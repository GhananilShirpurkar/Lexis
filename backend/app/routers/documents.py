import uuid
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, status, Request, UploadFile, File, Form, Response, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.db.session import get_db
from app.models.document import Document
from app.models.chat import Chat
from app.documents.validation import validate_file, validate_file_size, validate_file_signature, calculate_expiry
from app.storage.r2_client import upload_file, delete_file, delete_prefix, get_file_content
from app.rag.pipeline import index_document
from app.schemas.document import DocumentResponse, DocumentUpdate
from app.config import settings
from app.core.caching import invalidate_public_library
from app.documents.summarizer import generate_document_summary
from app.rag.semantic_cache import semantic_cache
from app.cache import cache
from app.auth.rate_limiter import check_upload_rate_limit


router = APIRouter(prefix="/documents", tags=["Documents"])


def _sanitize_filename(raw_name: str | None) -> str:
    """Strips directory components, control chars, quotes, and CRLF from filenames."""
    base = os.path.basename((raw_name or "document").replace("\\", "/"))
    cleaned = re.sub(r'[\x00-\x1f\x7f"<>|:*?]', "_", base).strip()
    return cleaned[:255] if cleaned and cleaned not in (".", "..") else "document"

@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and index a document",
    description="Uploads a document to object storage and compiles its vector search index."
)
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chat_id: str | None = Form(None),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(check_upload_rate_limit),
):
    """
    POST /documents/upload: Accepts a file and an optional chat_id via multipart/form-data.
    Validates file format and size, uploads it to storage, queues LlamaIndex indexing
    as a background task, and returns immediately with indexing_status="indexing".
    """
    # 1. Access authenticated user ID from request state
    user_id = request.state.user_id

    # 2. If chat_id is provided, validate that the chat exists and belongs to the user
    chat = None
    if chat_id:
        try:
            parsed_chat_id = uuid.UUID(chat_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail={
                    "error": {
                        "code": "INVALID_CHAT_ID",
                        "message": "The chat ID provided is not a valid UUID."
                    }
                }
            )
        
        query = select(Chat).where(Chat.id == parsed_chat_id, Chat.user_id == user_id)
        result = await db.execute(query)
        chat = result.scalars().first()
        if not chat:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail={
                    "error": {
                        "code": "CHAT_NOT_FOUND",
                        "message": "The requested chat does not exist or does not belong to you."
                    }
                }
            )

    # 3. Sanitize filename and validate file format and size
    safe_filename = _sanitize_filename(file.filename)
    validate_file(safe_filename, file.content_type)
    
    # Check headers for content-length if present, then actual size
    content_length = request.headers.get("content-length")
    try:
        content_length_int = int(content_length) if content_length is not None else None
    except ValueError:
        content_length_int = None

    await validate_file_size(file, content_length_int)

    # 4. Read file bytes
    file_bytes = await file.read()
    
    # 4.5. Verify file contents match declared type via magic bytes
    await validate_file_signature(file, safe_filename, file.content_type)
    
    # 5. Generate a unique document ID
    doc_id = uuid.uuid4()

    # 6. Upload to S3/Tigris
    r2_key = upload_file(
        user_id=user_id,
        doc_id=doc_id,
        filename=safe_filename,
        data=file_bytes,
        content_type=file.content_type
    )

    # 7. Resolve user chunking config for indexing
    from app.models.user import User
    user_result = await db.execute(select(User.settings).where(User.id == user_id))
    user_settings_row = user_result.scalar_one_or_none()
    user_settings = user_settings_row if isinstance(user_settings_row, dict) else {}
    chunk_size = user_settings.get("chunk_size", settings.RETRIEVAL_CHUNK_SIZE)
    chunk_overlap = user_settings.get("chunk_overlap", settings.RETRIEVAL_CHUNK_OVERLAP)

    # 8. Calculate timestamps
    uploaded_at = datetime.now(timezone.utc)
    expiry_at = calculate_expiry(uploaded_at)

    # 9. Create document record with indexing_status="indexing" (pending)
    try:
        db_document = Document(
            id=doc_id,
            user_id=user_id,
            filename=safe_filename,
            r2_key=r2_key,
            status="pending",
            indexing_status="indexing",
            summary=None,
            size_bytes=len(file_bytes),
            uploaded_at=uploaded_at,
            expiry_at=expiry_at,
            chunk_config={"chunk_size": chunk_size, "chunk_overlap": chunk_overlap},
            embedding_model_version=None,
        )
        db.add(db_document)

        if chat:
            chat.current_doc_id = doc_id
            chat.summary_status = "generating"
            if chat.title == "New Chat":
                derived_title = safe_filename
                if len(derived_title) > 60:
                    derived_title = derived_title[:60]
                chat.title = derived_title

        await db.commit()
        await db.refresh(db_document)
        await cache.delete_pattern(f"user:{user_id}:chats:*")
        if chat:
            await cache.delete(f"chat:{chat.id}:meta")

    except Exception as db_exc:
        await db.rollback()
        # Clean up storage upload on DB failure
        try:
            delete_file(r2_key)
        except Exception:
            pass
        raise db_exc

    # 10. Queue indexing as a background task
    background_tasks.add_task(
        _background_index_document,
        file_bytes=file_bytes,
        filename=safe_filename,
        user_id=user_id,
        doc_id=doc_id,
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        chat_id=str(chat.id) if chat else None,
    )

    # 11. Trigger summary generation after indexing completes (chained in background)
    background_tasks.add_task(
        _background_summary_after_index,
        chat_id=str(chat.id) if chat else None,
        document_id=doc_id,
        document_filename=safe_filename,
        user_id=user_id,
    )

    return {
        "id": doc_id,
        "user_id": user_id,
        "filename": safe_filename,
        "size_bytes": len(file_bytes),
        "status": "pending",
        "indexing_status": "indexing",
        "summary": None,
        "uploaded_at": uploaded_at,
        "expiry_at": expiry_at,
        "chunk_config": {"chunk_size": chunk_size, "chunk_overlap": chunk_overlap},
        "embedding_model_version": None,
    }


# ─── Background Indexing Tasks ───────────────────────────────────────────────

async def _background_index_document(
    file_bytes: bytes,
    filename: str,
    user_id: uuid.UUID,
    doc_id: uuid.UUID,
    chunk_size: int,
    chunk_overlap: int,
    chat_id: str | None = None,
) -> None:
    """
    Background task: runs LlamaIndex document indexing outside the request cycle.
    Updates the Document record with indexing_status="indexed" on success, or
    "failed" on error, and cleans up partial artifacts.
    """
    from app.db.session import AsyncSessionLocal
    import asyncio
    import logging as _logging

    _logger = _logging.getLogger(__name__)

    async with AsyncSessionLocal() as session:
        try:
            # Run CPU/IO-bound indexing in a thread to avoid blocking the event loop
            pipeline_result = await asyncio.to_thread(
                index_document,
                file_bytes=file_bytes,
                filename=filename,
                user_id=str(user_id),
                doc_id=str(doc_id),
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )

            # Update document record on success
            from sqlalchemy import select as sa_select
            doc_result = await session.execute(
                sa_select(Document).where(Document.id == doc_id)
            )
            doc = doc_result.scalars().first()
            if doc:
                doc.status = "completed"
                doc.indexing_status = "indexed"
                doc.summary = pipeline_result.get("summary")
                doc.chunk_config = pipeline_result.get("chunk_config")
                doc.embedding_model_version = pipeline_result.get("embedding_model_version")
                session.add(doc)
                await session.commit()

            # Invalidate public library cache
            try:
                from app.core.caching import invalidate_public_library
                invalidate_public_library()
            except Exception:
                pass

            # Trigger summary generation if a chat is associated
            if chat_id:
                try:
                    from app.documents.summarizer import generate_document_summary
                    chat_uuid = uuid.UUID(chat_id)
                    await generate_document_summary(
                        chat_id=chat_uuid,
                        document_id=doc_id,
                        document_filename=filename,
                        document_text=pipeline_result.get("text", ""),
                    )
                except Exception as sum_err:
                    _logger.warning(f"Background summary generation failed for doc {doc_id}: {sum_err}")

            _logger.info(f"Background indexing completed for doc {doc_id} (user {user_id})")

        except ValueError as val_err:
            if str(val_err) == "EMPTY_DOCUMENT":
                from sqlalchemy import select as sa_select
                doc_result = await session.execute(
                    sa_select(Document).where(Document.id == doc_id)
                )
                doc = doc_result.scalars().first()
                if doc:
                    doc.indexing_status = "failed"
                    doc.status = "failed"
                    session.add(doc)
                    await session.commit()
            _logger.warning(f"Background indexing failed for doc {doc_id}: {val_err}")
        except Exception as exc:
            from sqlalchemy import select as sa_select
            doc_result = await session.execute(
                sa_select(Document).where(Document.id == doc_id)
            )
            doc = doc_result.scalars().first()
            if doc:
                doc.indexing_status = "failed"
                doc.status = "failed"
                session.add(doc)
                await session.commit()

            # Clean up storage upload on indexing failure
            try:
                delete_file(f"{user_id}/{doc_id}/{filename}")
            except Exception:
                pass

            # Clean up local index directory
            persist_dir = os.path.join(settings.STORAGE_INDICES_DIR, str(user_id), str(doc_id))
            if os.path.exists(persist_dir):
                try:
                    shutil.rmtree(persist_dir)
                except Exception:
                    pass

            _logger.error(f"Background indexing error for doc {doc_id}: {exc}", exc_info=True)


async def _background_summary_after_index(
    chat_id: str | None,
    document_id: uuid.UUID,
    document_filename: str,
    user_id: uuid.UUID,
) -> None:
    """
    Background task: waits briefly for indexing to complete, then triggers
    document summary generation. This is a fallback in case the chained summary
    in _background_index_document doesn't run.
    """
    import asyncio
    from app.db.session import AsyncSessionLocal
    from sqlalchemy import select as sa_select

    # Poll for indexing completion (up to ~30 seconds)
    for _ in range(30):
        async with AsyncSessionLocal() as session:
            doc_result = await session.execute(
                sa_select(Document).where(Document.id == document_id)
            )
            doc = doc_result.scalars().first()
            if doc and doc.indexing_status == "indexed":
                # Indexing complete — generate summary if chat exists
                if chat_id:
                    try:
                        from app.documents.summarizer import generate_document_summary
                        chat_uuid = uuid.UUID(chat_id)
                        await generate_document_summary(
                            chat_id=chat_uuid,
                            document_id=document_id,
                            document_filename=document_filename,
                            document_text="",  # Will be loaded from index
                        )
                    except Exception as sum_err:
                        _logger = _logging.getLogger(__name__)
                        _logger.warning(
                            f"Fallback summary generation failed for doc {document_id}: {sum_err}"
                        )
                return
            elif doc and doc.indexing_status == "failed":
                return
        await asyncio.sleep(1)

    _logger = _logging.getLogger(__name__)
    _logger.warning(
        f"Indexing did not complete within timeout for doc {document_id} (user {user_id})"
    )


@router.get(
    "/{doc_id}",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
    summary="Get document metadata",
    description="Retrieves the metadata of a document if it belongs to the authenticated user."
)
async def get_document(
    request: Request,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    GET /documents/{doc_id}: Retrieves metadata for the requested document.
    Returns 404 Not Found if the document does not exist or does not belong to the user.
    """
    user_id = request.state.user_id

    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    return document


@router.delete(
    "/{doc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a document",
    description="Deletes a document from the database, storage, and local vector index."
)
async def delete_document(
    request: Request,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    DELETE /documents/{doc_id}: Hard deletes a document and cleans up related storage and vector index files.
    Returns 404 Not Found if the document does not exist or does not belong to the user.
    """
    user_id = request.state.user_id

    # 1. Fetch document and verify ownership
    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    r2_key = document.r2_key

    # 2. Perform DB deletion
    await db.delete(document)
    await db.commit()

    # 3. Clean up external storage (Tigris/S3) including backed-up vector indices
    try:
        delete_file(r2_key)
    except Exception:
        # Prevent blocking if external service has issues
        pass
    try:
        delete_prefix(f"indices/{user_id}/{doc_id}/")
    except Exception:
        pass

    # 4. Clean up local persistent index files
    persist_dir = os.path.join(settings.STORAGE_INDICES_DIR, str(user_id), str(doc_id))
    if os.path.exists(persist_dir):
        try:
            shutil.rmtree(persist_dir)
        except Exception:
            pass

    # 5. Invalidate semantic cache & user chat caches referencing this document
    try:
        await cache.delete_pattern(f"user:{user_id}:chats:*")
    except Exception:
        pass
    try:
        await semantic_cache.invalidate_document(str(doc_id))
    except Exception:
        pass

    invalidate_public_library()
    return


@router.get(
    "",
    response_model=list[DocumentResponse],
    status_code=status.HTTP_200_OK,
    summary="List all user documents",
    description="Returns all documents uploaded by the authenticated user, sorted by upload date."
)
async def list_documents(
    request: Request,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db)
):
    """
    GET /documents: Returns a list of all documents belonging to the authenticated user.
    """
    user_id = request.state.user_id

    query = (
        select(Document)
        .where(Document.user_id == user_id)
        .order_by(Document.uploaded_at.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await db.execute(query)
    documents = result.scalars().all()

    return documents


@router.patch(
    "/{doc_id}",
    response_model=DocumentResponse,
    status_code=status.HTTP_200_OK,
    summary="Rename a document",
    description="Updates the filename of a document owned by the authenticated user."
)
async def rename_document(
    request: Request,
    doc_id: uuid.UUID,
    payload: DocumentUpdate,
    db: AsyncSession = Depends(get_db)
):
    """
    PATCH /documents/{doc_id}: Renames the specified document.
    """
    user_id = request.state.user_id

    new_filename = _sanitize_filename(payload.filename)
    if not payload.filename.strip() or not new_filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "error": {
                    "code": "INVALID_FILENAME",
                    "message": "Filename cannot be empty."
                }
            }
        )

    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    document.filename = new_filename
    await db.commit()
    await db.refresh(document)

    return document


@router.get(
    "/{doc_id}/content",
    status_code=status.HTTP_200_OK,
    summary="Get extracted document content and summary",
    description="Returns page-grouped extracted text from the indexed docstore (or raw text fallback) along with summary metadata."
)
async def get_document_content(
    request: Request,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db)
):
    import json

    user_id = request.state.user_id
    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    docstore_path = os.path.join(settings.STORAGE_INDICES_DIR, str(user_id), str(doc_id), "docstore.json")
    raw_docstore: dict | None = None

    if os.path.exists(docstore_path):
        try:
            with open(docstore_path, "r", encoding="utf-8") as f:
                raw_docstore = json.load(f)
        except Exception:
            raw_docstore = None
    else:
        # Attempt restore of docstore.json from S3/Tigris backup
        try:
            docstore_bytes = get_file_content(f"indices/{user_id}/{doc_id}/docstore.json")
            if docstore_bytes:
                raw_docstore = json.loads(docstore_bytes.decode("utf-8"))
        except Exception:
            raw_docstore = None

    pages_map: dict[int, list[tuple[int, str]]] = {}

    if isinstance(raw_docstore, dict):
        entries = raw_docstore.get("docstore/data") or {}
        for idx, entry in enumerate(entries.values()):
            inner = entry.get("__data__") if isinstance(entry, dict) else None
            if not isinstance(inner, dict):
                continue
            text = (inner.get("text") or "").strip()
            if not text:
                continue
            meta = inner.get("metadata") or {}
            raw_page = meta.get("page_label")
            try:
                page_num = int(raw_page) if raw_page is not None else 1
            except (TypeError, ValueError):
                page_num = 1
            start_idx = inner.get("start_char_idx")
            order_key = start_idx if isinstance(start_idx, int) else idx
            pages_map.setdefault(page_num, []).append((order_key, text))

    # Fallback for plain text files if docstore is unavailable
    if not pages_map:
        file_bytes = get_file_content(document.r2_key)
        if file_bytes and document.filename.lower().endswith((".txt", ".md", ".csv", ".log", ".html", ".htm")):
            try:
                decoded = file_bytes.decode("utf-8", errors="replace").strip()
                if decoded:
                    pages_map[1] = [(0, decoded)]
            except Exception:
                pass

    pages = []
    for page_num in sorted(pages_map.keys()):
        sorted_chunks = [text for _, text in sorted(pages_map[page_num], key=lambda item: item[0])]
        # Merge overlapping chunk boundaries lightly by joining with paragraph spacing
        pages.append({
            "page_number": page_num,
            "chunks": sorted_chunks,
            "text": "\n\n".join(sorted_chunks),
        })

    full_text = "\n\n".join(p["text"] for p in pages)

    return {
        "id": document.id,
        "filename": document.filename,
        "summary": document.summary,
        "size_bytes": document.size_bytes,
        "status": document.status,
        "uploaded_at": document.uploaded_at,
        "pages": pages,
        "total_pages": len(pages),
        "full_text": full_text,
    }


MIME_TYPES_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".doc": "application/msword",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".ppt": "application/vnd.ms-powerpoint",
    ".md": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
}


@router.get(
    "/{doc_id}/file",
    summary="Serve original document file inline",
    description="Returns the raw document bytes with its accurate MIME type for in-browser rendering."
)
async def get_document_file(
    request: Request,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db)
):
    user_id = request.state.user_id

    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    file_bytes = get_file_content(document.r2_key)
    if file_bytes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "FILE_NOT_FOUND",
                    "message": "Original document file is not available in storage."
                }
            }
        )

    _, ext = os.path.splitext((document.filename or "").lower())
    media_type = MIME_TYPES_BY_EXT.get(ext, "application/octet-stream")
    safe_name = _sanitize_filename(document.filename)
    headers = {
        "Content-Disposition": f'inline; filename="{safe_name}"',
        "X-Content-Type-Options": "nosniff",
    }
    return Response(content=file_bytes, media_type=media_type, headers=headers)


@router.get(
    "/{doc_id}/download",
    summary="Download document file",
    description="Retrieves and serves the original document file as an attachment."
)
async def download_document(
    request: Request,
    doc_id: uuid.UUID,
    db: AsyncSession = Depends(get_db)
):
    """
    GET /documents/{doc_id}/download: Downloads the raw document file.
    """
    user_id = request.state.user_id

    query = select(Document).where(Document.id == doc_id, Document.user_id == user_id)
    result = await db.execute(query)
    document = result.scalars().first()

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

    file_bytes = get_file_content(document.r2_key)

    if file_bytes is None:
        # Fallback text if mock S3 or missing storage file
        fallback_content = (
            f"LEXIS Document Archive\n"
            f"Document Title: {document.filename}\n"
            f"Document ID: {document.id}\n"
            f"Summary:\n{document.summary or 'No summary available.'}\n"
        ).encode('utf-8')
        file_bytes = fallback_content

    safe_download_name = _sanitize_filename(document.filename)
    headers = {
        "Content-Disposition": f'attachment; filename="{safe_download_name}"',
        "X-Content-Type-Options": "nosniff",
    }
    return Response(content=file_bytes, media_type="application/octet-stream", headers=headers)

