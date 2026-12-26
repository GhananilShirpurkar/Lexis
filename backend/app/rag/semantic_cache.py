"""
Semantic Caching Engine (v1.3):
- Universal Redis backend using base64-encoded float32 unit vectors + numpy cosine scan
  (compatible with standard Redis, Upstash, and Render Redis — no RediSearch required)
- O(1) exact normalized-query fast path (skips embedding API call on identical repeats)
- Strictly scoped by (user_id, active_doc_ids, provider, retrieval_mode)
- Automatic invalidation by document or user, plus per-user hit/miss telemetry
- Fails open gracefully if Redis is unavailable
"""

import asyncio
import base64
import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
from app.cache import redis_client
from app.config import settings
from app.rag.hybrid import get_embed_metadata, get_embed_model

logger = logging.getLogger(__name__)

_PUNCT_SPACE_RE = re.compile(r"[^\w\s]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


# ─── Helpers ─────────────────────────────────────────────────────────────────


def normalize_query(query: str) -> str:
    """Normalizes a query string for O(1) exact duplicate detection."""
    cleaned = _PUNCT_SPACE_RE.sub(" ", (query or "").lower())
    return _MULTI_SPACE_RE.sub(" ", cleaned).strip()


def _sha256_short(raw: str, length: int = 24) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:length]


def build_scope_hash(
    scope_type: str,
    scope_ids: list[str],
    provider: str,
    retrieval_mode: str,
) -> str:
    """Builds a deterministic hash for a cache scope (doc set + provider + mode)."""
    sorted_ids = ",".join(sorted(str(s) for s in scope_ids if s))
    raw = f"{scope_type}|{sorted_ids}|{provider}|{retrieval_mode}"
    return _sha256_short(raw)


def encode_vector(vec: list[float] | np.ndarray) -> str:
    """L2-normalizes a vector and encodes it as base64 float32 bytes."""
    arr = np.asarray(vec, dtype=np.float32)
    norm = float(np.linalg.norm(arr))
    if norm > 0.0:
        arr = arr / norm
    return base64.b64encode(arr.tobytes()).decode("ascii")


def decode_vector(b64: str) -> np.ndarray:
    """Decodes a base64 float32 unit vector back into a numpy array."""
    raw = base64.b64decode(b64.encode("ascii"))
    return np.frombuffer(raw, dtype=np.float32)


def _normalize_vector(vec: list[float] | np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vec, dtype=np.float32)
    if arr.size == 0:
        return None
    norm = float(np.linalg.norm(arr))
    if norm == 0.0:
        return None
    return arr / norm


def _entry_key(entry_id: str) -> str:
    return f"semcache:entry:{entry_id}"


def _scope_key(user_id: str, scope_hash: str) -> str:
    return f"semcache:scope:{user_id}:{scope_hash}"


def _exact_key(user_id: str, scope_hash: str, norm_query: str) -> str:
    return f"semcache:exact:{user_id}:{scope_hash}:{_sha256_short(norm_query)}"


def _doc_index_key(doc_id: str) -> str:
    return f"semcache:doc:{doc_id}"


def _user_index_key(user_id: str) -> str:
    return f"semcache:user:{user_id}"


def _stats_key(user_id: str) -> str:
    return f"semcache:stats:{user_id}"


# ─── Core Semantic Cache ─────────────────────────────────────────────────────


class SemanticCache:
    """Redis-backed semantic response cache with exact + cosine similarity lookup."""

    def __init__(self, client: Any = None, retry_cooldown_seconds: float = 30.0):
        self._client = client
        self._retry_cooldown = retry_cooldown_seconds
        self._offline_until: float = 0.0

    def _is_offline(self) -> bool:
        return self._client is None and time.monotonic() < self._offline_until

    def _mark_offline(self) -> None:
        if self._client is None:
            self._offline_until = time.monotonic() + self._retry_cooldown

    @property
    def client(self) -> Any:
        return self._client if self._client is not None else redis_client

    async def _bump_stat(self, user_id: str, field: str, delta: int = 1) -> None:
        try:
            await self.client.hincrby(_stats_key(user_id), field, delta)
        except Exception as err:
            logger.debug(f"SemanticCache stat bump failed ({field}): {err}")

    async def _embed_query(
        self,
        query: str,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> tuple[np.ndarray | None, dict[str, Any]]:
        meta = get_embed_metadata()
        if embed_fn is not None:
            raw = await asyncio.to_thread(embed_fn, query)
            normed = _normalize_vector(raw)
            if normed is not None:
                meta = {**meta, "embed_dim": int(normed.size)}
            return normed, meta

        # Mock embeddings are not semantically meaningful; skip vector comparison
        # so random vectors never trigger false-positive cache hits.
        if meta.get("embed_provider") == "mock":
            return None, meta

        try:
            model = get_embed_model()
            raw = await asyncio.to_thread(model._get_query_embedding, query)
            normed = _normalize_vector(raw)
            return normed, meta
        except Exception as err:
            logger.warning(f"SemanticCache embedding failed; bypassing vector lookup: {err}")
            return None, meta

    async def _delete_entries(self, entry_ids: list[str]) -> int:
        if not entry_ids:
            return 0
        deleted = 0
        for eid in entry_ids:
            try:
                raw = await self.client.get(_entry_key(eid))
                if raw:
                    entry = json.loads(raw)
                    e_user = entry.get("user_id")
                    e_scope = entry.get("scope_hash")
                    e_norm = entry.get("norm_query")
                    e_docs = entry.get("doc_ids") or []
                    if e_user and e_scope:
                        await self.client.zrem(_scope_key(e_user, e_scope), eid)
                        if e_norm:
                            await self.client.delete(_exact_key(e_user, e_scope, e_norm))
                    if e_user:
                        await self.client.srem(_user_index_key(e_user), eid)
                    for doc_id in e_docs:
                        await self.client.srem(_doc_index_key(str(doc_id)), eid)
                await self.client.delete(_entry_key(eid))
                deleted += 1
            except Exception as err:
                logger.warning(f"SemanticCache delete failed for {eid}: {err}")
        return deleted

    async def lookup(
        self,
        user_id: str,
        scope_type: str,
        scope_ids: list[str],
        query: str,
        provider: str,
        retrieval_mode: str = "hybrid",
        threshold: float | None = None,
        enabled: bool | None = None,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> tuple[dict[str, Any] | None, np.ndarray | None]:
        """
        Attempts to serve a query from Redis semantic cache.
        Returns (hit_payload_or_None, computed_query_vector_or_None).
        Returning the query vector avoids paying for a second embedding call on miss.
        """
        use_cache = settings.SEMANTIC_CACHE_ENABLED if enabled is None else bool(enabled)
        if not use_cache or not query or not query.strip() or self._is_offline():
            return None, None

        t0 = time.perf_counter()
        uid = str(user_id)
        norm_q = normalize_query(query)
        if not norm_q:
            return None, None

        min_sim = settings.SEMANTIC_CACHE_THRESHOLD if threshold is None else float(threshold)
        min_sim = max(0.5, min(1.0, min_sim))
        s_hash = build_scope_hash(scope_type, scope_ids, provider, retrieval_mode)

        # 1. Exact normalized-query fast path (O(1), zero embedding latency/cost)
        try:
            exact_eid = await self.client.get(_exact_key(uid, s_hash, norm_q))
            if exact_eid:
                raw_entry = await self.client.get(_entry_key(exact_eid))
                if raw_entry:
                    entry = json.loads(raw_entry)
                    latency_ms = round((time.perf_counter() - t0) * 1000, 3)
                    await self._bump_stat(uid, "exact_hits")
                    return {
                        "entry_id": exact_eid,
                        "response": entry["response"],
                        "citations": entry.get("citations") or [],
                        "retrieval": entry.get("retrieval"),
                        "cache": {
                            "hit": True,
                            "match_type": "exact",
                            "similarity": 1.0,
                            "matched_query": entry.get("query"),
                            "latency_ms": latency_ms,
                        },
                    }, None
                # Stale pointer — clean up
                await self.client.delete(_exact_key(uid, s_hash, norm_q))
        except Exception as err:
            self._mark_offline()
            logger.warning(f"SemanticCache exact lookup failed (failing open): {err}")
            return None, None

        # 2. Vector similarity lookup across scope entries
        query_vec, embed_meta = await self._embed_query(query, embed_fn=embed_fn)
        if query_vec is None:
            await self._bump_stat(uid, "misses")
            return None, None

        try:
            s_key = _scope_key(uid, s_hash)
            entry_ids = await self.client.zrange(s_key, 0, -1)
            if not entry_ids:
                await self._bump_stat(uid, "misses")
                return None, query_vec

            raw_entries = await self.client.mget([_entry_key(eid) for eid in entry_ids])

            candidates: list[tuple[str, dict[str, Any], np.ndarray]] = []
            stale_ids: list[str] = []
            expected_provider = embed_meta.get("embed_provider")
            expected_dim = int(query_vec.size)

            for eid, raw in zip(entry_ids, raw_entries, strict=False):
                if not raw:
                    stale_ids.append(eid)
                    continue
                entry = json.loads(raw)
                vec_b64 = entry.get("vector")
                if not vec_b64:
                    continue
                if (
                    embed_fn is None
                    and entry.get("embed_provider") != expected_provider
                ):
                    continue
                if entry.get("embed_dim") != expected_dim:
                    continue
                vec = decode_vector(vec_b64)
                if vec.size != expected_dim:
                    continue
                candidates.append((eid, entry, vec))

            if stale_ids:
                await self.client.zrem(s_key, *stale_ids)

            if not candidates:
                await self._bump_stat(uid, "misses")
                return None, query_vec

            # Vectorized cosine similarity (all stored vectors & query_vec are L2-normalized)
            matrix = np.vstack([c[2] for c in candidates])
            sims = matrix @ query_vec
            best_idx = int(np.argmax(sims))
            best_sim = float(sims[best_idx])

            if best_sim >= min_sim:
                best_eid, best_entry, _ = candidates[best_idx]
                latency_ms = round((time.perf_counter() - t0) * 1000, 3)
                await self._bump_stat(uid, "semantic_hits")
                return {
                    "entry_id": best_eid,
                    "response": best_entry["response"],
                    "citations": best_entry.get("citations") or [],
                    "retrieval": best_entry.get("retrieval"),
                    "cache": {
                        "hit": True,
                        "match_type": "semantic",
                        "similarity": round(best_sim, 4),
                        "matched_query": best_entry.get("query"),
                        "latency_ms": latency_ms,
                    },
                }, query_vec

            await self._bump_stat(uid, "misses")
            return None, query_vec
        except Exception as err:
            logger.warning(f"SemanticCache vector lookup failed (failing open): {err}")
            return None, query_vec

    async def store(
        self,
        user_id: str,
        scope_type: str,
        scope_ids: list[str],
        query: str,
        response: str,
        citations: list[dict[str, Any]],
        provider: str,
        retrieval_mode: str = "hybrid",
        retrieval_meta: dict[str, Any] | None = None,
        query_vector: np.ndarray | list[float] | None = None,
        enabled: bool | None = None,
        ttl: int | None = None,
        embed_fn: Callable[[str], list[float]] | None = None,
    ) -> str | None:
        """Stores a completed RAG answer + vector in Redis."""
        use_cache = settings.SEMANTIC_CACHE_ENABLED if enabled is None else bool(enabled)
        if not use_cache or not query or not response or self._is_offline():
            return None

        uid = str(user_id)
        norm_q = normalize_query(query)
        if not norm_q:
            return None

        s_hash = build_scope_hash(scope_type, scope_ids, provider, retrieval_mode)
        ttl_sec = max(60, settings.SEMANTIC_CACHE_TTL_SECONDS if ttl is None else int(ttl))
        max_entries = max(5, settings.SEMANTIC_CACHE_MAX_ENTRIES_PER_SCOPE)
        doc_ids = sorted({str(d) for d in scope_ids if d})

        # Reuse query vector from lookup miss if available, otherwise compute once
        embed_meta = get_embed_metadata()
        normed_vec: np.ndarray | None = None
        if query_vector is not None:
            normed_vec = _normalize_vector(query_vector)
            if normed_vec is not None:
                embed_meta = {**embed_meta, "embed_dim": int(normed_vec.size)}
        else:
            normed_vec, embed_meta = await self._embed_query(query, embed_fn=embed_fn)

        entry_id = uuid.uuid4().hex
        payload = {
            "user_id": uid,
            "scope_type": scope_type,
            "scope_hash": s_hash,
            "doc_ids": doc_ids,
            "provider": provider,
            "retrieval_mode": retrieval_mode,
            "query": query,
            "norm_query": norm_q,
            "response": response,
            "citations": citations,
            "retrieval": retrieval_meta,
            "embed_provider": embed_meta.get("embed_provider"),
            "embed_dim": int(normed_vec.size) if normed_vec is not None else None,
            "vector": encode_vector(normed_vec) if normed_vec is not None else None,
            "created_at": time.time(),
        }

        try:
            s_key = _scope_key(uid, s_hash)
            await self.client.setex(_entry_key(entry_id), ttl_sec, json.dumps(payload, default=str))
            await self.client.setex(_exact_key(uid, s_hash, norm_q), ttl_sec, entry_id)
            await self.client.zadd(s_key, {entry_id: time.time()})
            await self.client.expire(s_key, ttl_sec)

            u_key = _user_index_key(uid)
            await self.client.sadd(u_key, entry_id)
            await self.client.expire(u_key, ttl_sec)

            for doc_id in doc_ids:
                d_key = _doc_index_key(doc_id)
                await self.client.sadd(d_key, entry_id)
                await self.client.expire(d_key, ttl_sec)

            # Enforce per-scope entry cap (evict oldest entries)
            count = await self.client.zcard(s_key)
            if count > max_entries:
                overflow = count - max_entries
                oldest_ids = await self.client.zrange(s_key, 0, overflow - 1)
                await self._delete_entries(oldest_ids)

            await self._bump_stat(uid, "stores")
            return entry_id
        except Exception as err:
            self._mark_offline()
            logger.warning(f"SemanticCache store failed (non-fatal): {err}")
            return None

    async def invalidate_document(self, doc_id: str) -> int:
        """Removes all cached responses that referenced the given document ID."""
        d_key = _doc_index_key(str(doc_id))
        try:
            entry_ids = list(await self.client.smembers(d_key) or [])
            deleted = await self._delete_entries(entry_ids)
            await self.client.delete(d_key)
            return deleted
        except Exception as err:
            logger.warning(f"SemanticCache invalidate_document failed for {doc_id}: {err}")
            return 0

    async def invalidate_user(self, user_id: str) -> int:
        """Clears all cached responses belonging to a user."""
        uid = str(user_id)
        u_key = _user_index_key(uid)
        try:
            entry_ids = list(await self.client.smembers(u_key) or [])
            deleted = await self._delete_entries(entry_ids)
            await self.client.delete(u_key)
            if deleted:
                await self._bump_stat(uid, "invalidations", deleted)
            return deleted
        except Exception as err:
            logger.warning(f"SemanticCache invalidate_user failed for {uid}: {err}")
            return 0

    async def get_stats(self, user_id: str) -> dict[str, Any]:
        """Returns hit/miss telemetry and live cached entry count for a user."""
        uid = str(user_id)
        try:
            raw_stats = await self.client.hgetall(_stats_key(uid)) or {}
            cached_entries = int(await self.client.scard(_user_index_key(uid)) or 0)
            redis_connected = True
        except Exception as err:
            logger.warning(f"SemanticCache get_stats failed for {uid}: {err}")
            raw_stats = {}
            cached_entries = 0
            redis_connected = False

        exact_hits = int(raw_stats.get("exact_hits", 0))
        semantic_hits = int(raw_stats.get("semantic_hits", 0))
        misses = int(raw_stats.get("misses", 0))
        stores = int(raw_stats.get("stores", 0))
        invalidations = int(raw_stats.get("invalidations", 0))
        total_lookups = exact_hits + semantic_hits + misses
        hit_rate = round((exact_hits + semantic_hits) / total_lookups, 4) if total_lookups > 0 else 0.0

        return {
            "exact_hits": exact_hits,
            "semantic_hits": semantic_hits,
            "total_hits": exact_hits + semantic_hits,
            "misses": misses,
            "stores": stores,
            "invalidations": invalidations,
            "hit_rate": hit_rate,
            "cached_entries": cached_entries,
            "redis_connected": redis_connected,
        }


async def adjust_threshold(
    user_id: str,
    current_threshold: float | None = None,
    min_threshold: float = 0.80,
    max_threshold: float = 0.99,
    low_hit_rate: float = 0.05,
    high_hit_rate: float = 0.40,
    adjustment: float = 0.02,
) -> dict[str, Any]:
    """
    Dynamically tune the semantic cache threshold based on observed hit rates.

    - If hit rate < low_hit_rate (5%): lower threshold to increase cache reuse
    - If hit rate > high_hit_rate (40%): raise threshold to avoid stale answers
    - Clamps to [min_threshold, max_threshold]

    Returns the new threshold and the stats that triggered the adjustment.
    """
    stats = await get_stats(user_id)
    hit_rate = stats.get("hit_rate", 0.0)
    threshold = current_threshold if current_threshold is not None else settings.SEMANTIC_CACHE_THRESHOLD
    total_lookups = stats.get("exact_hits", 0) + stats.get("semantic_hits", 0) + stats.get("misses", 0)

    new_threshold = threshold
    reason = "no_change"

    if hit_rate < low_hit_rate and total_lookups > 10:
        # Too few hits — lower threshold to catch more near-matches
        new_threshold = max(min_threshold, threshold - adjustment)
        reason = "lowered_for_more_hits"
    elif hit_rate > high_hit_rate and total_lookups > 10:
        # Too many hits — raise threshold to ensure freshness
        new_threshold = min(max_threshold, threshold + adjustment / 2)
        reason = "raised_for_freshness"

    return {
        "old_threshold": round(threshold, 4),
        "new_threshold": round(new_threshold, 4),
        "hit_rate": hit_rate,
        "reason": reason,
        "stats": stats,
    }


# ─── Chunk-Level Embedding Cache ──────────────────────────────────────────────

class ChunkEmbeddingCache:
    """
    Redis-backed cache for document chunk embeddings.

    Keyed by (doc_id, sha256(chunk_text)) to avoid re-embedding unchanged
    chunks during re-indexing. Vectors are stored as base64-encoded float32
    bytes with a TTL aligned to document retention.
    """

    def __init__(self, client: Any = None, ttl_seconds: int = 604800):
        self._client = client
        self._ttl = ttl_seconds
        self._memory_cache: dict[str, list[float]] = {}

    @property
    def client(self) -> Any:
        return self._client if self._client is not None else redis_client

    def _key(self, doc_id: str, chunk_text: str) -> str:
        chunk_hash = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()[:32]
        return f"embcache:{doc_id}:{chunk_hash}"

    async def get(self, doc_id: str, chunk_text: str) -> list[float] | None:
        """Retrieve a cached embedding vector for a chunk, or None if not cached."""
        # Check in-memory first
        mem_key = f"{doc_id}:{hashlib.sha256(chunk_text.encode('utf-8')).hexdigest()[:32]}"
        if mem_key in self._memory_cache:
            return self._memory_cache[mem_key]

        # Check Redis
        try:
            raw = await self.client.get(self._key(doc_id, chunk_text))
            if raw:
                vec = json.loads(raw)
                self._memory_cache[mem_key] = vec
                return vec
        except Exception as err:
            logger.debug(f"ChunkEmbeddingCache get failed: {err}")

        return None

    async def set(self, doc_id: str, chunk_text: str, vector: list[float]) -> None:
        """Store an embedding vector for a chunk in Redis and memory."""
        mem_key = f"{doc_id}:{hashlib.sha256(chunk_text.encode('utf-8')).hexdigest()[:32]}"
        self._memory_cache[mem_key] = vector

        try:
            await self.client.setex(
                self._key(doc_id, chunk_text),
                self._ttl,
                json.dumps(vector),
            )
        except Exception as err:
            logger.debug(f"ChunkEmbeddingCache set failed: {err}")

    async def invalidate_document(self, doc_id: str) -> int:
        """Remove all cached embeddings for a document."""
        try:
            pattern = f"embcache:{doc_id}:*"
            deleted = 0
            async for key in self.client.scan_iter(match=pattern, count=100):
                await self.client.delete(key)
                deleted += 1
            # Clear memory cache entries for this doc
            prefix = f"{doc_id}:"
            to_remove = [k for k in self._memory_cache if k.startswith(prefix)]
            for k in to_remove:
                del self._memory_cache[k]
            return deleted
        except Exception as err:
            logger.warning(f"ChunkEmbeddingCache invalidate_document failed for {doc_id}: {err}")
            return 0


chunk_embedding_cache = ChunkEmbeddingCache()

semantic_cache = SemanticCache()
