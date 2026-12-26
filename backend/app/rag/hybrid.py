"""
Hybrid Retrieval Engine (v1.2):
- Dense vector retrieval (Gemini embeddings via google-genai, MockEmbedding fallback)
- Sparse keyword retrieval (BM25Okapi over LlamaIndex docstore nodes)
- Weighted Reciprocal Rank Fusion (RRF)
- Cross-encoder re-ranking (FlashRank ONNX, with graceful RRF fallback)
"""

import asyncio
import hashlib
import json
import logging
import os
import re
import threading
from typing import Any

from app.config import settings
from app.rag import elasticsearch_store as es_store
from google import genai
from google.genai import types
from llama_index.core.embeddings import BaseEmbedding, MockEmbedding
from llama_index.core.schema import BaseNode, NodeWithScore
from pydantic import Field
from rank_bm25 import BM25Okapi

logger = logging.getLogger(__name__)

RETRIEVAL_META_FILENAME = "retrieval_meta.json"
BM25_MODEL_FILENAME = "bm25_model.pkl"
TOKEN_PATTERN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "has", "have", "in", "is", "it", "of", "on", "or", "that", "the", "this",
    "to", "was", "were", "will", "with",
})

VALID_RETRIEVAL_MODES = ("hybrid", "dense", "bm25")


# ─── Chunk-Level Embedding Cache ──────────────────────────────────────────────

class ChunkEmbeddingCache:
    """
    Memory cache for document chunk embeddings during indexing.

    Keyed by sha256(chunk_text) so identical chunks within a document (or
    across chunks in the same indexing batch) skip the embedding API call.
    Redis persistence can be added later for cross-request reuse.
    """

    def __init__(self):
        self._memory_cache: dict[str, list[float]] = {}

    def _key(self, chunk_text: str) -> str:
        return f"embcache:{hashlib.sha256(chunk_text.encode('utf-8')).hexdigest()[:32]}"

    def get(self, chunk_text: str) -> list[float] | None:
        """Retrieve a cached embedding vector for a chunk, or None."""
        return self._memory_cache.get(self._key(chunk_text))

    def set(self, chunk_text: str, vector: list[float]) -> None:
        """Store an embedding vector for a chunk."""
        self._memory_cache[self._key(chunk_text)] = vector

    def invalidate_document(self, doc_id: str) -> int:
        """No-op for content-hash-keyed cache (kept for interface compatibility)."""
        return 0


_chunk_embedding_cache = ChunkEmbeddingCache()


# ─── Dense Embedding Backend ─────────────────────────────────────────────────


class GeminiEmbeddingModel(BaseEmbedding):
    """LlamaIndex embedding adapter backed by the modern google-genai SDK."""

    api_key: str = Field(description="Google Gemini API key")
    model_name: str = Field(default="gemini-embedding-001", description="Primary embedding model")
    output_dimensionality: int = Field(default=768, description="Target embedding vector dimension")
    fallback_models: list[str] = Field(
        default_factory=lambda: ["text-embedding-004"],
        description="Fallback embedding models tried in order on non-auth errors",
    )

    def _embed(self, contents: list[str], task_type: str) -> list[list[float]]:
        client = genai.Client(api_key=self.api_key, http_options={"timeout": 30000})
        models_to_try = [self.model_name] + [
            m for m in self.fallback_models if m != self.model_name
        ]
        config = types.EmbedContentConfig(
            task_type=task_type,
            output_dimensionality=self.output_dimensionality,
        )

        last_err: Exception | None = None
        for model in models_to_try:
            try:
                response = client.models.embed_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
                embeddings = getattr(response, "embeddings", None) or []
                if not embeddings:
                    raise ValueError(f"Empty embedding response from model {model}")
                return [list(emb.values) for emb in embeddings]
            except Exception as err:
                last_err = err
                err_str = str(err).lower()
                logger.warning(
                    f"Gemini embedding model '{model}' failed: {type(err).__name__}: {err}"
                )
                if any(t in err_str for t in ("401", "403", "invalid_api_key", "unauthorized")):
                    break

        raise RuntimeError(f"All Gemini embedding models failed: {last_err}")

    def _get_query_embedding(self, query: str) -> list[float]:
        return self._embed([query], task_type="RETRIEVAL_QUERY")[0]

    async def _aget_query_embedding(self, query: str) -> list[float]:
        return await asyncio.to_thread(self._get_query_embedding, query)

    def _get_text_embedding(self, text: str) -> list[float]:
        return self._embed([text], task_type="RETRIEVAL_DOCUMENT")[0]

    def _get_text_embeddings(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        all_vectors: list[list[float]] = []
        batch_size = 100
        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            # Check cache first; only embed uncached texts
            cached: list[list[float] | None] = [
                _chunk_embedding_cache.get(t) for t in batch
            ]
            to_embed = [(j, t) for j, (t, c) in enumerate(zip(batch, cached)) if c is None]
            if to_embed:
                embeddings = self._embed([t for _, t in to_embed], task_type="RETRIEVAL_DOCUMENT")
                for (j, _), vec in zip(to_embed, embeddings):
                    _chunk_embedding_cache.set(batch[j], vec)
                    cached[j] = vec
            all_vectors.extend(c for c in cached if c is not None)
        return all_vectors


def get_embed_metadata() -> dict[str, Any]:
    """Describes the currently active embedding model for index compatibility checks."""
    if settings.FORCE_MOCK_LLM or not settings.GEMINI_API_KEY:
        return {
            "embed_provider": "mock",
            "embed_model": "mock-embedding",
            "embed_dim": 1536,
        }
    return {
        "embed_provider": "gemini",
        "embed_model": settings.GEMINI_EMBEDDING_MODEL,
        "embed_dim": settings.GEMINI_EMBEDDING_DIM,
    }


def get_embed_model() -> BaseEmbedding:
    """Returns GeminiEmbeddingModel when configured, else MockEmbedding."""
    if settings.FORCE_MOCK_LLM or not settings.GEMINI_API_KEY:
        return MockEmbedding(embed_dim=1536)
    return GeminiEmbeddingModel(
        api_key=settings.GEMINI_API_KEY,
        model_name=settings.GEMINI_EMBEDDING_MODEL,
        output_dimensionality=settings.GEMINI_EMBEDDING_DIM,
    )


def write_retrieval_meta(persist_dir: str, meta: dict[str, Any] | None = None) -> None:
    """Persists embedding metadata alongside a LlamaIndex vector store."""
    payload = meta or get_embed_metadata()
    path = os.path.join(persist_dir, RETRIEVAL_META_FILENAME)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f)


def read_retrieval_meta(persist_dir: str) -> dict[str, Any] | None:
    """Reads embedding metadata for a persisted index if present."""
    path = os.path.join(persist_dir, RETRIEVAL_META_FILENAME)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as err:
        logger.warning(f"Failed to read {path}: {err}")
        return None


def _inspect_stored_embed_dim(persist_dir: str) -> int | None:
    """Best-effort detection of vector dimension from legacy default__vector_store.json."""
    vs_path = os.path.join(persist_dir, "default__vector_store.json")
    if not os.path.exists(vs_path):
        return None
    try:
        with open(vs_path, encoding="utf-8") as f:
            data = json.load(f)
        embedding_dict = data.get("embedding_dict") or {}
        for vec in embedding_dict.values():
            if isinstance(vec, list) and vec:
                return len(vec)
    except Exception as err:
        logger.warning(f"Could not inspect vector dim in {vs_path}: {err}")
    return None


def _check_dense_compatibility(persist_dir: str | None) -> tuple[bool, str | None]:
    """
    Verifies that the active embed_model matches the persisted index vectors.
    Prevents numpy shape mismatches or mixing mock vectors with real Gemini vectors.
    """
    if not persist_dir or not os.path.exists(persist_dir):
        return True, None

    active = get_embed_metadata()
    stored = read_retrieval_meta(persist_dir)

    if stored is not None:
        if stored.get("embed_provider") != active["embed_provider"]:
            return (
                False,
                f"embed_provider_mismatch:{stored.get('embed_provider')}!={active['embed_provider']}",
            )
        if stored.get("embed_dim") != active["embed_dim"]:
            return (
                False,
                f"embed_dim_mismatch:{stored.get('embed_dim')}!={active['embed_dim']}",
            )
        return True, None

    # Legacy index without retrieval_meta.json — inspect stored vector dim
    stored_dim = _inspect_stored_embed_dim(persist_dir)
    if stored_dim is not None and stored_dim != active["embed_dim"]:
        return False, f"legacy_embed_dim_mismatch:{stored_dim}!={active['embed_dim']}"

    return True, None


# ─── Sparse BM25 Retrieval ───────────────────────────────────────────────────


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenizer with light stopword filtering."""
    if not text:
        return []
    tokens = TOKEN_PATTERN.findall(text.lower())
    filtered = [t for t in tokens if t not in STOPWORDS]
    return filtered if filtered else tokens


# ─── BM25 Model Persistence ───────────────────────────────────────────────────

def _bm25_model_path(persist_dir: str) -> str:
    return os.path.join(persist_dir, BM25_MODEL_FILENAME)


def _corpus_hash(tokenized_corpus: list[list[str]]) -> str:
    """Deterministic hash of the tokenized corpus for cache invalidation."""
    raw = "|".join(" ".join(toks) for toks in tokenized_corpus)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def save_bm25_model(
    persist_dir: str,
    bm25: BM25Okapi,
    tokenized_corpus: list[list[str]],
    node_ids: list[str],
) -> None:
    """
    Persist the BM25 model data as JSON to disk (no pickle).

    Only safe, data-only structures are serialized: tokenized corpus,
    node IDs, and corpus hash. The BM25Okapi model is rebuilt from the
    tokenized corpus on load, avoiding pickle deserialization entirely.
    This prevents remote code execution via crafted pickle payloads.
    """
    try:
        os.makedirs(persist_dir, exist_ok=True)
        payload = {
            "tokenized_corpus": tokenized_corpus,
            "node_ids": node_ids,
            "corpus_hash": _corpus_hash(tokenized_corpus),
        }
        with open(_bm25_model_path(persist_dir), "w", encoding="utf-8") as f:
            json.dump(payload, f)
        logger.debug(f"Saved BM25 model (JSON) to {_bm25_model_path(persist_dir)}")
    except Exception as err:
        logger.warning(f"Failed to save BM25 model: {err}")


def load_bm25_model(persist_dir: str) -> dict[str, Any] | None:
    """
    Load a persisted BM25 model data from JSON (no pickle).

    Rebuilds the BM25Okapi model from the stored tokenized corpus,
    eliminating the risk of arbitrary code execution from malicious
    pickle payloads.
    """
    path = _bm25_model_path(persist_dir)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if not isinstance(payload, dict):
            return None
        if "tokenized_corpus" not in payload or "node_ids" not in payload:
            return None

        # Rebuild BM25Okapi from tokenized corpus (no deserialization of objects)
        bm25 = BM25Okapi(payload["tokenized_corpus"])

        return {
            "bm25": bm25,
            "tokenized_corpus": payload["tokenized_corpus"],
            "node_ids": payload["node_ids"],
            "corpus_hash": payload.get("corpus_hash"),
        }
    except Exception as err:
        logger.warning(f"Failed to load BM25 model from {path}: {err}")
        return None


def _clone_node_with_metadata(node: BaseNode, extra_meta: dict[str, Any]) -> BaseNode:
    """Returns a shallow copy of a node with merged metadata to avoid mutating docstore."""
    copied = node.model_copy(deep=False)
    merged_meta = dict(node.metadata or {})
    merged_meta.update(extra_meta)
    copied.metadata = merged_meta
    return copied


def bm25_retrieve(
    nodes: list[BaseNode],
    query: str,
    top_k: int = 15,
    bm25_model: BM25Okapi | None = None,
    tokenized_corpus: list[list[str]] | None = None,
    filtered_nodes: list[BaseNode] | None = None,
) -> list[NodeWithScore]:
    """
    Scores docstore nodes against query using BM25Okapi.
    Handles empty corpora and single-node corpora (where Okapi IDF collapses to 0).

    If `bm25_model` is provided (from a persisted cache), skips model building
    and scores the query directly against the existing model.
    """
    if not nodes or not query or top_k <= 0:
        return []

    query_tokens = tokenize(query)
    if not query_tokens:
        return []

    if bm25_model is not None and filtered_nodes is not None:
        # Use pre-built model (from persisted cache)
        scores = bm25_model.get_scores(query_tokens)
        scored = [
            (idx, float(score))
            for idx, score in enumerate(scores)
            if score > 0.0
        ]
        if not scored:
            return []
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return [
            NodeWithScore(node=_clone_node_with_metadata(filtered_nodes[idx], {}), score=score)
            for idx, score in scored[:top_k]
        ]

    # Build model from scratch (original behavior)
    tokenized_corpus_local = [
        tokenize(n.get_content() if hasattr(n, "get_content") else (n.text or "")) for n in nodes
    ]
    non_empty_indices = [i for i, toks in enumerate(tokenized_corpus_local) if toks]
    if not non_empty_indices:
        return []

    filtered_nodes_local = [nodes[i] for i in non_empty_indices]
    filtered_corpus = [tokenized_corpus_local[i] for i in non_empty_indices]

    if len(filtered_nodes_local) == 1:
        # Single-chunk doc: BM25Okapi IDF is 0 for terms present in the only doc,
        # so compute exact unique query-term coverage ratio instead.
        doc_token_set = set(filtered_corpus[0])
        hits = sum(1 for qt in set(query_tokens) if qt in doc_token_set)
        if hits == 0:
            return []
        overlap_score = hits / len(set(query_tokens))
        return [NodeWithScore(node=_clone_node_with_metadata(filtered_nodes_local[0], {}), score=float(overlap_score))]

    bm25 = BM25Okapi(filtered_corpus)
    scores = bm25.get_scores(query_tokens)

    scored = [
        (idx, float(score))
        for idx, score in enumerate(scores)
        if score > 0.0
    ]
    if not scored:
        return []

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [
        NodeWithScore(node=_clone_node_with_metadata(filtered_nodes_local[idx], {}), score=score)
        for idx, score in scored[:top_k]
    ]


def bm25_retrieve_cached(
    persist_dir: str | None,
    nodes: list[BaseNode],
    query: str,
    top_k: int = 15,
) -> list[NodeWithScore]:
    """
    BM25 retrieval with persisted model caching.

    On first call, builds the BM25Okapi model and persists it to disk.
    On subsequent calls, loads the persisted model and skips re-tokenization
    of the full corpus, scoring only the query against the cached model.
    """
    if not nodes or not query or top_k <= 0:
        return []

    tokenized_corpus = [
        tokenize(n.get_content() if hasattr(n, "get_content") else (n.text or "")) for n in nodes
    ]
    non_empty_indices = [i for i, toks in enumerate(tokenized_corpus) if toks]
    if not non_empty_indices:
        return []

    filtered_nodes = [nodes[i] for i in non_empty_indices]
    filtered_corpus = [tokenized_corpus[i] for i in non_empty_indices]
    node_ids = [
        str(getattr(filtered_nodes[i], "node_id", None) or getattr(filtered_nodes[i], "id_", i))
        for i in range(len(filtered_nodes))
    ]

    # Single-chunk doc: no model needed
    if len(filtered_nodes) == 1:
        doc_token_set = set(filtered_corpus[0])
        query_tokens = tokenize(query)
        hits = sum(1 for qt in set(query_tokens) if qt in doc_token_set)
        if hits == 0:
            return []
        overlap_score = hits / len(set(query_tokens))
        return [NodeWithScore(node=_clone_node_with_metadata(filtered_nodes[0], {}), score=float(overlap_score))]

    # Try to load persisted model
    bm25 = None
    if persist_dir:
        cached = load_bm25_model(persist_dir)
        if cached is not None:
            cached_hash = cached.get("corpus_hash")
            current_hash = _corpus_hash(filtered_corpus)
            if cached_hash == current_hash:
                bm25 = cached["bm25"]
                logger.debug(f"Loaded persisted BM25 model from {persist_dir}")

    # Build if not cached
    if bm25 is None:
        bm25 = BM25Okapi(filtered_corpus)
        if persist_dir:
            save_bm25_model(persist_dir, bm25, filtered_corpus, node_ids)

    scores = bm25.get_scores(tokenize(query))

    scored = [
        (idx, float(score))
        for idx, score in enumerate(scores)
        if score > 0.0
    ]
    if not scored:
        return []

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return [
        NodeWithScore(node=_clone_node_with_metadata(filtered_nodes[idx], {}), score=score)
        for idx, score in scored[:top_k]
    ]


# ─── Reciprocal Rank Fusion (RRF) ────────────────────────────────────────────


def _node_key(nws: NodeWithScore) -> str:
    node = nws.node
    node_id = getattr(node, "node_id", None) or getattr(node, "id_", None)
    if node_id:
        return str(node_id)
    text = (node.get_content() if hasattr(node, "get_content") else (node.text or "")).strip()
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def reciprocal_rank_fusion(
    dense_nodes: list[NodeWithScore],
    sparse_nodes: list[NodeWithScore],
    k: int = 60,
    dense_weight: float = 0.5,
    sparse_weight: float = 0.5,
) -> list[NodeWithScore]:
    """
    Combines dense and sparse ranked lists via weighted Reciprocal Rank Fusion:
      RRF(d) = w_dense / (k + rank_dense(d)) + w_sparse / (k + rank_sparse(d))
    """
    k = max(1, int(k))
    fused: dict[str, dict[str, Any]] = {}

    for rank, nws in enumerate(dense_nodes, start=1):
        key = _node_key(nws)
        entry = fused.setdefault(
            key,
            {
                "node": nws.node,
                "rrf_score": 0.0,
                "dense_rank": None,
                "bm25_rank": None,
                "dense_score": None,
                "bm25_score": None,
                "sources": [],
            },
        )
        entry["rrf_score"] += dense_weight / (k + rank)
        entry["dense_rank"] = rank
        entry["dense_score"] = float(nws.score) if nws.score is not None else None
        if "dense" not in entry["sources"]:
            entry["sources"].append("dense")

    for rank, nws in enumerate(sparse_nodes, start=1):
        key = _node_key(nws)
        entry = fused.setdefault(
            key,
            {
                "node": nws.node,
                "rrf_score": 0.0,
                "dense_rank": None,
                "bm25_rank": None,
                "dense_score": None,
                "bm25_score": None,
                "sources": [],
            },
        )
        entry["rrf_score"] += sparse_weight / (k + rank)
        entry["bm25_rank"] = rank
        entry["bm25_score"] = float(nws.score) if nws.score is not None else None
        if "bm25" not in entry["sources"]:
            entry["sources"].append("bm25")

    ranked = sorted(fused.values(), key=lambda e: e["rrf_score"], reverse=True)
    result: list[NodeWithScore] = []
    for entry in ranked:
        retrieval_info = {
            "sources": entry["sources"],
            "dense_rank": entry["dense_rank"],
            "bm25_rank": entry["bm25_rank"],
            "dense_score": entry["dense_score"],
            "bm25_score": entry["bm25_score"],
            "rrf_score": round(entry["rrf_score"], 6),
        }
        copied_node = _clone_node_with_metadata(entry["node"], {"retrieval": retrieval_info})
        result.append(NodeWithScore(node=copied_node, score=float(entry["rrf_score"])))
    return result


# ─── Cross-Encoder Re-Ranking (FlashRank ONNX) ───────────────────────────────


class CrossEncoderReranker:
    """Lazy-loaded FlashRank ONNX cross-encoder with thread-safe initialization."""

    def __init__(self, model_name: str, cache_dir: str):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self._ranker: Any = None
        self._failed: bool = False
        self._lock = threading.Lock()

    def _get_ranker(self) -> Any:
        if self._ranker is not None:
            return self._ranker
        if self._failed:
            return None
        with self._lock:
            if self._ranker is not None:
                return self._ranker
            if self._failed:
                return None
            try:
                from flashrank import Ranker

                os.makedirs(self.cache_dir, exist_ok=True)
                self._ranker = Ranker(model_name=self.model_name, cache_dir=self.cache_dir)
                logger.info(f"FlashRank cross-encoder loaded: {self.model_name}")
            except Exception as err:
                self._failed = True
                logger.warning(
                    f"FlashRank initialization failed ({self.model_name}); falling back to RRF ordering: {err}"
                )
                return None
        return self._ranker

    def rerank(
        self,
        query: str,
        nodes: list[NodeWithScore],
        top_k: int,
        enabled: bool = True,
    ) -> tuple[list[NodeWithScore], bool]:
        """
        Re-ranks candidate nodes against query using FlashRank.
        Returns (top_k_nodes, was_reranked). Falls back to input order on any error.
        """
        if not nodes:
            return [], False
        if not enabled or settings.FORCE_MOCK_LLM or len(nodes) <= 1:
            return nodes[:top_k], False

        ranker = self._get_ranker()
        if ranker is None:
            return nodes[:top_k], False

        try:
            from flashrank import RerankRequest

            passages = [
                {
                    "id": idx,
                    "text": (
                        nws.node.get_content()
                        if hasattr(nws.node, "get_content")
                        else (nws.node.text or "")
                    )[:2000],
                }
                for idx, nws in enumerate(nodes)
            ]
            request = RerankRequest(query=query, passages=passages)
            ranked = ranker.rerank(request)

            reranked_nodes: list[NodeWithScore] = []
            for item in ranked[:top_k]:
                idx = item["id"]
                ce_score = float(item.get("score", 0.0))
                orig = nodes[idx]
                prev_retrieval = dict((orig.node.metadata or {}).get("retrieval") or {})
                prev_retrieval["rerank_score"] = round(ce_score, 6)
                copied_node = _clone_node_with_metadata(
                    orig.node,
                    {"retrieval": prev_retrieval},
                )
                reranked_nodes.append(NodeWithScore(node=copied_node, score=ce_score))

            return reranked_nodes, True
        except Exception as err:
            logger.warning(f"FlashRank rerank failed; falling back to RRF order: {err}")
            return nodes[:top_k], False


_reranker_instance: CrossEncoderReranker | None = None
_reranker_lock = threading.Lock()


def get_reranker() -> CrossEncoderReranker:
    """Returns process-wide singleton CrossEncoderReranker configured from settings."""
    global _reranker_instance
    if (
        _reranker_instance is None
        or _reranker_instance.model_name != settings.RERANK_MODEL
        or _reranker_instance.cache_dir != settings.RERANK_CACHE_DIR
    ):
        with _reranker_lock:
            if (
                _reranker_instance is None
                or _reranker_instance.model_name != settings.RERANK_MODEL
                or _reranker_instance.cache_dir != settings.RERANK_CACHE_DIR
            ):
                _reranker_instance = CrossEncoderReranker(
                    model_name=settings.RERANK_MODEL,
                    cache_dir=settings.RERANK_CACHE_DIR,
                )
    return _reranker_instance


def rerank_nodes(
    query: str,
    nodes: list[NodeWithScore],
    top_k: int = 5,
    enabled: bool | None = None,
) -> tuple[list[NodeWithScore], bool]:
    """Convenience helper for single- or cross-document cross-encoder re-ranking."""
    use_rerank = settings.RERANK_ENABLED if enabled is None else enabled
    return get_reranker().rerank(query=query, nodes=nodes, top_k=top_k, enabled=use_rerank)


# ─── Orchestrator ────────────────────────────────────────────────────────────


def hybrid_retrieve(
    index: Any,
    query: str,
    top_k: int = 5,
    persist_dir: str | None = None,
    mode: str | None = None,
    dense_weight: float | None = None,
    sparse_weight: float | None = None,
    rrf_k: int | None = None,
    candidate_k: int | None = None,
    rerank_enabled: bool | None = None,
    user_id: str | None = None,
    doc_id: str | None = None,
    explain: bool = False,
) -> tuple[list[NodeWithScore], dict[str, Any]]:
    """
    Runs hybrid retrieval (dense + BM25 -> RRF -> FlashRank cross-encoder re-ranking)
    against a loaded LlamaIndex VectorStoreIndex.

    When `explain=True`, the returned meta includes per-node retrieval details
    (dense rank/score, BM25 rank/score, RRF contribution, rerank score) for
    observability and the /retrieval/explain endpoint.
    """
    requested_mode = (mode or settings.RETRIEVAL_MODE or "hybrid").lower()
    if requested_mode not in VALID_RETRIEVAL_MODES:
        requested_mode = "hybrid"
    if not settings.HYBRID_SEARCH_ENABLED and mode is None:
        requested_mode = "dense"

    w_dense = settings.DENSE_WEIGHT if dense_weight is None else max(0.0, float(dense_weight))
    w_sparse = settings.BM25_WEIGHT if sparse_weight is None else max(0.0, float(sparse_weight))
    if w_dense == 0.0 and w_sparse == 0.0:
        w_dense, w_sparse = 0.5, 0.5

    k_rrf = settings.RRF_K if rrf_k is None else int(rrf_k)
    cand_k = max(top_k, settings.RETRIEVAL_CANDIDATE_K if candidate_k is None else int(candidate_k))
    use_rerank = settings.RERANK_ENABLED if rerank_enabled is None else bool(rerank_enabled)

    embed_model = get_embed_model()
    dense_nodes: list[NodeWithScore] = []
    sparse_nodes: list[NodeWithScore] = []
    dense_skipped_reason: str | None = None

    # 1. Dense vector retrieval
    if requested_mode in ("hybrid", "dense"):
        compatible, mismatch_reason = _check_dense_compatibility(persist_dir)
        if compatible:
            try:
                retriever = index.as_retriever(
                    similarity_top_k=cand_k,
                    embed_model=embed_model,
                )
                dense_nodes = list(retriever.retrieve(query) or [])
            except Exception as err:
                dense_skipped_reason = f"dense_error:{type(err).__name__}"
                logger.warning(f"Dense retrieval failed ({err}); continuing with BM25 if enabled.")
        else:
            dense_skipped_reason = mismatch_reason
            logger.warning(
                f"Skipping dense retrieval for {persist_dir} ({mismatch_reason}); using BM25 fallback."
            )

    # 2. Sparse retrieval: optional Elasticsearch BM25 adapter, falling back to in-memory BM25Okapi
    sparse_backend = "none"
    if requested_mode in ("hybrid", "bm25") or (requested_mode == "dense" and dense_skipped_reason):
        docstore_nodes = list(index.docstore.docs.values()) if getattr(index, "docstore", None) else []
        es_hits = None
        if user_id and doc_id and es_store.is_configured():
            nodes_by_id = {
                str(getattr(n, "node_id", None) or getattr(n, "id_", "")): n
                for n in docstore_nodes
            }
            es_hits = es_store.search_nodes(
                user_id=user_id,
                doc_id=doc_id,
                query=query,
                nodes_by_id=nodes_by_id,
                top_k=cand_k,
            )
        if es_hits is not None:
            sparse_nodes = es_hits
            sparse_backend = "elasticsearch"
        else:
            sparse_nodes = bm25_retrieve_cached(persist_dir, docstore_nodes, query, top_k=cand_k)
            sparse_backend = "bm25_okapi"

    # 3. Fuse candidates via Reciprocal Rank Fusion
    if requested_mode == "dense" and dense_nodes:
        fused_nodes = reciprocal_rank_fusion(
            dense_nodes, [], k=k_rrf, dense_weight=1.0, sparse_weight=0.0
        )
        effective_mode = "dense"
    elif requested_mode == "bm25" or (not dense_nodes and sparse_nodes):
        fused_nodes = reciprocal_rank_fusion(
            [], sparse_nodes, k=k_rrf, dense_weight=0.0, sparse_weight=1.0
        )
        effective_mode = "bm25"
    else:
        fused_nodes = reciprocal_rank_fusion(
            dense_nodes,
            sparse_nodes,
            k=k_rrf,
            dense_weight=w_dense,
            sparse_weight=w_sparse,
        )
        effective_mode = "hybrid"

    if not fused_nodes:
        raise ValueError("NO_CONTENT_RETRIEVED")

    # Build explain info before re-ranking (captures pre-rerank RRF scores)
    explain_nodes: list[dict[str, Any]] | None = None
    if explain:
        explain_nodes = []
        for nws in fused_nodes:
            retrieval_info = (nws.node.metadata or {}).get("retrieval") or {}
            explain_nodes.append({
                "node_id": str(getattr(nws.node, "node_id", None) or getattr(nws.node, "id_", "")),
                "text_preview": (nws.node.get_content() if hasattr(nws.node, "get_content") else (nws.node.text or ""))[:200],
                "dense_rank": retrieval_info.get("dense_rank"),
                "bm25_rank": retrieval_info.get("bm25_rank"),
                "dense_score": retrieval_info.get("dense_score"),
                "bm25_score": retrieval_info.get("bm25_score"),
                "rrf_score": retrieval_info.get("rrf_score"),
                "sources": retrieval_info.get("sources", []),
                "page_label": nws.node.metadata.get("page_label") if nws.node.metadata else None,
                "file_name": nws.node.metadata.get("file_name") if nws.node.metadata else None,
            })

    # 4. Cross-encoder re-ranking down to top_k
    rerank_pool = fused_nodes[:cand_k]
    final_nodes, was_reranked = rerank_nodes(
        query=query,
        nodes=rerank_pool,
        top_k=top_k,
        enabled=use_rerank,
    )

    # Attach rerank scores to explain info
    if explain and explain_nodes is not None:
        rerank_score_by_id: dict[str, float] = {}
        for nws in final_nodes:
            nid = str(getattr(nws.node, "node_id", None) or getattr(nws.node, "id_", ""))
            retrieval_info = (nws.node.metadata or {}).get("retrieval") or {}
            rerank_score_by_id[nid] = retrieval_info.get("rerank_score", 0.0)
        for item in explain_nodes:
            item["rerank_score"] = rerank_score_by_id.get(item["node_id"])

    meta = {
        "requested_mode": requested_mode,
        "mode": effective_mode,
        "sparse_backend": sparse_backend,
        "dense_count": len(dense_nodes),
        "bm25_count": len(sparse_nodes),
        "fused_count": len(fused_nodes),
        "reranked": was_reranked,
        "rerank_model": settings.RERANK_MODEL if was_reranked else None,
        "dense_skipped_reason": dense_skipped_reason,
    }
    if explain and explain_nodes is not None:
        meta["explain_nodes"] = explain_nodes
    return final_nodes, meta
