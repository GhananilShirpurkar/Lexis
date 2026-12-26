"""
Retrieval Telemetry (v2.0):

Tracks per-user retrieval metrics in Redis:
- Total queries by retrieval mode
- NO_CONTENT_RETRIEVED count
- Rerank rate
- Average chunks retrieved per query
- Cache hit/miss rates

These feed the /users/me/retrieval/stats endpoint for observability.
"""

import logging
from typing import Any

from app.cache import redis_client

logger = logging.getLogger(__name__)

_STATS_KEY = "retrieval:stats:{user_id}"


def _key(user_id: str) -> str:
    return _STATS_KEY.format(user_id=user_id)


async def record_query(
    user_id: str,
    mode: str,
    chunk_count: int,
    was_reranked: bool,
    no_content: bool = False,
    cache_hit: bool = False,
) -> None:
    """Increment retrieval telemetry counters for a user query."""
    try:
        key = _key(user_id)
        pipe = redis_client.pipeline()
        pipe.hincrby(key, f"queries:{mode}", 1)
        pipe.hincrby(key, "queries_total", 1)
        pipe.hincrby(key, "chunks_retrieved_total", chunk_count)
        if was_reranked:
            pipe.hincrby(key, "reranked_queries", 1)
        if no_content:
            pipe.hincrby(key, "no_content_retrieved", 1)
        if cache_hit:
            pipe.hincrby(key, "cache_hits", 1)
        else:
            pipe.hincrby(key, "cache_misses", 1)
        pipe.expire(key, 604800)  # 7-day TTL
        await pipe.execute()
    except Exception as err:
        logger.debug(f"Retrieval telemetry record failed: {err}")


async def get_stats(user_id: str) -> dict[str, Any]:
    """Retrieve retrieval telemetry stats for a user."""
    try:
        key = _key(user_id)
        raw = await redis_client.hgetall(key)
        if not raw:
            return {
                "queries_total": 0,
                "by_mode": {},
                "no_content_retrieved": 0,
                "reranked_queries": 0,
                "cache_hits": 0,
                "cache_misses": 0,
                "cache_hit_rate": 0.0,
                "rerank_rate": 0.0,
                "avg_chunks_per_query": 0.0,
                "no_content_rate": 0.0,
            }

        queries_total = int(raw.get(b"queries_total", 0) or 0)
        chunks_total = int(raw.get(b"chunks_retrieved_total", 0) or 0)
        no_content = int(raw.get(b"no_content_retrieved", 0) or 0)
        reranked = int(raw.get(b"reranked_queries", 0) or 0)
        cache_hits = int(raw.get(b"cache_hits", 0) or 0)
        cache_misses = int(raw.get(b"cache_misses", 0) or 0)

        by_mode: dict[str, int] = {}
        for k, v in raw.items():
            k_str = k.decode("utf-8") if isinstance(k, bytes) else k
            if k_str.startswith("queries:"):
                mode = k_str.split(":", 1)[1]
                by_mode[mode] = int(v or 0)

        cache_total = cache_hits + cache_misses
        return {
            "queries_total": queries_total,
            "by_mode": by_mode,
            "no_content_retrieved": no_content,
            "reranked_queries": reranked,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "cache_hit_rate": round(cache_hits / cache_total, 4) if cache_total > 0 else 0.0,
            "rerank_rate": round(reranked / queries_total, 4) if queries_total > 0 else 0.0,
            "avg_chunks_per_query": round(chunks_total / queries_total, 2) if queries_total > 0 else 0.0,
            "no_content_rate": round(no_content / queries_total, 4) if queries_total > 0 else 0.0,
        }
    except Exception as err:
        logger.warning(f"Retrieval telemetry get_stats failed: {err}")
        return {
            "queries_total": 0,
            "by_mode": {},
            "no_content_retrieved": 0,
            "reranked_queries": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "cache_hit_rate": 0.0,
            "rerank_rate": 0.0,
            "avg_chunks_per_query": 0.0,
            "no_content_rate": 0.0,
        }


async def reset_stats(user_id: str) -> int:
    """Reset retrieval telemetry for a user."""
    try:
        key = _key(user_id)
        return int(await redis_client.delete(key) or 0)
    except Exception as err:
        logger.warning(f"Retrieval telemetry reset_stats failed: {err}")
        return 0
