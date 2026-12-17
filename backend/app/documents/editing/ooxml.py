"""OOXML 패키지(ZIP 안에 XML 부분과 관계 파일이 든 문서) 공통 도우미.

Word(DOCX)와 PowerPoint(PPTX)는 같은 패키지 형식을 쓴다. 관계(``.rels``)의 대상 찾기, ``[Content_Types].xml``
검사처럼 두 형식에 공통인 부분을 여기에 둔다. 형식별 내용(문단, 슬라이드)은 ``docx.py``·``pptx.py`` 가 다룬다.

ZIP 항목 읽기·쓰기와 XML 읽기·쓰기는 한글(HWPX)도 쓰므로 ``package.py`` 에 있다. 예전 코드가 그대로 돌도록
여기서도 같은 이름으로 부를 수 있게 내보낸다.

오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다. DB 와 저장소를 모르는 순수 함수다.
"""

from collections.abc import Mapping

from lxml import etree

from app.documents.editing.package import (
    MARKER,
    NEW_DECLARATION,
    Entries,
    damaged,
    parse_xml,
    read_entries,
    serialize,
    write_entries,
)
from app.documents.editing.text import EditError

__all__ = [
    "CONTENT_TYPES",
    "NEW_DECLARATION",
    "PKG_REL",
    "REL_BASE",
    "REL_OFFICE_DOCUMENT",
    "Entries",
    "damaged",
    "has_macros",
    "main_part",
    "package_problems",
    "parse_xml",
    "read_entries",
    "relationships",
    "rels_name",
    "resolve",
    "serialize",
    "write_entries",
]
"""``package.py`` 로 옮긴 이름(ZIP·XML 도우미)도 예전처럼 ``ooxml.read_entries`` 로 부를 수 있게 내보낸다."""

PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
"""관계 파일(``.rels``)의 네임스페이스."""
REL_BASE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
"""관계 종류(``Type``)의 공통 앞부분 (예: ``…/relationships/image``)."""
CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
"""``[Content_Types].xml`` 의 네임스페이스."""
REL_OFFICE_DOCUMENT = REL_BASE + "officeDocument"
"""패키지 관계(``_rels/.rels``)에서 본문 부분(``word/document.xml``, ``ppt/presentation.xml``)을 가리키는 종류."""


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


# --- 구조 검사 -------------------------------------------------------------------------------------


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
            if MARKER.search(data):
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
