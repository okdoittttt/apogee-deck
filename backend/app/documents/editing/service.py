"""수정본·새 문서 만들기.

- 수정본: 원본 확인 → 원본 바이트 읽기 → 수정 적용·검사 → 수정본 저장 → 문서 행 추가.
- 새 문서: 이름·내용 검사 → 저장 → 문서 행 추가 (``create_new_document``).

수정본과 새 문서는 ``documents`` 의 새 행이다 (``created_by == "agent"``). 아래 설명은 둘 다 같다.
수정본은 원본과 같은 대화에 속하고 어느 메시지에도 붙지 않으며
(``message_id`` 가 ``None``), 원본은 바꾸지 않는다. 그래서 읽기(``read_document``)·다운로드·대화 삭제·
보관 기간 정리가 원본과 똑같이 동작한다.

텍스트 형식은 파싱이 글자 그대로라서 따로 파싱하지 않고 바로 ``ready`` 로 기록한다. 그래서 수정이 끝나자마자
다음 ``read_document`` 가 새 내용을 읽는다. DOCX 수정본은 본문(``content``)이 파싱 결과(Markdown, 그림 OCR)라서
업로드와 같은 파싱을 돌리고, 시간 제한 안에서 끝나기를 기다린다. 넘기면 수정본은 저장한 채 ``processing`` 으로
두고 파싱은 백그라운드에서 이어진다.

오류(``EditError``)의 메시지는 에이전트에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import asyncio
import csv
import hashlib
import io
import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.storage import ObjectNotFoundError, ObjectStorage
from app.documents import service as documents
from app.documents.editing import hwp, text
from app.documents.editing.docx import DEFAULT_AUTHOR, DocxDocument
from app.documents.editing.docx_create import build_docx
from app.documents.editing.docx_objects import ImageData
from app.documents.editing.hwpx import MARK_FORMAT, HwpxDocument
from app.documents.editing.pptx import PptxDocument
from app.documents.editing.pptx_create import SlideContent, Table, TableSource, build_presentation
from app.documents.editing.text import Change, Edit, EditError, TextShape
from app.documents.formats import MIME_TYPES, DocumentKind, safe_filename
from app.documents.service import storage_key
from app.models import Conversation, Document, DocumentElement

logger = logging.getLogger(__name__)

TEXT_KINDS = frozenset({DocumentKind.TXT, DocumentKind.MD, DocumentKind.CSV})
"""글자 그대로 고치는 텍스트 형식."""

EDITABLE_KINDS = TEXT_KINDS | {
    DocumentKind.DOCX,
    DocumentKind.PPTX,
    DocumentKind.HWPX,
    DocumentKind.HWP,
}
"""지금 고칠 수 있는 형식."""

NEW_DOCUMENT_KINDS = {
    "txt": DocumentKind.TXT,
    "md": DocumentKind.MD,
    "markdown": DocumentKind.MD,
    "csv": DocumentKind.CSV,
    "docx": DocumentKind.DOCX,
}
"""새로 만들 수 있는 확장자 → 형식."""

FILENAME_LIMIT = 255
"""파일 이름의 최대 글자 수 (``documents.filename`` 의 길이)."""

_REVISION_SUFFIX = re.compile(r"\s*\(수정 \d+\)$")
"""수정본 이름 끝에 붙는 `` (수정 N)``. 수정본을 다시 고칠 때 떼고 새 번호를 붙인다."""


@dataclass(frozen=True)
class Revision:
    """만든 수정본.

    Attributes:
        id: 수정본 문서 ID.
        filename: 수정본 파일 이름 (예: ``"보고서 (수정 2).md"``).
        revision: 버전 번호 (원본 1, 고칠 때마다 1씩 커진다).
        source_document_id: 수정본을 만든 직전 문서 ID.
        kind: 문서 형식 (원본과 같다).
        size_bytes: 수정본 크기.
        changes: 바뀐 곳 요약 (수정 순서대로). DOCX 면 ``line`` 이 문단 번호다.
        status: 수정본 상태. 텍스트 형식은 늘 ``ready``. DOCX 는 파싱을 기다린 결과
            (``ready`` | ``processing`` 시간 안에 못 끝남 | ``failed``).
        failures: 적용하지 못한 수정의 이유 (영어, 수정 순서대로). 나머지 수정만 수정본에 들어갔다.
        tracked: 변경 내용 추적으로 남겼는지 (DOCX). 사용자가 Word 에서 하나씩 수락·거절할 수 있다.
        author: 추적 기록·메모의 작성자 (DOCX).
        notes: 결과에 덧붙일 설명 (영어, 예: 옛 한글 형식에서 HWPX 로 바꿨다는 것).
    """

    id: uuid.UUID
    filename: str
    revision: int
    source_document_id: uuid.UUID
    kind: str
    size_bytes: int
    changes: list[Change]
    status: str = "ready"
    failures: list[str] = field(default_factory=list)
    tracked: bool = False
    author: str = ""
    notes: list[str] = field(default_factory=list)


def revision_filename(filename: str, revision: int) -> str:
    """수정본 파일 이름을 만든다.

    이름 끝의 `` (수정 N)`` 은 떼고 새 번호를 붙인다 (``"보고서 (수정 2).md"`` → ``"보고서 (수정 3).md"``).
    확장자는 그대로 두고, 길면 이름 부분을 줄여 ``FILENAME_LIMIT`` 안에 맞춘다.

    Args:
        filename: 직전 문서의 파일 이름.
        revision: 새 버전 번호.

    Returns:
        수정본 파일 이름.
    """
    stem, dot, ext = filename.rpartition(".")
    if not dot or not stem:  # 확장자가 없거나 ".env" 처럼 점으로 시작하는 이름
        stem, ext = filename, ""
    suffix = f" (수정 {revision})" + (f".{ext}" if ext else "")
    stem = _REVISION_SUFFIX.sub("", stem)
    return stem[: max(FILENAME_LIMIT - len(suffix), 1)] + suffix


def hwpx_filename(filename: str) -> str:
    """옛 한글 형식(``.hwp``) 이름을 HWPX 이름으로 (``"지침 (수정 2).hwp"`` → ``"지침 (수정 2).hwpx"``)."""
    stem, dot, ext = filename.rpartition(".")
    if dot and stem and ext.lower() == "hwp":
        return f"{stem}.hwpx"
    return f"{filename}.hwpx"


def hwp_note(lost: Sequence[str]) -> str:
    """HWP 를 HWPX 로 바꿔 고쳤다는 결과 설명 (영어). 변환에서 빠진 것이 있으면 함께 알린다."""
    note = (
        "The original was in the older Hangul format (HWP): it was converted to HWPX, so this "
        "version and later ones are .hwpx files. Tell the user that Hangul opens them the same "
        "way"
    )
    if lost:
        note += (
            f", and that the conversion left out {', '.join(lost)}: ask them to check those in "
            "Hangul"
        )
    return note + "."


_IMAGE_REF = re.compile(
    r"img:\s*\{?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.IGNORECASE
)
"""수정·Markdown 안의 프로젝트 그림 이름 (``img:<그림 요소 id>``)."""


def image_refs(edits: Sequence[Edit], markdown: str = "") -> set[uuid.UUID]:
    """수정이 넣으려는 프로젝트 그림의 요소 ID.

    Args:
        edits: 수정들 (``insert_image`` 의 ``image``, ``edit_image`` 의 ``target``,
            ``insert_markdown`` 의 ``new_text`` 안 그림 주소를 본다).
        markdown: 새로 만들 문서의 Markdown (``create_document``).

    Returns:
        그림 요소 ID.
    """
    values = [markdown]
    for edit in edits:
        values += [edit.image or "", edit.target or ""]
        if edit.op == "insert_markdown":
            values.append(edit.new_text)
    return {uuid.UUID(m.group(1)) for value in values for m in _IMAGE_REF.finditer(value)}


def picture_file(data: bytes) -> ImageData | None:
    """저장된 그림을 Word 에 넣을 파일로. PNG·JPEG·GIF 는 그대로, 그 밖(WebP 등)은 PNG 로 바꾼다.

    2019 이전 Word 는 WebP 를 보여 주지 못한다 (설계 기록 16.12 결정 2).

    Args:
        data: 그림 파일 내용.

    Returns:
        넣을 그림 파일. 그림으로 읽을 수 없으면 ``None``.
    """
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            kind = (image.format or "").lower()
            width, height = image.size
            if kind in ("png", "jpeg", "gif"):
                return ImageData(data, kind, width, height)
            alpha = "A" in image.getbands() or "transparency" in image.info
            converted = image.convert("RGBA" if alpha else "RGB")
            buffer = io.BytesIO()
            converted.save(buffer, "PNG")
            return ImageData(buffer.getvalue(), "png", width, height)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None


async def project_images(
    session: AsyncSession,
    storage: ObjectStorage,
    project_id: uuid.UUID | None,
    ids: set[uuid.UUID],
) -> dict[str, ImageData]:
    """프로젝트 문서의 그림 요소를 Word 에 넣을 파일로 읽는다.

    그 프로젝트에 속한 문서의 그림만 읽는다. 모델이 다른 프로젝트의 그림 id 를 주면 찾지 못한 것으로 본다.

    Args:
        session: DB 세션.
        storage: 저장소.
        project_id: 대화가 속한 프로젝트 ID (서버가 정한 값). 없으면 빈 사전.
        ids: 읽을 그림 요소 ID.

    Returns:
        ``{"img:<요소 id>": 그림 파일}``. 찾지 못했거나 읽을 수 없는 그림은 빠진다.
    """
    if project_id is None or not ids:
        return {}
    rows = await session.execute(
        select(DocumentElement.id, DocumentElement.image_key)
        .join(Document, Document.id == DocumentElement.document_id)
        .where(
            DocumentElement.id.in_(ids),
            DocumentElement.kind == "image",
            DocumentElement.image_key.is_not(None),
            Document.project_id == project_id,
        )
    )
    found: dict[str, ImageData] = {}
    for element_id, key in rows.all():
        try:
            data = await storage.get(key)
        except ObjectNotFoundError:
            continue
        picture = await asyncio.to_thread(picture_file, data)
        if picture is not None:
            found[f"img:{element_id}"] = picture
    return found


def _parse_id(value: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(value.strip())
    except (ValueError, AttributeError):
        return None


def _not_found(document_id: str) -> EditError:
    # 다른 대화·프로젝트의 문서도 같은 말로 답한다 (있는지 없는지 숨긴다).
    return EditError(
        f"No editable document with id {document_id!r} in this conversation. Use a document_id "
        "from the attachment list or from a previous edit result."
    )


@dataclass(frozen=True)
class EditableText:
    r"""고칠 텍스트 문서(TXT·MD·CSV)와 그 원본에서 만든 글자.

    Attributes:
        source: 고칠 문서 행 (본문 ``content`` 는 읽지 않았다).
        text: 원본 바이트에서 만든 ``\n`` 기준 글자 (``documents.content`` 와 같은 글자).
        shape: 원본 형태 (BOM, 줄바꿈). 수정본을 저장할 때 되돌린다.
    """

    source: Document
    text: str
    shape: TextShape


@dataclass(frozen=True)
class EditableDocx:
    """고칠 DOCX 문서와 그 원본을 연 것.

    Attributes:
        source: 고칠 문서 행 (본문 ``content`` 는 읽지 않았다).
        document: 원본 바이트로 연 DOCX.
    """

    source: Document
    document: DocxDocument


@dataclass(frozen=True)
class EditablePptx:
    """고칠 PPTX 발표자료와 그 원본을 연 것.

    Attributes:
        source: 고칠 문서 행 (본문 ``content`` 는 읽지 않았다).
        document: 원본 바이트로 연 PPTX.
    """

    source: Document
    document: PptxDocument


@dataclass(frozen=True)
class EditableHwpx:
    """고칠 한글(HWPX) 문서와 그 원본을 연 것.

    Attributes:
        source: 고칠 문서 행 (본문 ``content`` 는 읽지 않았다).
        document: 원본 바이트로 연 HWPX. 원본이 옛 한글 형식(HWP)이면 HWPX 로 바꾼 것.
        converted: 원본이 HWP 라서 HWPX 로 바꿨는지. 수정본은 ``.hwpx`` 로 저장한다.
        lost: HWP 를 바꿀 때 빠진 것 (영어 이름).
    """

    source: Document
    document: HwpxDocument
    converted: bool = False
    lost: tuple[str, ...] = ()


Editable = EditableText | EditableDocx | EditablePptx | EditableHwpx
"""``load_editable`` 이 여는 문서."""


async def load_editable(
    session: AsyncSession,
    storage: ObjectStorage,
    *,
    document_id: str,
    conversation_id: str,
) -> Editable:
    """고칠 문서를 확인하고 원본 바이트를 형식에 맞게 연다.

    지금 대화에 붙은 문서(이전 수정본 포함)만 고칠 수 있다. 프로젝트 문서는 아직 고치지 않는다.
    보기 도구와 수정 도구가 같은 확인을 거치도록 둘 다 이 함수를 쓴다.

    업로드한 문서는 파싱이 끝나(``ready``) 있어야 한다 (파싱이 실패한 파일은 암호·손상 등 열 수 없는 경우가
    많다). 에이전트가 만든 수정본은 원본을 우리가 만들었으므로 파싱이 아직이거나 실패해도 고칠 수 있다.

    Args:
        session: DB 세션.
        storage: 첨부 저장소.
        document_id: 고칠 문서 ID (모델이 넘긴 값).
        conversation_id: 지금 대화 ID (서버가 정한 값).

    Returns:
        텍스트 형식이면 ``EditableText``, DOCX 면 ``EditableDocx``, PPTX 면 ``EditablePptx``,
        HWPX·HWP 면 ``EditableHwpx`` (HWP 는 HWPX 로 바꿔서 연다).

    Raises:
        EditError: 문서가 없거나 다른 대화·프로젝트의 문서일 때, 고칠 수 없는 형식이거나 준비되지
            않았을 때, 원본이 저장소에서 지워졌을 때, 원본을 열 수 없을 때 (텍스트: 줄바꿈이 섞였거나
            UTF-8 이 아님, DOCX·PPTX: 손상·매크로, HWPX: 손상·암호, HWP: 손상·암호·배포용·변환 실패).
    """
    doc_id, conv_id = _parse_id(document_id), _parse_id(conversation_id)
    if doc_id is None or conv_id is None:
        raise _not_found(document_id)
    source = await session.scalar(
        select(Document)
        .options(defer(Document.content))
        .where(
            Document.id == doc_id,
            Document.conversation_id == conv_id,
            Document.project_id.is_(None),
        )
    )
    if source is None:
        raise _not_found(document_id)
    if source.kind == DocumentKind.HWPML:
        raise EditError(
            "Hangul documents saved as XML (HWPML) cannot be edited. Ask the user to open the "
            "file in Hangul, save it as HWPX (File > Save As > .hwpx) and attach that file "
            "instead."
        )
    if source.kind not in EDITABLE_KINDS:
        raise EditError(
            f"Editing {source.kind.upper()} documents is not supported yet. Only TXT, MD, CSV, "
            "Word (DOCX), PowerPoint (PPTX) and Hangul (HWPX, HWP) documents can be edited."
        )
    if source.status != "ready" and source.created_by != "agent":
        raise EditError(
            "This document is not ready (it is still being processed or failed to process). "
            "Try again after it is ready."
        )
    try:
        data = await storage.get(source.storage_key)
    except ObjectNotFoundError as exc:
        raise EditError(
            "The original file of this document is no longer stored (it may have expired), so "
            "it cannot be edited."
        ) from exc
    if source.kind == DocumentKind.DOCX:
        return EditableDocx(source, DocxDocument.from_bytes(data))
    if source.kind == DocumentKind.PPTX:
        return EditablePptx(source, PptxDocument.from_bytes(data))
    if source.kind == DocumentKind.HWPX:
        return EditableHwpx(source, HwpxDocument.from_bytes(data))
    if source.kind == DocumentKind.HWP:
        converted = await asyncio.to_thread(hwp.to_hwpx, data)
        document = HwpxDocument.from_bytes(converted.data)
        return EditableHwpx(source, document, converted=True, lost=converted.lost)
    decoded, shape = text.decode(data)
    return EditableText(source, decoded, shape)


async def latest_revision(session: AsyncSession, source: Document) -> Document | None:
    """``source`` 를 원본으로 이어진 수정본 사슬(원본 → v2 → v3)의 마지막 수정본.

    같은 대화 안에서 ``source_document_id`` 를 따라간다. 한 문서에서 수정본이 여럿 갈라졌으면 가장 최근 것을
    따른다.

    Args:
        session: DB 세션.
        source: 기준 문서.

    Returns:
        더 새 수정본. 없으면 ``None``.
    """
    latest = None
    current = source.id
    for _ in range(1000):  # 사슬이 끝없이 이어지는 일은 없지만 안전하게 끊는다
        child = await session.scalar(
            select(Document)
            .options(defer(Document.content))
            .where(
                Document.source_document_id == current,
                Document.conversation_id == source.conversation_id,
            )
            .order_by(Document.created_at.desc())
            .limit(1)
        )
        if child is None:
            break
        latest, current = child, child.id
    return latest


async def _wait_for_parse(
    session: AsyncSession, doc_id: uuid.UUID, task: asyncio.Task, wait: float
) -> str:
    """수정본 파싱을 ``wait`` 초까지 기다리고 상태를 돌려준다. 넘기면 파싱은 백그라운드에서 이어진다."""
    try:
        # shield: 시간이 지나도 파싱 작업 자체는 취소하지 않는다.
        await asyncio.wait_for(asyncio.shield(task), timeout=max(wait, 0))
    except TimeoutError:
        return "processing"
    status = await session.scalar(select(Document.status).where(Document.id == doc_id))
    return status or "processing"


async def create_revision(
    session: AsyncSession,
    storage: ObjectStorage,
    *,
    document_id: str,
    conversation_id: str,
    edits: Sequence[Edit],
    max_bytes: int,
    parse_wait: float = 0.0,
    track_changes: bool | None = None,
    author: str = DEFAULT_AUTHOR,
    project_id: uuid.UUID | None = None,
    mark_changes: bool = False,
) -> Revision:
    """문서에 수정을 적용해 수정본을 만든다. 원본은 바꾸지 않는다.

    고칠 수 있는 문서인지는 ``load_editable`` 과 같은 규칙으로 확인한다. 이 문서로 만든 더 새 수정본이 있으면
    고치지 않는다 (예전 버전을 고치면 그 뒤의 수정이 빠진 갈래가 생긴다). 수정본 원본을 저장소에 먼저 올리고
    DB 에 기록한다. 기록이 실패해서 남은 객체는 보관 기간 규칙이 지운다.

    적용할 수 없는 수정은 건너뛰고 이유를 ``Revision.failures`` 에 담는다. 하나도 적용하지 못하면 수정본을
    만들지 않고 오류를 올린다.

    텍스트 형식은 바로 ``ready`` 로 기록한다. DOCX·PPTX·HWPX 는 ``processing`` 으로 기록하고 업로드와 같은 파싱을
    시작해서 ``parse_wait`` 초까지 기다린다.

    Args:
        session: DB 세션. 이 함수가 commit 한다.
        storage: 첨부 저장소.
        document_id: 고칠 문서 ID (모델이 넘긴 값).
        conversation_id: 지금 대화 ID (서버가 정한 값).
        edits: 적용할 수정 (순서대로).
        max_bytes: 수정본의 최대 크기 (``Settings.document_max_bytes``).
        parse_wait: DOCX 수정본의 파싱을 기다릴 최대 시간(초).
        track_changes: DOCX 를 변경 내용 추적으로 고칠지. ``None`` 이면 원본에 Word 의 "변경 내용 추적" 이
            켜져 있을 때만 추적한다. 텍스트 형식에서 ``True`` 면 오류.
        author: DOCX 추적 기록·메모의 작성자.
        project_id: 대화가 속한 프로젝트 ID (서버가 정한 값). 그 프로젝트 문서의 그림(``img:<id>``)만 넣을
            수 있다.
        mark_changes: 한글(HWPX·HWP) 문서에서 바꾸거나 새로 넣은 글자를 빨간색으로 표시할지. 다른 형식에서
            ``True`` 면 오류.

    Returns:
        만든 수정본.

    Raises:
        EditError: 고칠 수 있는 문서가 아니거나(``load_editable`` 참고), 더 새 수정본이 있거나, 수정을
            하나도 적용할 수 없거나,
            CSV 가 깨지거나 문서가 비게 되거나, 수정본이 너무 클 때.
    """
    loaded = await load_editable(
        session, storage, document_id=document_id, conversation_id=conversation_id
    )
    source = loaded.source
    newer = await latest_revision(session, source)
    if newer is not None:
        raise EditError(
            f"A newer version of this document exists: {newer.filename} (document_id: "
            f"{newer.id}, revision {newer.revision}). Edit that version instead, so that earlier "
            "changes are not lost; look at it with view_document_for_edit first."
        )
    content: str | None
    tracked = False
    notes: list[str] = []
    if mark_changes and not isinstance(loaded, EditableHwpx):
        raise EditError(
            "mark_changes only works for Hangul (HWPX, HWP) documents. For Word documents use "
            "track_changes; for other files edit without it."
        )
    kind, mime_type = source.kind, source.mime_type
    filename = revision_filename(source.filename, source.revision + 1)
    if isinstance(loaded, EditableDocx):
        tracked = loaded.document.tracks_revisions if track_changes is None else track_changes
        images = await project_images(session, storage, project_id, image_refs(edits))
        changes, failures = loaded.document.apply_some(
            edits, track=tracked, author=author, images=images
        )
        if not changes:
            raise text.combine_failures(failures)
        new_data = loaded.document.to_bytes()
        content, status = None, "processing"
    elif isinstance(loaded, EditablePptx):
        if track_changes:
            raise EditError(
                "PowerPoint has no tracked changes, so this presentation cannot be edited with "
                "track_changes. Edit it without track_changes."
            )
        edits = await _resolve_slide_specs(session, storage, conversation_id, edits)
        changes, failures = loaded.document.apply_some(edits)
        if not changes:
            raise text.combine_failures(failures)
        new_data = loaded.document.to_bytes()
        if problems := loaded.document.check(new_data):
            # 우리 코드의 문제다. 깨진 파일을 사용자에게 주지 않는다.
            logger.error("PPTX 수정본 구조 검사 실패 (%s): %s", source.id, problems)
            raise EditError(
                "The edited presentation failed an internal structure check, so it was not "
                "saved. This is a problem in the editing tool, not in your edits: tell the user "
                "that this change could not be made, and do not retry the same edits."
            )
        content, status = None, "processing"
    elif isinstance(loaded, EditableHwpx):
        if track_changes:
            raise EditError(
                "Tracked changes are not available for Hangul (HWPX) documents yet. Edit this "
                "document without track_changes; to let the user see what changed, set "
                "mark_changes to color the changed text red."
            )
        changes, failures = loaded.document.apply_some(
            edits, mark=MARK_FORMAT if mark_changes else None
        )
        if not changes:
            raise text.combine_failures(failures)
        new_data = loaded.document.to_bytes()
        if mark_changes:
            notes.append(
                "The changed and new text is colored red so the user can find it (deleted text is "
                "not marked). To finish the document, the user can make it black again in Hangul, "
                "or you can with op format and color auto."
            )
        if loaded.converted:
            kind, mime_type = DocumentKind.HWPX, MIME_TYPES[DocumentKind.HWPX]
            filename = hwpx_filename(filename)
            notes.append(hwp_note(loaded.lost))
        if problems := loaded.document.check(new_data):
            # 우리 코드의 문제다. 깨진 파일을 사용자에게 주지 않는다.
            logger.error("HWPX 수정본 구조 검사 실패 (%s): %s", source.id, problems)
            raise EditError(
                "The edited document failed an internal structure check, so it was not saved. "
                "This is a problem in the editing tool, not in your edits: tell the user that "
                "this change could not be made, and do not retry the same edits."
            )
        content, status = None, "processing"
    else:
        if track_changes:
            raise EditError(
                "Tracked changes only work for Word documents. Edit this file without "
                "track_changes."
            )
        before, shape = loaded.text, loaded.shape
        content, changes, failures = text.apply_some(before, edits)
        if not changes:
            raise text.combine_failures(failures)
        if source.kind == DocumentKind.CSV:
            text.check_csv(before, content)
        new_data = text.encode(content, shape)
        status = "ready"
    if len(new_data) > max_bytes:
        raise EditError(
            f"The edited document would be {len(new_data):,} bytes, larger than the limit of "
            f"{max_bytes:,} bytes."
        )

    revision = source.revision + 1
    doc = Document(
        id=uuid.uuid4(),
        user_id=source.user_id,
        conversation_id=source.conversation_id,
        source_document_id=source.id,
        revision=revision,
        created_by="agent",
        filename=filename,
        kind=kind,
        mime_type=mime_type,
        size_bytes=len(new_data),
        sha256=hashlib.sha256(new_data).hexdigest(),
        status=status,
        content=content,
        parsed_at=datetime.now(UTC) if status == "ready" else None,
    )
    doc.storage_key = storage_key(doc.id)
    await storage.put(doc.storage_key, new_data, doc.mime_type)
    session.add(doc)
    await session.commit()
    if status == "processing":
        task = documents.schedule_parse(doc.id, new_data, doc.kind, doc.filename)
        status = await _wait_for_parse(session, doc.id, task, parse_wait)
    return Revision(
        id=doc.id,
        filename=doc.filename,
        revision=revision,
        source_document_id=source.id,
        kind=doc.kind,
        size_bytes=doc.size_bytes,
        changes=changes,
        status=status,
        failures=[str(f) for f in failures],
        tracked=tracked,
        author=author if tracked else "",
        notes=notes,
    )


@dataclass(frozen=True)
class NewDocument:
    """새로 만든 문서.

    Attributes:
        id: 문서 ID.
        filename: 파일 이름.
        kind: 문서 형식.
        size_bytes: 파일 크기.
        line_count: 줄 수 (에이전트에게 결과를 알려줄 때 쓴다). DOCX 는 본문 문단 수.
        tables: 표 수 (DOCX).
        status: 문서 상태. 텍스트 형식은 늘 ``ready``, DOCX 는 파싱을 기다린 결과.
        notes: 결과에 덧붙일 설명 (영어, DOCX 에서 넣지 못한 그림 등).
        template_id: 양식으로 쓴 문서 ID (DOCX, 없으면 ``None``).
    """

    id: uuid.UUID
    filename: str
    kind: str
    size_bytes: int
    line_count: int
    tables: int = 0
    status: str = "ready"
    notes: list[str] = field(default_factory=list)
    template_id: uuid.UUID | None = None


def new_document_shape(kind: DocumentKind) -> TextShape:
    r"""새로 만드는 문서의 파일 형태.

    줄바꿈은 ``\n`` 이다. CSV 에만 BOM 을 붙인다: Excel 은 BOM 이 없는 UTF-8 CSV 의 한글을 깨뜨려 보여준다.
    (수정본은 원본 형태를 따르므로 이 규칙을 쓰지 않는다.)

    Args:
        kind: 문서 형식.

    Returns:
        저장할 때 쓸 형태.
    """
    return TextShape(bom=kind is DocumentKind.CSV, newline="\n")


async def create_new_document(
    session: AsyncSession,
    storage: ObjectStorage,
    *,
    conversation_id: str,
    filename: str,
    content: str,
    max_bytes: int,
    parse_wait: float = 0.0,
    author: str = DEFAULT_AUTHOR,
    template_document_id: str | None = None,
    project_id: uuid.UUID | None = None,
) -> NewDocument:
    """새 문서(TXT·MD·CSV·DOCX)를 만들어 지금 대화에 붙인다.

    수정본처럼 대화에 속하고 어느 메시지에도 붙지 않는 문서로 기록한다 (``revision`` 1, 직전 문서 없음).
    그래서 받기·읽기·고치기(``edit_document``)·보관 기간 정리가 업로드한 문서와 똑같이 동작한다.
    문서의 주인은 대화의 주인이다 (받을 때 주인인지 확인한다).

    Args:
        session: DB 세션. 이 함수가 commit 한다.
        storage: 첨부 저장소.
        conversation_id: 지금 대화 ID (서버가 정한 값).
        filename: 파일 이름 (모델이 넘긴 값). 확장자로 형식을 정한다.
        content: 파일 내용. DOCX 면 Markdown 으로 읽어 Word 문서로 만든다.
        max_bytes: 최대 크기 (``Settings.document_max_bytes``).
        parse_wait: DOCX 를 파싱할 때 기다릴 최대 시간(초). 넘기면 파싱은 백그라운드에서 이어진다.
        author: DOCX 문서 속성의 만든 이.
        template_document_id: DOCX 의 양식으로 쓸 지금 대화의 DOCX (모델이 넘긴 값).
            머리글·바닥글·스타일·쪽 설정을 그대로 두고 본문만 새로 쓴다.
        project_id: 대화가 속한 프로젝트 ID (서버가 정한 값). DOCX Markdown 의 ``![설명](img:<id>)`` 은 그
            프로젝트 문서의 그림만 넣는다.

    Returns:
        만든 문서.

    Raises:
        EditError: 확장자가 없거나 지원하지 않을 때, 내용이 비었거나 NUL 글자가 있을 때, CSV 가 올바른
            표가 아닐 때, 너무 클 때, 대화를 찾을 수 없을 때, 양식이 지금 대화의 DOCX 가 아니거나
            DOCX 가 아닌 파일에 양식을 줬을 때.
    """
    name = safe_filename(filename)
    stem, dot, ext = name.rpartition(".")
    kind = NEW_DOCUMENT_KINDS.get(ext.lower()) if dot and stem else None
    if dot and stem and ext.lower() == "pptx":
        raise EditError("To create a PowerPoint presentation, use create_presentation.")
    if kind is None:
        raise EditError(
            f"Cannot create {name!r}: the filename must end with .docx, .txt, .md or .csv "
            "(other formats cannot be created yet)."
        )
    if template_document_id and kind is not DocumentKind.DOCX:
        raise EditError("template_document_id only works when creating a .docx file.")
    body = content.replace("\r\n", "\n")
    if not body.strip():
        raise EditError("The content is empty. Write the full text of the document.")
    if "\x00" in body:
        raise EditError("The content contains NUL characters, which text files cannot have.")
    template_id: uuid.UUID | None = None
    created = None
    if kind is DocumentKind.DOCX:
        template = None
        if template_document_id:
            loaded = await load_editable(
                session, storage, document_id=template_document_id, conversation_id=conversation_id
            )
            if not isinstance(loaded, EditableDocx):
                raise EditError("The template must be a Word (DOCX) document.")
            template, template_id = loaded.document.to_bytes(), loaded.source.id
        images = await project_images(session, storage, project_id, image_refs([], body))
        created = build_docx(body, author=author, template=template, images=images)
        data = created.data
    else:
        if kind is DocumentKind.CSV:
            text.check_new_csv(body)
        data = text.encode(body, new_document_shape(kind))
    doc = await _store_new_document(
        session,
        storage,
        conversation_id=conversation_id,
        filename=name,
        kind=kind,
        data=data,
        max_bytes=max_bytes,
        content=body if created is None else None,
    )
    if created is None:
        lines = body.count("\n") + (0 if body.endswith("\n") else 1)
        return NewDocument(doc.id, doc.filename, doc.kind, doc.size_bytes, lines)
    task = documents.schedule_parse(doc.id, data, doc.kind, doc.filename)
    status = await _wait_for_parse(session, doc.id, task, parse_wait)
    return NewDocument(
        doc.id,
        doc.filename,
        doc.kind,
        doc.size_bytes,
        created.paragraphs,
        tables=created.tables,
        status=status,
        notes=created.notes,
        template_id=template_id,
    )


@dataclass(frozen=True)
class NewPresentation:
    """새로 만든 발표자료.

    Attributes:
        id: 문서 ID.
        filename: 파일 이름.
        size_bytes: 파일 크기.
        slides: 슬라이드마다 한 줄 (예: ``'3 bullets "추진 일정"'``).
        status: 파싱을 기다린 결과 (``ready``·``processing``·``failed``).
        notes: 결과에 덧붙일 설명 (영어, 레이아웃 대체·표 나눔 등).
        template_id: 디자인으로 쓴 문서 ID (없으면 ``None``, 기본 템플릿).
    """

    id: uuid.UUID
    filename: str
    size_bytes: int
    slides: list[str]
    status: str
    notes: list[str] = field(default_factory=list)
    template_id: uuid.UUID | None = None


async def create_new_presentation(
    session: AsyncSession,
    storage: ObjectStorage,
    *,
    conversation_id: str,
    filename: str,
    slides: Sequence[SlideContent],
    max_bytes: int,
    parse_wait: float = 0.0,
    author: str = DEFAULT_AUTHOR,
    template_document_id: str | None = None,
) -> NewPresentation:
    """슬라이드 목록으로 새 PowerPoint 발표자료를 만들어 지금 대화에 붙인다 (설계 ``works/pptx/15-create.md``).

    표의 ``TableSource`` 는 지금 대화의 CSV 문서를 읽어 그대로 넣는다.

    Args:
        session: DB 세션. 이 함수가 commit 한다.
        storage: 첨부 저장소.
        conversation_id: 지금 대화 ID (서버가 정한 값).
        filename: 파일 이름 (모델이 넘긴 값). ``.pptx`` 가 아니면 붙인다.
        slides: 만들 슬라이드 (모델이 쓴 것).
        max_bytes: 최대 크기 (``Settings.document_max_bytes``).
        parse_wait: 파싱을 기다릴 최대 시간(초). 넘기면 파싱은 백그라운드에서 이어진다.
        author: 문서 속성의 만든 이.
        template_document_id: 디자인으로 쓸 지금 대화의 PPTX (모델이 넘긴 값). 기존 슬라이드는 지운다.

    Returns:
        만든 발표자료.

    Raises:
        EditError: 칸이 잘못됐거나 넘칠 때, 표 원본이 지금 대화의 CSV 가 아니거나 없는 열을 골랐을 때,
            템플릿이 지금 대화의 PPTX 가 아니거나 쓸 수 없을 때, 너무 클 때, 대화를 찾을 수 없을 때.
    """
    name = safe_filename(filename)
    stem, dot, _ = name.rpartition(".")
    name = safe_filename(f"{stem if dot and stem else name}.pptx")
    template: bytes | None = None
    template_id: uuid.UUID | None = None
    if template_document_id:
        loaded = await load_editable(
            session, storage, document_id=template_document_id, conversation_id=conversation_id
        )
        if not isinstance(loaded, EditablePptx):
            raise EditError("The template must be a PowerPoint (PPTX) document.")
        template, template_id = loaded.document.to_bytes(), loaded.source.id
    resolved = [
        await _resolve_table(session, storage, conversation_id, number, slide)
        for number, slide in enumerate(slides, 1)
    ]
    created = build_presentation(resolved, template=template, author=author)
    doc = await _store_new_document(
        session,
        storage,
        conversation_id=conversation_id,
        filename=name,
        kind=DocumentKind.PPTX,
        data=created.data,
        max_bytes=max_bytes,
        content=None,
    )
    task = documents.schedule_parse(doc.id, created.data, doc.kind, doc.filename)
    status = await _wait_for_parse(session, doc.id, task, parse_wait)
    return NewPresentation(
        doc.id,
        doc.filename,
        doc.size_bytes,
        created.slides,
        status,
        notes=created.notes,
        template_id=template_id,
    )


async def _resolve_slide_specs(
    session: AsyncSession, storage: ObjectStorage, conversation_id: str, edits: Sequence[Edit]
) -> list[Edit]:
    """``add_slide`` 의 ``slide_spec`` 표 ``source``(CSV)를 칸 그대로인 표로 바꾼다.

    Raises:
        EditError: CSV 문서를 읽을 수 없거나 열 이름이 없을 때 (``Edit N:`` 으로 시작).
    """
    resolved: list[Edit] = []
    for index, edit in enumerate(edits, 1):
        if edit.slide_spec is not None and isinstance(edit.slide_spec.table, TableSource):
            try:
                spec = await _resolve_table(session, storage, conversation_id, 0, edit.slide_spec)
            except EditError as exc:
                raise EditError(str(exc).replace("slide 0:", f"Edit {index}:"), index) from exc
            edit = replace(edit, slide_spec=spec)
        resolved.append(edit)
    return resolved


async def _resolve_table(
    session: AsyncSession,
    storage: ObjectStorage,
    conversation_id: str,
    number: int,
    slide: SlideContent,
) -> SlideContent:
    """슬라이드의 ``TableSource`` 를 CSV 문서의 칸 그대로인 ``Table`` 로 바꾼다. 아니면 그대로."""
    source = slide.table
    if not isinstance(source, TableSource):
        return slide
    loaded = await load_editable(
        session, storage, document_id=source.document_id, conversation_id=conversation_id
    )
    if not isinstance(loaded, EditableText) or loaded.source.kind != DocumentKind.CSV:
        raise EditError(
            f"slide {number}: table.source must be a CSV document attached to this conversation. "
            "For other data, write the table columns and rows instead."
        )
    rows = [
        row
        for row in csv.reader(io.StringIO(loaded.text, newline=""))
        if any(c.strip() for c in row)
    ]
    if not rows:
        raise EditError(f"slide {number}: the CSV document {source.document_id} is empty.")
    header = [cell.strip() for cell in rows[0]]
    picked = list(range(len(header)))
    if source.columns:
        lookup = {name.casefold(): i for i, name in enumerate(header)}
        missing = [c for c in source.columns if c.strip().casefold() not in lookup]
        if missing:
            raise EditError(
                f"slide {number}: the CSV has no column {', '.join(repr(m) for m in missing)}. "
                f"Its columns are: {', '.join(header)}."
            )
        picked = [lookup[c.strip().casefold()] for c in source.columns]
    table = Table(
        [header[i] for i in picked],
        [[row[i].strip() if i < len(row) else "" for i in picked] for row in rows[1:]],
    )
    return replace(slide, table=table)


async def _store_new_document(
    session: AsyncSession,
    storage: ObjectStorage,
    *,
    conversation_id: str,
    filename: str,
    kind: DocumentKind,
    data: bytes,
    max_bytes: int,
    content: str | None,
) -> Document:
    """새로 만든 파일을 저장하고 지금 대화에 붙인다 (``revision`` 1, 직전 문서 없음). 이 함수가 commit 한다.

    Args:
        session: DB 세션.
        storage: 첨부 저장소.
        conversation_id: 지금 대화 ID (서버가 정한 값).
        filename: 정리한 파일 이름.
        kind: 문서 형식.
        data: 파일 내용.
        max_bytes: 최대 크기.
        content: 텍스트 형식의 본문. 있으면 바로 ``ready``, 없으면(DOCX·PPTX) 파싱을 기다리는 ``processing``.

    Returns:
        저장한 문서 행.

    Raises:
        EditError: 너무 클 때, 대화를 찾을 수 없을 때.
    """
    if len(data) > max_bytes:
        raise EditError(
            f"The document would be {len(data):,} bytes, larger than the limit of "
            f"{max_bytes:,} bytes."
        )
    conv_id = _parse_id(conversation_id)
    if conv_id is None:
        raise EditError("This conversation cannot store documents.")
    owner = await session.scalar(select(Conversation.user_id).where(Conversation.id == conv_id))
    if owner is None:
        raise EditError("This conversation cannot store documents.")
    doc = Document(
        id=uuid.uuid4(),
        user_id=owner,
        conversation_id=conv_id,
        revision=1,
        created_by="agent",
        filename=filename,
        kind=kind.value,
        mime_type=MIME_TYPES[kind],
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        status="ready" if content is not None else "processing",
        content=content,
        parsed_at=datetime.now(UTC) if content is not None else None,
    )
    doc.storage_key = storage_key(doc.id)
    await storage.put(doc.storage_key, data, doc.mime_type)
    session.add(doc)
    await session.commit()
    return doc
