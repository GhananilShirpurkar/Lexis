import uuid
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.db.session import get_db
from app.expiry.service import check_document_expirations, check_expiry_warnings
from app.main import app
from app.routers.documents import _sanitize_filename
from app.routers.users import _has_valid_image_signature
from fastapi import status
from fastapi.testclient import TestClient


@pytest.fixture
def mock_db():
    db = AsyncMock()
    res = MagicMock()
    res.scalars.return_value.first.return_value = None
    res.scalars.return_value.all.return_value = []
    res.scalar_one_or_none.return_value = None
    db.execute.return_value = res
    return db


@pytest.fixture
def client(mock_db):
    async def override_get_db():
        yield mock_db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as tc:
        yield tc
    app.dependency_overrides.clear()


# ─── IDOR Cache-Before-Ownership Fixes ───────────────────────────────────────


def test_get_chat_idor_blocked_even_when_cache_warm(client, mock_db):
    """Attacker must receive 404 even when the victim's chat is cached in Redis."""
    attacker_id = uuid.uuid4()
    victim_id = uuid.uuid4()
    chat_id = uuid.uuid4()

    cached_victim_chat = {
        "id": str(chat_id),
        "user_id": str(victim_id),
        "title": "Victim Secret",
        "messages": [],
    }
    res = MagicMock()
    res.scalar_one_or_none.return_value = None  # attacker does NOT own chat
    mock_db.execute.return_value = res

    with patch("app.auth.middleware.decode_token", return_value={"sub": str(attacker_id), "email": "a@x.com"}), \
         patch("app.routers.chats.cache.get", new_callable=AsyncMock, return_value=cached_victim_chat) as mock_cache_get:
        resp = client.get(f"/chats/{chat_id}", headers={"Authorization": "Bearer fake"})

    assert resp.status_code == status.HTTP_404_NOT_FOUND
    mock_cache_get.assert_not_called()


def test_get_chat_messages_idor_blocked_even_when_cache_warm(client, mock_db):
    """Attacker must receive 404 on /messages even when victim messages are cached."""
    attacker_id = uuid.uuid4()
    chat_id = uuid.uuid4()

    res = MagicMock()
    res.scalar_one_or_none.return_value = None
    mock_db.execute.return_value = res

    with patch("app.auth.middleware.decode_token", return_value={"sub": str(attacker_id), "email": "a@x.com"}), \
         patch("app.routers.chats.cache.get", new_callable=AsyncMock, return_value=[{"content": "secret"}]) as mock_cache_get:
        resp = client.get(f"/chats/{chat_id}/messages", headers={"Authorization": "Bearer fake"})

    assert resp.status_code == status.HTTP_404_NOT_FOUND
    mock_cache_get.assert_not_called()


def test_get_workspace_idor_blocked_even_when_cache_warm(client, mock_db):
    """Attacker must receive 404 on /workspaces/{id} even when victim workspace is cached."""
    attacker_id = uuid.uuid4()
    victim_id = uuid.uuid4()
    ws_id = uuid.uuid4()

    res = MagicMock()
    res.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = res

    cached_ws = {"id": str(ws_id), "user_id": str(victim_id), "name": "Victim WS"}
    with patch("app.auth.middleware.decode_token", return_value={"sub": str(attacker_id), "email": "a@x.com"}), \
         patch("app.routers.workspaces.cache.get", new_callable=AsyncMock, return_value=cached_ws) as mock_cache_get:
        resp = client.get(f"/workspaces/{ws_id}", headers={"Authorization": "Bearer fake"})

    assert resp.status_code == status.HTTP_404_NOT_FOUND
    mock_cache_get.assert_not_called()


# ─── Avatar Upload XSS / Spoofing Hardening ──────────────────────────────────


def test_upload_avatar_rejects_svg_xss(client):
    user_id = uuid.uuid4()
    with patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "u@x.com"}):
        files = {"file": ("evil.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml")}
        resp = client.post("/users/me/avatar", files=files, headers={"Authorization": "Bearer fake"})
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "SVG" in resp.json()["detail"]


def test_upload_avatar_rejects_spoofed_magic_bytes(client):
    user_id = uuid.uuid4()
    with patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "u@x.com"}):
        files = {"file": ("evil.png", b"<script>alert(1)</script>", "image/png")}
        resp = client.post("/users/me/avatar", files=files, headers={"Authorization": "Bearer fake"})
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    assert "do not match" in resp.json()["detail"]


def test_image_signature_validator():
    assert _has_valid_image_signature(b"\x89PNG\r\n\x1a\nrest", "image/png") is True
    assert _has_valid_image_signature(b"\xff\xd8\xff\xe0rest", "image/jpeg") is True
    assert _has_valid_image_signature(b"GIF89arest", "image/gif") is True
    assert _has_valid_image_signature(b"RIFF1234WEBPrest", "image/webp") is True
    assert _has_valid_image_signature(b"<svg/>", "image/svg+xml") is False


def test_update_profile_duplicate_username_returns_409(client, mock_db):
    user_id = uuid.uuid4()
    mock_user = MagicMock()
    mock_user.id = user_id

    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_user
    dup_res = MagicMock()
    dup_res.scalar_one_or_none.return_value = uuid.uuid4()
    mock_db.execute.side_effect = [user_res, dup_res]

    with patch("app.auth.middleware.decode_token", return_value={"sub": str(user_id), "email": "u@x.com"}):
        resp = client.patch(
            "/users/me",
            json={"username": "taken_name"},
            headers={"Authorization": "Bearer fake"},
        )
    assert resp.status_code == status.HTTP_409_CONFLICT


# ─── Filename Sanitization & Expiry Fixes ────────────────────────────────────


def test_sanitize_filename_strips_traversal_and_crlf():
    assert _sanitize_filename("../../etc/passwd") == "passwd"
    assert _sanitize_filename("report\r\nX-Injected: 1.pdf") == "report__X-Injected_ 1.pdf"
    assert _sanitize_filename('quote"name.txt') == "quote_name.txt"
    assert _sanitize_filename("..") == "document"


@pytest.mark.asyncio
async def test_expiry_warning_uses_uuid_without_name_error():
    mock_db = AsyncMock()
    doc = MagicMock()
    doc.id = uuid.uuid4()
    doc.user_id = uuid.uuid4()
    doc.filename = "contract.pdf"
    doc.uploaded_at = datetime.now(UTC) - timedelta(days=6)
    doc.expiry_at = datetime.now(UTC) + timedelta(hours=12)

    docs_res = MagicMock()
    docs_res.scalars.return_value.all.return_value = [doc]
    existing_res = MagicMock()
    existing_res.scalars.return_value.first.return_value = None
    mock_db.execute.side_effect = [docs_res, existing_res, MagicMock()]

    await check_expiry_warnings(mock_db)
    mock_db.commit.assert_called_once()


@pytest.mark.asyncio
async def test_expiry_purges_s3_index_prefix_and_semantic_cache():
    mock_db = AsyncMock()
    doc = MagicMock()
    doc.id = uuid.uuid4()
    doc.user_id = uuid.uuid4()
    doc.filename = "old.pdf"
    doc.r2_key = f"{doc.user_id}/{doc.id}/old.pdf"
    doc.expiry_at = datetime.now(UTC) - timedelta(hours=1)
    doc.status = "completed"

    docs_res = MagicMock()
    docs_res.scalars.return_value.all.return_value = [doc]
    mock_db.execute.return_value = docs_res

    with patch("app.expiry.service.delete_file") as mock_del_file, \
         patch("app.expiry.service.delete_prefix") as mock_del_prefix, \
         patch("app.expiry.service.semantic_cache.invalidate_document", new_callable=AsyncMock) as mock_inv:
        await check_document_expirations(mock_db)

    mock_del_file.assert_called_once_with(doc.r2_key)
    mock_del_prefix.assert_called_once_with(f"indices/{doc.user_id}/{doc.id}/")
    mock_inv.assert_called_once_with(str(doc.id))
    assert doc.status == "expired"
