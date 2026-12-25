from unittest.mock import MagicMock, patch

from app.config import settings
from app.rag import elasticsearch_store as es_store
from app.rag.hybrid import hybrid_retrieve
from llama_index.core.schema import NodeWithScore, TextNode


def _make_index(nodes: list[TextNode]) -> MagicMock:
    idx = MagicMock()
    idx.docstore.docs = {n.node_id: n for n in nodes}
    retriever = MagicMock()
    retriever.retrieve.return_value = [NodeWithScore(node=nodes[0], score=0.8)]
    idx.as_retriever.return_value = retriever
    return idx


def test_is_configured_defaults_false(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", False)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "")
    assert es_store.is_configured() is False
    assert es_store.search_nodes("u1", "d1", "hello", {"n1": TextNode(id_="n1", text="hello")}) is None


def test_search_nodes_scopes_by_tenant_and_uses_auto_fuzziness(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(settings, "ELASTICSEARCH_INDEX", "lexis-test")

    node = TextNode(id_="n2", text="Indemnification supercap is 3x fees.", metadata={"page_label": "4"})
    mock_es = MagicMock()
    mock_es.search.return_value = {
        "hits": {
            "hits": [
                {"_score": 6.4, "_source": {"node_id": "n2"}},
                {"_score": 2.1, "_source": {"node_id": "stale-missing"}},
            ]
        }
    }

    with patch.object(es_store, "_get_client", return_value=mock_es):
        hits = es_store.search_nodes("u-1", "d-1", "indemnifcation supercap", {"n2": node}, top_k=5)

    assert hits is not None
    assert len(hits) == 1
    assert hits[0].node.node_id == "n2"
    assert hits[0].score == 6.4

    call_kwargs = mock_es.search.call_args.kwargs
    assert call_kwargs["index"] == "lexis-test"
    query = call_kwargs["query"]["bool"]
    assert query["must"][0]["match"]["content"]["fuzziness"] == "AUTO"
    assert {"term": {"user_id": "u-1"}} in query["filter"]
    assert {"term": {"doc_id": "d-1"}} in query["filter"]


def test_delete_document_scopes_by_user_and_doc(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(settings, "ELASTICSEARCH_INDEX", "lexis-test")

    mock_es = MagicMock()
    assert es_store.delete_document("u-9", "d-9", client=mock_es) is True
    query_filters = mock_es.delete_by_query.call_args.kwargs["query"]["bool"]["filter"]
    assert {"term": {"user_id": "u-9"}} in query_filters
    assert {"term": {"doc_id": "d-9"}} in query_filters


def test_index_nodes_creates_mapping_and_bulk_indexes(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(settings, "ELASTICSEARCH_INDEX", "lexis-test-idx")
    es_store._ensured_indices.clear()

    mock_es = MagicMock()
    mock_es.indices.exists.return_value = False
    nodes = [
        TextNode(id_="c1", text="First chunk"),
        TextNode(id_="c2", text="Second chunk"),
    ]

    mock_helpers = MagicMock()
    mock_helpers.bulk.return_value = (2, [])
    fake_pkg = MagicMock(helpers=mock_helpers)

    with (
        patch.object(es_store, "_get_client", return_value=mock_es),
        patch.dict("sys.modules", {"elasticsearch": fake_pkg}),
    ):
        count = es_store.index_nodes("u-1", "d-1", nodes)

    assert count == 2
    mock_es.indices.create.assert_called_once()
    actions = mock_helpers.bulk.call_args.args[1]
    assert len(actions) == 2
    assert actions[0]["_id"] == "u-1:d-1:c1"
    assert actions[0]["_source"]["user_id"] == "u-1"
    assert actions[0]["_source"]["doc_id"] == "d-1"


def test_hybrid_retrieve_uses_elasticsearch_when_available(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    nodes = [
        TextNode(id_="n1", text="General intro"),
        TextNode(id_="n2", text="Exact statutory reference"),
    ]
    es_hit = [NodeWithScore(node=nodes[1].model_copy(deep=False), score=9.0)]

    with (
        patch.object(es_store, "search_nodes", return_value=es_hit) as mock_search,
        patch("app.rag.hybrid.rerank_nodes", side_effect=lambda query, nodes, top_k=5, enabled=None: (nodes[:top_k], False)),
    ):
        results, meta = hybrid_retrieve(
            index=_make_index(nodes),
            query="statutory",
            top_k=2,
            mode="hybrid",
            user_id="u-1",
            doc_id="d-1",
        )

    mock_search.assert_called_once()
    assert meta["sparse_backend"] == "elasticsearch"
    assert meta["bm25_count"] == 1
    assert any(r.node.node_id == "n2" for r in results)


def test_hybrid_retrieve_falls_back_to_bm25_when_es_unavailable(monkeypatch):
    monkeypatch.setattr(settings, "ELASTICSEARCH_ENABLED", True)
    monkeypatch.setattr(settings, "ELASTICSEARCH_URL", "http://localhost:9200")
    monkeypatch.setattr(settings, "FORCE_MOCK_LLM", True)

    nodes = [
        TextNode(id_="n1", text="General intro"),
        TextNode(id_="n2", text="Exact INDEM-7788 reference"),
        TextNode(id_="n3", text="Annual billing cycle overview"),
    ]

    with (
        patch.object(es_store, "search_nodes", return_value=None),
        patch("app.rag.hybrid.rerank_nodes", side_effect=lambda query, nodes, top_k=5, enabled=None: (nodes[:top_k], False)),
    ):
        results, meta = hybrid_retrieve(
            index=_make_index(nodes),
            query="INDEM-7788",
            top_k=2,
            mode="hybrid",
            user_id="u-1",
            doc_id="d-1",
        )

    assert meta["sparse_backend"] == "bm25_okapi"
    assert any(r.node.node_id == "n2" for r in results)
