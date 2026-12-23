import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.config import settings
from app.rag.query_router import (
    _parse_and_validate_plan,
    assess_query_complexity,
    format_plan_instructions,
    plan_query,
)


def test_simple_query_uses_fast_path():
    res = assess_query_complexity("What is the liability cap?", has_doc=True, web_search_enabled=False)
    assert res["is_complex"] is False
    assert res["strategy"] == "direct"


def test_complex_queries_detected_accurately():
    comp = assess_query_complexity("Compare Section 8 confidentiality and Section 11 liability caps.")
    assert comp["is_complex"] is True
    assert comp["strategy"] == "comparative"

    multi_q = assess_query_complexity("What is the SLA target? And what is the failover time?")
    assert multi_q["is_complex"] is True
    assert multi_q["score"] >= 0.45

    hop = assess_query_complexity("How does leader election timeout affect failover convergence and also RPO?")
    assert hop["is_complex"] is True

    web_hybrid = assess_query_complexity(
        "What does our policy say and what are the latest 2026 GDPR updates?",
        has_doc=True,
        web_search_enabled=True,
    )
    assert web_hybrid["is_complex"] is True
    assert web_hybrid["web_recommended"] is True


@pytest.mark.asyncio
async def test_plan_query_fast_path_skips_llm(monkeypatch):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", False)
    with patch("app.rag.query_router._plan_with_llm", new_callable=AsyncMock) as mock_llm:
        plan = await plan_query("Who wrote this report?", provider="gemini", has_doc=True)
    assert plan["planner"] == "fast_path"
    assert plan["strategy"] == "direct"
    assert len(plan["steps"]) == 1
    mock_llm.assert_not_called()


@pytest.mark.asyncio
async def test_plan_query_disabled_returns_direct():
    plan = await plan_query(
        "Compare X and Y across all sections?",
        provider="gemini",
        has_doc=True,
        enabled=False,
    )
    assert plan["planner"] == "disabled"
    assert plan["strategy"] == "direct"
    assert len(plan["steps"]) == 1


@pytest.mark.asyncio
async def test_plan_query_heuristic_fallback_decomposes_comparison(monkeypatch):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    plan = await plan_query(
        "Compare indemnification caps and data security supercaps",
        provider="gemini",
        has_doc=True,
        web_search_enabled=False,
        max_sub_queries=3,
    )
    assert plan["planner"] == "heuristic_fallback"
    assert plan["strategy"] == "comparative"
    assert len(plan["steps"]) == 3
    assert all(s["source"] == "doc" for s in plan["steps"])


@pytest.mark.asyncio
async def test_plan_query_heuristic_splits_multiple_questions(monkeypatch):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    plan = await plan_query(
        "What is the write latency target? What is the disaster recovery RTO?",
        provider="gemini",
        has_doc=True,
        max_sub_queries=4,
    )
    assert plan["planner"] == "heuristic_fallback"
    assert len(plan["steps"]) == 2
    assert "latency" in plan["steps"][0]["query"].lower()
    assert "rto" in plan["steps"][1]["query"].lower()


def test_parse_and_validate_plan_fences_and_source_clamping():
    raw = """```json
    {
      "strategy": "comparative",
      "reasoning": "Split across two terms.",
      "steps": [
        {"query": "term A", "source": "web", "purpose": "Check term A"},
        {"query": "term B", "source": "both", "purpose": "Check term B"},
        {"query": "term C", "source": "doc", "purpose": "Check term C"}
      ]
    }
    ```"""
    plan = _parse_and_validate_plan(
        raw_text=raw,
        original_query="Compare A, B, and C",
        has_doc=True,
        web_search_enabled=False,  # should downgrade all sources to "doc"
        max_steps=2,               # should clamp to 2 steps
        planner_label="llm_gemini",
        complexity_score=0.75,
    )
    assert plan is not None
    assert plan["strategy"] == "comparative"
    assert len(plan["steps"]) == 2
    assert all(s["source"] == "doc" for s in plan["steps"])
    assert plan["web_recommended"] is False


def test_format_plan_instructions():
    direct = {"strategy": "direct", "steps": [{"id": 1, "query": "q", "source": "doc", "purpose": "Direct"}]}
    assert format_plan_instructions(direct) == ""

    multi = {
        "strategy": "comparative",
        "steps": [
            {"id": 1, "query": "SLA uptime", "source": "doc", "purpose": "Check SLA"},
            {"id": 2, "query": "RPO guarantee", "source": "doc", "purpose": "Check RPO"},
        ],
    }
    formatted = format_plan_instructions(multi)
    assert "Multi-Step Research Plan" in formatted
    assert "Step 1 (Check SLA): SLA uptime" in formatted
    assert "Step 2 (Check RPO): RPO guarantee" in formatted


@pytest.mark.asyncio
async def test_query_pipeline_emits_query_plan_and_fans_out(monkeypatch, tmp_path):
    import app.db.base  # noqa: F401
    from app.models.chat import Chat
    from app.rag.pipeline import index_document, query

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    monkeypatch.setattr(settings, "SEMANTIC_CACHE_ENABLED", False)

    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    chat_id = uuid.uuid4()
    index_document(
        b"Section 1: Indemnification cap is 12 months fees.\n\nSection 2: Data security supercap is 3x fees.",
        "msa.txt",
        user_id,
        doc_id,
    )

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_res = MagicMock()
    mock_res.scalars.return_value.first.return_value = Chat(
        id=chat_id,
        user_id=user_id,
        current_doc_id=doc_id,
        last_provider="gemini",
        title="MSA",
    )
    mock_db.execute.return_value = mock_res

    async def mock_stream(_prompt):
        yield "Comparison complete [Page 1]."

    with patch("app.rag.providers.stream_gemini", side_effect=mock_stream):
        events = [
            json.loads(ev.replace("data: ", "").strip())
            async for ev in query(
                chat_id=chat_id,
                user_message="Compare indemnification caps and data security supercaps",
                provider="gemini",
                db=mock_db,
                retrieval_config={"agentic_routing_enabled": True, "max_sub_queries": 3, "rerank_enabled": False},
            )
        ]

    assert events[0]["type"] == "query_plan"
    assert len(events[0]["plan"]["steps"]) >= 2
    assert events[-1]["type"] == "done"
    assert events[-1]["query_plan"]["strategy"] == "comparative"
