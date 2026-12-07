"""OOXML 패키지(ZIP 안에 XML 부분과 관계 파일이 든 문서) 공통 도우미.

Word(DOCX)와 PowerPoint(PPTX)는 같은 패키지 형식을 쓴다. ZIP 항목 읽기·쓰기, XML 읽기·쓰기, 관계(``.rels``)의
대상 찾기처럼 형식과 상관없는 부분을 여기에 둔다. 형식별 내용(문단, 슬라이드)은 ``docx.py``·``pptx.py`` 가 다룬다.

목표는 **바꾼 부분 말고는 아무것도 달라지지 않는 것**이다. 그래서 저장할 때 고친 부분만 다시 쓰고, 나머지 ZIP
항목은 원래 바이트를 그대로 복사하며, 항목의 순서·이름·날짜·압축 방식도 원본을 따른다.

오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다. DB 와 저장소를 모르는 순수 함수다.
"""

import io
import re
import zipfile
from collections.abc import Collection, Mapping, Sequence

from lxml import etree

from app.documents.editing.text import EditError

PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
"""관계 파일(``.rels``)의 네임스페이스."""
REL_BASE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
"""관계 종류(``Type``)의 공통 앞부분 (예: ``…/relationships/image``)."""
CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
"""``[Content_Types].xml`` 의 네임스페이스."""
REL_OFFICE_DOCUMENT = REL_BASE + "officeDocument"
"""패키지 관계(``_rels/.rels``)에서 본문 부분(``word/document.xml``, ``ppt/presentation.xml``)을 가리키는 종류."""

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


def resolve(base: str, target: str) -> str:
    """관계(rels)의 대상 경로를 ZIP 항목 이름으로 바꾼다.

    Args:
        base: 관계를 가진 부분의 ZIP 항목 이름 (패키지 관계면 ``""``).
        target: 관계의 ``Target`` (상대 경로이거나 ``/`` 로 시작하는 절대 경로).

    Returns:
        ZIP 항목 이름 (예: ``ppt/slides/slide3.xml``).
    """
    if target.startswith("/"):
        return target.lstrip("/")
    folder = base.rsplit("/", 1)[0] if "/" in base else ""
    parts = [p for p in folder.split("/") if p]
    for piece in target.split("/"):
        if piece == "..":
            if parts:
                parts.pop()
        elif piece and piece != ".":
            parts.append(piece)
    return "/".join(parts)


def rels_name(part: str) -> str:
    """부분의 관계 파일 이름 (예: ``ppt/slides/_rels/slide1.xml.rels``)."""
    folder, _, name = part.rpartition("/")
    return f"{folder}/_rels/{name}.rels" if folder else f"_rels/{name}.rels"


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


def has_macros(contents: Mapping[str, bytes]) -> bool:
    """매크로가 든 문서(``.docm``·``.pptm``)인지. 이런 문서는 안전을 위해 고치지 않는다."""
    content_types = contents.get("[Content_Types].xml", b"")
    return b"macroEnabled" in content_types or any(
        name.endswith("vbaProject.bin") for name in contents
    )


def main_part(contents: Mapping[str, bytes], noun: str) -> str | None:
    """패키지 관계(``_rels/.rels``)가 가리키는 본문 부분. 찾지 못하면 ``None``.

    Args:
        contents: ZIP 항목 이름 → 내용.
        noun: 오류 메시지에 쓸 형식 이름.

    Returns:
        본문 부분의 ZIP 항목 이름 (예: ``ppt/presentation.xml``).
    """
    rels = contents.get("_rels/.rels")
    if rels is None:
        return None
    for rel in parse_xml(rels, noun).iter(f"{{{PKG_REL}}}Relationship"):
        if rel.get("Type") == REL_OFFICE_DOCUMENT:
            name = resolve("", rel.get("Target", ""))
            if name in contents:
                return name
    return None


def relationships(
    part: str, contents: Mapping[str, bytes], noun: str
) -> dict[str, tuple[str, str]]:
    """부분의 관계 ``{rId: (종류, ZIP 항목 이름)}``. 외부 링크는 뺀다.

    종류는 공통 앞부분(``REL_BASE``)을 뗀 이름이다 (예: ``"slideLayout"``, ``"notesSlide"``).
    앞부분이 다른 종류(마이크로소프트 확장)는 전체 주소 그대로다.

    Args:
        part: 부분의 ZIP 항목 이름.
        contents: ZIP 항목 이름 → 내용.
        noun: 오류 메시지에 쓸 형식 이름.

    Returns:
        관계 ID → (종류, 대상 ZIP 항목 이름). 관계 파일이 없으면 빈 사전.
    """
    rels = contents.get(rels_name(part))
    if rels is None:
        return {}
    result = {}
    for rel in parse_xml(rels, noun).iter(f"{{{PKG_REL}}}Relationship"):
        if rel.get("TargetMode") == "External":
            continue
        kind = rel.get("Type", "").removeprefix(REL_BASE)
        result[rel.get("Id", "")] = (kind, resolve(part, rel.get("Target", "")))
    return result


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


# --- 구조 검사 -------------------------------------------------------------------------------------

_MARKER = re.compile(rb"\sokdoit-[\w-]+=")
"""수정하는 동안 우리가 다는 임시 속성 (``okdoit-paragraph="3"`` 등). 저장한 파일에 남으면 안 된다."""


def package_problems(contents: Mapping[str, bytes]) -> set[str]:
    """형식과 상관없는 패키지 구조 문제를 찾는다.

    - XML 부분(``.xml``·``.rels``)이 모두 읽히는지.
    - 내부 관계의 대상 파일이 있는지.
    - 모든 부분이 ``[Content_Types].xml`` 에 등록됐는지. XML 부분은 이름(Override)으로, 나머지는 확장자로도
      된다 (``customXml/`` 아래는 확장자로 된다).
    - 우리가 단 임시 속성(``okdoit-…``)이 남지 않았는지.

    문제는 같은 문제면 늘 같은 글자로 쓴다 (원본과 비교해 새로 생긴 문제만 고르기 위해).

    Args:
        contents: ZIP 항목 이름 → 내용.

    Returns:
        문제 설명 (영어).
    """
    problems: set[str] = set()
    roots: dict[str, etree._Element] = {}
    for name, data in contents.items():
        if name.endswith((".xml", ".rels")):
            try:
                roots[name] = parse_xml(data)
            except EditError:
                problems.add(f"{name} is not well-formed XML")
                continue
            if _MARKER.search(data):
                problems.add(f"{name} still has a temporary editing attribute (okdoit-…)")
    for name, root in roots.items():
        if not name.endswith(".rels"):
            continue
        folder, _, file = name.rpartition("_rels/")
        source = folder + file.removesuffix(".rels")
        for rel in root.iter(f"{{{PKG_REL}}}Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            target = resolve(source, rel.get("Target", ""))
            if target not in contents:
                problems.add(f"{name} {rel.get('Id', '')} points to a missing part {target}")
    types = roots.get("[Content_Types].xml")
    if types is None:
        problems.add("[Content_Types].xml is missing")
        return problems
    defaults = {
        (d.get("Extension") or "").lower() for d in types.iter(f"{{{CONTENT_TYPES}}}Default")
    }
    overrides = {
        (o.get("PartName") or "").lstrip("/") for o in types.iter(f"{{{CONTENT_TYPES}}}Override")
    }
    for name in contents:
        if name == "[Content_Types].xml" or name.endswith("/"):
            continue
        if name in overrides:
            continue
        extension = name.rpartition(".")[2].lower() if "." in name.rpartition("/")[2] else ""
        if extension == "xml" and not name.startswith("customXml/"):
            # XML 부분은 종류(슬라이드, 노트…)마다 내용 형식이 달라서 이름으로 등록해야 한다.
            # 확장자 기본값(보통 application/xml)으로는 PowerPoint·Word 가 무엇인지 모른다.
            problems.add(f"{name} has no content type in [Content_Types].xml")
        elif extension not in defaults:
            problems.add(f"{name} has no content type in [Content_Types].xml")
    for name in overrides:
        if name not in contents:
            problems.add(f"[Content_Types].xml lists a missing part {name}")
    return problems
