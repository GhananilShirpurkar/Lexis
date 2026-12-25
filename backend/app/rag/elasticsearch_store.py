"""
Optional Elasticsearch sparse BM25 adapter.

Disabled by default (ELASTICSEARCH_ENABLED=False, ELASTICSEARCH_URL="").
When enabled and reachable, serves the sparse retrieval leg (fuzziness,
stemming, tenant-scoped BM25 match queries). On any error or when
unconfigured, callers transparently fall back to in-memory BM25Okapi.
"""

import logging
import threading
from typing import Any

from app.config import settings
from llama_index.core.schema import BaseNode, NodeWithScore

logger = logging.getLogger(__name__)

_client: Any = None
_client_url: str | None = None
_client_api_key: str | None = None
_ensured_indices: set[str] = set()
_lock = threading.Lock()


def is_configured() -> bool:
    """Returns True when Elasticsearch sparse retrieval is explicitly enabled and configured."""
    return bool(settings.ELASTICSEARCH_ENABLED and settings.ELASTICSEARCH_URL.strip())


def _get_client() -> Any | None:
    """Lazily initializes and caches the Elasticsearch client."""
    global _client, _client_url, _client_api_key
    if not is_configured():
        return None

    url = settings.ELASTICSEARCH_URL.strip()
    api_key = settings.ELASTICSEARCH_API_KEY.strip() or None

    if _client is not None and _client_url == url and _client_api_key == api_key:
        return _client

    with _lock:
        if _client is not None and _client_url == url and _client_api_key == api_key:
            return _client
        try:
            from elasticsearch import Elasticsearch

            kwargs: dict[str, Any] = {"hosts": [url], "request_timeout": 5}
            if api_key:
                kwargs["api_key"] = api_key
            _client = Elasticsearch(**kwargs)
            _client_url = url
            _client_api_key = api_key
            _ensured_indices.clear()
            return _client
        except Exception as err:
            logger.warning(f"Elasticsearch client unavailable; falling back to BM25Okapi: {err}")
            return None


def ensure_index(client: Any | None = None) -> bool:
    """Creates the configured chunk index with a sparse BM25 mapping if it does not exist."""
    es = client or _get_client()
    if es is None:
        return False

    index_name = settings.ELASTICSEARCH_INDEX
    if index_name in _ensured_indices:
        return True

    try:
        if not es.indices.exists(index=index_name):
            es.indices.create(
                index=index_name,
                mappings={
                    "properties": {
                        "user_id": {"type": "keyword"},
                        "doc_id": {"type": "keyword"},
                        "node_id": {"type": "keyword"},
                        "content": {"type": "text", "analyzer": "english"},
                    }
                },
            )
        _ensured_indices.add(index_name)
        return True
    except Exception as err:
        logger.warning(f"Failed to ensure Elasticsearch index '{index_name}': {err}")
        return False


def _node_id_and_text(node: BaseNode) -> tuple[str, str]:
    node_id = str(getattr(node, "node_id", None) or getattr(node, "id_", "") or "")
    text = node.get_content() if hasattr(node, "get_content") else (node.text or "")
    return node_id, text


def index_nodes(user_id: Any, doc_id: Any, nodes: list[BaseNode]) -> int:
    """
    Replaces sparse chunks for (user_id, doc_id) in Elasticsearch.
    Returns count of indexed chunks, or 0 if unconfigured or on failure.
    """
    es = _get_client()
    if es is None or not nodes:
        return 0
    if not ensure_index(es):
        return 0

    uid = str(user_id)
    did = str(doc_id)
    index_name = settings.ELASTICSEARCH_INDEX

    try:
        from elasticsearch import helpers

        delete_document(uid, did, client=es)

        actions = []
        for node in nodes:
            node_id, text = _node_id_and_text(node)
            if not node_id or not text.strip():
                continue
            actions.append(
                {
                    "_index": index_name,
                    "_id": f"{uid}:{did}:{node_id}",
                    "_source": {
                        "user_id": uid,
                        "doc_id": did,
                        "node_id": node_id,
                        "content": text,
                    },
                }
            )
        if not actions:
            return 0
        success_count, _ = helpers.bulk(es, actions, raise_on_error=False, refresh=True)
        return int(success_count)
    except Exception as err:
        logger.warning(f"Elasticsearch index_nodes failed for {uid}/{did}: {err}")
        return 0


def delete_document(user_id: Any, doc_id: Any, client: Any | None = None) -> bool:
    """Deletes all indexed chunks belonging to (user_id, doc_id)."""
    es = client or _get_client()
    if es is None:
        return False

    index_name = settings.ELASTICSEARCH_INDEX
    try:
        es.delete_by_query(
            index=index_name,
            query={
                "bool": {
                    "filter": [
                        {"term": {"user_id": str(user_id)}},
                        {"term": {"doc_id": str(doc_id)}},
                    ]
                }
            },
            ignore_unavailable=True,
            refresh=True,
        )
        return True
    except Exception as err:
        logger.warning(f"Elasticsearch delete_document failed for {user_id}/{doc_id}: {err}")
        return False


def search_nodes(
    user_id: Any,
    doc_id: Any,
    query: str,
    nodes_by_id: dict[str, BaseNode],
    top_k: int = 15,
) -> list[NodeWithScore] | None:
    """
    Runs a tenant-scoped BM25 match query with AUTO fuzziness.
    Returns None when Elasticsearch is disabled or unavailable (signaling fallback
    to in-memory BM25Okapi), or a ranked list of NodeWithScore hits otherwise.
    """
    if not query or top_k <= 0 or not nodes_by_id:
        return None
    es = _get_client()
    if es is None:
        return None

    index_name = settings.ELASTICSEARCH_INDEX
    try:
        response = es.search(
            index=index_name,
            size=top_k,
            query={
                "bool": {
                    "must": [
                        {
                            "match": {
                                "content": {
                                    "query": query,
                                    "fuzziness": "AUTO",
                                    "operator": "or",
                                }
                            }
                        }
                    ],
                    "filter": [
                        {"term": {"user_id": str(user_id)}},
                        {"term": {"doc_id": str(doc_id)}},
                    ],
                }
            },
        )
        hits = (response.get("hits") or {}).get("hits") or []
        results: list[NodeWithScore] = []
        for hit in hits:
            src = hit.get("_source") or {}
            node_id = str(src.get("node_id") or "")
            node = nodes_by_id.get(node_id)
            if node is None:
                continue
            score = float(hit.get("_score") or 0.0)
            copied = node.model_copy(deep=False)
            copied.metadata = dict(node.metadata or {})
            results.append(NodeWithScore(node=copied, score=score))
        return results
    except Exception as err:
        logger.warning(f"Elasticsearch search failed for {user_id}/{doc_id}; falling back to BM25Okapi: {err}")
        return None
