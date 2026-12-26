"""
Retrieval observability endpoints.

Provides per-chunk retrieval explainability (dense rank, BM25 rank, RRF
contribution, rerank score) and retrieval telemetry statistics.
"""

import logging
import uuid
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status, Query, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import get_db, AsyncSessionLocal
from app.models.document import Document
from app.models.chat import Chat
from app.rag.hybrid import hybrid_retrieve
from app.rag.pipeline import retrieve_context, _last_retrieval_meta, _active_retrieval_config
from app.rag.retrieval_telemetry import get_stats, reset_stats
from app.rag.semantic_cache import adjust_threshold
from app.config import settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/retrieval", tags=["retrieval"])


@router.get(
    "/explain",
    summary="Explain retrieval for a query",
    description="Returns per-chunk retrieval details (dense rank/score, BM25 rank/score, RRF contribution, rerank score) for a given query against a document."
)
async def explain_retrieval(
    request,
    doc_id: UUID = Query(..., description="Document ID to retrieve from"),
    query: str = Query(..., description="Query to explain retrieval for"),
    top_k: int = Query(5, ge=1, le=20, description="Number of chunks to retrieve"),
    db: AsyncSession = Depends(get_db),
):
    """
    GET /retrieval/explain: Returns detailed per-chunk retrieval explainability.

    Verifies document ownership before running retrieval with explain=True.
    """
    user_id = request.state.user_id

    # Verify document ownership
    doc_query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    doc_result = await db.execute(doc_query)
    document = doc_result.scalars().first()
    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "DOCUMENT_NOT_FOUND",
                    "message": "The requested document does not exist or does not belong to you."
                }
            }
        )

    # Check indexing status
    if document.indexing_status != "indexed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "DOCUMENT_NOT_INDEXED",
                    "message": f"Document indexing status is '{document.indexing_status}'. Must be 'indexed' to explain retrieval."
                }
            }
        )

    # Run retrieval with explain=True
    retrieval_config = {
        "retrieval_mode": settings.RETRIEVAL_MODE,
        "dense_weight": settings.DENSE_WEIGHT,
        "bm25_weight": settings.BM25_WEIGHT,
        "rrf_k": settings.RRF_K,
        "candidate_k": settings.RETRIEVAL_CANDIDATE_K,
        "rerank_enabled": settings.RERANK_ENABLED,
    }

    cfg_token = _active_retrieval_config.set(retrieval_config)
    _last_retrieval_meta.set(None)
    try:
        nodes = await _run_explain_retrieval(
            user_id=str(user_id),
            doc_id=str(doc_id),
            query=query,
            top_k=top_k,
        )
        meta = _last_retrieval_meta.get() or {}
    finally:
        _active_retrieval_config.reset(cfg_token)

    explain_nodes = meta.get("explain_nodes", [])

    return {
        "query": query,
        "doc_id": str(doc_id),
        "mode": meta.get("mode", "unknown"),
        "dense_count": meta.get("dense_count", 0),
        "bm25_count": meta.get("bm25_count", 0),
        "fused_count": meta.get("fused_count", 0),
        "reranked": meta.get("reranked", False),
        "rerank_model": meta.get("rerank_model"),
        "chunks": explain_nodes,
    }


async def _run_explain_retrieval(
    user_id: str,
    doc_id: str,
    query: str,
    top_k: int,
) -> list:
    """
    Internal helper: loads the index and runs hybrid_retrieve with explain=True.
    """
    import os
    from llama_index.core import StorageContext, load_index_from_storage
    from app.rag.hybrid import get_embed_model

    persist_dir = os.path.join(settings.STORAGE_INDICES_DIR, user_id, doc_id)
    if not os.path.exists(persist_dir):
        raise FileNotFoundError(f"Index directory {persist_dir} does not exist")

    embed_model = get_embed_model()
    storage_context = StorageContext.from_defaults(persist_dir=persist_dir)
    index = load_index_from_storage(storage_context, embed_model=embed_model)

    nodes, meta = hybrid_retrieve(
        index=index,
        query=query,
        top_k=top_k,
        persist_dir=persist_dir,
        mode=settings.RETRIEVAL_MODE,
        dense_weight=settings.DENSE_WEIGHT,
        sparse_weight=settings.BM25_WEIGHT,
        rrf_k=settings.RRF_K,
        candidate_k=settings.RETRIEVAL_CANDIDATE_K,
        rerank_enabled=settings.RERANK_ENABLED,
        user_id=user_id,
        doc_id=doc_id,
        explain=True,
    )
    _last_retrieval_meta.set(meta)
    return nodes


@router.get(
    "/stats",
    summary="Get retrieval telemetry stats",
    description="Returns retrieval telemetry statistics for the current user (query counts by mode, cache hit rate, rerank rate, etc.)."
)
async def get_retrieval_stats(
    request,
    db: AsyncSession = Depends(get_db),
):
    """
    GET /retrieval/stats: Returns retrieval telemetry for the current user.
    """
    user_id = request.state.user_id
    return await get_stats(str(user_id))


@router.delete(
    "/stats",
    summary="Reset retrieval telemetry stats",
    description="Resets retrieval telemetry counters for the current user."
)
async def reset_retrieval_stats(
    request,
):
    """
    DELETE /retrieval/stats: Resets retrieval telemetry for the current user.
    """
    user_id = request.state.user_id
    deleted = await reset_stats(str(user_id))
    return {"deleted": deleted}


@router.post(
    "/tune-threshold",
    summary="Tune semantic cache threshold",
    description="Dynamically adjusts the semantic cache similarity threshold based on observed hit rates."
)
async def tune_cache_threshold(
    request,
    current_threshold: float | None = Query(None, description="Current threshold to adjust from (defaults to settings)"),
):
    """
    POST /retrieval/tune-threshold: Auto-tunes the semantic cache threshold.

    - If hit rate < 5%: lowers threshold to increase cache reuse
    - If hit rate > 40%: raises threshold to ensure freshness
    """
    user_id = request.state.user_id
    result = await adjust_threshold(
        user_id=str(user_id),
        current_threshold=current_threshold,
        min_threshold=settings.DYNAMIC_CACHE_MIN_THRESHOLD,
        max_threshold=settings.DYNAMIC_CACHE_MAX_THRESHOLD,
        low_hit_rate=settings.DYNAMIC_CACHE_LOW_HIT_RATE,
        high_hit_rate=settings.DYNAMIC_CACHE_HIGH_HIT_RATE,
        adjustment=settings.DYNAMIC_CACHE_ADJUSTMENT,
    )
    return result


@router.get(
    "/reindex-check",
    summary="Check documents needing re-index",
    description="Returns documents whose embedding model version or chunk config no longer matches current settings."
)
async def check_reindex_needed(
    request,
    db: AsyncSession = Depends(get_db),
):
    """
    GET /retrieval/reindex-check: Lists documents that need re-indexing.

    Compares each document's stored embedding_model_version and chunk_config
    against current settings to find mismatches.
    """
    user_id = request.state.user_id

    # Fetch all completed/indexed documents for this user
    query = select(Document).where(
        Document.user_id == user_id,
        Document.indexing_status == "indexed",
    )
    result = await db.execute(query)
    documents = result.scalars().all()

    current_embed_model = settings.GEMINI_EMBEDDING_MODEL
    current_chunk_size = settings.RETRIEVAL_CHUNK_SIZE
    current_chunk_overlap = settings.RETRIEVAL_CHUNK_OVERLAP

    needs_reindex = []
    for doc in documents:
        reasons = []

        # Check embedding model version
        if doc.embedding_model_version and doc.embedding_model_version != current_embed_model:
            reasons.append(
                f"embedding model changed ({doc.embedding_model_version} -> {current_embed_model})"
            )

        # Check chunk config
        if doc.chunk_config:
            stored_size = doc.chunk_config.get("chunk_size")
            stored_overlap = doc.chunk_config.get("chunk_overlap")
            if stored_size != current_chunk_size or stored_overlap != current_chunk_overlap:
                reasons.append(
                    f"chunk config changed ({stored_size}/{stored_overlap} -> {current_chunk_size}/{current_chunk_overlap})"
                )
        else:
            # No chunk config stored — was indexed before chunk settings existed
            reasons.append("missing chunk config (indexed before v2.0)")

        if reasons:
            needs_reindex.append({
                "doc_id": str(doc.id),
                "filename": doc.filename,
                "reasons": reasons,
                "stored_embedding_model": doc.embedding_model_version,
                "stored_chunk_config": doc.chunk_config,
                "status": doc.status,
            })

    return {
        "user_id": str(user_id),
        "total_indexed_docs": len(documents),
        "needs_reindex_count": len(needs_reindex),
        "documents": needs_reindex,
    }


@router.post(
    "/reindex",
    summary="Trigger re-indexing of documents",
    description="Re-indexes one or more documents that need rebuilding due to configuration changes."
)
async def trigger_reindex(
    request,
    background_tasks: BackgroundTasks,
    doc_ids: list[str] | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    POST /retrieval/reindex: Triggers background re-indexing.

    If `doc_ids` is not provided, all documents needing re-index will be queued.
    """
    from app.rag.pipeline import index_document

    user_id = request.state.user_id

    # Determine which documents to re-index
    if doc_ids:
        target_ids = [UUID(d) for d in doc_ids]
    else:
        # Auto-detect: fetch all documents needing re-index
        check_result = await check_reindex_needed(request, db)
        target_ids = [UUID(d["doc_id"]) for d in check_result["documents"]]

    if not target_ids:
        return {
            "user_id": str(user_id),
            "queued_count": 0,
            "message": "No documents need re-indexing.",
        }

    # Queue re-indexing for each document
    queued = []
    for doc_id in target_ids:
        # Fetch document to get filename and stored config
        doc_query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
        doc_result = await db.execute(doc_query)
        document = doc_result.scalars().first()

        if not document:
            continue

        # Read original file from storage to re-index
        from app.storage.r2_client import get_file_content
        try:
            file_bytes = get_file_content(document.r2_key)
            if file_bytes is None:
                logger.warning(f"Cannot re-index {doc_id}: file not in storage")
                continue
        except Exception as err:
            logger.warning(f"Cannot re-index {doc_id}: {err}")
            continue

        # Use stored chunk config or defaults
        chunk_size = settings.RETRIEVAL_CHUNK_SIZE
        chunk_overlap = settings.RETRIEVAL_CHUNK_OVERLAP
        if document.chunk_config:
            chunk_size = document.chunk_config.get("chunk_size", chunk_size)
            chunk_overlap = document.chunk_config.get("chunk_overlap", chunk_overlap)

        background_tasks.add_task(
            _background_reindex_document,
            file_bytes=file_bytes,
            filename=document.filename,
            user_id=user_id,
            doc_id=doc_id,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )
        queued.append({
            "doc_id": str(doc_id),
            "filename": document.filename,
        })

    return {
        "user_id": str(user_id),
        "queued_count": len(queued),
        "documents": queued,
    }


async def _background_reindex_document(
    file_bytes: bytes,
    filename: str,
    user_id: uuid.UUID,
    doc_id: uuid.UUID,
    chunk_size: int,
    chunk_overlap: int,
) -> None:
    """
    Background task: re-indexes a document and updates its record.
    """
    import asyncio
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select as sa_select
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    async with AsyncSessionLocal() as session:
        try:
            pipeline_result = await asyncio.to_thread(
                index_document,
                file_bytes=file_bytes,
                filename=filename,
                user_id=str(user_id),
                doc_id=str(doc_id),
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )

            doc_result = await session.execute(
                sa_select(Document).where(Document.id == doc_id)
            )
            doc = doc_result.scalars().first()
            if doc:
                doc.indexing_status = "indexed"
                doc.status = "completed"
                doc.embedding_model_version = pipeline_result.get("embedding_model_version")
                doc.chunk_config = pipeline_result.get("chunk_config")
                session.add(doc)
                await session.commit()

            _logger.info(f"Re-indexing completed for doc {doc_id} (user {user_id})")
        except Exception as exc:
            _logger.error(f"Re-indexing error for doc {doc_id}: {exc}", exc_info=True)
