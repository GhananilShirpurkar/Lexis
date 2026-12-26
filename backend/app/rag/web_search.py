"""
Tavily Web Search Service for LEXIS RAG Pipeline.

Provides web search capability with Redis-backed caching (10-min TTL)
and rate limiting (1 search per 3 seconds). Results are ephemeral —
not persisted to DB, only included in SSE response payloads.
URL deduplication across multi-step web sub-queries is supported.
"""
import time
import hashlib
import logging
import asyncio
from typing import Optional
from app.config import settings
from app.cache import redis_client

logger = logging.getLogger(__name__)

# Redis cache TTL for search results
_CACHE_TTL_SECONDS = 600  # 10 minutes

# Rate limiter state (in-memory, per-process)
_last_search_time: float = 0.0
_RATE_LIMIT_INTERVAL = 3.0  # seconds

# In-memory set of URLs seen in the current request (for dedup within multi-step queries)
# Reset at the start of each RAG query via reset_seen_urls()
_seen_urls_request: set[str] = set()


def reset_seen_urls() -> None:
    """Reset the per-request URL dedup set. Call at the start of each RAG query."""
    _seen_urls_request.clear()


def is_url_seen(url: str) -> bool:
    """Check if a URL was already seen in this request."""
    return url in _seen_urls_request


def mark_url_seen(url: str) -> None:
    """Mark a URL as seen in this request."""
    _seen_urls_request.add(url)


def _cache_key(query: str, max_results: int, depth: str) -> str:
    raw = f"{query.lower().strip()}|{max_results}|{depth}"
    return f"webcache:{hashlib.sha256(raw.encode()).hexdigest()}"


async def _get_cached(key: str) -> Optional[list[dict]]:
    """Retrieve cached search results from Redis."""
    try:
        raw = await redis_client.get(key)
        if raw:
            import json
            entry = json.loads(raw)
            if time.time() - entry.get("timestamp", 0) < _CACHE_TTL_SECONDS:
                logger.debug(f"Tavily Redis cache HIT for key {key[:16]}...")
                return entry.get("results", [])
            # Expired — delete
            await redis_client.delete(key)
    except Exception as err:
        logger.debug(f"Tavily Redis cache get failed: {err}")
    return None


async def _set_cached(key: str, results: list[dict]) -> None:
    """Store search results in Redis with TTL."""
    try:
        import json
        payload = {"results": results, "timestamp": time.time()}
        await redis_client.setex(key, _CACHE_TTL_SECONDS, json.dumps(payload))
    except Exception as err:
        logger.debug(f"Tavily Redis cache set failed: {err}")


def _check_rate_limit() -> bool:
    global _last_search_time
    now = time.time()
    if now - _last_search_time < _RATE_LIMIT_INTERVAL:
        return False
    _last_search_time = now
    return True


async def search_web(
    query: str,
    max_results: int | None = None,
    search_depth: str | None = None,
    dedup_urls: bool = True,
) -> tuple[list[dict], str | None]:
    """
    Performs a Tavily web search and returns formatted results along with an optional system warning.

    Returns tuple: (list of dicts, system_warning_string_or_None)
    Each result dict: { "title": str, "url": str, "content": str, "score": float }
    Returns ([], warning_msg) on error (graceful degradation).

    Args:
        query: Search query string
        max_results: Maximum number of results to return
        search_depth: Tavily search depth ("basic" or "advanced")
        dedup_urls: If True, skip URLs already seen in this request
    """
    if not settings.TAVILY_API_KEY:
        logger.warning("TAVILY_API_KEY not configured — web search disabled")
        return [], "Web search unavailable (API key not configured)"

    max_results = max_results or settings.TAVILY_MAX_RESULTS
    search_depth = search_depth or settings.TAVILY_SEARCH_DEPTH

    # Check Redis cache first
    key = _cache_key(query, max_results, search_depth)
    cached = await _get_cached(key)
    if cached is not None:
        # Filter out already-seen URLs if dedup is requested
        if dedup_urls:
            cached = [r for r in cached if not is_url_seen(r.get("url", ""))]
            for r in cached:
                mark_url_seen(r.get("url", ""))
        return cached, None

    # Rate limit check
    if not _check_rate_limit():
        logger.warning("Tavily rate limit hit — skipping web search for this request")
        return [], "Web search rate limit reached — please wait a moment"

    try:
        from tavily import TavilyClient
        from app.core.circuit_breaker import tavily_breaker, CircuitBreakerOpenException

        def _do_search():
            client = TavilyClient(api_key=settings.TAVILY_API_KEY)
            return client.search(
                query=query,
                max_results=max_results,
                search_depth=search_depth,
                include_answer=False,
            )

        # Execute Tavily search via Circuit Breaker
        try:
            now = time.time()
            if tavily_breaker.state == "OPEN":
                if now - tavily_breaker.last_state_change > tavily_breaker.recovery_timeout:
                    tavily_breaker.state = "HALF-OPEN"
                    tavily_breaker.last_state_change = now
                else:
                    raise CircuitBreakerOpenException(
                        "tavily", "Circuit breaker is OPEN. Web search temporarily offline."
                    )

            # Perform call with timeout
            start = time.time()
            response = await asyncio.to_thread(_do_search)
            if time.time() - start > tavily_breaker.call_timeout:
                tavily_breaker._record_failure(TimeoutError("Tavily search call timed out"))
                return [], "Web search request timed out"
            tavily_breaker._record_success()
        except CircuitBreakerOpenException as cbo:
            logger.warning(f"Tavily Circuit Breaker OPEN: {cbo}")
            return [], "⚠️ Web search temporarily offline"
        except Exception as err:
            tavily_breaker._record_failure(err)
            raise err

        results = []
        # Total token budget approximation: ~4 chars per token -> 1500 tokens = ~6000 chars max total context
        max_total_chars = getattr(settings, "TAVILY_TOKEN_CAP", 1500) * 4
        current_total_chars = 0

        raw_results = response.get("results", [])
        if not raw_results:
            logger.info(f"Tavily search returned 0 results for: {query[:60]}")
            return [], "No web search results found"

        # Per-result budget calculation
        per_result_max = max(500, max_total_chars // max(1, len(raw_results)))

        for item in raw_results:
            url = item.get("url", "")
            # Skip already-seen URLs (dedup across sub-queries)
            if dedup_urls and url and is_url_seen(url):
                continue
            if url:
                mark_url_seen(url)

            content_str = (item.get("content") or "").strip()
            if len(content_str) > per_result_max:
                content_str = content_str[:per_result_max] + "..."

            if current_total_chars + len(content_str) > max_total_chars:
                remaining = max_total_chars - current_total_chars
                if remaining > 100:
                    content_str = content_str[:remaining] + "..."
                else:
                    break

            current_total_chars += len(content_str)
            results.append({
                "title": item.get("title", "Untitled"),
                "url": url,
                "content": content_str,
                "score": item.get("score", 0.0),
            })

        # Cache the results in Redis
        await _set_cached(key, results)
        logger.info(f"Tavily search returned {len(results)} results for: {query[:60]}...")
        return results, None

    except CircuitBreakerOpenException as cbo:
        logger.warning(f"Tavily Circuit Breaker OPEN: {cbo}")
        return [], "⚠️ Web search temporarily offline"
    except ImportError:
        logger.error("tavily-python package not installed. Run: pip install tavily-python")
        return [], "Web search package unavailable"
    except Exception as e:
        logger.error(f"Tavily web search failed: {e}")
        return [], "Web search service unavailable"
