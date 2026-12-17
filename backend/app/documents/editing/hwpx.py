"""한글(HWPX) 문서를 열고, 문단 번호를 붙여 보여주고, 글자를 고친다.

설계: ``works/05.hwpx.md`` (조사 근거 ``works/hwpx/``).

- 구역(``Contents/section*.xml``) 순서는 ``content.hpf`` 의 ``spine`` 순서다. 파일 이름의 번호를 믿지 않는다.
- 문단 번호는 문서 전체에 이어 매긴다 (``[p7]``). 표는 그 표를 담은 문단 바로 뒤에 칸 순서대로 나오고, 머리글·바닥글
  문단은 모든 본문 뒤에 온다.
- 표 칸 위치는 경로로 쓴다 (``표1 2행 1열 › 표1 1행 2열``). 행·열은 파일에 적힌 칸 주소(``hp:cellAddr``)를 쓰고,
  합친 칸은 범위(``1~2행``)로 쓴다. 바깥 표 번호는 본문(또는 머리글 하나) 안에서, 중첩 표 번호는 그 칸 안에서 센다.
- 지금은 글자 바꾸기(``replace``)와 빈 문단 채우기만 한다. 문단·표 구조와 서식은 바꾸지 않는다.

글자를 고친 문단은 줄 배치 캐시(``hp:linesegarray``)를 지운다. 한글은 캐시가 없는 문단을 열 때 다시 배치한다.
캐시를 남기면 글자가 겹치거나 "손상된 문서" 로 거부되고, 구역 전체를 지우면 안 고친 쪽까지 다시 배치된다.

저장(``to_bytes``)은 고친 구역만 다시 쓰고 나머지 ZIP 항목은 원래 바이트 그대로 복사한다 (``package``).
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import posixpath
import re
from collections.abc import Hashable, Iterator, Sequence
from dataclasses import dataclass, field

from lxml import etree

from app.documents.editing import diff, package
from app.documents.editing.docx import LINE_BREAK, WALL, ParagraphView
from app.documents.editing.text import (
    Change,
    Edit,
    EditError,
    in_url,
    matches_query,
    snippets,
    targets_url,
    url_spans,
)

MIMETYPE = b"application/hwp+zip"
"""HWPX 패키지의 ``mimetype`` 항목 내용."""

_NOUN = "Hangul (HWPX) document"
"""오류 메시지에 쓰는 형식 이름."""

_HP = frozenset(
    {
        "http://www.hancom.co.kr/hwpml/2011/paragraph",
        "http://www.owpml.org/owpml/2024/paragraph",
    }
)
"""본문(문단·run·글자·표) 네임스페이스. 실제 문서는 거의 다 2011 판이다."""
_HH = frozenset(
    {
        "http://www.hancom.co.kr/hwpml/2011/head",
        "http://www.owpml.org/owpml/2024/head",
    }
)
"""``header.xml`` (서식·스타일 목록) 네임스페이스."""
_OPF = "http://www.idpf.org/2007/opf/"
"""``content.hpf`` 의 네임스페이스 (끝에 ``/`` 가 붙는다)."""
_OCF = "urn:oasis:names:tc:opendocument:xmlns:container"
_PACKAGE_MEDIA = "application/hwpml-package+xml"
_DEFAULT_HPF = "Contents/content.hpf"

HWPX_OPS = ("replace",)
"""한글 문서에서 지금 할 수 있는 수정 종류."""

NBSP = "\u00a0"
"""묶음 빈칸(``hp:nbSpace``)을 보기에서 나타내는 글자."""
FWSP = "\u3000"
"""고정폭 빈칸(``hp:fwSpace``)을 보기에서 나타내는 글자."""
NBHYPHEN = "\u2011"
"""하이픈(``hp:hyphen``)을 보기에서 나타내는 글자."""

_INLINE_GLYPHS = {
    "tab": "\t",
    "lineBreak": LINE_BREAK,
    "nbSpace": NBSP,
    "fwSpace": FWSP,
    "hyphen": NBHYPHEN,
}
"""``hp:t`` 안에 섞이는 요소 중 글자 하나로 보여주는 것 → 보기 글자."""
_GLYPH_ELEMENTS = {char: name for name, char in _INLINE_GLYPHS.items()}
"""넣을 글자 → 만들 요소 (탭·줄바꿈·특수 빈칸은 글자가 아니라 요소로 쓴다)."""
_INLINE_MARKS = frozenset({"markpenBegin", "markpenEnd", "titleMark"})
"""``hp:t`` 안의 길이 없는 표시 (형광펜 범위, 차례 표시). 그대로 둔다."""
_TRACK_MARKS = frozenset({"insertBegin", "insertEnd", "deleteBegin", "deleteEnd"})
"""``hp:t`` 안의 변경 추적 범위 표시. 이런 문단은 고치지 않는다."""

_ZERO_CTRLS = frozenset(
    {
        "colPr",
        "pageNum",
        "pageHiding",
        "newNum",
        "pageNumCtrl",
        "header",
        "footer",
        "bookmark",
        "indexmark",
        "fieldBegin",
        "fieldEnd",
        "hiddenComment",
    }
)
"""길이 없이 그대로 두는 컨트롤(``hp:ctrl`` 의 자식). 나머지(각주·미주·자동 번호 등)는 벽이다."""
_NOTE_CTRLS = {"header": "머리글", "footer": "바닥글"}
"""보기에 따로 보여줄 머리글·바닥글 컨트롤 → 위치 표시."""

_HIDDEN_STYLES = frozenset({"바탕글", "본문", "Normal", "Body"})
"""보기에서 표시하지 않는 스타일 이름 (평범한 본문)."""

_FORBIDDEN_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ufffe\uffff]")
"""한글 글자로 쓸 수 없는 제어 문자 (탭·줄바꿈은 따로 다룬다)."""
_PARAGRAPH_REF = re.compile(r"\[?\s*p?(\d+)\s*\]?", re.IGNORECASE)
_PARAGRAPH_PREFIX = re.compile(r"\s*\[p\d+\]", re.IGNORECASE)

_OVERFLOW_RATIO = 1.3
_OVERFLOW_CHARS = 20
"""쪽을 넘지 못하는 표의 글자가 처음보다 이 비율과 글자 수를 모두 넘게 늘면 알린다 (설계 결정 6)."""


def _local(element: etree._Element) -> str:
    """요소의 이름 (네임스페이스 제외). 주석·처리 명령이면 빈 글자."""
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _is(element: etree._Element, name: str, spaces: frozenset[str] = _HP) -> bool:
    """``element`` 가 ``spaces`` 네임스페이스의 ``name`` 요소인지."""
    if not isinstance(element.tag, str):
        return False
    qname = etree.QName(element)
    return qname.localname == name and qname.namespace in spaces


def _children(element: etree._Element, name: str) -> Iterator[etree._Element]:
    """``element`` 의 자식 중 본문 네임스페이스의 ``name`` 요소."""
    return (child for child in element if _is(child, name))


def _make(near: etree._Element, name: str) -> etree._Element:
    """``near`` 와 같은 네임스페이스로 새 요소를 만든다 (2011·2024 판이 섞이지 않게)."""
    namespace = etree.QName(near).namespace
    return near.makeelement(f"{{{namespace}}}{name}" if namespace else name)


# --- 글자 모델 ----------------------------------------------------------------------------------------


@dataclass
class _Token:
    """run 내용을 앞에서부터 늘어놓은 조각 하나.

    Attributes:
        shown: 보기 글자 (글자 하나). 길이 없는 조각(구역 설정, 필드 경계, 형광펜 표시)이면 빈 글자.
        element: 글자가 아닌 조각의 요소 (탭, 컨트롤, 표 등). 평범한 글자면 ``None``.
        in_t: ``hp:t`` 안에 있는 조각인지 (아니면 run 의 직접 자식).
        wall: 고칠 수 없는 자리인지 (표·그림·각주 번호 등).
        deleted: 변경 추적에서 지운 글자인지 (보기에 내지 않는다).
    """

    shown: str
    element: etree._Element | None = None
    in_t: bool = True
    wall: bool = False
    deleted: bool = False


@dataclass(frozen=True)
class _Glyph:
    """문단 보기 글자 하나와 그 출처.

    Attributes:
        char: 보기 글자.
        run: 글자가 든 run (``hp:run``).
        index: run 조각 목록 안의 위치.
        wall: 고칠 수 없는 글자인지.
        key: 서식 열쇠 (run 의 ``charPrIDRef``).
        scope: 글자가 든 필드(누름틀·링크·메모)의 id. 필드 밖이면 ``None``.
    """

    char: str
    run: etree._Element
    index: int
    wall: bool
    key: Hashable
    scope: str | None


@dataclass
class _Layout:
    """문단 하나를 펼친 결과.

    Attributes:
        glyphs: 보기 글자들 (``text`` 와 하나하나 맞는다).
        tokens: run → 조각 목록.
        tracked: 변경 추적 표시가 있는지.
        container: 표를 품은 문단인지.
    """

    glyphs: list[_Glyph]
    tokens: dict[etree._Element, list[_Token]]
    tracked: bool
    container: bool

    @property
    def text(self) -> str:
        return "".join(g.char for g in self.glyphs)


def _run_tokens(run: etree._Element, state: dict[str, bool]) -> tuple[list[_Token], bool, bool]:
    """``hp:run`` 을 조각 목록으로 펼친다.

    Args:
        run: ``hp:run``.
        state: 문단 안에서 이어지는 상태 (``"deleting"``: 지운 추적 범위 안인지).

    Returns:
        ``(조각들, 추적 표시가 있는지, 표가 있는지)``.
    """
    tokens: list[_Token] = []
    tracked = container = False

    def chars(text: str | None) -> None:
        for ch in text or "":
            tokens.append(_Token(ch, deleted=state["deleting"]))

    for child in run:
        if not isinstance(child.tag, str):
            continue
        name = _local(child)
        if _is(child, "t"):
            chars(child.text)
            for sub in child:
                sub_name = _local(sub)
                if sub_name in _INLINE_GLYPHS:
                    tokens.append(_Token(_INLINE_GLYPHS[sub_name], sub, deleted=state["deleting"]))
                elif sub_name in _TRACK_MARKS:
                    tracked = True
                    if sub_name == "deleteBegin":
                        state["deleting"] = True
                    elif sub_name == "deleteEnd":
                        state["deleting"] = False
                    tokens.append(_Token("", sub))
                elif sub_name in _INLINE_MARKS or not isinstance(sub.tag, str):
                    tokens.append(_Token("", sub))
                else:
                    tokens.append(_Token(WALL, sub, wall=True))
                chars(sub.tail)
        elif name == "ctrl":
            kinds = {_local(c) for c in child if isinstance(c.tag, str)}
            if kinds and kinds <= _ZERO_CTRLS:
                tokens.append(_Token("", child, in_t=False))
            else:
                tokens.append(_Token(WALL, child, in_t=False, wall=True))
        elif name == "secPr":
            tokens.append(_Token("", child, in_t=False))
        else:  # 표, 그림, 도형, 수식, 양식 개체 …
            if name == "tbl":
                container = True
            tokens.append(_Token(WALL, child, in_t=False, wall=True))
    return tokens, tracked, container


def _glyph_list(by_run: dict[etree._Element, list[_Token]]) -> list[_Glyph]:
    """``hp:run`` 별 조각 목록을 보기 글자 목록으로. 글자마다 서식 열쇠와 든 필드를 붙인다."""
    glyphs: list[_Glyph] = []
    fields: list[str] = []  # 열린 필드 id (안쪽이 끝)
    for run, tokens in by_run.items():
        key = run.get("charPrIDRef", "")
        for index, token in enumerate(tokens):
            if token.element is not None and _local(token.element) == "ctrl":
                for control in token.element:
                    if _local(control) == "fieldBegin":
                        fields.append(control.get("id", ""))
                    elif _local(control) == "fieldEnd":
                        ref = control.get("beginIDRef", "")
                        if ref in fields:
                            del fields[fields.index(ref) :]
                        elif fields:
                            fields.pop()
            if not token.shown or token.deleted:
                continue
            scope = fields[-1] if fields else None
            glyphs.append(_Glyph(token.shown, run, index, token.wall, key, scope))
    return glyphs


def _layout(paragraph: etree._Element) -> _Layout:
    """문단을 보기 글자 목록으로 펼친다."""
    by_run: dict[etree._Element, list[_Token]] = {}
    state = {"deleting": False}
    tracked = container = False
    for run in _children(paragraph, "run"):
        tokens, run_tracked, run_container = _run_tokens(run, state)
        tracked |= run_tracked
        container |= run_container
        by_run[run] = tokens
    return _Layout(_glyph_list(by_run), by_run, tracked, container)


def _paragraph_text(paragraph: etree._Element) -> str:
    return _layout(paragraph).text


# --- 문서 ----------------------------------------------------------------------------------------------


@dataclass
class Paragraph:
    r"""번호를 붙인 문단 하나 (``hp:p``).

    Attributes:
        number: 문서 전체에서의 문단 번호 (1부터). 보기의 ``[p12]`` 와 같다.
        location: 위치 표시 (예: ``"표1 2행 1열"``, ``"표3 1행 1~2열 › 표1 1행 1열"``, ``"머리글 1"``).
            본문의 일반 문단이면 ``None``. 표 번호는 구역을 넘어 이어 센다.
        style: 스타일 이름 (예: ``"개요 1"``). 평범한 본문이면 ``None``.
        text: 보기 글자 (탭 ``\t``, 문단 안 줄바꿈 ``⏎``, 고칠 수 없는 자리 ``￼``).
        element: 문단 XML 요소.
        part: 문단이 든 구역의 ZIP 항목 이름.
        tracked: 변경 추적 표시가 있는지 (있으면 고칠 수 없다).
        container: 표를 품은 문단인지 (이번 단계에서는 이 문단의 글자를 고치지 않는다).
        empty_cell: 빈 표 칸의 첫 문단인지 (보기에 ``빈 칸`` 으로 보여준다).
        table: 문단이 든 가장 안쪽 표의 경로 (예: ``"표3"``, ``"표3 2행 1열 › 표1"``). 표 밖이면 ``None``.
        rigid: 문단이 든 표가 쪽을 넘어 나뉘지 못하는 표인지 (글자처럼 취급, 쪽 나눔 없음).
        section: 문단이 든 구역 번호 (1부터, ``spine`` 순서).
        holds: 이 문단에 든 표들의 이름 (예: ``("표3",)``). 보기에서 ``(표3 자리)`` 로 보여준다.
    """

    number: int
    location: str | None
    style: str | None
    text: str
    element: etree._Element = field(repr=False)
    part: str
    tracked: bool = False
    container: bool = False
    empty_cell: bool = False
    table: str | None = None
    rigid: bool = False
    section: int = 1
    holds: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Place:
    """문단을 훑을 때의 자리.

    Attributes:
        prefix: 머리글·바닥글 표시 (예: ``"머리글 1"``). 본문이면 ``None``.
        path: 표 칸 경로의 단계들 (예: ``("표3 2행 1열", "표1 1행 1열")``).
        table: 가장 안쪽 표의 경로.
        rigid: 가장 안쪽 표가 쪽을 넘지 못하는지.
        section: 구역 번호 (1부터).
    """

    prefix: str | None = None
    path: tuple[str, ...] = ()
    table: str | None = None
    rigid: bool = False
    section: int = 1

    @property
    def location(self) -> str | None:
        parts = [x for x in (self.prefix, " › ".join(self.path)) if x]
        return " · ".join(parts) or None


_Found = tuple[etree._Element, str, _Place, bool, list[str]]
"""훑은 문단: ``(문단, 구역 ZIP 이름, 자리, 빈 칸 첫 문단인지, 문단에 든 표 이름들)``."""


@dataclass(frozen=True)
class _State:
    """수정 하나를 되돌리기 위해 기억하는 상태."""

    roots: dict[str, bytes]
    dirty: set[str]


class HwpxDocument:
    """보고 고칠 HWPX 문서 하나. ``from_bytes`` 로 열고 ``to_bytes`` 로 저장한다."""

    def __init__(
        self, entries: package.Entries, sections: list[str], header: str | None, original: bytes
    ) -> None:
        """열린 패키지로 문서를 만든다. 직접 부르지 말고 ``from_bytes`` 를 쓴다.

        Args:
            entries: ZIP 항목과 (압축을 푼) 내용, 원래 순서대로.
            sections: 구역 XML 의 ZIP 항목 이름, ``spine`` 순서대로.
            header: ``header.xml`` 의 ZIP 항목 이름. 없으면 ``None``.
            original: 원본 파일 내용 (구조 검사에서 원본과 비교한다).
        """
        self._entries = entries
        self._data = {info.filename: data for info, data in entries}
        self._sections = sections
        self._header = header
        self._original = original
        self._roots: dict[str, etree._Element] = {}
        self._dirty: set[str] = set()
        self._paragraphs: list[Paragraph] | None = None
        self._styles: list[str] | None = None

    @classmethod
    def from_bytes(cls, data: bytes) -> "HwpxDocument":
        """HWPX 파일 내용을 연다.

        Args:
            data: HWPX 파일 내용.

        Returns:
            열린 문서.

        Raises:
            EditError: ZIP·XML 이 깨졌거나, HWPX 가 아니거나, 암호가 걸렸거나, 본문 구역이 없을 때.
        """
        entries = package.read_entries(data, _NOUN)
        contents = {info.filename: body for info, body in entries}
        if contents.get("mimetype", b"").strip() != MIMETYPE:
            raise EditError(
                "This file does not look like a Hangul (HWPX) document, so it cannot be edited."
            )
        if b"encryption-data" in contents.get("META-INF/manifest.xml", b""):
            raise EditError("This Hangul document is password-protected, so it cannot be edited.")
        sections, header = _package_parts(contents)
        if not sections:
            raise EditError(
                "This Hangul document has no body sections that can be read, so it cannot be "
                "edited."
            )
        return cls(entries, sections, header, data)

    def _root(self, part: str) -> etree._Element:
        if part not in self._roots:
            self._roots[part] = package.parse_xml(self._data[part], _NOUN)
        return self._roots[part]

    def _style_names(self) -> list[str]:
        """스타일 이름들, ``header.xml`` 목록 순서대로 (한글은 번호를 목록 자리로 찾는다)."""
        if self._styles is None:
            names: list[str] = []
            if self._header is not None:
                head = self._root(self._header)
                styles = next(
                    (e for e in head.iter() if _is(e, "styles", _HH)),
                    None,
                )
                if styles is not None:
                    names = [s.get("name", "") for s in styles if _is(s, "style", _HH)]
            self._styles = names
        return self._styles

    def _style(self, paragraph: etree._Element) -> str | None:
        try:
            position = int(paragraph.get("styleIDRef", ""))
        except ValueError:
            return None
        names = self._style_names()
        name = names[position] if 0 <= position < len(names) else ""
        return name if name and name not in _HIDDEN_STYLES else None

    # --- 문단 훑기 -------------------------------------------------------------------------------

    @property
    def paragraphs(self) -> list[Paragraph]:
        """모든 문단 (구역 순서대로 본문과 표 칸, 그다음 머리글·바닥글. 빈 문단 포함)."""
        if self._paragraphs is None:
            found: list[_Found] = []
            notes: list[
                tuple[str, etree._Element, str, int]
            ] = []  # (종류, 컨트롤, 구역, 구역 번호)
            counter = [0]
            for number, part in enumerate(self._sections, 1):
                place = _Place(section=number)
                for paragraph in _children(self._root(part), "p"):
                    self._walk(paragraph, part, place, counter, found, notes)
            seen = {"header": 0, "footer": 0}
            for kind, control, part, section in notes:
                seen[kind] += 1
                place = _Place(prefix=f"{_NOTE_CTRLS[kind]} {seen[kind]}", section=section)
                note_counter = [0]
                for sub in _children(control, "subList"):
                    for paragraph in _children(sub, "p"):
                        self._walk(paragraph, part, place, note_counter, found, None)
            paragraphs = []
            for number, (element, part, place, empty_cell, holds) in enumerate(found, 1):
                layout = _layout(element)
                paragraphs.append(
                    Paragraph(
                        number,
                        place.location,
                        self._style(element),
                        layout.text,
                        element,
                        part,
                        layout.tracked,
                        layout.container,
                        empty_cell,
                        place.table,
                        place.rigid,
                        place.section,
                        tuple(holds),
                    )
                )
            self._paragraphs = paragraphs
        return self._paragraphs

    def _walk(
        self,
        paragraph: etree._Element,
        part: str,
        place: _Place,
        counter: list[int],
        found: list["_Found"],
        notes: list[tuple[str, etree._Element, str, int]] | None,
        empty_cell: bool = False,
    ) -> None:
        """문단과, 그 문단에 든 표의 칸 문단을 순서대로 ``found`` 에 넣는다.

        Args:
            paragraph: 훑을 문단.
            part: 문단이 든 구역.
            place: 문단의 자리.
            counter: 이 자리에서 표 번호를 세는 칸 (바깥 표는 본문·머리글마다, 중첩 표는 칸마다 새로).
            found: 찾은 ``(문단, 구역, 자리, 빈 칸 첫 문단인지, 문단에 든 표 이름들)`` 를 넣을 목록.
            notes: 머리글·바닥글 컨트롤을 넣을 목록. 머리글 안을 훑을 때는 ``None`` (또 넣지 않는다).
            empty_cell: 빈 표 칸의 첫 문단인지.
        """
        holds: list[str] = []
        found.append((paragraph, part, place, empty_cell, holds))
        for run in _children(paragraph, "run"):
            for child in run:
                if _is(child, "tbl"):
                    counter[0] += 1
                    holds.append(f"표{counter[0]}")
                    self._table(child, part, place, counter[0], found)
                elif _is(child, "ctrl") and notes is not None:
                    for control in child:
                        kind = _local(control)
                        if kind in _NOTE_CTRLS:
                            notes.append((kind, control, part, place.section))

    def _table(
        self,
        table: etree._Element,
        part: str,
        place: _Place,
        number: int,
        found: list["_Found"],
    ) -> None:
        """표의 칸 문단을 행·열 순서대로 훑는다."""
        steps = place.path
        name = f"표{number}"
        table_path = " › ".join([*steps, name])
        rigid = _rigid(table)
        for row in _children(table, "tr"):
            for cell in _children(row, "tc"):
                label = f"{name} {_cell_label(cell)}"
                cell_place = _Place(place.prefix, (*steps, label), table_path, rigid, place.section)
                paragraphs = [p for sub in _children(cell, "subList") for p in _children(sub, "p")]
                empty = bool(paragraphs) and not any(_paragraph_text(p).strip() for p in paragraphs)
                nested = [0]
                for position, paragraph in enumerate(paragraphs):
                    self._walk(
                        paragraph,
                        part,
                        cell_place,
                        nested,
                        found,
                        None,
                        empty_cell=empty and position == 0,
                    )

    def properties(self) -> dict[str, int]:
        """보기 머리에 보여줄 문서 정보: 구역·표·그림 수."""
        tables = pictures = 0
        for part in self._sections:
            for element in self._root(part).iter():
                if _is(element, "tbl"):
                    tables += 1
                elif _is(element, "pic"):
                    pictures += 1
        return {"sections": len(self._sections), "tables": tables, "pictures": pictures}

    # --- 보기 ------------------------------------------------------------------------------------

    def view(
        self, first: int, limit: int, max_chars: int | None = None, query: str | None = None
    ) -> ParagraphView:
        """문단에 번호를 붙여 일부를 보여준다.

        구역이 둘 이상이면 구역이 바뀌는 곳에 머리 줄(``=== 구역 2 ===``)을 붙인다.
        빈 문단은 번호만 차지하고 보여주지 않는다 (빈 표 칸은 ``빈 칸`` 으로 보여준다). ``max_chars`` 를 주면
        결과가 그 글자 수를 넘기 전에 멈춘다. 그래도 첫 문단은 길어도 보여준다. ``query`` 를 주면 그 글자가 든
        문단만 보여준다.

        Args:
            first: 보여줄 첫 문단 번호 (1부터). 1보다 작으면 1로 본다.
            limit: 보여줄 최대 문단 수 (1 이상, 보이지 않는 빈 문단은 세지 않는다).
            max_chars: 결과 글자 수의 상한. ``None`` 이면 문단 수로만 자른다.
            query: 찾을 글자 (대소문자 무시). ``None`` 이나 빈 글자면 모든 문단.

        Returns:
            번호를 붙인 줄들과 범위, 전체 문단 수 (찾았으면 맞는 문단 수).
        """
        paragraphs = self.paragraphs
        total = len(paragraphs)
        first = max(first, 1)
        query = query.strip() if query and query.strip() else None
        shown: list[str] = []
        size, count, matches, last = 0, 0, 0, first - 1
        full = False
        many = len(self._sections) > 1
        current = 0  # 마지막으로 머리 줄을 붙인 구역
        for paragraph in paragraphs[first - 1 :]:
            if query is not None:
                if not matches_query(paragraph.text, query):
                    if not full:
                        last = paragraph.number
                    continue
                matches += 1
            elif not (paragraph.text.strip() or paragraph.empty_cell):
                if not full:
                    last = paragraph.number
                continue
            if full:
                continue
            if count >= max(limit, 1):
                full = True
                continue
            lines = [_format_paragraph(paragraph)]
            if many and paragraph.section != current:
                lines = [*([""] if shown else []), f"=== 구역 {paragraph.section} ===", *lines]
            added = sum(len(x) + 1 for x in lines) - (0 if shown else 1)
            if shown and max_chars is not None and size + added > max_chars:
                full = True
                continue
            shown.extend(lines)
            size += added
            current = paragraph.section
            count += 1
            last = paragraph.number
        if query is None and not full:
            last = total
        return ParagraphView(
            "\n".join(shown), first, last, total, matches if query is not None else None, count
        )

    # --- 수정 ------------------------------------------------------------------------------------

    def apply_some(self, edits: Sequence[Edit]) -> tuple[list[Change], list[EditError]]:
        """수정을 순서대로 적용하고, 적용할 수 없는 수정은 그 수정만 되돌리고 건너뛴다.

        문단 번호(``paragraph``)는 이 호출을 시작할 때의 번호다 (이번 단계에서는 문단 수가 바뀌지 않는다).
        ``old_text`` 는 앞 수정을 적용한 글자에서 찾는다. 쪽을 넘지 못하는 표의 글자가 크게 늘면 그 수정의 요약에
        알림을 붙인다.

        Args:
            edits: 적용할 수정 (1개 이상).

        Returns:
            ``(성공한 수정의 바뀐 곳 요약, 실패한 수정의 오류)``.

        Raises:
            EditError: 수정이 없을 때.
        """
        if not edits:
            raise EditError("No edits were given.")
        baseline = self._table_sizes()
        warned: set[str] = set()
        changes: list[Change] = []
        failures: list[EditError] = []
        for index, edit in enumerate(edits, 1):
            snapshot = self._snapshot()
            try:
                change = self._dispatch(index, edit)
            except EditError as exc:
                self._restore(snapshot)
                failures.append(exc)
                continue
            changes.append(self._overflow(change, baseline, warned))
        return changes, failures

    def apply_edits(self, edits: Sequence[Edit]) -> list[Change]:
        """수정을 순서대로 적용한다. 하나라도 실패하면 아무것도 적용하지 않는다.

        Args:
            edits: 적용할 수정 (1개 이상).

        Returns:
            바뀐 곳 요약.

        Raises:
            EditError: 수정이 없거나, 어느 수정이든 적용할 수 없을 때 (첫 실패의 오류).
        """
        snapshot = self._snapshot()
        changes, failures = self.apply_some(edits)
        if failures:
            self._restore(snapshot)
            raise failures[0]
        return changes

    def check(self, saved: bytes) -> list[str]:
        """저장한 내용(``to_bytes``)에 원본에 없던 구조 문제가 있는지 (``check_saved``).

        Args:
            saved: 저장한 파일 내용.

        Returns:
            새로 생긴 구조 문제 (영어). 없으면 빈 목록.
        """
        return check_saved(self._original, saved)

    def _snapshot(self) -> _State:
        return _State({n: etree.tostring(r) for n, r in self._roots.items()}, set(self._dirty))

    def _restore(self, state: _State) -> None:
        self._roots = {n: package.parse_xml(data, _NOUN) for n, data in state.roots.items()}
        self._dirty = set(state.dirty)
        self._paragraphs = None
        self._styles = None

    def _dispatch(self, index: int, edit: Edit) -> Change:
        if edit.op == "replace":
            return self._replace(index, edit)
        raise EditError(
            f"Edit {index}: op {edit.op!r} is not available for Hangul (HWPX) documents yet. "
            "Only text can be replaced (op replace), including filling an empty paragraph or "
            "table cell.",
            index,
        )

    def _paragraph(self, index: int, ref: str | None) -> Paragraph:
        """수정의 문단 번호(``"p12"``)가 가리키는 문단."""
        if not ref or not ref.strip():
            raise EditError(f'Edit {index}: paragraph is required (for example "p12").', index)
        match = _PARAGRAPH_REF.fullmatch(ref.strip())
        if not match:
            raise EditError(f'Edit {index}: paragraph must look like "p12".', index)
        number = int(match.group(1))
        paragraphs = self.paragraphs
        if not 1 <= number <= len(paragraphs):
            raise EditError(
                f"Edit {index}: paragraph p{number} does not exist "
                f"(the document has p1 to p{len(paragraphs)}).",
                index,
            )
        return paragraphs[number - 1]

    def _changed(self, paragraph: Paragraph) -> None:
        """문단을 고친 뒤: 구역을 다시 쓸 목록에 넣고, 문단 목록(보기 글자)을 다시 만들게 한다."""
        self._dirty.add(paragraph.part)
        self._paragraphs = None

    # --- 글자 바꾸기 ------------------------------------------------------------------------------

    def _replace(self, index: int, edit: Edit) -> Change:
        old = edit.old_text.replace("\r\n", "\n")
        new = edit.new_text.replace("\r\n", "\n")
        if not old:
            if edit.paragraph and new:
                return self._fill(index, self._paragraph(index, edit.paragraph), new)
            raise EditError(
                f"Edit {index}: old_text is empty. To put text into an empty paragraph or "
                'table cell, also set paragraph (for example "p12").',
                index,
            )
        if old == new:
            raise EditError(f"Edit {index}: old_text and new_text are the same.", index)
        target = self._paragraph(index, edit.paragraph) if edit.paragraph else None
        targets = [target] if target is not None else self.paragraphs
        hits = [(p, start) for p in targets for start in diff.find_all(p.text, old)]
        if not hits and "\n" in old:
            # 문단 안 줄바꿈을 날것의 줄바꿈으로 쓴 old_text 도 받는다.
            soft_old, soft_new = old.replace("\n", LINE_BREAK), new.replace("\n", LINE_BREAK)
            soft = [(p, start) for p in targets for start in diff.find_all(p.text, soft_old)]
            if soft:
                old, new, hits = soft_old, soft_new, soft
        if not hits:
            raise self._not_found(index, old, targets, edit.paragraph)
        _check_new_text(index, new)
        if len(hits) > 1 and not edit.replace_all:
            raise EditError(
                f"Edit {index}: old_text appears {len(hits)} times. Include more surrounding text "
                'so that it matches exactly one place, set paragraph (for example "p12") to '
                "search only one paragraph, or set replace_all to change every occurrence.",
                index,
            )
        in_urls: list[int] = []
        if edit.replace_all and not targets_url(old):
            in_urls = [p.number for p, s in hits if in_url(url_spans(p.text), s, s + len(old))]
        by_paragraph: dict[int, tuple[Paragraph, list[int]]] = {}
        for paragraph, start in hits:
            _check_editable(index, paragraph)
            _, starts = by_paragraph.setdefault(paragraph.number, (paragraph, []))
            if not starts or start >= starts[-1] + len(old):  # replace_all 은 겹치지 않게
                starts.append(start)
        first = hits[0][0]
        lost, count, places = 0, 0, []
        for paragraph, starts in by_paragraph.values():
            editor = _Editor(paragraph.element, index, paragraph.number)
            for start in starts:
                span = editor.glyphs[start : start + len(old)]
                lost += diff.lost_formatting(
                    old, new, [g.key for g in span], [g.wall for g in span]
                )
            # 같은 문단 안에서는 뒤에서부터 고쳐야 앞쪽 글자 위치가 그대로다.
            for start in reversed(starts):
                editor.replace(start, old, new)
            editor.commit()
            self._changed(paragraph)
            count += len(starts)
            places.extend([paragraph.number] * len(starts))
        notes = [first.location] if len(by_paragraph) == 1 and first.location else []
        if lost:
            notes.append(
                f"{lost} formatted piece{'s' if lost > 1 else ''} (such as bold words) did not "
                "appear unchanged in new_text, so that text now has the formatting of the text "
                "around it"
            )
        before, after = snippets(old, new)
        return Change(
            index,
            first.number,
            count,
            before,
            after,
            note="; ".join(notes),
            places=tuple(places),
            in_urls=tuple(in_urls),
        )

    def _not_found(
        self, index: int, old: str, targets: list[Paragraph], ref: str | None
    ) -> EditError:
        where = f"paragraph {ref}" if ref is not None else "the document"
        message = f"Edit {index}: old_text was not found in {where}."
        joined = "\n".join(p.text for p in targets)
        if ref is None and "\n" in old and old in joined:
            message += (
                " It spans more than one paragraph; edit each paragraph (or table cell) separately."
            )
        elif _PARAGRAPH_PREFIX.match(old):
            message += " Do not include paragraph number prefixes such as [p12] in old_text."
        else:
            message += (
                " Copy it exactly from the view, including spaces and punctuation, "
                "and keep it inside one paragraph."
            )
        return EditError(message, index)

    def _fill(self, index: int, paragraph: Paragraph, new: str) -> Change:
        """빈 문단(빈 표 칸 포함)에 글자를 넣는다. 서식은 그 문단의 마지막 run 을 따른다."""
        if paragraph.text:
            raise EditError(
                f"Edit {index}: old_text is empty, but paragraph p{paragraph.number} is not empty. "
                "Put the text to change in old_text.",
                index,
            )
        _check_editable(index, paragraph)
        _check_new_text(index, new)
        editor = _Editor(paragraph.element, index, paragraph.number)
        editor.fill(new)
        editor.commit()
        self._changed(paragraph)
        where = f" ({paragraph.location})" if paragraph.location else ""
        note = f"filled empty paragraph p{paragraph.number}{where}"
        return Change(index, paragraph.number, 1, "", snippets("", new)[1], note=note)

    def _table_sizes(self) -> dict[str, int]:
        """쪽을 넘지 못하는 표마다 지금 글자 수 (넘침 알림의 기준)."""
        sizes: dict[str, int] = {}
        for paragraph in self.paragraphs:
            if paragraph.rigid and paragraph.table is not None:
                sizes[paragraph.table] = sizes.get(paragraph.table, 0) + len(paragraph.text)
        return sizes

    def _overflow(self, change: Change, baseline: dict[str, int], warned: set[str]) -> Change:
        """바꾼 문단이 든 표가 쪽을 넘지 못하는 표이고 글자가 크게 늘었으면 요약에 알림을 붙인다."""
        sizes = self._table_sizes()
        grown = []
        for number in dict.fromkeys(change.places or (change.line,)):
            paragraph = self.paragraphs[number - 1]
            table = paragraph.table
            if table is None or not paragraph.rigid or table in warned:
                continue
            before, after = baseline.get(table, 0), sizes.get(table, 0)
            if after > before * _OVERFLOW_RATIO and after - before > _OVERFLOW_CHARS:
                warned.add(table)
                grown.append(table)
        if not grown:
            return change
        warning = (
            f"the text of table {', '.join(grown)} grew a lot, and this table cannot break across "
            "pages: if it no longer fits on its page, its bottom may be cut off. Ask the user to "
            "open the file in Hangul and check it"
        )
        note = f"{change.note}; {warning}" if change.note else warning
        return Change(
            change.index,
            change.line,
            change.count,
            change.before,
            change.after,
            change.kind,
            note,
            change.places,
            change.in_urls,
            change.skipped,
        )

    # --- 저장 ------------------------------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """고친 구역만 다시 쓰고 나머지 항목은 내용 그대로 복사한 HWPX 파일 내용.

        ZIP 항목의 순서·이름·날짜·압축 방식은 원본을 따른다 (``mimetype`` 이 첫 항목·무압축으로 남는다).

        Returns:
            저장할 HWPX 파일 내용.
        """
        changed = {
            name: package.serialize(self._roots[name], self._data[name])
            for name in sorted(self._dirty)
        }
        return package.write_entries(self._entries, changed=changed)


def _rigid(table: etree._Element) -> bool:
    """쪽을 넘어 나뉘지 못하는 표인지 (글자처럼 취급한 표, 쪽 나눔 ``NONE``)."""
    position = next(_children(table, "pos"), None)
    inline = position is not None and position.get("treatAsChar") == "1"
    return inline or table.get("pageBreak") == "NONE"


def _cell_label(cell: etree._Element) -> str:
    """칸 위치 (``"2행 1열"``, 합친 칸은 ``"1~2행 3열"``). 칸 주소가 없으면 ``"?행 ?열"``."""
    address = next(_children(cell, "cellAddr"), None)
    span = next(_children(cell, "cellSpan"), None)

    def part(name: str, span_name: str, unit: str) -> str:
        try:
            start = int(address.get(name, "")) + 1 if address is not None else None
        except ValueError:
            start = None
        if start is None:
            return f"?{unit}"
        try:
            size = int(span.get(span_name, "1")) if span is not None else 1
        except ValueError:
            size = 1
        return f"{start}{unit}" if size <= 1 else f"{start}~{start + size - 1}{unit}"

    return f"{part('rowAddr', 'rowSpan', '행')} {part('colAddr', 'colSpan', '열')}"


def _format_paragraph(paragraph: Paragraph) -> str:
    labels = [x for x in (paragraph.location, paragraph.style) if x]
    labels += [f"{name} 자리" for name in paragraph.holds]
    if paragraph.empty_cell:
        labels.append("빈 칸")
    if paragraph.tracked:
        labels.append("변경 추적 기록 있음")
    prefix = f"[p{paragraph.number}]"
    if labels:
        prefix += " " + " ".join(f"({x})" for x in labels)
    return f"{prefix} {paragraph.text}".rstrip(" ")


def _check_editable(index: int, paragraph: Paragraph) -> None:
    """이번 단계에서 고칠 수 없는 문단이면 오류를 올린다."""
    if paragraph.tracked:
        raise EditError(
            f"Edit {index}: paragraph p{paragraph.number} has tracked changes (recorded "
            "insertions or deletions), which cannot be edited yet. Ask the user to accept or "
            "reject them in Hangul first.",
            index,
        )
    if paragraph.container:
        raise EditError(
            f"Edit {index}: paragraph p{paragraph.number} holds a table, so its own text cannot "
            "be edited yet. The text inside the table cells is shown as separate paragraphs "
            "and can be edited.",
            index,
        )


def _check_new_text(index: int, text: str) -> None:
    if "\n" in text:
        raise EditError(
            f"Edit {index}: new_text contains a line break. Hangul (HWPX) paragraphs cannot be "
            f"split yet: keep the new text in one paragraph, or use {LINE_BREAK} for a line "
            "break inside the paragraph.",
            index,
        )
    if _FORBIDDEN_CHARS.search(text):
        raise EditError(f"Edit {index}: new_text contains control characters.", index)
    if WALL in text:
        raise EditError(
            f"Edit {index}: new_text contains {WALL}, which stands for a table, picture or other "
            "object. Objects cannot be added.",
            index,
        )


# --- 고치기 ----------------------------------------------------------------------------------------


class _Editor:
    """문단 하나의 글자를 run 단위로 고친다.

    한 문단 안의 여러 바꾸기는 **뒤에서부터** 적용해야 한다 (앞쪽 글자의 위치가 그대로 남도록).
    ``commit`` 이 바뀐 run 만 XML 로 다시 쓰고, 문단의 줄 배치 캐시를 지운다.
    """

    def __init__(self, paragraph: etree._Element, index: int, number: int) -> None:
        layout = _layout(paragraph)
        self.glyphs = layout.glyphs
        self._paragraph = paragraph
        self._tokens = layout.tokens
        self._index = index
        self._number = number
        self._changed: set[etree._Element] = set()

    def _error(self, message: str) -> EditError:
        return EditError(f"Edit {self._index}: {message}", self._index)

    def replace(self, start: int, old: str, new: str) -> None:
        """``start`` 에서 시작하는 ``old`` 를 ``new`` 로 바꾼다. 달라진 부분만 고친다.

        Raises:
            EditError: 표·그림·각주 번호 같은 개체나 필드(누름틀·링크) 경계에 걸릴 때.
        """
        span = self.glyphs[start : start + len(old)]
        ops = diff.diff_ops(old, new, [g.key for g in span], [g.wall for g in span])
        for _, i1, i2, j1, j2 in reversed(ops):
            self._change(start + i1, start + i2, new[j1:j2], (start, start + len(old)))

    def fill(self, text: str) -> None:
        """글자가 없는 문단에 글자를 넣는다. 마지막 run 의 끝에 넣어 그 서식을 따른다.

        Raises:
            EditError: 문단에 run 이 없을 때.
        """
        runs = list(self._tokens)
        if not runs:
            raise self._error(f"paragraph p{self._number} has no text run to take formatting from.")
        run = runs[-1]
        self._tokens[run].extend(_new_tokens(run, text))
        self._changed.add(run)

    def _change(self, begin: int, end: int, text: str, match: tuple[int, int]) -> None:
        """보기 글자 ``[begin, end)`` 를 ``text`` 로 바꾼다 (``begin == end`` 면 넣기)."""
        removed = self.glyphs[begin:end]
        if any(g.wall for g in removed):
            raise self._error(
                f"the text to change in paragraph p{self._number} touches a table, picture, "
                f"footnote number or other object (shown as {WALL}) that cannot be edited. "
                "Narrow old_text so that it changes only the plain text around it."
            )
        if len({g.scope for g in removed}) > 1:
            raise self._error(
                f"the text to change in paragraph p{self._number} crosses the edge of a form "
                "field, link or memo. Change the text inside and outside it separately."
            )
        anchor = self._anchor(begin, end, match)
        if anchor is None:
            raise self._error(
                f"there is no plain text next to this position in paragraph p{self._number} "
                "to take formatting from."
            )
        run, position = anchor
        drop: dict[etree._Element, set[int]] = {}
        for glyph in removed:
            drop.setdefault(glyph.run, set()).add(glyph.index)
        inserted = _new_tokens(run, text)
        for target in {run, *drop}:
            tokens = self._tokens[target]
            gone = drop.get(target, set())
            rebuilt: list[_Token] = []
            for i, token in enumerate(tokens):
                if target is run and i == position:
                    rebuilt.extend(inserted)
                if i not in gone:
                    rebuilt.append(token)
            if target is run and position >= len(tokens):
                rebuilt.extend(inserted)
            self._tokens[target] = rebuilt
            self._changed.add(target)
        # 같은 문단의 다음(앞쪽) 바꾸기를 위해 글자 목록을 다시 맞춘다.
        self._relayout()

    def _relayout(self) -> None:
        """조각 목록이 바뀐 뒤 보기 글자 목록을 다시 만든다 (XML 은 아직 그대로)."""
        self.glyphs = _glyph_list(self._tokens)

    def _anchor(
        self, begin: int, end: int, match: tuple[int, int]
    ) -> tuple[etree._Element, int] | None:
        """새 글자를 넣을 ``(run, 조각 위치)``. 넣은 글자는 그 run 의 서식을 따른다.

        바꾸기면 바뀌는 첫 글자의 run 에 넣는다. 넣기면 ``old_text`` 안의 이웃 글자를 먼저 따르고 (바로 앞, 없으면
        바로 뒤), 없으면 밖의 바로 앞, 바로 뒤 글자 순서로 본다. 개체(벽) 글자는 따르지 않는다.
        """
        low, high = match
        candidates = [
            (begin, 0, begin < end),
            (begin - 1, 1, begin - 1 >= low),
            (begin, 0, begin < high),
            (begin - 1, 1, True),
            (end, 0, True),
        ]
        for position, offset, allowed in candidates:
            if not allowed or not 0 <= position < len(self.glyphs):
                continue
            glyph = self.glyphs[position]
            if not glyph.wall:
                return glyph.run, glyph.index + offset
        return None

    def commit(self) -> None:
        """바뀐 run 을 XML 로 다시 쓰고, 문단의 줄 배치 캐시를 지운다."""
        if not self._changed:
            return
        for run in list(_children(self._paragraph, "run")):
            if run in self._changed:
                _write_run(run, self._tokens[run])
        for run in list(_children(self._paragraph, "run")):
            left = sum(1 for _ in _children(self._paragraph, "run"))
            if run in self._changed and len(run) == 0 and left > 1:
                self._paragraph.remove(run)
        for cache in list(_children(self._paragraph, "linesegarray")):
            self._paragraph.remove(cache)


def _new_tokens(run: etree._Element, text: str) -> list[_Token]:
    """넣을 글자를 조각으로. 탭·줄바꿈·특수 빈칸은 ``hp:t`` 안의 요소로 만든다."""
    tokens = []
    for ch in text:
        name = _GLYPH_ELEMENTS.get(ch)
        if name is None:
            tokens.append(_Token(ch))
        else:
            tokens.append(_Token(ch, _make(run, name)))
    return tokens


def _write_run(run: etree._Element, tokens: list[_Token]) -> None:
    """조각 목록으로 run 의 자식을 다시 쓴다.

    ``hp:t`` 안의 조각은 이어진 것끼리 ``hp:t`` 하나로 모으고 (원래 ``hp:t`` 요소를 앞에서부터 다시 쓴다),
    구역 설정·컨트롤·표 같은 run 의 직접 자식은 원래 요소를 그 자리에 그대로 둔다. 비게 된 run 은 부르는 쪽이
    정리한다 (``_Editor.commit``).

    Args:
        run: 다시 쓸 ``hp:run``.
        tokens: 새 조각 목록.
    """
    spare = [child for child in run if _is(child, "t")]
    for child in list(run):
        run.remove(child)
    current: etree._Element | None = None
    last: etree._Element | None = None

    def open_t() -> etree._Element:
        t = spare.pop(0) if spare else _make(run, "t")
        t.text = None
        for sub in list(t):
            t.remove(sub)
        run.append(t)
        return t

    for token in tokens:
        if not token.in_t:
            current = last = None
            assert token.element is not None
            run.append(token.element)
            continue
        if current is None:
            current, last = open_t(), None
        if token.element is None:
            if last is None:
                current.text = (current.text or "") + token.shown
            else:
                last.tail = (last.tail or "") + token.shown
        else:
            token.element.tail = None
            current.append(token.element)
            last = token.element


# --- 패키지 ----------------------------------------------------------------------------------------


def _package_parts(contents: dict[str, bytes]) -> tuple[list[str], str | None]:
    """구역 XML 들(``spine`` 순서)과 ``header.xml`` 의 ZIP 항목 이름.

    ``content.hpf`` 를 읽지 못하면 ``Contents/section<번호>.xml`` 을 번호 순서로 쓴다.
    """
    hpf = _hpf_name(contents)
    sections: list[str] = []
    header: str | None = None
    if hpf is not None:
        try:
            root = package.parse_xml(contents[hpf], _NOUN)
        except EditError:
            root = None
        if root is not None:
            folder = posixpath.dirname(hpf)
            items: dict[str, str] = {}
            for item in root.iter(f"{{{_OPF}}}item"):
                href = item.get("href", "")
                if href not in contents and folder:
                    href = posixpath.normpath(posixpath.join(folder, href))
                items[item.get("id", "")] = href
            for ref in root.iter(f"{{{_OPF}}}itemref"):
                name = items.get(ref.get("idref", ""), "")
                if not name.endswith(".xml") or name not in contents:
                    continue
                try:
                    kind = _local(package.parse_xml(contents[name], _NOUN))
                except EditError:
                    continue
                if kind == "sec":
                    sections.append(name)
                elif kind == "head" and header is None:
                    header = name
    if not sections:
        numbered = []
        for name in contents:
            match = re.fullmatch(r"Contents/section(\d+)\.xml", name)
            if match:
                numbered.append((int(match.group(1)), name))
        sections = [name for _, name in sorted(numbered)]
    if header is None and "Contents/header.xml" in contents:
        header = "Contents/header.xml"
    return sections, header


def _hpf_name(contents: dict[str, bytes]) -> str | None:
    """``META-INF/container.xml`` 이 가리키는 ``content.hpf``. 없으면 기본 이름."""
    container = contents.get("META-INF/container.xml")
    if container is not None:
        try:
            root = package.parse_xml(container, _NOUN)
        except EditError:
            root = None
        if root is not None:
            for rootfile in root.iter(f"{{{_OCF}}}rootfile"):
                path = rootfile.get("full-path", "")
                if rootfile.get("media-type") == _PACKAGE_MEDIA and path in contents:
                    return path
    return _DEFAULT_HPF if _DEFAULT_HPF in contents else None


# --- 구조 검사 -------------------------------------------------------------------------------------


def hwpx_problems(entries: package.Entries) -> set[str]:
    """HWPX 구조 문제를 찾는다.

    한글이 "손상된 문서" 로 거부하거나 죽는다고 알려진 모양 중 글자 바꾸기가 만들 수 있는 것을 본다
    (``works/hwpx/03-format-and-fit.md`` 4.7절). 스키마 검사는 하지 않는다 (실제 한글 저장본도 스키마와 다르다).

    - ``mimetype`` 이 첫 항목·무압축이고 내용이 맞는지.
    - XML 항목이 모두 읽히고, 우리가 단 임시 속성(``okdoit-…``)이 남지 않았는지.
    - ``content.hpf`` 의 항목 파일이 모두 있는지, ``header.xml`` 의 구역 수(``secCnt``)가 맞는지.
    - 구역마다 첫 문단에 구역 설정(``hp:secPr``)이 있는지.
    - 필드 시작·끝(``fieldBegin``·``fieldEnd``)이 짝이 맞는지.
    - 칸·머리글 같은 문단 목록(``hp:subList``)에 문단이 하나 이상 있는지.
    - run 의 글자 모양 번호(``charPrIDRef``)가 ``header.xml`` 목록 안을 가리키는지.

    Args:
        entries: ZIP 항목과 내용, 원래 순서대로.

    Returns:
        문제 설명 (영어). 같은 문제면 늘 같은 글자다 (원본과 비교해 새로 생긴 문제만 고르기 위해).
    """
    problems: set[str] = set()
    if not entries or entries[0][0].filename != "mimetype":
        problems.add("mimetype is not the first entry")
    contents = {info.filename: data for info, data in entries}
    for info, data in entries:
        if info.filename == "mimetype":
            if info.compress_type != 0:
                problems.add("mimetype is compressed")
            if data.strip() != MIMETYPE:
                problems.add("mimetype has the wrong content")
    roots: dict[str, etree._Element] = {}
    for name, data in contents.items():
        if name.endswith((".xml", ".hpf", ".rdf")):
            try:
                roots[name] = package.parse_xml(data, _NOUN)
            except EditError:
                problems.add(f"{name} is not well-formed XML")
                continue
            if package.MARKER.search(data):
                problems.add(f"{name} still has a temporary editing attribute (okdoit-…)")
    hpf = _hpf_name(contents)
    if hpf is None:
        problems.add("content.hpf is missing")
    elif hpf in roots:
        folder = posixpath.dirname(hpf)
        for item in roots[hpf].iter(f"{{{_OPF}}}item"):
            href = item.get("href", "")
            if href not in contents and posixpath.normpath(posixpath.join(folder, href)) not in (
                contents
            ):
                problems.add(f"content.hpf lists a missing file {href}")
    sections, header = _package_parts(contents)
    char_count: int | None = None
    if header is not None and header in roots:
        head = roots[header]
        count = head.get("secCnt")
        if count is not None and count != str(len(sections)):
            problems.add(f"header.xml secCnt is {count} but the document has {len(sections)}")
        char_props = next((e for e in head.iter() if _is(e, "charProperties", _HH)), None)
        if char_props is not None:
            char_count = sum(1 for e in char_props if _is(e, "charPr", _HH))
    for name in sections:
        root = roots.get(name)
        if root is None:
            continue
        first = next(_children(root, "p"), None)
        if first is None or not any(_is(e, "secPr") for e in first.iter()):
            problems.add(f"{name} has no section settings (secPr) in its first paragraph")
        begins: dict[str, int] = {}
        ends: dict[str, int] = {}
        for element in root.iter():
            if _is(element, "fieldBegin"):
                key = element.get("id", "")
                begins[key] = begins.get(key, 0) + 1
            elif _is(element, "fieldEnd"):
                key = element.get("beginIDRef", "")
                ends[key] = ends.get(key, 0) + 1
            elif _is(element, "subList") and next(_children(element, "p"), None) is None:
                problems.add(f"{name} has a cell, header or note with no paragraph")
            elif _is(element, "run") and char_count is not None:
                try:
                    value = int(element.get("charPrIDRef", "0"))
                except ValueError:
                    value = -1
                if not 0 <= value < char_count:
                    problems.add(f"{name} has a run with charPrIDRef {value} outside header.xml")
        for key in sorted(set(begins) | set(ends)):
            if begins.get(key, 0) != ends.get(key, 0):
                problems.add(f"{name} field {key!r} has unmatched begin and end")
    return problems


def check_saved(original: bytes, saved: bytes) -> list[str]:
    """수정본에 **새로 생긴** 구조 문제를 찾는다.

    원본에 원래 있던 문제는 실패로 치지 않는다 (다른 프로그램이 만든 파일은 규칙을 조금씩 어기기도 한다).

    Args:
        original: 원본 파일 내용.
        saved: 수정본 파일 내용.

    Returns:
        새로 생긴 문제 (영어, 정렬됨). 없으면 빈 목록.

    Raises:
        EditError: 원본이나 수정본이 ZIP 으로 열리지 않을 때.
    """
    before = hwpx_problems(package.read_entries(original, _NOUN))
    after = hwpx_problems(package.read_entries(saved, _NOUN))
    return sorted(after - before)
