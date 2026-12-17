"""ZIP 안에 XML 이 든 문서 패키지(DOCX·PPTX·HWPX)의 공통 도우미.

ZIP 항목 읽기·쓰기와 XML 읽기·쓰기처럼 형식과 상관없는 부분을 여기에 둔다. OOXML(DOCX·PPTX)의 관계 파일과
``[Content_Types].xml`` 은 ``ooxml.py``, 한글(HWPX)의 ``content.hpf`` 는 ``hwpx.py`` 가 다룬다.

목표는 **바꾼 부분 말고는 아무것도 달라지지 않는 것**이다. 그래서 저장할 때 고친 부분만 다시 쓰고, 나머지 ZIP
항목은 원래 바이트를 그대로 복사하며, 항목의 순서·이름·날짜·압축 방식도 원본을 따른다. HWPX 의 ``mimetype``
(첫 항목, 무압축) 규칙도 이 덕분에 저절로 지켜진다.

오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다. DB 와 저장소를 모르는 순수 함수다.
"""

import io
import re
import zipfile
from collections.abc import Collection, Mapping, Sequence

from lxml import etree

from app.documents.editing.text import EditError

NEW_DECLARATION = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
"""새로 만드는 XML 부분의 선언."""

_DECLARATION = re.compile(rb"^\s*<\?xml[^>]*\?>\s*")

Entries = list[tuple[zipfile.ZipInfo, bytes]]
"""ZIP 항목과 (압축을 푼) 내용, 원래 순서대로."""


def damaged(noun: str) -> EditError:
    """파일이 깨졌다는 오류 (``noun``: ``"Word document"`` 처럼 형식을 나타내는 말)."""
    return EditError(f"This {noun} is damaged and cannot be edited.")


def parse_xml(data: bytes, noun: str = "document") -> etree._Element:
    """ZIP 항목의 XML 을 안전하게(외부 엔티티·네트워크 없이) 읽는다.

    Args:
        data: XML 바이트.
        noun: 오류 메시지에 쓸 형식 이름 (예: ``"Word document"``).

    Returns:
        루트 요소.

    Raises:
        EditError: XML 이 깨졌을 때.
    """
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, huge_tree=False, remove_blank_text=False
    )
    try:
        return etree.fromstring(data, parser)
    except etree.XMLSyntaxError as exc:
        raise damaged(noun) from exc


def serialize(root: etree._Element, original: bytes) -> bytes:
    """XML 을 원본의 선언(``<?xml … standalone="yes"?>``)을 그대로 붙여 쓴다.

    Args:
        root: 쓸 XML.
        original: 원래 바이트 (선언을 가져온다). 선언이 없으면 붙이지 않는다.

    Returns:
        XML 바이트.
    """
    match = _DECLARATION.match(original)
    head = match.group(0) if match else b""
    return head + etree.tostring(root, encoding="UTF-8", xml_declaration=False)


def read_entries(data: bytes, noun: str) -> Entries:
    """파일 내용을 ZIP 으로 열어 모든 항목을 원래 순서대로 읽는다.

    압축 폭탄 검사는 업로드 때(``formats.detect``) 이미 거쳤다.

    Args:
        data: 파일 내용.
        noun: 오류 메시지에 쓸 형식 이름.

    Returns:
        ZIP 항목과 내용.

    Raises:
        EditError: ZIP 이 깨졌을 때.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            return [(info, zf.read(info)) for info in zf.infolist()]
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError) as exc:
        raise damaged(noun) from exc


def write_entries(
    entries: Entries,
    *,
    changed: Mapping[str, bytes],
    removed: Collection[str] = (),
    added: Sequence[tuple[str, bytes]] = (),
) -> bytes:
    """ZIP 파일을 다시 쓴다. 고친 항목만 바꾸고 나머지는 원래 바이트 그대로 복사한다.

    원래 항목은 원본의 순서·이름·날짜·압축 방식을 따르고, 새 항목은 그 뒤에 압축해서 붙인다.

    Args:
        entries: 원래 ZIP 항목과 내용 (``read_entries``).
        changed: 내용을 바꿀 원래 항목 이름 → 새 내용.
        removed: 뺄 원래 항목 이름.
        added: 새로 붙일 ``(이름, 내용)``, 붙일 순서대로.

    Returns:
        새 파일 내용.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for info, data in entries:
            if info.filename in removed:
                continue
            zf.writestr(info, changed.get(info.filename, data), compress_type=info.compress_type)
        for name, data in added:
            zf.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


MARKER = re.compile(rb"\sokdoit-[\w-]+=")
"""수정하는 동안 우리가 다는 임시 속성 (``okdoit-paragraph="3"`` 등). 저장한 파일에 남으면 안 된다."""
