import tempfile
from unittest.mock import MagicMock, patch

import pytest
from app.config import settings
from app.rag.pipeline import generate_summary, index_document
from hypothesis import HealthCheck, given
from hypothesis import settings as h_settings
from hypothesis import strategies as st


@given(
    content=st.text(alphabet=[" ", "\t", "\n", "\r", "\v", "\f"], min_size=0, max_size=500),
    ext=st.sampled_from([".txt", ".md"]),
    filename_base=st.text(min_size=1, max_size=50).filter(lambda s: "." not in s and "/" not in s and "\x00" not in s),
    user_id=st.integers(min_value=1, max_value=100000),
    doc_id=st.integers(min_value=1, max_value=100000)
)
@h_settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_property_document_parser_empty_states(content, ext, filename_base, user_id, doc_id):
    """
    Property 22: Property test verifying that blank parser extractions
    (i.e., empty or whitespace-only documents) always throw ValueError("EMPTY_DOCUMENT").
    """
    file_bytes = content.encode("utf-8")
    filename = f"{filename_base}{ext}"
    
    with tempfile.TemporaryDirectory() as tmp_dir:
        with patch.object(settings, "STORAGE_INDICES_DIR", tmp_dir):
            with pytest.raises(ValueError, match="EMPTY_DOCUMENT"):
                index_document(file_bytes, filename, user_id, doc_id)


# ---------------------------------------------------------------------------
# Property 13: Document summary stays within length bounds
# Validates: Requirements 2.5, 8.1, 10.2, 10.3
# ---------------------------------------------------------------------------

@given(
    llm_response=st.text(min_size=1, max_size=6000),
    input_text=st.text(min_size=1, max_size=500),
    filename=st.just("test_document.txt"),
)
@h_settings(max_examples=100)
def test_property_summary_within_length_bounds_when_llm_succeeds(
    llm_response, input_text, filename
):
    """
    Property 13 (Part A): When the LLM returns a non-empty response, generate_summary
    must return a string that is at most 5,000 characters and at most 150 words.

    The mock intercepts the Gemini call so no real API key is required.
    """
    mock_gemini_response = MagicMock()
    mock_gemini_response.text = llm_response

    mock_model = MagicMock()
    mock_model.generate_content.return_value = mock_gemini_response

    with patch("app.rag.pipeline.genai.configure"), \
         patch("app.rag.pipeline.genai.GenerativeModel", return_value=mock_model), \
         patch.object(settings, "GEMINI_API_KEY", "mock-key"), \
         patch.object(settings, "GROQ_API_KEY", None):

        result = generate_summary(input_text, filename)

    # The result must be a string
    assert isinstance(result, str), "generate_summary must return a str"

    if result:
        # Character bound
        assert len(result) <= 5000, (
            f"Summary exceeds 5000-character limit: got {len(result)} chars"
        )
        # Word bound — split on whitespace, filter empty tokens
        word_count = len([w for w in result.split() if w])
        assert word_count <= 150, (
            f"Summary exceeds 150-word limit: got {word_count} words"
        )


@given(
    input_text=st.text(min_size=1, max_size=500),
    filename=st.just("test_document.txt"),
)
@h_settings(max_examples=50)
def test_property_summary_empty_string_when_both_providers_fail(input_text, filename):
    """
    Property 13 (Part B): When both Gemini and Groq raise exceptions,
    generate_summary must return an empty string — never raise.
    """
    with patch.object(settings, "GEMINI_API_KEY", "mock-key"), \
         patch.object(settings, "GROQ_API_KEY", "mock-groq-key"), \
         patch("app.rag.pipeline.genai.configure"), \
         patch(
             "app.rag.pipeline.genai.GenerativeModel",
             side_effect=Exception("Gemini connection error"),
         ), \
         patch(
             "app.rag.pipeline.Groq",
             side_effect=Exception("Groq connection error"),
         ):

        result = generate_summary(input_text, filename)

    assert result == "", (
        f"Expected empty string on total provider failure, got: {result!r}"
    )


@given(
    input_text=st.text(min_size=1, max_size=500),
    filename=st.just("test_document.txt"),
)
@h_settings(max_examples=50)
def test_property_summary_empty_string_when_no_api_keys(input_text, filename):
    """
    Property 13 (Part C): When no API keys are configured,
    generate_summary must return an empty string without raising.
    """
    with patch.object(settings, "GEMINI_API_KEY", None), \
         patch.object(settings, "GROQ_API_KEY", None):

        result = generate_summary(input_text, filename)

    assert result == "", (
        f"Expected empty string with no API keys configured, got: {result!r}"
    )


# ---------------------------------------------------------------------------
# Property 12: chunk retrieval count limits
# ---------------------------------------------------------------------------

@given(
    num_chunks=st.integers(min_value=0, max_value=10)
)
@h_settings(max_examples=50)
def test_property_retrieval_chunk_limit(num_chunks):
    """
    Property 12: Mock retriever returning `num_chunks` chunks.
    Verify that:
    1. If zero chunks: triggers `NO_CONTENT_RETRIEVED` without calling LLM.
    2. If > 0 chunks: pipeline passes at most 5 chunks to build_prompt and the LLM.
    """
    import asyncio
    import json
    import uuid

    from app.models.chat import Chat
    from app.rag.pipeline import query
    from llama_index.core.schema import NodeWithScore, TextNode

    # Setup mock nodes
    mock_nodes = [
        NodeWithScore(
            node=TextNode(text=f"Chunk content {i}", metadata={"file_name": "doc.pdf"}),
            score=0.8
        )
        for i in range(num_chunks)
    ]

    # Mock DB, Chat, retrieve_context, and stream_gemini
    mock_db = MagicMock()
    # Mock AsyncSession's execute
    mock_execute_result = MagicMock()
    mock_chat = Chat(
        id=uuid.uuid4(),
        user_id=123,
        current_doc_id=uuid.uuid4(),
        last_provider="gemini"
    )
    mock_execute_result.scalars().first.return_value = mock_chat
    
    # We need an async execute
    async def async_execute(*args, **kwargs):
        return mock_execute_result
    mock_db.execute = async_execute

    # Keep track of build_prompt arguments
    prompt_nodes_passed = []
    def spy_build_prompt(query_text, nodes):
        prompt_nodes_passed.extend(nodes)
        return "mock prompt"

    async def mock_stream(prompt):
        yield "response token"

    # Mock retrieve_context to mimic actual retrieval where similarity_top_k=5
    # So the retriever will return at most 5 nodes.
    retrieved_nodes = mock_nodes[:5]

    if num_chunks == 0:
        # Zero chunks triggers ValueError("NO_CONTENT_RETRIEVED")
        def mock_retrieve_context_empty(user_id, doc_id, query_str, top_k=5):
            raise ValueError("NO_CONTENT_RETRIEVED")
        
        with patch("app.rag.pipeline.retrieve_context", side_effect=mock_retrieve_context_empty), \
             patch("app.rag.providers.stream_gemini", side_effect=mock_stream) as mock_llm_call:
            
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            async def run_query():
                events = []
                async for event in query(chat_id=mock_chat.id, user_message="hello", provider="gemini", db=mock_db):
                    events.append(event)
                return events

            events = loop.run_until_complete(run_query())
            loop.close()

            assert len(events) == 1
            data = json.loads(events[0].replace("data: ", "").strip())
            assert data["type"] == "error"
            assert data["code"] == "NO_CONTENT_RETRIEVED"
            mock_llm_call.assert_not_called()
    else:
        # > 0 chunks
        def mock_retrieve_context_nodes(user_id, doc_id, query_str, top_k=5):
            return retrieved_nodes

        with patch("app.rag.pipeline.retrieve_context", side_effect=mock_retrieve_context_nodes), \
             patch("app.rag.pipeline.build_prompt", side_effect=spy_build_prompt), \
             patch("app.rag.providers.stream_gemini", side_effect=mock_stream) as mock_llm_call:
            
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            async def run_query():
                events = []
                async for event in query(chat_id=mock_chat.id, user_message="hello", provider="gemini", db=mock_db):
                    events.append(event)
                return events

            events = loop.run_until_complete(run_query())
            loop.close()

            assert len(events) > 0
            # Ensure at most 5 nodes were passed to build_prompt
            assert len(prompt_nodes_passed) <= 5
            assert len(prompt_nodes_passed) == min(num_chunks, 5)
            mock_llm_call.assert_called_once()


# ---------------------------------------------------------------------------
# Additional RAG Pipeline Tests: Chunking, Node Splitting, & Query Retrieval
# ---------------------------------------------------------------------------


def test_index_document_chunks_large_text_into_multiple_nodes(monkeypatch, tmp_path):
    """Verify SentenceSplitter splits a large document into multiple indexed nodes."""
    from app.rag.pipeline import index_document

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    # ~1,800 words exceeds default 1024-token SentenceSplitter chunk size
    paragraph = (
        "Distributed consensus protocols maintain state machine replication across "
        "multiple availability zones using leader leases and quorum commits. "
    )
    large_text = "\n\n".join([f"Section {i}: {paragraph * 5}" for i in range(20)])

    res = index_document(large_text.encode("utf-8"), "consensus_spec.txt", "user-1", "doc-1")
    nodes = list(res["index"].docstore.docs.values())

    assert len(nodes) > 1
    assert all(n.metadata.get("file_name") == "consensus_spec.txt" for n in nodes)


def test_index_document_sanitizes_control_characters(monkeypatch, tmp_path):
    """Verify NUL bytes and stray control characters are stripped during indexing."""
    from app.rag.pipeline import index_document

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    dirty = b"Clean header\x00\x07\x1b body content for retrieval."
    res = index_document(dirty, "dirty.txt", "user-2", "doc-2")

    assert "\x00" not in res["text"]
    assert "\x07" not in res["text"]
    assert "Clean header" in res["text"]


def test_retrieve_context_returns_top_k_nodes(monkeypatch, tmp_path):
    """Verify retrieve_context loads persisted VectorStoreIndex and respects top_k."""
    from app.rag.pipeline import index_document, retrieve_context

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    paragraph = (
        "Indemnification caps limit aggregate liability to twelve months of fees "
        "except in cases of willful misconduct or data security incidents. "
    )
    large_text = "\n\n".join([f"Clause {i}: {paragraph * 6}" for i in range(15)])
    index_document(large_text.encode("utf-8"), "msa.txt", "user-3", "doc-3")

    nodes = retrieve_context("user-3", "doc-3", "indemnification liability cap", top_k=3)
    assert 1 <= len(nodes) <= 3
    assert all(n.node.metadata.get("file_name") == "msa.txt" for n in nodes)


def test_retrieve_context_missing_index_raises_file_not_found(monkeypatch, tmp_path):
    """Verify retrieve_context raises FileNotFoundError when local and S3 indices are absent."""
    from app.rag.pipeline import retrieve_context

    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "FORCE_MOCK_S3", True)

    with pytest.raises(FileNotFoundError):
        retrieve_context("missing-user", "missing-doc", "any query", top_k=5)


def test_build_prompt_and_build_prompt_with_web_citations():
    """Verify prompt builders include document chunks, web sources, and citation rules."""
    from app.rag.pipeline import build_prompt, build_prompt_with_web
    from llama_index.core.schema import NodeWithScore, TextNode

    node = NodeWithScore(
        node=TextNode(
            text="Failover completes in under 450ms.",
            metadata={"file_name": "spec.pdf", "page_label": "4"},
        ),
        score=0.92,
    )
    doc_prompt, _trunc_info = build_prompt("What is the failover target?", [node])
    assert "Source: spec.pdf, Page: 4" in doc_prompt
    assert "[Page X]" in doc_prompt
    assert "Failover completes in under 450ms." in doc_prompt

    web_results = [
        {"title": "Raft Consensus", "url": "https://raft.github.io", "content": "Leader election overview."}
    ]
    hybrid_prompt, _trunc_info = build_prompt_with_web("Explain failover", [node], web_results)
    assert "[Document Sources]" in hybrid_prompt
    assert "[Web Sources]" in hybrid_prompt
    assert "[Web N: Title](url)" in hybrid_prompt
    assert "https://raft.github.io" in hybrid_prompt


@pytest.mark.asyncio
async def test_query_web_search_only_without_document():
    """Verify query() supports web_search_enabled=True even when no document is attached."""
    import json
    import uuid
    from unittest.mock import AsyncMock

    import app.db.base  # noqa: F401  # Register all SQLAlchemy models
    from app.models.chat import Chat
    from app.rag.pipeline import query

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_chat = Chat(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        current_doc_id=None,
        last_provider="gemini",
        title="Web Chat",
    )
    mock_result.scalars().first.return_value = mock_chat
    mock_db.execute.return_value = mock_result

    async def mock_stream(_prompt):
        yield "Live "
        yield "answer."

    web_hits = [
        {"title": "Example Result", "url": "https://example.com", "content": "Live web snippet.", "score": 0.9}
    ]

    with patch("app.rag.web_search.search_web", return_value=(web_hits, None)), \
         patch("app.rag.providers.stream_gemini", side_effect=mock_stream):
        events = []
        async for ev in query(
            chat_id=mock_chat.id,
            user_message="Latest status?",
            provider="gemini",
            db=mock_db,
            web_search_enabled=True,
        ):
            events.append(json.loads(ev.replace("data: ", "").strip()))

    event_types = [e["type"] for e in events]
    assert "web_search_status" in event_types
    assert "token" in event_types
    assert event_types[-1] == "done"
    assert events[-1]["web_sources"][0]["url"] == "https://example.com"

