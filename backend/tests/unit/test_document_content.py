import json
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.config import settings
from app.db.session import get_db
from app.main import app
from app.models.document import Document
from fastapi import status
from fastapi.testclient import TestClient


@pytest.fixture
def mock_db():
    db = AsyncMock()
    res = MagicMock()
    res.scalars.return_value.first.return_value = None
    db.execute.return_value = res
    return db


@pytest.fixture
def client(mock_db):
    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_get_document_content_groups_and_sorts_pages(client, mock_db, monkeypatch, tmp_path):
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))

    persist_dir = tmp_path / str(user_id) / str(doc_id)
    persist_dir.mkdir(parents=True)
    docstore = {
        "docstore/data": {
            "c2": {"__data__": {"text": "Second chunk on page 1.", "metadata": {"page_label": 1}, "start_char_idx": 50}},
            "c3": {"__data__": {"text": "Page two text.", "metadata": {"page_label": "2"}, "start_char_idx": 0}},
            "c1": {"__data__": {"text": "First chunk on page 1.", "metadata": {"page_label": 1}, "start_char_idx": 0}},
        }
    }
    (persist_dir / "docstore.json").write_text(json.dumps(docstore), encoding="utf-8")

    doc = Document(
        id=doc_id,
        user_id=user_id,
        filename="report.pdf",
        r2_key=f"{user_id}/{doc_id}/report.pdf",
        status="completed",
        summary="Executive summary here.",
        size_bytes=1234,
        uploaded_at=datetime.now(UTC),
    )
    mock_db.execute.return_value.scalars.return_value.first.return_value = doc

    with patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "a@b.com"}):
        res = client.get(f"/documents/{doc_id}/content", headers={"Authorization": "Bearer tok"})

    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["filename"] == "report.pdf"
    assert body["summary"] == "Executive summary here."
    assert body["total_pages"] == 2
    assert body["pages"][0]["page_number"] == 1
    assert body["pages"][0]["chunks"] == ["First chunk on page 1.", "Second chunk on page 1."]
    assert body["pages"][1]["page_number"] == 2
    assert "Page two text." in body["full_text"]


def test_get_document_content_falls_back_to_raw_text(client, mock_db, monkeypatch, tmp_path):
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    monkeypatch.setattr(settings, "STORAGE_INDICES_DIR", str(tmp_path))

    doc = Document(
        id=doc_id,
        user_id=user_id,
        filename="notes.md",
        r2_key=f"{user_id}/{doc_id}/notes.md",
        status="completed",
        summary="Short notes.",
        size_bytes=20,
        uploaded_at=datetime.now(UTC),
    )
    mock_db.execute.return_value.scalars.return_value.first.return_value = doc

    def fake_get_file(key):
        if key.endswith("docstore.json"):
            return None
        return b"# Title\n\nExact markdown text."

    with (
        patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "a@b.com"}),
        patch("app.routers.documents.get_file_content", side_effect=fake_get_file),
    ):
        res = client.get(f"/documents/{doc_id}/content", headers={"Authorization": "Bearer tok"})

    assert res.status_code == status.HTTP_200_OK
    body = res.json()
    assert body["total_pages"] == 1
    assert "Exact markdown text." in body["pages"][0]["text"]


def test_get_document_content_returns_404_when_not_owned(client, mock_db):
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    mock_db.execute.return_value.scalars.return_value.first.return_value = None

    with patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "a@b.com"}):
        res = client.get(f"/documents/{doc_id}/content", headers={"Authorization": "Bearer tok"})

    assert res.status_code == status.HTTP_404_NOT_FOUND


def test_get_document_file_serves_inline_with_mime_type(client, mock_db):
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        user_id=user_id,
        filename="contract.pdf",
        r2_key=f"{user_id}/{doc_id}/contract.pdf",
        status="completed",
        summary="Contract.",
        size_bytes=9,
        uploaded_at=datetime.now(UTC),
    )
    mock_db.execute.return_value.scalars.return_value.first.return_value = doc

    with (
        patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "a@b.com"}),
        patch("app.routers.documents.get_file_content", return_value=b"%PDF-1.4\n"),
    ):
        res = client.get(f"/documents/{doc_id}/file", headers={"Authorization": "Bearer tok"})

    assert res.status_code == status.HTTP_200_OK
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline;")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.content == b"%PDF-1.4\n"


def test_get_document_file_returns_404_when_missing_in_storage(client, mock_db):
    user_id = uuid.uuid4()
    doc_id = uuid.uuid4()
    doc = Document(
        id=doc_id,
        user_id=user_id,
        filename="missing.pdf",
        r2_key=f"{user_id}/{doc_id}/missing.pdf",
        status="completed",
        summary="Missing.",
        size_bytes=9,
        uploaded_at=datetime.now(UTC),
    )
    mock_db.execute.return_value.scalars.return_value.first.return_value = doc

    with (
        patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "a@b.com"}),
        patch("app.routers.documents.get_file_content", return_value=None),
    ):
        res = client.get(f"/documents/{doc_id}/file", headers={"Authorization": "Bearer tok"})

    assert res.status_code == status.HTTP_404_NOT_FOUND
