import os
import tempfile
import shutil
import uuid
import hashlib
import math
from typing import AsyncGenerator
from contextvars import ContextVar
from sqlalchemy.ext.asyncio import AsyncSession
from llama_index.core import VectorStoreIndex, SimpleDirectoryReader, Settings
from llama_index.core.llms.mock import MockLLM
from llama_index.core.embeddings import MockEmbedding
from llama_index.core.node_parser import SentenceSplitter
from llama_index.core.schema import NodeWithScore
from app.config import settings
from app.rag import elasticsearch_store as es_store
from app.rag.hybrid import (
    get_embed_model,
    get_embed_metadata,
    write_retrieval_meta,
    hybrid_retrieve,
    rerank_nodes,
)
from app.rag.retrieval_telemetry import record_query
from app.rag.semantic_cache import semantic_cache
from app.rag.query_router import plan_query, format_plan_instructions, expand_query
from app.rag.text_utils import sanitize_text
from app.storage.r2_client import delete_file, get_r2_client
import logging
from google import genai
from groq import Groq

logger = logging.getLogger(__name__)


def _safe_persist_dir(user_id: str | int, doc_id: str | int) -> str:
    """Construct a persist directory path that is guaranteed to be under
    STORAGE_INDICES_DIR, preventing path traversal attacks.

    user_id and doc_id are expected to be UUIDs (hex strings), but this
    function validates the resolved path as defense-in-depth.
    """
    base_dir = os.path.realpath(settings.STORAGE_INDICES_DIR)
    target_dir = os.path.realpath(os.path.join(base_dir, str(user_id), str(doc_id)))

    # Ensure the resolved path is still under the base directory
    if not target_dir.startswith(base_dir + os.sep) and target_dir != base_dir:
        raise ValueError(f"Path traversal detected: {target_dir} is outside {base_dir}")

    return target_dir


def _safe_error_message(exc: Exception, default: str = "An internal error occurred.") -> str:
    """Return a sanitized error message safe for client consumption.

    Raw exception strings can leak stack traces, file paths, dependency
    versions, or other sensitive information. This helper returns a generic
    message unless the exception is a known safe type.
    """
    # Known safe error codes that are intentionally leaked to clients
    safe_codes = {
        "NO_CONTENT_RETRIEVED",
        "EMPTY_DOCUMENT",
        "CHAT_NOT_FOUND",
        "DOCUMENT_NOT_FOUND",
        "INVALID_PROVIDER",
        "CIRCUIT_OPEN",
        "PROVIDER_UNAVAILABLE",
        "WORKSPACE_NOT_FOUND",
        "PROJECT_NOT_FOUND",
        "UNIFIED_CHAT_NOT_FOUND",
        "INVALID_FILE_TYPE",
        "INVALID_FILE_SIGNATURE",
        "FILE_TOO_LARGE",
        "EMPTY_FILE",
    }
    exc_str = _safe_error_message(exc)
    if exc_str in safe_codes:
        return exc_str
    return default

# Async-task-local retrieval telemetry populated by retrieve_context()
_last_retrieval_meta: ContextVar[dict | None] = ContextVar("_last_retrieval_meta", default=None)
_active_retrieval_config: ContextVar[dict | None] = ContextVar("_active_retrieval_config", default=None)


def _aggregate_retrieval_meta(meta_list: list[dict], cross_doc_reranked: bool) -> dict | None:
    """Aggregates per-document retrieval telemetry for unified/workspace queries."""
    if not meta_list:
        return None
    modes = {m.get("mode") for m in meta_list if m.get("mode")}
    mode = next(iter(modes)) if len(modes) == 1 else "hybrid"
    return {
        "mode": mode,
        "docs_searched": len(meta_list),
        "dense_count": sum(m.get("dense_count", 0) for m in meta_list),
        "bm25_count": sum(m.get("bm25_count", 0) for m in meta_list),
        "reranked": cross_doc_reranked or any(m.get("reranked") for m in meta_list),
        "cross_doc_reranked": cross_doc_reranked,
    }


def _semantic_cache_opts(retrieval_config: dict | None) -> tuple[bool, float | None, str]:
    cfg = retrieval_config or {}
    enabled = bool(cfg.get("semantic_cache_enabled", settings.SEMANTIC_CACHE_ENABLED))
    threshold = cfg.get("semantic_cache_threshold")
    mode = str(cfg.get("retrieval_mode") or settings.RETRIEVAL_MODE or "hybrid")
    return enabled, threshold, mode


def _agentic_routing_opts(retrieval_config: dict | None) -> tuple[bool, int]:
    cfg = retrieval_config or {}
    enabled = bool(cfg.get("agentic_routing_enabled", settings.AGENTIC_ROUTING_ENABLED))
    try:
        max_sq = max(2, min(6, int(cfg.get("max_sub_queries", settings.AGENTIC_MAX_SUB_QUERIES))))
    except (TypeError, ValueError):
        max_sq = settings.AGENTIC_MAX_SUB_QUERIES
    return enabled, max_sq


def _dedup_subquery_nodes(tagged_nodes: list[tuple[str, object]]) -> list:
    """Deduplicates nodes retrieved across multiple sub-queries, keeping highest score."""
    by_text: dict[str, tuple[object, list[str]]] = {}
    for sub_q, nws in tagged_nodes:
        text = (nws.node.text or "").strip()
        if not text:
            continue
        existing = by_text.get(text)
        if existing is None:
            by_text[text] = (nws, [sub_q])
        else:
            prev_nws, q_list = existing
            if sub_q not in q_list:
                q_list.append(sub_q)
            if (nws.score or 0.0) > (prev_nws.score or 0.0):
                by_text[text] = (nws, q_list)

    merged = []
    for nws, q_list in by_text.values():
        if hasattr(nws.node, "metadata") and isinstance(nws.node.metadata, dict):
            nws.node.metadata["matched_sub_queries"] = q_list
        merged.append(nws)
    merged.sort(key=lambda x: x.score or 0.0, reverse=True)
    return merged


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 characters per token."""
    return max(1, len(text) // 4)


def _self_correct_query(query: str) -> str:
    """
    Self-correction for failed retrieval.

    Rewrites the query to be broader and more likely to match document content:
    - Removes negation words (not, no, never, without, etc.)
    - Removes restrictive qualifiers (exactly, specifically, only)
    - Keeps key content terms

    Returns the corrected query, or the original if no correction applies.
    """
    if not query:
        return query

    corrected = query.strip()

    # Remove negation words
    negation_patterns = [
        r"\bnot\b", r"\bno\b", r"\bnever\b", r"\bwithout\b", r"\bnone\b",
        r"\bneither\b", r"\bnor\b",
    ]
    for pat in negation_patterns:
        corrected = re.sub(pat, "", corrected, flags=re.IGNORECASE)

    # Remove restrictive qualifiers
    restrictive_patterns = [
        r"\bexactly\b", r"\bspecifically\b", r"\bonly\b", r"\bjust\b",
        r"\bsimply\b", r"\bmerely\b",
    ]
    for pat in restrictive_patterns:
        corrected = re.sub(pat, "", corrected, flags=re.IGNORECASE)

    # Clean up extra whitespace and punctuation
    corrected = re.sub(r"\s+", " ", corrected).strip()
    corrected = re.sub(r"[,;:]\s*$", "", corrected).strip()

    # If correction removed too much, return original
    if len(corrected) < 3 or corrected.lower() == query.lower():
        return query

    return corrected


def _mmr_diversify(
    nodes: list[NodeWithScore],
    query: str,
    top_k: int,
    lambda_param: float = 0.7,
    max_per_page: int = 2,
) -> list[NodeWithScore]:
    """
    Maximal Marginal Relevance diversification to prevent result clustering
    on a single page/section. Selects nodes that are both relevant to the
    query and dissimilar to already-selected nodes.
    """
    if not nodes or top_k <= 0:
        return []

    # Track per-page counts for diversification cap
    page_counts: dict[str, int] = {}
    selected: list[NodeWithScore] = []
    remaining = list(nodes)

    # Simple text-similarity proxy using word overlap
    def _text_overlap(a: str, b: str) -> float:
        tokens_a = set(a.lower().split())
        tokens_b = set(b.lower().split())
        if not tokens_a or not tokens_b:
            return 0.0
        intersection = len(tokens_a & tokens_b)
        union = len(tokens_a | tokens_b)
        return intersection / union if union > 0 else 0.0

    query_text = (query or "").lower()

    while remaining and len(selected) < top_k:
        best_idx = -1
        best_mmr_score = -float("inf")

        for i, candidate in enumerate(remaining):
            # Page cap check
            meta = candidate.node.metadata or {}
            page_key = str(meta.get("page_label", meta.get("page_num", "unknown")))
            if page_counts.get(page_key, 0) >= max_per_page:
                continue

            # Relevance: candidate's existing score (already RRF + rerank)
            relevance = float(candidate.score or 0.0)

            # Diversity: max similarity to already-selected nodes
            candidate_text = (candidate.node.get_content() if hasattr(candidate.node, "get_content") else (candidate.node.text or ""))
            if selected:
                max_sim = max(
                    _text_overlap(candidate_text, (s.node.get_content() if hasattr(s.node, "get_content") else (s.node.text or "")))
                    for s in selected
                )
            else:
                max_sim = 0.0

            # Also factor query relevance (how well candidate matches query terms)
            query_sim = _text_overlap(candidate_text, query_text)

            mmr = lambda_param * relevance - (1 - lambda_param) * max_sim + 0.1 * query_sim

            if mmr > best_mmr_score:
                best_mmr_score = mmr
                best_idx = i

        if best_idx == -1:
            break

        best = remaining.pop(best_idx)
        page_key = str((best.node.metadata or {}).get("page_label", best.node.metadata.get("page_num", "unknown")))
        page_counts[page_key] = page_counts.get(page_key, 0) + 1
        selected.append(best)

    return selected


def _truncate_context_by_tokens(
    nodes: list[NodeWithScore],
    max_tokens: int,
) -> tuple[list[NodeWithScore], bool]:
    """
    Truncates nodes to fit within a token budget, dropping lowest-scoring
    chunks first. Returns (truncated_nodes, was_truncated).
    """
    if not nodes:
        return nodes, False

    total = sum(_estimate_tokens((n.node.get_content() if hasattr(n.node, "get_content") else (n.node.text or ""))) for n in nodes)
    if total <= max_tokens:
        return nodes, False

    # Sort by score ascending (drop lowest first)
    sorted_nodes = sorted(nodes, key=lambda n: n.score or 0.0)
    kept: list[NodeWithScore] = []
    running = 0

    for n in sorted_nodes:
        text = n.node.get_content() if hasattr(n.node, "get_content") else (n.node.text or "")
        t = _estimate_tokens(text)
        if running + t > max_tokens:
            continue
        kept.append(n)
        running += t

    # Re-sort by score descending for presentation
    kept.sort(key=lambda n: n.score or 0.0, reverse=True)
    return kept, len(kept) < len(nodes)


async def _serve_semantic_cache_hit(
    db: AsyncSession,
    chat_obj,
    chat_id: uuid.UUID,
    user_id: uuid.UUID,
    doc_id: uuid.UUID | None,
    user_message: str,
    provider: str,
    hit: dict,
):
    """Persists a cached response + citations to DB and emits SSE token + done events."""
    import json
    from datetime import datetime, timedelta, timezone

    from app.models.citation import Citation
    from app.models.message import Message

    response_text = hit["response"]
    citations_data = hit.get("citations") or []
    now_time = datetime.now(timezone.utc)

    user_msg = Message(
        id=uuid.uuid4(),
        chat_id=chat_id,
        user_id=user_id,
        role="user",
        content=user_message,
        provider=None,
        doc_id=doc_id,
        created_at=now_time - timedelta(milliseconds=50),
    )
    assistant_msg = Message(
        id=uuid.uuid4(),
        chat_id=chat_id,
        user_id=user_id,
        role="assistant",
        content=response_text,
        provider=provider,
        doc_id=doc_id,
        created_at=now_time,
    )
    db.add(user_msg)
    db.add(assistant_msg)
    await db.flush()

    if citations_data:
        citation_values = [
            {
                "id": uuid.uuid4(),
                "message_id": assistant_msg.id,
                "document_id": uuid.UUID(c["document_id"]),
                "excerpt": sanitize_text(c["excerpt"]),
                "page_number": c.get("page_number"),
            }
            for c in citations_data
            if c.get("document_id")
        ]
        if citation_values:
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            for i in range(0, len(citation_values), 500):
                await db.execute(pg_insert(Citation).values(citation_values[i : i + 500]))

    if chat_obj is not None:
        chat_obj.last_provider = provider
    await db.commit()
    try:
        from app.cache import cache

        await cache.delete_pattern(f"chat:{chat_id}:messages:*")
        await cache.delete(f"chat:{chat_id}:meta")
        await cache.delete_pattern(f"user:{user_id}:chats:*")
    except Exception:
        pass

    yield f"data: {json.dumps({'type': 'token', 'content': response_text})}\n\n"
    done_payload = {
        "type": "done",
        "citations": citations_data,
        "message_id": str(assistant_msg.id),
        "cache": hit["cache"],
    }
    if hit.get("retrieval"):
        done_payload["retrieval"] = hit["retrieval"]
    yield f"data: {json.dumps(done_payload)}\n\n"

SUMMARIZATION_PROMPT = (
    "You are an expert summarizer. Summarize the following document.\n"
    "Document name: {filename}\n"
    "Document content:\n"
    "{text}\n\n"
    "Guidelines:\n"
    "- Provide a plain-text summary describing the contents.\n"
    "- Do not use markdown formatting (like bold, italics, bullets, headers). Use plain text paragraphs.\n"
    "- The summary must be strictly under 150 words and under 5000 characters.\n"
)

def generate_summary(text: str, filename: str) -> str:
    """
    Generates a summary of the document using LLM.
    Attempts Gemini first (via modern google.genai SDK), falls back to Groq,
    and falls back to an algorithmic summary if unconfigured or failed.
    """
    if settings.FORCE_MOCK_LLM:
        return f"Simulated summary for '{filename}': The document details key concepts and references with an overall size of {len(text)} characters. Eager-loaded in vector index and ready for search queries."

    truncated_text = text[:10000]
    prompt = SUMMARIZATION_PROMPT.format(filename=filename, text=truncated_text)

    # 1. Try Gemini via modern google.genai SDK
    if settings.GEMINI_API_KEY:
        try:
            client = genai.Client(api_key=settings.GEMINI_API_KEY, http_options={"timeout": 30000})
            for m in ["gemini-2.5-flash", "gemini-1.5-flash", "gemini-1.5-pro", "gemini-2.0-flash-exp"]:
                try:
                    res = client.models.generate_content(model=m, contents=prompt)
                    if res and res.text:
                        return res.text.strip()
                except Exception as m_err:
                    logger.error(f"model {m} failed: {type(m_err).__name__}: {repr(m_err)}", exc_info=True)
                    err_str = str(m_err).lower()
                    if any(term in err_str for term in ["401", "403", "invalid_api_key", "unauthorized"]):
                        break
                    continue
        except Exception as e:
            logger.error(f"google.genai summarization failed: {type(e).__name__}: {repr(e)}", exc_info=True)

    # 2. Try Groq (Fallback)
    if settings.GROQ_API_KEY:
        try:
            client = Groq(api_key=settings.GROQ_API_KEY)
            for m in ["llama-3.3-70b-versatile", "llama3-8b-8192", "mixtral-8x7b-32768"]:
                try:
                    completion = client.chat.completions.create(
                        messages=[{"role": "user", "content": prompt}],
                        model=m,
                    )
                    if completion and completion.choices and completion.choices[0].message.content:
                        return completion.choices[0].message.content.strip()
                except Exception as m_err:
                    logger.error(f"model {m} failed: {type(m_err).__name__}: {repr(m_err)}", exc_info=True)
                    err_str = str(m_err).lower()
                    if any(term in err_str for term in ["401", "403", "invalid_api_key", "unauthorized"]):
                        break
                    continue
        except Exception as e:
            logger.error(f"Groq summarization failed: {type(e).__name__}: {repr(e)}", exc_info=True)

    # 3. Dynamic excerpt fallback if API unavailable
    lines = [line.strip() for line in text.split('\n') if line.strip()]
    summary_excerpt = " ".join(lines[:3]) if lines else text[:300]
    return f"Document summary for '{filename}': {summary_excerpt[:350]}..."


# ─── OCR Fallback for Scanned PDFs ───────────────────────────────────────────

def _ocr_pdf(file_path: str) -> str:
    """
    Extract text from a scanned/image-based PDF using OCR.

    Converts each PDF page to an image and runs pytesseract OCR.
    Returns the concatenated text from all pages, or empty string on failure.
    """
    try:
        from pdf2image import convert_from_path
        import pytesseract

        images = convert_from_path(file_path, dpi=200)
        all_text = []
        for i, image in enumerate(images):
            try:
                page_text = pytesseract.image_to_string(image)
                if page_text.strip():
                    all_text.append(f"--- Page {i + 1} ---\n{page_text.strip()}")
            except Exception as e:
                logger.warning(f"OCR failed for page {i + 1}: {e}")
                continue

        if all_text:
            return "\n\n".join(all_text)
    except ImportError:
        logger.warning("OCR dependencies not installed (pdf2image, pytesseract). Scanned PDFs will fail.")
    except Exception as e:
        logger.warning(f"OCR extraction failed for {file_path}: {e}")

    return ""


# Global configuration to avoid default OpenAI API key errors
Settings.llm = MockLLM()
Settings.embed_model = MockEmbedding(embed_dim=1536)

def index_document(
    file_bytes: bytes,
    filename: str,
    user_id: str | int,
    doc_id: str | int,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> dict:
    """
    Parses document bytes according to its extension using LlamaIndex readers.
    Chunks the document using SentenceSplitter with user-configured chunk size/overlap,
    and indexes the document nodes.
    Serializes the index locally under {STORAGE_INDICES_DIR}/{user_id}/{doc_id}.
    Returns a dictionary with the index reference, full text, and initial summary.
    """
    _, ext = os.path.splitext(filename)
    # Resolve chunking config: explicit params > settings defaults
    resolved_chunk_size = chunk_size if chunk_size is not None else settings.RETRIEVAL_CHUNK_SIZE if hasattr(settings, "RETRIEVAL_CHUNK_SIZE") else 512
    resolved_chunk_overlap = chunk_overlap if chunk_overlap is not None else settings.RETRIEVAL_CHUNK_OVERLAP if hasattr(settings, "RETRIEVAL_CHUNK_OVERLAP") else 128

    # SimpleDirectoryReader expects physical files on disk
    with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tmp_file:
        tmp_file.write(file_bytes)
        tmp_path = tmp_file.name

    try:
        file_extractor = {}
        if ext.lower() == ".pdf":
            pdf_reader_obj = None
            try:
                from llama_index.readers.file import PyPDFReader
                pdf_reader_obj = PyPDFReader()
            except Exception:
                try:
                    from pypdf import PdfReader
                    from llama_index.core import Document as LlamaDocument

                    class CustomPyPDFReader:
                        def load_data(self, file_path, extra_info=None):
                            reader = PdfReader(file_path)
                            docs = []
                            for i, page in enumerate(reader.pages):
                                text = page.extract_text() or ""
                                if text.strip():
                                    metadata = {"page_label": i + 1, "file_name": filename}
                                    if extra_info:
                                        metadata.update(extra_info)
                                    docs.append(LlamaDocument(text=text, metadata=metadata))
                            return docs

                    pdf_reader_obj = CustomPyPDFReader()
                except Exception as e:
                    logger.warning(f"Could not load PDF reader: {e}")

            if pdf_reader_obj:
                file_extractor[".pdf"] = pdf_reader_obj

        reader = SimpleDirectoryReader(input_files=[tmp_path], file_extractor=file_extractor)
        documents = reader.load_data()

        # Enforce original filename in metadata for clean citations and LLM context
        for doc in documents:
            doc.metadata["file_name"] = filename
            if doc.text:
                cleaned_text = sanitize_text(doc.text) or ""
                if hasattr(doc, "set_content"):
                    doc.set_content(cleaned_text)
                else:
                    doc.text = cleaned_text

        # Extract complete parsed text
        full_text = "\n".join([doc.text for doc in documents]).strip()
        full_text = sanitize_text(full_text) or ""
        full_text = full_text.strip()

        # OCR fallback for scanned/image-based PDFs with no extractable text
        if not full_text and ext.lower() == ".pdf":
            logger.info(f"No extractable text from PDF {filename}; attempting OCR fallback")
            ocr_text = _ocr_pdf(tmp_path)
            if ocr_text:
                full_text = sanitize_text(ocr_text) or ""
                full_text = full_text.strip()
                # Create a document node from OCR text
                if full_text:
                    from llama_index.core import Document as LlamaDocument
                    documents = [LlamaDocument(text=full_text, metadata={"file_name": filename, "page_label": 1})]

        if not full_text:
            raise ValueError("EMPTY_DOCUMENT")

        # Build index with SentenceSplitter and active embedding model (Gemini or Mock)
        embed_model = get_embed_model()
        embed_meta = get_embed_metadata()
        splitter = SentenceSplitter(
            chunk_size=resolved_chunk_size,
            chunk_overlap=resolved_chunk_overlap,
        )
        index = VectorStoreIndex.from_documents(
            documents,
            transformations=[splitter],
            embed_model=embed_model,
        )

        # Serialize index locally under storage/indices/{user_id}/{doc_id}
        persist_dir = _safe_persist_dir(user_id, doc_id)
        if os.path.exists(persist_dir):
            shutil.rmtree(persist_dir)
        os.makedirs(persist_dir, exist_ok=True)
        index.storage_context.persist(persist_dir=persist_dir)
        write_retrieval_meta(persist_dir, embed_meta)

        # Persist BM25Okapi model for faster sparse retrieval on subsequent queries
        try:
            from app.rag.hybrid import save_bm25_model, BM25Okapi, tokenize
            docstore_nodes = list(index.docstore.docs.values()) if getattr(index, "docstore", None) else []
            if docstore_nodes:
                tokenized_corpus = [
                    tokenize(n.get_content() if hasattr(n, "get_content") else (n.text or "")) for n in docstore_nodes
                ]
                non_empty = [(n, t) for n, t in zip(docstore_nodes, tokenized_corpus) if t]
                if len(non_empty) > 1:
                    bm25_nodes = [n for n, _ in non_empty]
                    bm25_corpus = [t for _, t in non_empty]
                    bm25_model = BM25Okapi(bm25_corpus)
                    bm25_node_ids = [
                        str(getattr(n, "node_id", None) or getattr(n, "id_", i))
                        for i, n in enumerate(bm25_nodes)
                    ]
                    save_bm25_model(persist_dir, bm25_model, bm25_corpus, bm25_node_ids)
        except Exception as bm_err:
            logger.warning(f"Failed to persist BM25 model for {user_id}/{doc_id}: {bm_err}")

        # Optional sparse indexing into Elasticsearch (no-op unless configured)
        if es_store.is_configured():
            es_store.index_nodes(user_id, doc_id, list(index.docstore.docs.values()))

        # Backup index files to Tigris/S3
        try:
            client = get_r2_client()
            for fname in os.listdir(persist_dir):
                fpath = os.path.join(persist_dir, fname)
                if os.path.isfile(fpath):
                    with open(fpath, "rb") as f:
                        data = f.read()
                    client.put_object(
                        Bucket=settings.S3_BUCKET_NAME,
                        Key=f"indices/{user_id}/{doc_id}/{fname}",
                        Body=data
                    )
        except Exception as err:
            logger.warning(f"Failed to backup vector index to S3 for {user_id}/{doc_id}: {err}")

        # Generate summary using the LLM provider pipeline
        summary = generate_summary(full_text, filename)

        return {
            "summary": summary,
            "text": full_text,
            "index": index,
            "embedding_model_version": embed_meta.get("embed_model"),
            "chunk_config": {
                "chunk_size": resolved_chunk_size,
                "chunk_overlap": resolved_chunk_overlap,
            },
        }
    except Exception as e:
        # Rollback uploaded file from storage (Tigris)
        r2_key = f"{user_id}/{doc_id}/{filename}"
        try:
            delete_file(r2_key)
        except Exception:
            pass

        # Cleanup local persistent directory if it exists
        persist_dir = _safe_persist_dir(user_id, doc_id)
        if os.path.exists(persist_dir):
            try:
                shutil.rmtree(persist_dir)
            except Exception:
                pass

        raise e
    finally:
        # Cleanup temporary files
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


def retrieve_context(user_id: str, doc_id: str, query: str, top_k: int = 5) -> list:
    """
    Loads the serialized index for the given user_id and doc_id,
    and retrieves up to top_k (default 5) relevant nodes/chunks.
    If no chunks are retrieved, raises ValueError("NO_CONTENT_RETRIEVED").
    """
    from llama_index.core import StorageContext, load_index_from_storage

    persist_dir = _safe_persist_dir(user_id, doc_id)
    if not os.path.exists(persist_dir):
        # Try to restore index from S3/Tigris
        try:
            client = get_r2_client()
            prefix = f"indices/{user_id}/{doc_id}/"
            response = client.list_objects_v2(Bucket=settings.S3_BUCKET_NAME, Prefix=prefix)
            contents = response.get("Contents", [])
            if not contents:
                raise FileNotFoundError(f"Index directory {persist_dir} does not exist")
            os.makedirs(persist_dir, exist_ok=True)
            for obj in contents:
                key = obj["Key"]
                fname = key.split("/")[-1]
                if fname:
                    get_res = client.get_object(Bucket=settings.S3_BUCKET_NAME, Key=key)
                    body = get_res["Body"].read()
                    with open(os.path.join(persist_dir, fname), "wb") as f:
                        f.write(body)
        except FileNotFoundError:
            raise
        except Exception as err:
            logger.warning(f"Failed to restore index from S3 for {user_id}/{doc_id}: {err}")
            raise FileNotFoundError(f"Index directory {persist_dir} does not exist")
    
    embed_model = get_embed_model()
    storage_context = StorageContext.from_defaults(persist_dir=persist_dir)
    index = load_index_from_storage(storage_context, embed_model=embed_model)

    cfg = _active_retrieval_config.get() or {}
    nodes, meta = hybrid_retrieve(
        index=index,
        query=query,
        top_k=top_k,
        persist_dir=persist_dir,
        mode=cfg.get("retrieval_mode"),
        dense_weight=cfg.get("dense_weight"),
        sparse_weight=cfg.get("bm25_weight"),
        rrf_k=cfg.get("rrf_k"),
        candidate_k=cfg.get("candidate_k"),
        rerank_enabled=cfg.get("rerank_enabled"),
        user_id=str(user_id),
        doc_id=str(doc_id),
    )
    _last_retrieval_meta.set(meta)

    if not nodes:
        raise ValueError("NO_CONTENT_RETRIEVED")

    return nodes


async def aretrieve_context(
    user_id: str,
    doc_id: str,
    query: str,
    top_k: int = 5,
) -> list:
    """
    Async variant of retrieve_context that runs the synchronous LlamaIndex
    retrieval in a thread pool, avoiding blocking the event loop.
    """
    return await asyncio.to_thread(retrieve_context, user_id, doc_id, query, top_k)


def build_prompt(
    query: str,
    nodes: list,
    max_tokens: int | None = None,
    diversify: bool = True,
) -> tuple[str, dict]:
    """
    Combines retrieved context chunks, system prompt, and user query.
    Applies MMR diversification and token-budget truncation before building context.
    Returns (prompt_string, truncation_info).
    """
    if max_tokens is None:
        max_tokens = settings.MAX_CONTEXT_TOKENS

    truncation_info = {
        "original_chunk_count": len(nodes),
        "final_chunk_count": len(nodes),
        "diversified": False,
        "truncated": False,
    }

    # Apply MMR diversification to avoid page clustering
    if diversify and len(nodes) > 1:
        nodes = _mmr_diversify(
            nodes=nodes,
            query=query,
            top_k=min(len(nodes), 8),  # cap before token budget
            lambda_param=0.7,
            max_per_page=2,
        )
        truncation_info["diversified"] = True
        truncation_info["final_chunk_count"] = len(nodes)

    # Apply token budget truncation (drop lowest-scoring chunks first)
    if max_tokens and max_tokens > 0:
        nodes, was_truncated = _truncate_context_by_tokens(nodes, max_tokens)
        truncation_info["truncated"] = was_truncated
        truncation_info["final_chunk_count"] = len(nodes)

    system_prompt = (
        "You are Lexis, an expert precision retrieval assistant for documents.\n\n"
        "Core Response Guidelines:\n"
        "1. ADAPTIVE DEPTH: Analyze the user query. If it's a brief/direct question (e.g. 'what is X?', 'when does Y happen?'), provide a direct, concise 1-2 sentence response. If it's complex, architectural, or broad (e.g. 'how is X implemented?', 'summarize...'), provide a detailed, deeply technical response with section subheadings and bullet points.\n"
        "2. FORMATTING: Use clean Markdown formatting (e.g. `### Section`, `**bold key terms**`, bullet lists). Do NOT include robotic preamble phrases like 'According to document X' or 'The document states'. Answer directly.\n"
        "3. TYPO CORRECTION: Clean up document hyphenation artifacts or OCR errors (e.g. convert 'enhance- ments' to 'enhancements').\n"
        "4. CITATIONS: For every claim or detail retrieved, attach an inline citation tag at the end of the sentence using the exact syntax `[Page X]` (where X is the page number from context). If multiple pages apply, use `[Page X, Y]`.\n"
        "5. TRUTHFULNESS: Base your answers ONLY on the provided context below. If the context does not contain the answer, state: 'The provided document does not contain information to answer this query.'\n\n"
        "Retrieved Document Context:\n{context}\n\n"
        "User Inquiry: {query}"
    )

    context_str = ""
    for i, node in enumerate(nodes):
        metadata = node.node.metadata or {}
        page_num = metadata.get("page_label", metadata.get("page_num", "unknown"))
        file_name = metadata.get("file_name", "document")
        context_str += f"--- Chunk {i+1} (Source: {file_name}, Page: {page_num}) ---\n"
        context_str += node.node.text.strip() + "\n\n"

    if truncation_info["truncated"]:
        context_str += "\n[Note: Some retrieved chunks were omitted to fit the context budget.]\n"

    return system_prompt.format(context=context_str.strip(), query=query), truncation_info


def build_prompt_with_web(
    query: str,
    doc_nodes: list | None,
    web_results: list[dict],
    max_tokens: int | None = None,
    diversify: bool = True,
) -> tuple[str, dict]:
    """
    Builds a combined prompt with both document context and web search results.
    Adapts the system instructions based on which source types are present.
    Applies MMR diversification and token-budget truncation to document nodes.
    Returns (prompt_string, truncation_info).
    """
    if max_tokens is None:
        max_tokens = settings.MAX_CONTEXT_TOKENS

    truncation_info = {
        "original_chunk_count": len(doc_nodes) if doc_nodes else 0,
        "final_chunk_count": len(doc_nodes) if doc_nodes else 0,
        "diversified": False,
        "truncated": False,
    }

    has_docs = doc_nodes and len(doc_nodes) > 0
    has_web = web_results and len(web_results) > 0

    # Apply MMR diversification to document nodes
    if diversify and has_docs and len(doc_nodes) > 1:
        doc_nodes = _mmr_diversify(
            nodes=doc_nodes,
            query=query,
            top_k=min(len(doc_nodes), 8),
            lambda_param=0.7,
            max_per_page=2,
        )
        truncation_info["diversified"] = True
        truncation_info["final_chunk_count"] = len(doc_nodes)

    # Apply token budget truncation to document nodes
    if max_tokens and max_tokens > 0 and has_docs:
        doc_nodes, was_truncated = _truncate_context_by_tokens(doc_nodes, max_tokens)
        truncation_info["truncated"] = was_truncated
        truncation_info["final_chunk_count"] = len(doc_nodes)

    # Build citation instructions based on available sources
    citation_instructions = ""
    if has_docs and has_web:
        citation_instructions = (
            "4. CITATIONS: For document-sourced claims, attach `[Page X]` (where X is page number). "
            "For web-sourced claims, attach `[Web N: Title](url)` (where N is web source number 1..N, Title is brief title, url is the web link). "
            "Always attribute each fact directly to its source.\n"
        )
    elif has_docs:
        citation_instructions = (
            "4. CITATIONS: For every claim or detail retrieved, attach an inline citation tag "
            "using the exact syntax `[Page X]`.\n"
        )
    elif has_web:
        citation_instructions = (
            "4. CITATIONS: For every web-sourced claim, attach `[Web N: Title](url)` (where N is web source number 1..N, Title is brief title, url is the web link). "
            "Always attribute each fact directly to its source.\n"
        )

    truthfulness = (
        "5. TRUTHFULNESS: Base your answers on the provided context below. "
        "If the context does not contain the answer, answer using general knowledge while noting limitations.\n"
    )

    system_prompt = (
        "You are Lexis, an expert precision retrieval assistant.\n\n"
        "Core Response Guidelines:\n"
        "1. ADAPTIVE DEPTH: Analyze the user query. If it's brief/direct, provide a concise 1-2 sentence response. "
        "If it's complex or broad, provide a detailed response with section subheadings and bullet points.\n"
        "2. FORMATTING: Use clean Markdown formatting (e.g. `### Section`, `**bold key terms**`, bullet lists). "
        "Do NOT include robotic preamble phrases. Answer directly.\n"
        "3. TYPO CORRECTION: Clean up document hyphenation artifacts or OCR errors.\n"
        + citation_instructions
        + truthfulness
    )

    # Build document context block
    context_parts = []
    if has_docs:
        context_parts.append("[Document Sources]")
        for i, node in enumerate(doc_nodes):
            metadata = node.node.metadata or {}
            page_num = metadata.get("page_label", metadata.get("page_num", "unknown"))
            file_name = metadata.get("file_name", "document")
            context_parts.append(f"--- Chunk {i+1} (Source: {file_name}, Page: {page_num}) ---")
            context_parts.append(node.node.text.strip())
            context_parts.append("")

    # Build web context block
    if has_web:
        context_parts.append("[Web Sources]")
        for i, result in enumerate(web_results):
            title = result.get("title", "Untitled")
            url = result.get("url", "")
            content = result.get("content", "")
            context_parts.append(f"--- Web {i+1}: {title} ({url}) ---")
            context_parts.append(content.strip())
            context_parts.append("")

    if not has_docs and not has_web:
        context_parts.append("(No external document or web context retrieved. Rely on general AI knowledge.)")

    context_str = "\n".join(context_parts).strip()

    if truncation_info["truncated"]:
        context_str += "\n[Note: Some retrieved document chunks were omitted to fit the context budget.]\n"

    full_prompt = (
        system_prompt + "\n\n"
        "Retrieved Context:\n" + context_str + "\n\n"
        "User Inquiry: " + query
    )

    return full_prompt, truncation_info


async def query(
    chat_id: str | uuid.UUID,
    user_message: str,
    provider: str,
    db: AsyncSession,
    web_search_enabled: bool = False,
    retrieval_config: dict | None = None
) -> AsyncGenerator[str, None]:
    """
    Executes a RAG query pipeline:
    1. Loads the VectorStoreIndex for the chat's document (if present).
    2. Retrieves context chunks from local index.
    3. Optionally runs Tavily web search in parallel with graceful fallback.
    4. Builds the prompt (doc-only, web-only, or combined).
    5. Streams tokens from selected provider with retry logic.
    6. Deduplicates citations and yields a 'done' SSE event with web_sources and system_warning.
    7. Persists the user and assistant messages to database atomically.
    """
    import asyncio
    import json
    import uuid
    from datetime import datetime, timezone
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.models.chat import Chat
    from app.models.message import Message
    from app.models.citation import Citation

    # 1. Fetch chat
    chat_query = select(Chat).where(Chat.id == chat_id)
    chat_result = await db.execute(chat_query)
    chat = chat_result.scalars().first()
    if not chat:
        yield f"data: {json.dumps({'type': 'error', 'code': 'CHAT_NOT_FOUND', 'message': 'Chat session not found'})}\n\n"
        return

    # Document requirement check — bypassed when web search is enabled
    if not chat.current_doc_id and not web_search_enabled:
        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_DOCUMENT_ASSOCIATED', 'message': 'No document is associated with this chat'})}\n\n"
        return

    # 1.5. Semantic cache lookup (bypassed for web search queries or doc-less chats)
    sc_enabled, sc_threshold, sc_mode = _semantic_cache_opts(retrieval_config)
    cached_query_vec = None
    if chat.current_doc_id and not web_search_enabled and sc_enabled:
        hit, cached_query_vec = await semantic_cache.lookup(
            user_id=str(chat.user_id),
            scope_type="doc",
            scope_ids=[str(chat.current_doc_id)],
            query=user_message,
            provider=provider,
            retrieval_mode=sc_mode,
            threshold=sc_threshold,
            enabled=sc_enabled,
        )
        if hit is not None:
            async for event in _serve_semantic_cache_hit(
                db=db,
                chat_obj=chat,
                chat_id=chat.id,
                user_id=chat.user_id,
                doc_id=chat.current_doc_id,
                user_message=user_message,
                provider=provider,
                hit=hit,
            ):
                yield event
            return

    # 1.75. Agentic Query Routing (v1.4): classify & optionally decompose complex inquiries
    ar_enabled, ar_max_sq = _agentic_routing_opts(retrieval_config)
    query_plan = await plan_query(
        query=user_message,
        provider=provider,
        has_doc=bool(chat.current_doc_id),
        web_search_enabled=web_search_enabled,
        enabled=ar_enabled,
        max_sub_queries=ar_max_sq,
    )
    yield f"data: {json.dumps({'type': 'query_plan', 'plan': query_plan})}\n\n"

    doc_steps = [s for s in query_plan["steps"] if s["source"] in ("doc", "both")]
    if not doc_steps and chat.current_doc_id:
        doc_steps = [{"id": 1, "query": user_message, "source": "doc", "purpose": "Primary search"}]

    # 2. Retrieve document chunks via Hybrid Retrieval (single fast-path or multi-step fan-out)
    nodes = None
    retrieval_meta = None
    if chat.current_doc_id:
        cfg_token = _active_retrieval_config.set(retrieval_config)
        _last_retrieval_meta.set(None)
        try:
            if len(doc_steps) <= 1:
                step_q = doc_steps[0]["query"] if doc_steps else user_message

                # Query expansion (v2.0): retrieve for multiple paraphrased variants
                qx_enabled = bool((retrieval_config or {}).get("query_expansion_enabled", settings.QUERY_EXPANSION_ENABLED))
                qx_use_llm = bool((retrieval_config or {}).get("query_expansion_use_llm", False))
                qx_max = int((retrieval_config or {}).get("query_expansion_max_rewrites", settings.QUERY_EXPANSION_MAX_REWRITES))

                if qx_enabled:
                    query_variants = await expand_query(
                        query=step_q,
                        provider=provider,
                        max_expansions=qx_max,
                        use_llm=qx_use_llm,
                    )
                else:
                    query_variants = [step_q]

                # Retrieve for each variant and merge
                all_tagged: list[tuple[str, object]] = []
                all_meta: list[dict] = []
                for qv in query_variants:
                    _last_retrieval_meta.set(None)
                    try:
                        # Call directly (not via to_thread) to preserve ContextVar
                        variant_nodes = retrieve_context(
                            chat.user_id,
                            chat.current_doc_id,
                            qv,
                            5,
                        )
                        variant_meta = _last_retrieval_meta.get()
                        if variant_meta:
                            all_meta.append(variant_meta)
                        for sn in variant_nodes:
                            all_tagged.append((qv, sn))
                    except ValueError:
                        continue

                if not all_tagged:
                    raise ValueError("NO_CONTENT_RETRIEVED")

                merged_nodes = _dedup_subquery_nodes(all_tagged)
                if not merged_nodes:
                    raise ValueError("NO_CONTENT_RETRIEVED")

                # Re-rank merged results
                rerank_flag = (retrieval_config or {}).get("rerank_enabled")
                nodes, multi_reranked = rerank_nodes(
                    query=user_message,
                    nodes=merged_nodes,
                    top_k=5,
                    enabled=rerank_flag,
                )

                # Aggregate retrieval meta from all variants
                retrieval_meta = _aggregate_retrieval_meta(all_meta, multi_reranked)
                retrieval_meta["query_expansion"] = {
                    "enabled": qx_enabled,
                    "variant_count": len(query_variants),
                    "variants": query_variants,
                }

                await record_query(
                    user_id=str(chat.user_id),
                    mode=(retrieval_meta or {}).get("mode", "unknown"),
                    chunk_count=len(nodes) if nodes else 0,
                    was_reranked=bool((retrieval_meta or {}).get("reranked")),
                    no_content=False,
                )
            else:
                async def _retrieve_step(step: dict) -> tuple[list, dict | None]:
                    _last_retrieval_meta.set(None)
                    try:
                        step_nodes = await asyncio.to_thread(
                            retrieve_context,
                            chat.user_id,
                            chat.current_doc_id,
                            step["query"],
                            5,
                        )
                        return step_nodes, _last_retrieval_meta.get()
                    except ValueError:
                        return [], None

                results = await asyncio.gather(
                    *[_retrieve_step(step) for step in doc_steps],
                    return_exceptions=True,
                )
                tagged: list[tuple[str, object]] = []
                meta_list: list[dict] = []
                for step, result in zip(doc_steps, results):
                    if isinstance(result, Exception):
                        continue
                    step_nodes, step_meta = result
                    if step_meta:
                        meta_list.append(step_meta)
                    for sn in step_nodes:
                        tagged.append((step["query"], sn))
                merged_nodes = _dedup_subquery_nodes(tagged)
                if not merged_nodes:
                    raise ValueError("NO_CONTENT_RETRIEVED")
                rerank_flag = (retrieval_config or {}).get("rerank_enabled")
                nodes, multi_reranked = rerank_nodes(
                    query=user_message,
                    nodes=merged_nodes,
                    top_k=5,
                    enabled=rerank_flag,
                )
                retrieval_meta = _aggregate_retrieval_meta(meta_list, multi_reranked)
                await record_query(
                    user_id=str(chat.user_id),
                    mode=(retrieval_meta or {}).get("mode", "unknown"),
                    chunk_count=len(nodes) if nodes else 0,
                    was_reranked=bool((retrieval_meta or {}).get("reranked")),
                    no_content=False,
                )
        except ValueError as val_err:
            if _safe_error_message(val_err) == "NO_CONTENT_RETRIEVED":
                nodes = None  # No doc results — acceptable
                await record_query(
                    user_id=str(chat.user_id),
                    mode=(retrieval_config or {}).get("retrieval_mode", "unknown"),
                    chunk_count=0,
                    was_reranked=False,
                    no_content=True,
                )

                # 4.2 Self-correction: retry with a broader query on NO_CONTENT_RETRIEVED
                sc_enabled = bool((retrieval_config or {}).get("self_correction_enabled", True))
                if sc_enabled and not web_search_enabled:
                    corrected_q = _self_correct_query(user_message)
                    if corrected_q != user_message:
                        logger.info(f"Self-correction retry: '{user_message}' -> '{corrected_q}'")
                        try:
                            _last_retrieval_meta.set(None)
                            sc_nodes = await asyncio.to_thread(
                                retrieve_context,
                                chat.user_id,
                                chat.current_doc_id,
                                corrected_q,
                                5,
                            )
                            sc_meta = _last_retrieval_meta.get()
                            if sc_nodes:
                                nodes = sc_nodes
                                retrieval_meta = sc_meta
                                retrieval_meta = retrieval_meta or {}
                                retrieval_meta["self_corrected"] = True
                                retrieval_meta["original_query"] = user_message
                                retrieval_meta["corrected_query"] = corrected_q
                                await record_query(
                                    user_id=str(chat.user_id),
                                    mode=(retrieval_meta or {}).get("mode", "unknown"),
                                    chunk_count=len(nodes) if nodes else 0,
                                    was_reranked=bool((retrieval_meta or {}).get("reranked")),
                                    no_content=False,
                                )
                                # Skip the error yield below — we have results
                                nodes = nodes  # continue to prompt building
                            else:
                                raise ValueError("NO_CONTENT_RETRIEVED")
                        except ValueError:
                            if not web_search_enabled:
                                yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No relevant context found in document (even after query correction)'})}\n\n"
                                return
                        except Exception as exc:
                            if not web_search_enabled:
                                yield f"data: {json.dumps({'type': 'error', 'code': 'RETRIEVAL_ERROR', 'message': _safe_error_message(exc)})}\n\n"
                                return
                    else:
                        if not web_search_enabled:
                            yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No relevant context found in document'})}\n\n"
                            return
                else:
                    if not web_search_enabled:
                        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No relevant context found in document'})}\n\n"
                        return
            else:
                if not web_search_enabled:
                    yield f"data: {json.dumps({'type': 'error', 'code': 'RETRIEVAL_ERROR', 'message': _safe_error_message(val_err)})}\n\n"
                    return
                nodes = None
        except Exception as exc:
            if not web_search_enabled:
                yield f"data: {json.dumps({'type': 'error', 'code': 'RETRIEVAL_ERROR', 'message': _safe_error_message(exc)})}\n\n"
                return
            else:
                logger.warning(f"Document retrieval failed but web search enabled, continuing: {exc}")
                nodes = None
        finally:
            _active_retrieval_config.reset(cfg_token)

    # 3. Run web search if enabled (supports multi-step web sub-queries, capped at 2 calls)
    web_results = []
    system_warning = None
    if web_search_enabled:
        try:
            from app.rag.web_search import search_web, reset_seen_urls

            # Reset per-request URL dedup state
            reset_seen_urls()

            web_steps = [s["query"] for s in query_plan["steps"] if s["source"] in ("web", "both")]
            if not web_steps:
                web_steps = [user_message]
            for wq in web_steps[:2]:
                step_results, step_warning = await search_web(wq)
                if step_warning and not system_warning:
                    system_warning = step_warning
                web_results.extend(step_results)
        except Exception as web_err:
            logger.warning(f"Web search failed, continuing with local RAG / LLM: {web_err}")
            web_results = []
            system_warning = "Web search service unavailable"

    # Emit web search status event so frontend knows search completed (or failed)
    if web_search_enabled:
        status_event = {'type': 'web_search_status', 'count': len(web_results)}
        if system_warning:
            status_event['warning'] = system_warning
        yield f"data: {json.dumps(status_event)}\n\n"

    # 4. Build prompt (include multi-step plan guidance when decomposed)
    retrieval_truncation = {"diversified": False, "truncated": False, "original_chunk_count": 0, "final_chunk_count": 0}
    if web_results or web_search_enabled:
        prompt, trunc_info = build_prompt_with_web(user_message, nodes, web_results)
        retrieval_truncation.update(trunc_info)
    else:
        prompt, trunc_info = build_prompt(user_message, nodes)
        retrieval_truncation.update(trunc_info)
    prompt = format_plan_instructions(query_plan) + prompt

    # 5. Stream LLM tokens
    from app.rag.providers import stream_gemini, stream_groq, LLMUnavailableError
    from app.core.circuit_breaker import CircuitBreakerOpenException
    full_response = ""
    try:
        if provider == "gemini":
            stream_gen = stream_gemini(prompt)
        elif provider == "groq":
            stream_gen = stream_groq(prompt)
        else:
            yield f"data: {json.dumps({'type': 'error', 'code': 'INVALID_PROVIDER', 'message': f'Unsupported provider: {provider}'})}\n\n"
            return

        async for token in stream_gen:
            full_response += token
            yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

    except CircuitBreakerOpenException as cbe:
        yield f"data: {json.dumps({'type': 'error', 'code': 'CIRCUIT_OPEN', 'message': cbe.message})}\n\n"
        return
    except LLMUnavailableError as err:
        yield f"data: {json.dumps({'type': 'error', 'code': 'PROVIDER_UNAVAILABLE', 'message': str(err)})}\n\n"
        return
    except Exception as exc:
        yield f"data: {json.dumps({'type': 'error', 'code': 'LLM_ERROR', 'message': _safe_error_message(exc)})}\n\n"
        return

    # 6. Extract document citations (only for doc-sourced nodes)
    grouped_citations_data = []
    if nodes:
        seen_page_keys = set()
        for node in nodes:
            metadata = node.node.metadata or {}
            doc_filename = metadata.get("file_name", "document")
            page_num = metadata.get("page_label", metadata.get("page_num", None))
            if page_num is not None:
                try:
                    page_num = int(page_num)
                except ValueError:
                    page_num = None

            full_text = node.node.text.strip()
            doc_id = chat.current_doc_id

            # Citation confidence derived from retrieval score (normalized 0-1)
            raw_score = float(node.score or 0.0)
            # RRF scores are typically small (0.01-0.1), rerank scores can be larger.
            # Normalize using sigmoid-like scaling for display.
            confidence = round(1.0 / (1.0 + math.exp(-raw_score * 10)), 3) if raw_score > 0 else 0.0

            page_key = (str(doc_id), page_num)
            if page_key in seen_page_keys:
                for c_item in grouped_citations_data:
                    if c_item["document_id"] == str(doc_id) and c_item["page_number"] == page_num:
                        if full_text not in c_item["excerpt"]:
                            c_item["excerpt"] += "\n\n" + full_text
                        break
            else:
                seen_page_keys.add(page_key)
                grouped_citations_data.append({
                    "document_id": str(doc_id),
                    "excerpt": full_text,
                    "page_number": page_num,
                    "doc_filename": doc_filename,
                    "retrieval_confidence": confidence,
                })

    # Build ephemeral web_sources payload (not persisted to DB)
    web_sources_data = []
    for r in web_results:
        web_sources_data.append({
            "title": r.get("title", "Untitled"),
            "url": r.get("url", ""),
            "snippet": (r.get("content", "")[:200] + "...") if len(r.get("content", "")) > 200 else r.get("content", "")
        })

    # 7. Save messages to NeonDB atomically BEFORE yielding done event
    try:
        from datetime import timedelta
        now_time = datetime.now(timezone.utc)
        user_msg = Message(
            id=uuid.uuid4(),
            chat_id=chat.id,
            user_id=chat.user_id,
            role="user",
            content=user_message,
            provider=None,
            doc_id=chat.current_doc_id,
            created_at=now_time - timedelta(milliseconds=50)
        )
        assistant_msg = Message(
            id=uuid.uuid4(),
            chat_id=chat.id,
            user_id=chat.user_id,
            role="assistant",
            content=full_response,
            provider=provider,
            doc_id=chat.current_doc_id,
            web_sources=web_sources_data if web_sources_data else None,
            created_at=now_time
        )
        db.add(user_msg)
        db.add(assistant_msg)
        await db.flush()

        # Bulk insert document citations via PostgreSQL Core
        if grouped_citations_data:
            citation_values = [
                {
                    "id": uuid.uuid4(),
                    "message_id": assistant_msg.id,
                    "document_id": uuid.UUID(c_data["document_id"]),
                    "excerpt": sanitize_text(c_data["excerpt"]),
                    "page_number": c_data["page_number"]
                }
                for c_data in grouped_citations_data
            ]
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            BATCH_SIZE = 500
            for i in range(0, len(citation_values), BATCH_SIZE):
                chunk = citation_values[i:i + BATCH_SIZE]
                stmt = pg_insert(Citation).values(chunk)
                await db.execute(stmt)

        chat.last_provider = provider
        await db.commit()
        try:
            from app.cache import cache
            await cache.delete_pattern(f"chat:{chat_id}:messages:*")
            await cache.delete(f"chat:{chat_id}:meta")
            await cache.delete_pattern(f"user:{chat.user_id}:chats:*")
        except Exception:
            pass
    except asyncio.CancelledError:
        logger.info("SSE connection cancelled. Rolling back transaction.")
        await db.rollback()
        raise
    except Exception as db_exc:
        logger.error(f"Error persisting conversation to database: {db_exc}")
        await db.rollback()
        raise

    # 7.5. Populate semantic cache on doc-grounded non-web misses
    if chat.current_doc_id and not web_search_enabled and sc_enabled and full_response:
        await semantic_cache.store(
            user_id=str(chat.user_id),
            scope_type="doc",
            scope_ids=[str(chat.current_doc_id)],
            query=user_message,
            response=full_response,
            citations=grouped_citations_data,
            provider=provider,
            retrieval_mode=sc_mode,
            retrieval_meta=retrieval_meta,
            query_vector=cached_query_vec,
            enabled=sc_enabled,
        )

    # 8. Yield done chunk with citations AND web_sources AFTER commit is guaranteed
    done_payload = {
        'type': 'done',
        'citations': grouped_citations_data,
        'message_id': str(assistant_msg.id),
        'cache': {'hit': False},
        'retrieval_truncation': retrieval_truncation,
    }
    if web_sources_data:
        done_payload['web_sources'] = web_sources_data
    if system_warning:
        done_payload['system_warning'] = system_warning
    if retrieval_meta:
        done_payload['retrieval'] = retrieval_meta
    if query_plan:
        done_payload['query_plan'] = query_plan
    yield f"data: {json.dumps(done_payload)}\n\n"


async def query_unified(
    project_id: str | uuid.UUID,
    user_message: str,
    provider: str,
    db: AsyncSession,
    retrieval_config: dict | None = None
) -> AsyncGenerator[str, None]:
    """
    Executes a RAG query pipeline across all documents in a project's member chats:
    1. Fetches all member chats and their associated documents.
    2. Retrieves up to 5 chunks from each active, unexpired document.
    3. Merges all retrieved chunks, deduplicates them by text content, and selects the top 5 by score.
    4. If no chunks retrieved, yields NO_CONTENT_RETRIEVED error and returns.
    5. Streams tokens from selected provider with retry logic.
    6. Deduplicates citations per document and yields a 'done' SSE event.
    7. Persists user/assistant messages and citations atomically (user_msg and assistant_msg doc_id is None).
    """
    import asyncio
    import json
    import uuid
    from datetime import datetime, timezone
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.models.project import Project, ProjectChat
    from app.models.chat import Chat
    from app.models.document import Document
    from app.models.message import Message
    from app.models.citation import Citation

    # 1. Fetch project and get its user_id
    project_result = await db.execute(select(Project).where(Project.id == project_id))
    project = project_result.scalars().first()
    if not project:
        yield f"data: {json.dumps({'type': 'error', 'code': 'PROJECT_NOT_FOUND', 'message': 'Project not found'})}\n\n"
        return

    # Find the Unified Chat of the project.
    unified_chat_result = await db.execute(
        select(Chat).where(Chat.project_id == project_id, Chat.is_unified == True)
    )
    unified_chat = unified_chat_result.scalars().first()
    if not unified_chat:
        yield f"data: {json.dumps({'type': 'error', 'code': 'UNIFIED_CHAT_NOT_FOUND', 'message': 'Unified chat not found for project'})}\n\n"
        return

    # Fetch member chats
    chats_result = await db.execute(
        select(Chat)
        .join(ProjectChat, ProjectChat.chat_id == Chat.id)
        .where(ProjectChat.project_id == project_id)
    )
    member_chats = chats_result.scalars().all()

    # 2. Collect documents
    doc_ids = [c.current_doc_id for c in member_chats if c.current_doc_id is not None]
    if not doc_ids:
        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No documents associated with project chats'})}\n\n"
        return

    docs_result = await db.execute(
        select(Document).where(Document.id.in_(doc_ids))
    )
    documents = docs_result.scalars().all()

    active_docs = []
    now_utc = datetime.now(timezone.utc)
    for doc in documents:
        if doc.status == "active" and (doc.expiry_at is None or doc.expiry_at > now_utc):
            active_docs.append(doc)

    if not active_docs:
        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No active or unexpired documents in project'})}\n\n"
        return

    # 2.5. Semantic cache lookup across active project document IDs
    sc_enabled, sc_threshold, sc_mode = _semantic_cache_opts(retrieval_config)
    project_scope_ids = [str(d.id) for d in active_docs]
    cached_query_vec = None
    if sc_enabled:
        hit, cached_query_vec = await semantic_cache.lookup(
            user_id=str(project.user_id),
            scope_type="project",
            scope_ids=project_scope_ids,
            query=user_message,
            provider=provider,
            retrieval_mode=sc_mode,
            threshold=sc_threshold,
            enabled=sc_enabled,
        )
        if hit is not None:
            async for event in _serve_semantic_cache_hit(
                db=db,
                chat_obj=unified_chat,
                chat_id=unified_chat.id,
                user_id=unified_chat.user_id,
                doc_id=None,
                user_message=user_message,
                provider=provider,
                hit=hit,
            ):
                yield event
            return

    # 2.75. Agentic Query Routing (v1.4) for cross-document project queries
    ar_enabled, ar_max_sq = _agentic_routing_opts(retrieval_config)
    query_plan = await plan_query(
        query=user_message,
        provider=provider,
        has_doc=True,
        web_search_enabled=False,
        enabled=ar_enabled,
        max_sub_queries=ar_max_sq,
    )
    yield f"data: {json.dumps({'type': 'query_plan', 'plan': query_plan})}\n\n"
    step_queries = [s["query"] for s in query_plan["steps"] if s["source"] in ("doc", "both")] or [user_message]

    # 3. Retrieve and merge chunks via Hybrid Retrieval (across docs & planned sub-queries)
    tagged_nodes: list[tuple[str, object]] = []
    retrieval_meta_list = []
    cfg_token = _active_retrieval_config.set(retrieval_config)
    try:
        for doc in active_docs:
            for sq in step_queries:
                _last_retrieval_meta.set(None)
                try:
                    nodes = retrieve_context(project.user_id, doc.id, sq, top_k=5)
                    doc_meta = _last_retrieval_meta.get()
                    if doc_meta:
                        retrieval_meta_list.append(doc_meta)
                    for node in nodes:
                        # Enrich node metadata so we can associate citation to the correct document
                        node.node.metadata["document_id"] = str(doc.id)
                        node.node.metadata["file_name"] = doc.filename
                        tagged_nodes.append((sq, node))
                except ValueError as val_err:
                    if _safe_error_message(val_err) == "NO_CONTENT_RETRIEVED":
                        continue
                    else:
                        yield f"data: {json.dumps({'type': 'error', 'code': 'RETRIEVAL_ERROR', 'message': _safe_error_message(val_err)})}\n\n"
                        return
                except Exception as exc:
                    yield f"data: {json.dumps({'type': 'error', 'code': 'RETRIEVAL_ERROR', 'message': _safe_error_message(exc)})}\n\n"
                    return
    finally:
        _active_retrieval_config.reset(cfg_token)

    unique_nodes = _dedup_subquery_nodes(tagged_nodes)
    rerank_flag = (retrieval_config or {}).get("rerank_enabled")
    top_nodes, cross_doc_reranked = rerank_nodes(
        query=user_message,
        nodes=unique_nodes,
        top_k=5,
        enabled=rerank_flag,
    )
    unified_retrieval_meta = _aggregate_retrieval_meta(retrieval_meta_list, cross_doc_reranked)
    await record_query(
        user_id=str(project.user_id),
        mode=(unified_retrieval_meta or {}).get("mode", "unknown"),
        chunk_count=len(top_nodes) if top_nodes else 0,
        was_reranked=bool((unified_retrieval_meta or {}).get("reranked")),
        no_content=False,
    )

    # Apply MMR diversification + token budget to top_nodes
    retrieval_truncation = {"diversified": False, "truncated": False, "original_chunk_count": len(top_nodes), "final_chunk_count": len(top_nodes)}
    if len(top_nodes) > 1:
        top_nodes = _mmr_diversify(
            nodes=top_nodes,
            query=user_message,
            top_k=min(len(top_nodes), 8),
            lambda_param=0.7,
            max_per_page=2,
        )
        retrieval_truncation["diversified"] = True
        retrieval_truncation["final_chunk_count"] = len(top_nodes)
    top_nodes, was_truncated = _truncate_context_by_tokens(top_nodes, settings.MAX_CONTEXT_TOKENS)
    retrieval_truncation["truncated"] = was_truncated
    retrieval_truncation["final_chunk_count"] = len(top_nodes)

    if not top_nodes:
        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No relevant context found'})}\n\n"
        return

    # 4. Build prompt
    prompt, trunc_info = build_prompt(user_message, top_nodes)
    retrieval_truncation.update(trunc_info)
    prompt = format_plan_instructions(query_plan) + prompt

    # 5. Stream LLM tokens
    from app.rag.providers import stream_gemini, stream_groq, LLMUnavailableError
    from app.core.circuit_breaker import CircuitBreakerOpenException
    full_response = ""
    try:
        if provider == "gemini":
            stream_gen = stream_gemini(prompt)
        elif provider == "groq":
            stream_gen = stream_groq(prompt)
        else:
            yield f"data: {json.dumps({'type': 'error', 'code': 'INVALID_PROVIDER', 'message': f'Unsupported provider: {provider}'})}\n\n"
            return

        async for token in stream_gen:
            full_response += token
            yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

    except CircuitBreakerOpenException as cbe:
        yield f"data: {json.dumps({'type': 'error', 'code': 'CIRCUIT_OPEN', 'message': cbe.message})}\n\n"
        return
    except LLMUnavailableError as err:
        yield f"data: {json.dumps({'type': 'error', 'code': 'PROVIDER_UNAVAILABLE', 'message': str(err)})}\n\n"
        return
    except Exception as exc:
        yield f"data: {json.dumps({'type': 'error', 'code': 'LLM_ERROR', 'message': _safe_error_message(exc)})}\n\n"
        return

    # 6. Extract full verbatim citations per page/node
    grouped_citations_data = []
    seen_page_keys = set()

    for node in top_nodes:
        metadata = node.node.metadata or {}
        doc_filename = metadata.get("file_name", "document")
        doc_id_str = metadata.get("document_id")
        if not doc_id_str:
            continue

        page_num = metadata.get("page_label", metadata.get("page_num", None))
        if page_num is not None:
            try:
                page_num = int(page_num)
            except ValueError:
                page_num = None

        full_text = node.node.text.strip()
        page_key = (doc_id_str, page_num)

        # Citation confidence derived from retrieval score
        raw_score = float(node.score or 0.0)
        confidence = round(1.0 / (1.0 + math.exp(-raw_score * 10)), 3) if raw_score > 0 else 0.0

        if page_key in seen_page_keys:
            for c_item in grouped_citations_data:
                if c_item["document_id"] == doc_id_str and c_item["page_number"] == page_num:
                    if full_text not in c_item["excerpt"]:
                        c_item["excerpt"] += "\n\n" + full_text
                    break
        else:
            seen_page_keys.add(page_key)
            grouped_citations_data.append({
                "document_id": doc_id_str,
                "excerpt": full_text,
                "page_number": page_num,
                "doc_filename": doc_filename,
                "retrieval_confidence": confidence,
            })

    # 7. Save messages to NeonDB atomically BEFORE yielding done event
    try:
        from datetime import timedelta
        now_time = datetime.now(timezone.utc)
        user_msg = Message(
            id=uuid.uuid4(),
            chat_id=unified_chat.id,
            user_id=unified_chat.user_id,
            role="user",
            content=user_message,
            provider=None,
            doc_id=None,
            created_at=now_time - timedelta(milliseconds=50)
        )
        assistant_msg = Message(
            id=uuid.uuid4(),
            chat_id=unified_chat.id,
            user_id=unified_chat.user_id,
            role="assistant",
            content=full_response,
            provider=provider,
            doc_id=None,
            created_at=now_time
        )
        db.add(user_msg)
        db.add(assistant_msg)
        await db.flush()

        # Bulk insert document citations via PostgreSQL Core
        if grouped_citations_data:
            citation_values = [
                {
                    "id": uuid.uuid4(),
                    "message_id": assistant_msg.id,
                    "document_id": uuid.UUID(c_data["document_id"]),
                    "excerpt": sanitize_text(c_data["excerpt"]),
                    "page_number": c_data["page_number"]
                }
                for c_data in grouped_citations_data
            ]
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            BATCH_SIZE = 500
            for i in range(0, len(citation_values), BATCH_SIZE):
                chunk = citation_values[i:i + BATCH_SIZE]
                stmt = pg_insert(Citation).values(chunk)
                await db.execute(stmt)
        
        unified_chat.last_provider = provider
        await db.commit()
    except asyncio.CancelledError:
        logger.info("SSE connection cancelled. Rolling back transaction.")
        await db.rollback()
        raise
    except Exception as db_exc:
        logger.error(f"Error persisting conversation to database: {db_exc}")
        await db.rollback()
        raise

    # 7.5. Populate semantic cache for project unified queries
    if sc_enabled and full_response:
        await semantic_cache.store(
            user_id=str(project.user_id),
            scope_type="project",
            scope_ids=project_scope_ids,
            query=user_message,
            response=full_response,
            citations=grouped_citations_data,
            provider=provider,
            retrieval_mode=sc_mode,
            retrieval_meta=unified_retrieval_meta,
            query_vector=cached_query_vec,
            enabled=sc_enabled,
        )

    # 8. Yield done chunk with citations AFTER commit is guaranteed
    done_payload = {
        'type': 'done',
        'citations': grouped_citations_data,
        'message_id': str(assistant_msg.id),
        'cache': {'hit': False},
        'retrieval_truncation': retrieval_truncation,
    }
    if unified_retrieval_meta:
        done_payload['retrieval'] = unified_retrieval_meta
    if query_plan:
        done_payload['query_plan'] = query_plan
    yield f"data: {json.dumps(done_payload)}\n\n"


async def query_workspace(
    workspace_id: str | uuid.UUID,
    workspace_chat_id: str | uuid.UUID,
    user_message: str,
    provider: str,
    db: AsyncSession,
    retrieval_config: dict | None = None
) -> AsyncGenerator[str, None]:
    """
    Executes a workspace-scoped RAG query pipeline:
    1. Fetches all member chats and their associated documents.
    2. Parallel retrieves up to 5 chunks from each document via asyncio.gather.
    3. Fetches last 10 messages from each member chat + workspace chat as context.
    4. Builds a workspace-aware prompt with source attribution.
    5. Streams LLM tokens and persists messages with cross-document citations.
    """
    import asyncio
    import json
    import uuid as uuid_mod
    from datetime import datetime, timezone
    from sqlalchemy import select
    from app.models.workspace import Workspace, WorkspaceChat as WorkspaceChatModel, WorkspaceChatMetadata
    from app.models.chat import Chat
    from app.models.document import Document
    from app.models.message import Message
    from app.models.citation import Citation

    HISTORY_WINDOW = 10

    # 1. Fetch workspace and verify
    ws_result = await db.execute(select(Workspace).where(Workspace.id == workspace_id))
    workspace = ws_result.scalars().first()
    if not workspace:
        yield f"data: {json.dumps({'type': 'error', 'code': 'WORKSPACE_NOT_FOUND', 'message': 'Workspace not found'})}\n\n"
        return

    # 2. Fetch member chats
    members_result = await db.execute(
        select(Chat)
        .join(WorkspaceChatModel, WorkspaceChatModel.chat_id == Chat.id)
        .where(WorkspaceChatModel.workspace_id == workspace_id)
    )
    member_chats = members_result.scalars().all()

    # 3. Collect active documents from member chats
    doc_ids = [c.current_doc_id for c in member_chats if c.current_doc_id is not None]
    chat_doc_map = {}
    for c in member_chats:
        if c.current_doc_id:
            chat_doc_map[str(c.current_doc_id)] = c.title

    active_docs = []
    if doc_ids:
        docs_result = await db.execute(select(Document).where(Document.id.in_(doc_ids)))
        documents = docs_result.scalars().all()
        now_utc = datetime.now(timezone.utc)
        for doc in documents:
            exp = doc.expiry_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if doc.status != "expired" and (exp is None or exp > now_utc):
                active_docs.append(doc)

    # 3.5. Semantic cache lookup (only for doc-backed workspace queries; skip when no docs)
    sc_enabled, sc_threshold, sc_mode = _semantic_cache_opts(retrieval_config)
    ws_scope_ids = [str(d.id) for d in active_docs]
    cached_query_vec = None
    if ws_scope_ids and sc_enabled:
        hit, cached_query_vec = await semantic_cache.lookup(
            user_id=str(workspace.user_id),
            scope_type="workspace",
            scope_ids=ws_scope_ids,
            query=user_message,
            provider=provider,
            retrieval_mode=sc_mode,
            threshold=sc_threshold,
            enabled=sc_enabled,
        )
        if hit is not None:
            ws_chat_res = await db.execute(select(Chat).where(Chat.id == workspace_chat_id))
            ws_chat_obj = ws_chat_res.scalars().first()
            async for event in _serve_semantic_cache_hit(
                db=db,
                chat_obj=ws_chat_obj,
                chat_id=workspace_chat_id,
                user_id=workspace.user_id,
                doc_id=None,
                user_message=user_message,
                provider=provider,
                hit=hit,
            ):
                yield event
            return

    # 3.75. Agentic Query Routing (v1.4) for multi-document workspace queries
    ar_enabled, ar_max_sq = _agentic_routing_opts(retrieval_config)
    query_plan = await plan_query(
        query=user_message,
        provider=provider,
        has_doc=bool(active_docs),
        web_search_enabled=False,
        enabled=ar_enabled,
        max_sub_queries=ar_max_sq,
    )
    yield f"data: {json.dumps({'type': 'query_plan', 'plan': query_plan})}\n\n"
    ws_step_queries = [s["query"] for s in query_plan["steps"] if s["source"] in ("doc", "both")] or [user_message]

    # 4. Parallel document + sub-query retrieval via asyncio
    tagged_nodes: list[tuple[str, object]] = []
    ws_meta_list = []
    if active_docs:
        async def _retrieve_doc_step(doc, sq):
            try:
                import asyncio as _aio

                def _run():
                    inner_tok = _active_retrieval_config.set(retrieval_config)
                    _last_retrieval_meta.set(None)
                    try:
                        n = retrieve_context(workspace.user_id, doc.id, sq, top_k=5)
                        return n, _last_retrieval_meta.get()
                    finally:
                        _active_retrieval_config.reset(inner_tok)

                nodes, doc_meta = await _aio.to_thread(_run)
                for node in nodes:
                    node.node.metadata["document_id"] = str(doc.id)
                    node.node.metadata["file_name"] = doc.filename
                    node.node.metadata["source_chat"] = chat_doc_map.get(str(doc.id), "Unknown Chat")
                return sq, nodes, doc_meta
            except ValueError:
                return sq, [], None
            except Exception:
                return sq, [], None

        results = await asyncio.gather(
            *[_retrieve_doc_step(doc, sq) for doc in active_docs for sq in ws_step_queries]
        )
        for sq, node_list, doc_meta in results:
            for n in node_list:
                tagged_nodes.append((sq, n))
            if doc_meta:
                ws_meta_list.append(doc_meta)

    unique_nodes = _dedup_subquery_nodes(tagged_nodes)
    ws_rerank_flag = (retrieval_config or {}).get("rerank_enabled")
    top_nodes, ws_cross_doc_reranked = rerank_nodes(
        query=user_message,
        nodes=unique_nodes,
        top_k=8,
        enabled=ws_rerank_flag,
    )
    workspace_retrieval_meta = _aggregate_retrieval_meta(ws_meta_list, ws_cross_doc_reranked)
    await record_query(
        user_id=str(workspace.user_id),
        mode=(workspace_retrieval_meta or {}).get("mode", "unknown"),
        chunk_count=len(top_nodes) if top_nodes else 0,
        was_reranked=bool((workspace_retrieval_meta or {}).get("reranked")),
        no_content=False,
    )

    # Apply MMR diversification + token budget to top_nodes
    ws_retrieval_truncation = {"diversified": False, "truncated": False, "original_chunk_count": len(top_nodes), "final_chunk_count": len(top_nodes)}
    if len(top_nodes) > 1:
        top_nodes = _mmr_diversify(
            nodes=top_nodes,
            query=user_message,
            top_k=min(len(top_nodes), 8),
            lambda_param=0.7,
            max_per_page=2,
        )
        ws_retrieval_truncation["diversified"] = True
        ws_retrieval_truncation["final_chunk_count"] = len(top_nodes)
    top_nodes, ws_was_truncated = _truncate_context_by_tokens(top_nodes, settings.MAX_CONTEXT_TOKENS)
    ws_retrieval_truncation["truncated"] = ws_was_truncated
    ws_retrieval_truncation["final_chunk_count"] = len(top_nodes)

    # 5. Fetch recent chat history window (last 10 messages per chat)
    history_context = ""
    all_history_chats = list(member_chats)

    # Add workspace chat itself
    ws_chat_result = await db.execute(select(Chat).where(Chat.id == workspace_chat_id))
    ws_chat = ws_chat_result.scalars().first()
    if ws_chat:
        all_history_chats.append(ws_chat)

    for chat in all_history_chats:
        msgs_result = await db.execute(
            select(Message)
            .where(Message.chat_id == chat.id)
            .order_by(Message.created_at.desc())
            .limit(HISTORY_WINDOW)
        )
        recent_msgs = list(reversed(msgs_result.scalars().all()))
        if recent_msgs:
            label = "Workspace Chat" if chat.id == workspace_chat_id else chat.title
            history_context += f"\n[Chat: {label} — Recent History]\n"
            for msg in recent_msgs:
                role_label = "User" if msg.role == "user" else "Assistant"
                truncated = msg.content[:500] if len(msg.content) > 500 else msg.content
                history_context += f"{role_label}: {truncated}\n"

    # 6. Build workspace-aware prompt
    if not top_nodes and not history_context.strip():
        yield f"data: {json.dumps({'type': 'error', 'code': 'NO_CONTENT_RETRIEVED', 'message': 'No documents or history available in this workspace.'})}\n\n"
        return

    doc_context = ""
    for i, node in enumerate(top_nodes):
        metadata = node.node.metadata or {}
        page_num = metadata.get("page_label", metadata.get("page_num", "unknown"))
        file_name = metadata.get("file_name", "document")
        source_chat = metadata.get("source_chat", "Unknown")
        doc_context += f"--- Chunk {i+1} (Doc: {file_name} • Chat: {source_chat}, Page: {page_num}) ---\n"
        doc_context += node.node.text.strip() + "\n\n"

    system_prompt = (
        "You are Lexis Workspace Assistant — an expert cross-document retrieval assistant.\n\n"
        "You have access to multiple documents and conversation histories from this workspace.\n\n"
        "Core Response Guidelines:\n"
        "1. ADAPTIVE DEPTH: If the query is direct, answer concisely. If complex, provide detailed analysis.\n"
        "2. FORMATTING: Use clean Markdown. No robotic preamble.\n"
        "3. CROSS-DOCUMENT SYNTHESIS: When information spans multiple documents, synthesize and compare.\n"
        "4. CITATIONS: Attach inline `[Page X]` citations. When citing across documents, specify the source: `[Doc: filename.pdf, Page X]`.\n"
        "5. TRUTHFULNESS: Base answers ONLY on provided context. State clearly if information is not found.\n\n"
    )

    if doc_context.strip():
        system_prompt += f"Retrieved Document Context:\n{doc_context.strip()}\n\n"
    if history_context.strip():
        system_prompt += f"Relevant Conversation History:\n{history_context.strip()}\n\n"

    prompt = format_plan_instructions(query_plan) + system_prompt + f"User Inquiry: {user_message}"

    # 7. Stream LLM tokens
    from app.rag.providers import stream_gemini, stream_groq, LLMUnavailableError
    from app.core.circuit_breaker import CircuitBreakerOpenException

    full_response = ""
    try:
        if provider == "gemini":
            stream_gen = stream_gemini(prompt)
        elif provider == "groq":
            stream_gen = stream_groq(prompt)
        else:
            yield f"data: {json.dumps({'type': 'error', 'code': 'INVALID_PROVIDER', 'message': f'Unsupported provider: {provider}'})}\n\n"
            return

        async for token in stream_gen:
            full_response += token
            yield f"data: {json.dumps({'type': 'token', 'content': token})}\n\n"

    except CircuitBreakerOpenException as cbe:
        yield f"data: {json.dumps({'type': 'error', 'code': 'CIRCUIT_OPEN', 'message': cbe.message})}\n\n"
        return
    except LLMUnavailableError as err:
        yield f"data: {json.dumps({'type': 'error', 'code': 'PROVIDER_UNAVAILABLE', 'message': str(err)})}\n\n"
        return
    except Exception as exc:
        yield f"data: {json.dumps({'type': 'error', 'code': 'LLM_ERROR', 'message': _safe_error_message(exc)})}\n\n"
        return

    # 8. Extract citations with source attribution
    grouped_citations_data = []
    seen_page_keys = set()

    for node in top_nodes:
        metadata = node.node.metadata or {}
        doc_filename = metadata.get("file_name", "document")
        doc_id_str = metadata.get("document_id")
        source_chat = metadata.get("source_chat", "Unknown")
        if not doc_id_str:
            continue

        page_num = metadata.get("page_label", metadata.get("page_num", None))
        if page_num is not None:
            try:
                page_num = int(page_num)
            except ValueError:
                page_num = None

        full_text = node.node.text.strip()
        page_key = (doc_id_str, page_num)

        # Citation confidence derived from retrieval score
        raw_score = float(node.score or 0.0)
        confidence = round(1.0 / (1.0 + math.exp(-raw_score * 10)), 3) if raw_score > 0 else 0.0

        if page_key in seen_page_keys:
            for c_item in grouped_citations_data:
                if c_item["document_id"] == doc_id_str and c_item["page_number"] == page_num:
                    if full_text not in c_item["excerpt"]:
                        c_item["excerpt"] += "\n\n" + full_text
                    break
        else:
            seen_page_keys.add(page_key)
            grouped_citations_data.append({
                "document_id": doc_id_str,
                "excerpt": full_text,
                "page_number": page_num,
                "doc_filename": doc_filename,
                "source_chat": source_chat,
                "retrieval_confidence": confidence,
            })

    # 9. Persist messages atomically
    try:
        from datetime import timedelta
        now_time = datetime.now(timezone.utc)
        user_msg = Message(
            id=uuid_mod.uuid4(),
            chat_id=workspace_chat_id,
            user_id=workspace.user_id,
            role="user",
            content=user_message,
            provider=None,
            doc_id=None,
            created_at=now_time - timedelta(milliseconds=50)
        )
        assistant_msg = Message(
            id=uuid_mod.uuid4(),
            chat_id=workspace_chat_id,
            user_id=workspace.user_id,
            role="assistant",
            content=full_response,
            provider=provider,
            doc_id=None,
            created_at=now_time
        )
        db.add(user_msg)
        db.add(assistant_msg)
        await db.flush()

        if grouped_citations_data:
            citation_values = [
                {
                    "id": uuid_mod.uuid4(),
                    "message_id": assistant_msg.id,
                    "document_id": uuid_mod.UUID(c_data["document_id"]),
                    "excerpt": sanitize_text(c_data["excerpt"]),
                    "page_number": c_data["page_number"]
                }
                for c_data in grouped_citations_data
            ]
            from sqlalchemy.dialects.postgresql import insert as pg_insert
            BATCH_SIZE = 500
            for i in range(0, len(citation_values), BATCH_SIZE):
                chunk = citation_values[i:i + BATCH_SIZE]
                stmt = pg_insert(Citation).values(chunk)
                await db.execute(stmt)

        # Update workspace chat's last_provider
        if ws_chat:
            ws_chat.last_provider = provider

        await db.commit()
        try:
            from app.cache import cache
            await cache.delete_pattern(f"chat:{workspace_chat_id}:messages:*")
            await cache.delete(f"chat:{workspace_chat_id}:meta")
            await cache.delete_pattern(f"user:{workspace.user_id}:chats:*")
        except Exception:
            pass
    except asyncio.CancelledError:
        logger.info("SSE connection cancelled. Rolling back transaction.")
        await db.rollback()
        raise
    except Exception as db_exc:
        logger.error(f"Error persisting workspace conversation to database: {db_exc}")
        await db.rollback()
        raise

    # 9.5. Populate semantic cache for doc-backed workspace queries
    if ws_scope_ids and sc_enabled and full_response:
        await semantic_cache.store(
            user_id=str(workspace.user_id),
            scope_type="workspace",
            scope_ids=ws_scope_ids,
            query=user_message,
            response=full_response,
            citations=grouped_citations_data,
            provider=provider,
            retrieval_mode=sc_mode,
            retrieval_meta=workspace_retrieval_meta,
            query_vector=cached_query_vec,
            enabled=sc_enabled,
        )

    # 10. Yield done event with citations
    done_payload = {
        'type': 'done',
        'citations': grouped_citations_data,
        'message_id': str(assistant_msg.id),
        'cache': {'hit': False},
        'retrieval_truncation': ws_retrieval_truncation,
    }
    if workspace_retrieval_meta:
        done_payload['retrieval'] = workspace_retrieval_meta
    if query_plan:
        done_payload['query_plan'] = query_plan
    yield f"data: {json.dumps(done_payload)}\n\n"
