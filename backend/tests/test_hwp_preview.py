from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.routers import documents
from app.core.storage import ObjectNotFoundError


@pytest.mark.parametrize("kind", ["hwp", "hwpx"])
async def test_preview_renders_selected_version_once(monkeypatch, kind):
    doc = SimpleNamespace(
        id=uuid4(),
        kind=kind,
        project_id=None,
        storage_key="documents/version",
        created_at=datetime.now(UTC),
    )
    objects = {doc.storage_key: b"version bytes"}

    async def read(key):
        if key not in objects:
            raise ObjectNotFoundError(key)
        return objects[key]

    async def write(key, data, mime):
        assert mime == "application/pdf"
        objects[key] = data

    monkeypatch.setattr(documents, "_load", AsyncMock(return_value=(doc, None)))
    monkeypatch.setattr(documents, "_storage_or_503", lambda: SimpleNamespace(get=read, put=write))
    render = Mock(return_value=b"%PDF-result")
    monkeypatch.setattr(documents.preview, "render_pdf", render)
    for _ in range(2):
        response = await documents.preview_document(doc.id, AsyncMock(), Mock())
        assert response.media_type == "application/pdf"
        assert response.body == b"%PDF-result"
    render.assert_called_once_with(b"version bytes", kind)
    doc.created_at -= timedelta(days=documents.get_settings().attachment_retention_days + 1)
    with pytest.raises(HTTPException) as exc:
        await documents.preview_document(doc.id, AsyncMock(), Mock())
    assert exc.value.status_code == 410
