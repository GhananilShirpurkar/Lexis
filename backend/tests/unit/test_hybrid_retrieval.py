from datetime import UTC
from unittest.mock import MagicMock, patch

import pytest
from app.config import settings
from app.rag.hybrid import (
    RETRIEVAL_META_FILENAME,
    CrossEncoderReranker,
    GeminiEmbeddingModel,
    bm25_retrieve,
    get_embed_metadata,
    get_embed_model,
    hybrid_retrieve,
    read_retrieval_meta,
    reciprocal_rank_fusion,
    tokenize,
    write_retrieval_meta,
)
from app.rag.pipeline import index_document, retrieve_context
from llama_index.core.embeddings import MockEmbedding
from llama_index.core.schema import NodeWithScore, TextNode


def _make_nws(node_id: str, text: str, score: float = 0.5, page: int = 1) -> NodeWithScore:
    node = TextNode(
        id_=node_id,
        text=text,
        metadata={"file_name": "doc.pdf", "page_label": str(page)},
    )
    return NodeWithScore(node=node, score=score)


# ─── Tokenization & BM25 ─────────────────────────────────────────────────────


def test_tokenize_preserves_codes_and_strips_stopwords():
    tokens = tokenize("What is the HTTP 429 limit in Section 4.2?")
    assert "http" in tokens
    assert "429" in tokens
    assert "section" in tokens
    assert "4" in tokens
    assert "2" in tokens
    assert "the" not in tokens
    assert "is" not in tokens


def test_tokenize_all_stopwords_falls_back_gracefully():
    assert tokenize("is the a") == ["is", "the", "a"]
    assert tokenize("") == []


def test_bm25_retrieve_ranks_exact_keyword_match_first():
    nodes = [
        TextNode(id_="n1", text="General introduction to distributed systems and networking."),
        TextNode(id_="n2", text="The indemnification supercap is 3x fees under Section 11.2."),
        TextNode(id_="n3", text="Annual subscription pricing and billing cycles."),
    ]
    results = bm25_retrieve(nodes, "indemnification supercap 11.2", top_k=3)
    assert len(results) >= 1
    assert results[0].node.node_id == "n2"
    assert results[0].score > 0


def test_bm25_retrieve_handles_single_node_and_no_match():
    single = [TextNode(id_="only", text="Raft consensus failover target is 450ms.")]
    hits = bm25_retrieve(single, "failover 450ms", top_k=5)
    assert len(hits) == 1
    assert hits[0].node.node_id == "only"
    assert hits[0].score > 0

    no_hits = bm25_retrieve(single, "quantum entanglement", top_k=5)
    assert no_hits == []
    assert bm25_retrieve([], "anything", top_k=5) == []


# ─── Reciprocal Rank Fusion (RRF) ────────────────────────────────────────────


def test_rrf_boosts_document_present_in_both_lists():
    dense = [
        _make_nws("a", "alpha", score=0.95),
        _make_nws("b", "beta", score=0.90),
        _make_nws("c", "gamma", score=0.85),
    ]
    sparse = [
        _make_nws("d", "delta", score=5.0),
        _make_nws("b", "beta", score=4.0),
        _make_nws("e", "epsilon", score=3.0),
    ]
    fused = reciprocal_rank_fusion(dense, sparse, k=60, dense_weight=0.5, sparse_weight=0.5)
    assert fused[0].node.node_id == "b"
    assert fused[0].node.metadata["retrieval"]["sources"] == ["dense", "bm25"]
    assert fused[0].node.metadata["retrieval"]["dense_rank"] == 2
    assert fused[0].node.metadata["retrieval"]["bm25_rank"] == 2

    # Check exact RRF score formula for node "b"
    expected = (0.5 / 62) + (0.5 / 62)
    assert abs(fused[0].score - expected) < 1e-6


def test_rrf_respects_weights():
    dense = [_make_nws("dense_top", "semantic hit"), _make_nws("sparse_top", "keyword hit")]
    sparse = [_make_nws("sparse_top", "keyword hit"), _make_nws("dense_top", "semantic hit")]

    bm25_favored = reciprocal_rank_fusion(
        dense, sparse, k=60, dense_weight=0.1, sparse_weight=0.9
    )
    assert bm25_favored[0].node.node_id == "sparse_top"

    dense_favored = reciprocal_rank_fusion(
        dense, sparse, k=60, dense_weight=0.9, sparse_weight=0.1
    )
    assert dense_favored[0].node.node_id == "dense_top"


# ─── Cross-Encoder Re-Ranker ─────────────────────────────────────────────────


def test_cross_encoder_reranker_reorders_using_flashrank(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", False)
    reranker = CrossEncoderReranker(model_name="mock-model", cache_dir=str(tmp_path))

    mock_ranker = MagicMock()
    mock_ranker.rerank.return_value = [
        {"id": 1, "text": "exact answer", "score": 0.99},
        {"id": 0, "text": "generic text", "score": 0.12},
    ]
    reranker._ranker = mock_ranker

    candidates = [
        _make_nws("n0", "generic text", score=0.016),
        _make_nws("n1", "exact answer", score=0.015),
    ]
    reranked, was_reranked = reranker.rerank("what is the answer?", candidates, top_k=2, enabled=True)

    assert was_reranked is True
    assert [n.node.node_id for n in reranked] == ["n1", "n0"]
    assert reranked[0].score == pytest.approx(0.99)
    assert reranked[0].node.metadata["retrieval"]["rerank_score"] == pytest.approx(0.99)


def test_cross_encoder_reranker_falls_back_on_error(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", False)
    reranker = CrossEncoderReranker(model_name="mock-model", cache_dir=str(tmp_path))

    mock_ranker = MagicMock()
    mock_ranker.rerank.side_effect = RuntimeError("ONNX failure")
    reranker._ranker = mock_ranker

    candidates = [_make_nws("n0", "first"), _make_nws("n1", "second")]
    result, was_reranked = reranker.rerank("query", candidates, top_k=2, enabled=True)

    assert was_reranked is False
    assert [n.node.node_id for n in result] == ["n0", "n1"]


def test_cross_encoder_reranker_skips_in_mock_mode(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    reranker = CrossEncoderReranker(model_name="mock-model", cache_dir=str(tmp_path))

    candidates = [_make_nws("n0", "first"), _make_nws("n1", "second")]
    result, was_reranked = reranker.rerank("query", candidates, top_k=1, enabled=True)

    assert was_reranked is False
    assert len(result) == 1
    assert result[0].node.node_id == "n0"


# ─── Gemini Embedding Adapter ────────────────────────────────────────────────


def test_get_embed_model_uses_mock_without_key_or_when_forced(monkeypatch):
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "fake-key")
    assert isinstance(get_embed_model(), MockEmbedding)
    assert get_embed_metadata()["embed_provider"] == "mock"

    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    assert isinstance(get_embed_model(), MockEmbedding)

    monkeypatch.setattr(settings, "GEMINI_API_KEY", "live-key")
    model = get_embed_model()
    assert isinstance(model, GeminiEmbeddingModel)
    assert get_embed_metadata()["embed_provider"] == "gemini"


def test_gemini_embedding_model_calls_google_genai():
    emb = MagicMock()
    emb.values = [0.1, 0.2, 0.3]
    mock_resp = MagicMock()
    mock_resp.embeddings = [emb]
    mock_client = MagicMock()
    mock_client.models.embed_content.return_value = mock_resp

    model = GeminiEmbeddingModel(
        api_key="test-key",
        model_name="gemini-embedding-001",
        output_dimensionality=3,
    )
    with patch("app.rag.hybrid.genai.Client", return_value=mock_client):
        q_vec = model._get_query_embedding("search query")
        d_vecs = model._get_text_embeddings(["doc one"])

    assert q_vec == [0.1, 0.2, 0.3]
    assert d_vecs == [[0.1, 0.2, 0.3]]
    assert mock_client.models.embed_content.call_count == 2


# ─── End-to-End Integration & Dimension Mismatch Fallback ────────────────────


def test_index_writes_retrieval_meta_and_retrieves_hybrid(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    text = "\n\n".join([
        "Section 1: Overview of platform tenancy and encryption rotation every 90 days.",
        "Section 2: Multi-region Raft failover completes in under 450ms with zero RPO.",
        "Section 3: Liability supercap equals 3x annual fees for willful misconduct.",
    ])
    index_document(text.encode("utf-8"), "architecture.txt", "u-hybrid", "d-hybrid")

    persist_dir = tmp_path / "u-hybrid" / "d-hybrid"
    assert (persist_dir / RETRIEVAL_META_FILENAME).exists()
    meta = read_retrieval_meta(str(persist_dir))
    assert meta["embed_provider"] == "mock"
    assert meta["embed_dim"] == 1536

    nodes = retrieve_context("u-hybrid", "d-hybrid", "Raft failover 450ms RPO", top_k=2)
    assert len(nodes) >= 1
    assert "retrieval" in nodes[0].node.metadata


def test_hybrid_retrieve_falls_back_to_bm25_on_embed_mismatch(monkeypatch, tmp_path):
    """Legacy MockEmbedding(1536) index queried under Gemini(768) must fall back to BM25 safely."""
    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    text = "Paragraph one about onboarding.\n\nParagraph two about INDEM-7788 liability cap."
    res = index_document(text.encode("utf-8"), "legacy.txt", "u-leg", "d-leg")
    persist_dir = str(tmp_path / "u-leg" / "d-leg")
    write_retrieval_meta(persist_dir, {"embed_provider": "mock", "embed_model": "mock", "embed_dim": 1536})

    # Simulate switching server to live Gemini embeddings without re-uploading legacy index
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "live-key")
    monkeypatch.setattr(settings, "GEMINI_EMBEDDING_DIM", 768)

    with patch("app.rag.hybrid.rerank_nodes", side_effect=lambda query, nodes, top_k=5, enabled=None: (nodes[:top_k], False)):
        nodes, meta = hybrid_retrieve(
            index=res["index"],
            query="INDEM-7788 liability",
            top_k=2,
            persist_dir=persist_dir,
            mode="hybrid",
        )

    assert meta["mode"] == "bm25"
    assert meta["dense_skipped_reason"].startswith("embed_provider_mismatch")
    assert len(nodes) >= 1
    assert "INDEM-7788" in nodes[0].node.get_content()


@pytest.mark.asyncio
async def test_query_pipeline_emits_retrieval_metadata(monkeypatch, tmp_path):
    """End-to-end query() streams tokens and includes hybrid retrieval telemetry in done event."""
    import json
    import uuid
    from unittest.mock import AsyncMock

    import app.db.base  # noqa: F401
    from app.models.chat import Chat
    from app.rag.pipeline import query

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    chat_id = uuid.uuid4()

    text = "Section 1: Overview.\n\nSection 2: Failover target is 450ms across regions."
    index_document(text.encode("utf-8"), "spec.txt", user_id, doc_id)

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = Chat(
        id=chat_id,
        user_id=user_id,
        current_doc_id=doc_id,
        last_provider="gemini",
        title="Spec Chat",
    )
    mock_db.execute.return_value = mock_result

    async def mock_stream(_prompt):
        yield "Failover is 450ms [Page 1]."

    with patch("app.rag.providers.stream_gemini", side_effect=mock_stream):
        events = []
        async for ev in query(
            chat_id=chat_id,
            user_message="failover 450ms",
            provider="gemini",
            db=mock_db,
            retrieval_config={"retrieval_mode": "hybrid", "rerank_enabled": False},
        ):
            events.append(json.loads(ev.replace("data: ", "").strip()))

    assert events[-1]["type"] == "done"
    retrieval = events[-1]["retrieval"]
    assert retrieval["mode"] == "hybrid"
    assert retrieval["dense_count"] >= 1
    assert retrieval["bm25_count"] >= 1
    assert retrieval["reranked"] is False


@pytest.mark.asyncio
async def test_query_workspace_runs_hybrid_and_cross_doc_rerank(monkeypatch, tmp_path):
    """query_workspace() fans out hybrid retrieval across docs and cross-doc reranks."""
    import json
    import uuid
    from datetime import datetime, timedelta, timezone
    from unittest.mock import AsyncMock

    import app.db.base  # noqa: F401
    from app.models.chat import Chat
    from app.models.document import Document
    from app.models.workspace import Workspace
    from app.rag.pipeline import query_workspace

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    user_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    ws_chat_id = uuid.uuid4()
    doc1_id = uuid.uuid4()
    doc2_id = uuid.uuid4()

    index_document(b"SLA uptime target is 99.95% for tier one.", "sla.txt", user_id, doc1_id)
    index_document(b"Indemnification supercap is 3x annual fees.", "msa.txt", user_id, doc2_id)

    ws = Workspace(id=ws_id, user_id=user_id, name="Legal WS")
    c1 = Chat(id=uuid.uuid4(), user_id=user_id, title="SLA Chat", current_doc_id=doc1_id)
    c2 = Chat(id=uuid.uuid4(), user_id=user_id, title="MSA Chat", current_doc_id=doc2_id)
    ws_chat = Chat(id=ws_chat_id, user_id=user_id, title="Workspace Chat", is_workspace_chat=True)
    future = datetime.now(UTC) + timedelta(days=5)
    d1 = Document(id=doc1_id, user_id=user_id, filename="sla.txt", status="completed", expiry_at=future, size_bytes=50, r2_key="k1")
    d2 = Document(id=doc2_id, user_id=user_id, filename="msa.txt", status="completed", expiry_at=future, size_bytes=50, r2_key="k2")

    def _res(first=None, all_=None):
        r = MagicMock()
        r.scalars.return_value.first.return_value = first
        r.scalars.return_value.all.return_value = all_ if all_ is not None else []
        return r

    mock_db = AsyncMock()
    mock_db.add = MagicMock()
    mock_db.execute.side_effect = [
        _res(first=ws),          # workspace lookup
        _res(all_=[c1, c2]),     # member chats
        _res(all_=[d1, d2]),     # documents
        _res(first=ws_chat),     # workspace chat
        _res(all_=[]),           # history c1
        _res(all_=[]),           # history c2
        _res(all_=[]),           # history ws_chat
        _res(),                  # bulk citation insert
    ]

    async def mock_stream(_prompt):
        yield "Synthesized answer."

    with patch("app.rag.providers.stream_gemini", side_effect=mock_stream):
        events = []
        async for ev in query_workspace(
            workspace_id=ws_id,
            workspace_chat_id=ws_chat_id,
            user_message="supercap annual fees",
            provider="gemini",
            db=mock_db,
            retrieval_config={"retrieval_mode": "hybrid", "rerank_enabled": False},
        ):
            events.append(json.loads(ev.replace("data: ", "").strip()))

    assert events[-1]["type"] == "done"
    retrieval = events[-1]["retrieval"]
    assert retrieval["docs_searched"] == 2
    assert retrieval["mode"] == "hybrid"
    assert retrieval["bm25_count"] >= 1

