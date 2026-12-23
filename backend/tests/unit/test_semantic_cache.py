import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.config import settings
from app.rag.semantic_cache import (
    SemanticCache,
    decode_vector,
    encode_vector,
    normalize_query,
)


class FakeAsyncRedis:
    """Minimal in-memory async Redis stub covering semantic_cache commands."""

    def __init__(self):
        self.kv: dict[str, str] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.sets: dict[str, set[str]] = {}
        self.hashes: dict[str, dict[str, str]] = {}

    async def get(self, key: str):
        return self.kv.get(key)

    async def setex(self, key: str, _ttl: int, value: str):
        self.kv[key] = value
        return True

    async def mget(self, keys: list[str]):
        return [self.kv.get(k) for k in keys]

    async def delete(self, *keys: str):
        removed = 0
        for k in keys:
            if k in self.kv:
                del self.kv[k]
                removed += 1
            if k in self.zsets:
                del self.zsets[k]
                removed += 1
            if k in self.sets:
                del self.sets[k]
                removed += 1
        return removed

    async def expire(self, _key: str, _ttl: int):
        return True

    async def zadd(self, key: str, mapping: dict[str, float]):
        z = self.zsets.setdefault(key, {})
        z.update(mapping)
        return len(mapping)

    async def zcard(self, key: str):
        return len(self.zsets.get(key, {}))

    async def zrange(self, key: str, start: int, end: int):
        items = sorted(self.zsets.get(key, {}).items(), key=lambda kv: kv[1])
        keys = [k for k, _ in items]
        if end == -1:
            return keys[start:]
        return keys[start : end + 1]

    async def zrem(self, key: str, *members: str):
        z = self.zsets.get(key, {})
        for m in members:
            z.pop(m, None)
        return True

    async def sadd(self, key: str, *members: str):
        s = self.sets.setdefault(key, set())
        s.update(members)
        return len(members)

    async def smembers(self, key: str):
        return set(self.sets.get(key, set()))

    async def scard(self, key: str):
        return len(self.sets.get(key, set()))

    async def srem(self, key: str, *members: str):
        s = self.sets.get(key, set())
        for m in members:
            s.discard(m)
        return True

    async def hincrby(self, key: str, field: str, delta: int = 1):
        h = self.hashes.setdefault(key, {})
        val = int(h.get(field, "0")) + delta
        h[field] = str(val)
        return val

    async def hgetall(self, key: str):
        return dict(self.hashes.get(key, {}))


def _vec_for(query: str) -> list[float]:
    q = query.lower()
    if "liability" in q or "cap" in q or "indemn" in q:
        return [0.98, 0.15, 0.05]
    if "paraphrase" in q:
        return [0.96, 0.25, 0.08]
    if "unrelated" in q or "weather" in q:
        return [0.0, 0.0, 1.0]
    return [0.5, 0.5, 0.5]


def test_normalize_and_vector_roundtrip():
    assert normalize_query("  What is the   Cap?! ") == "what is the cap"
    b64 = encode_vector([3.0, 4.0, 0.0])
    decoded = decode_vector(b64)
    assert decoded.shape == (3,)
    assert abs(float((decoded**2).sum()) - 1.0) < 1e-5


@pytest.mark.asyncio
async def test_exact_match_fast_path_skips_embedding():
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)
    embed_calls = 0

    def counting_embed(q: str):
        nonlocal embed_calls
        embed_calls += 1
        return _vec_for(q)

    await sc.store(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="What is the liability cap?",
        response="3x annual fees.",
        citations=[{"document_id": "d1", "excerpt": "3x fees", "page_number": 2}],
        provider="gemini",
        embed_fn=counting_embed,
    )
    embed_calls = 0

    hit, _ = await sc.lookup(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="  what is the LIABILITY cap?! ",
        provider="gemini",
        embed_fn=counting_embed,
    )
    assert hit is not None
    assert embed_calls == 0
    assert hit["cache"]["match_type"] == "exact"
    assert hit["cache"]["similarity"] == 1.0
    assert hit["response"] == "3x annual fees."


@pytest.mark.asyncio
async def test_semantic_hit_and_threshold_miss():
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)

    await sc.store(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="Explain the liability cap",
        response="Capped at 12 months fees.",
        citations=[],
        provider="gemini",
        embed_fn=_vec_for,
    )

    # Close paraphrase -> cosine ~0.99 -> HIT
    hit, _ = await sc.lookup(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="paraphrase please",
        provider="gemini",
        threshold=0.92,
        embed_fn=_vec_for,
    )
    assert hit is not None
    assert hit["cache"]["match_type"] == "semantic"
    assert hit["cache"]["similarity"] >= 0.92

    # Unrelated query -> cosine ~0.05 -> MISS
    miss, returned_vec = await sc.lookup(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="unrelated weather question",
        provider="gemini",
        threshold=0.92,
        embed_fn=_vec_for,
    )
    assert miss is None
    assert returned_vec is not None  # reused for store()


@pytest.mark.asyncio
async def test_tenant_and_document_isolation():
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)

    await sc.store(
        user_id="alice",
        scope_type="doc",
        scope_ids=["d1"],
        query="Secret liability cap",
        response="Alice secret.",
        citations=[],
        provider="gemini",
        embed_fn=_vec_for,
    )

    # Different user -> MISS
    hit_bob, _ = await sc.lookup(
        user_id="bob",
        scope_type="doc",
        scope_ids=["d1"],
        query="Secret liability cap",
        provider="gemini",
        embed_fn=_vec_for,
    )
    assert hit_bob is None

    # Same user, different doc -> MISS
    hit_d2, _ = await sc.lookup(
        user_id="alice",
        scope_type="doc",
        scope_ids=["d2"],
        query="Secret liability cap",
        provider="gemini",
        embed_fn=_vec_for,
    )
    assert hit_d2 is None


@pytest.mark.asyncio
async def test_invalidate_document_and_user_and_stats():
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)

    await sc.store(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="q1 liability",
        response="a1",
        citations=[],
        provider="gemini",
        embed_fn=_vec_for,
    )
    await sc.store(
        user_id="u1",
        scope_type="workspace",
        scope_ids=["d1", "d2"],
        query="q2 weather",
        response="a2",
        citations=[],
        provider="gemini",
        embed_fn=_vec_for,
    )
    await sc.store(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d3"],
        query="q3 unrelated",
        response="a3",
        citations=[],
        provider="gemini",
        embed_fn=_vec_for,
    )

    # Hit q1 once
    await sc.lookup("u1", "doc", ["d1"], "q1 liability", "gemini", embed_fn=_vec_for)
    stats_before = await sc.get_stats("u1")
    assert stats_before["exact_hits"] == 1
    assert stats_before["stores"] == 3
    assert stats_before["cached_entries"] == 3

    # Invalidate d1 -> removes both q1 (doc d1) and q2 (workspace d1+d2), leaves q3
    removed = await sc.invalidate_document("d1")
    assert removed == 2
    assert (await sc.get_stats("u1"))["cached_entries"] == 1

    # Invalidate user -> clears remaining q3
    removed_user = await sc.invalidate_user("u1")
    assert removed_user == 1
    assert (await sc.get_stats("u1"))["cached_entries"] == 0


@pytest.mark.asyncio
async def test_scope_lru_eviction(monkeypatch):
    monkeypatch.setattr(settings, "SEMANTIC_CACHE_MAX_ENTRIES_PER_SCOPE", 5)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)

    for i in range(8):
        await sc.store(
            user_id="u1",
            scope_type="doc",
            scope_ids=["d1"],
            query=f"query number {i}",
            response=f"answer {i}",
            citations=[],
            provider="gemini",
            query_vector=[1.0, 0.0, 0.0],
        )

    assert (await sc.get_stats("u1"))["cached_entries"] == 5
    # Oldest query 0 should have been evicted
    miss, _ = await sc.lookup("u1", "doc", ["d1"], "query number 0", "gemini", enabled=True)
    # Using mock embedder, exact lookup returns None because entry 0 was evicted
    assert miss is None


@pytest.mark.asyncio
async def test_mock_mode_disables_false_semantic_matches(monkeypatch):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    redis = FakeAsyncRedis()
    sc = SemanticCache(client=redis)

    await sc.store(
        user_id="u1",
        scope_type="doc",
        scope_ids=["d1"],
        query="original question",
        response="cached answer",
        citations=[],
        provider="gemini",
    )

    # Exact still hits
    hit, _ = await sc.lookup("u1", "doc", ["d1"], "original question", "gemini")
    assert hit is not None
    assert hit["cache"]["match_type"] == "exact"

    # Different phrasing does NOT trigger mock vector scan
    miss, vec = await sc.lookup("u1", "doc", ["d1"], "totally different phrasing", "gemini")
    assert miss is None
    assert vec is None


@pytest.mark.asyncio
async def test_fail_open_when_redis_unavailable():
    broken = AsyncMock()
    broken.get.side_effect = ConnectionError("Redis down")
    sc = SemanticCache(client=broken)

    hit, vec = await sc.lookup("u1", "doc", ["d1"], "hello", "gemini", embed_fn=_vec_for)
    assert hit is None
    assert vec is None


@pytest.mark.asyncio
async def test_query_pipeline_cache_miss_then_hit(monkeypatch, tmp_path):
    import app.db.base  # noqa: F401
    from app.models.chat import Chat
    from app.rag.pipeline import index_document, query

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    redis = FakeAsyncRedis()
    fake_sc = SemanticCache(client=redis)

    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    chat_id = uuid.uuid4()
    index_document(b"SLA uptime guarantee is 99.95% annually.", "sla.txt", user_id, doc_id)

    def _make_db():
        db = AsyncMock()
        db.add = MagicMock()
        res = MagicMock()
        res.scalars.return_value.first.return_value = Chat(
            id=chat_id,
            user_id=user_id,
            current_doc_id=doc_id,
            last_provider="gemini",
            title="SLA",
        )
        db.execute.return_value = res
        return db

    llm_calls = 0

    async def mock_stream(_prompt):
        nonlocal llm_calls
        llm_calls += 1
        yield "SLA uptime is 99.95% [Page 1]."

    with patch("app.rag.pipeline.semantic_cache", fake_sc), \
         patch("app.rag.providers.stream_gemini", side_effect=mock_stream):
        # 1st call: MISS -> calls LLM and populates cache
        events1 = [
            json.loads(ev.replace("data: ", "").strip())
            async for ev in query(chat_id, "What is the SLA uptime?", "gemini", _make_db())
        ]
        assert events1[-1]["type"] == "done"
        assert events1[-1]["cache"]["hit"] is False
        assert llm_calls == 1

        # 2nd call: EXACT HIT -> skips LLM completely
        events2 = [
            json.loads(ev.replace("data: ", "").strip())
            async for ev in query(chat_id, "what is the sla uptime", "gemini", _make_db())
        ]
        assert events2[-1]["type"] == "done"
        assert events2[-1]["cache"]["hit"] is True
        assert events2[-1]["cache"]["match_type"] == "exact"
        assert llm_calls == 1
        assert "99.95%" in events2[0]["content"]

        # 3rd call with web_search=True -> bypasses cache and calls LLM again
        with patch("app.rag.web_search.search_web", return_value=([], None)):
            events3 = [
                json.loads(ev.replace("data: ", "").strip())
                async for ev in query(
                    chat_id, "What is the SLA uptime?", "gemini", _make_db(), web_search_enabled=True
                )
            ]
        assert events3[-1]["type"] == "done"
        assert events3[-1]["cache"]["hit"] is False
        assert llm_calls == 2
