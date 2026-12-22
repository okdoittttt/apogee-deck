"""한글(HWPX) 문서를 열고, 문단 번호를 붙여 보여주고, 글자를 고친다.

설계: ``works/05.hwpx.md`` (조사 근거 ``works/hwpx/``).

- 구역(``Contents/section*.xml``) 순서는 ``content.hpf`` 의 ``spine`` 순서다. 파일 이름의 번호를 믿지 않는다.
- 문단 번호는 문서 전체에 이어 매긴다 (``[p7]``). 표는 그 표를 담은 문단 바로 뒤에 칸 순서대로 나오고, 머리글·바닥글
  문단은 모든 본문 뒤에 온다.
- 표 칸 위치는 경로로 쓴다 (``표1 2행 1열 › 표1 1행 2열``). 행·열은 파일에 적힌 칸 주소(``hp:cellAddr``)를 쓰고,
  합친 칸은 범위(``1~2행``)로 쓴다. 바깥 표 번호는 본문(또는 머리글 하나) 안에서, 중첩 표 번호는 그 칸 안에서 센다.
- 할 수 있는 수정 (``HWPX_OPS``): 글자 바꾸기(``replace``, 빈 문단 채우기 포함), 이름표 옆 칸 채우기
  (``fill_cell``), 문단 넣기·지우기·옮기기, 표 행 넣기·지우기 (설계 ``works/hwpx/05-structure.md``).
  글자 서식은 바꾸지 않는다. 새 문단·칸은 이웃 문단·칸의 모양 번호를 그대로 쓴다.
- 한 호출 안의 문단 번호는 호출을 시작할 때의 번호다. 시작할 때 문단마다 임시 속성으로 번호를 달아 두고
  (``okdoit-paragraph``), 끝나면 지운다. 앞 수정이 문단을 넣거나 지워도 같은 문단을 찾는다.

글자를 고친 문단은 줄 배치 캐시(``hp:linesegarray``)를 지운다. 한글은 캐시가 없는 문단을 열 때 다시 배치한다.
캐시를 남기면 글자가 겹치거나 "손상된 문서" 로 거부되고, 구역 전체를 지우면 안 고친 쪽까지 다시 배치된다.
새로 넣거나 옮긴 문단, 새 행의 칸 문단에도 캐시를 두지 않는다.

저장(``to_bytes``)은 고친 구역만 다시 쓰고 나머지 ZIP 항목은 원래 바이트 그대로 복사한다 (``package``).
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import posixpath
import re
from collections.abc import Callable, Hashable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass, field

from lxml import etree

from app.documents.editing import diff, package
from app.documents.editing.compare import word_parts
from app.documents.editing.docx import (
    _COLORS,
    _HEX,
    LINE_BREAK,
    WALL,
    ParagraphView,
    _describe_format,
)
from app.documents.editing.text import (
    SNIPPET_CHARS,
    Change,
    Edit,
    EditError,
    TextFormat,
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

HWPX_OPS = (
    "replace",
    "fill_cell",
    "format",
    "insert_paragraph",
    "delete_paragraph",
    "move_paragraph",
    "insert_row",
    "delete_row",
)
"""한글 문서에서 지금 할 수 있는 수정 종류."""

_MARK = "okdoit-paragraph"
"""호출을 시작할 때의 문단 번호를 다는 임시 속성 (저장 전에 지운다)."""
_TABLE_MARK = "okdoit-table"
"""호출을 시작할 때의 표 순서를 다는 임시 속성 (넘침 알림이 같은 표를 비교하도록)."""
_TEMPORARY = (_MARK, _TABLE_MARK)

MARK_FORMAT = TextFormat(color="red")
"""고친 곳 표시(``apply_some(mark=...)``)에 쓰는 서식: 공문서 검토 관행대로 빨간 글자."""

_CHAR_PR_ORDER = (
    "fontRef", "ratio", "spacing", "relSz", "offset", "italic", "bold", "underline",
    "strikeout", "outline", "shadow", "emboss", "engrave", "supscript", "subscript",
)  # fmt: skip
"""``hh:charPr`` 자식의 스키마 순서 (한글이 쓰는 순서)."""
_AUTO_COLORS = frozenset({"auto", "default", "none", "기본", "기본색", "자동"})
_NO_HIGHLIGHT = frozenset({"none", "no", "off", "없음", "빼기"})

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
_INNER_CTRLS = {"footNote": "각주", "endNote": "미주"}
"""글이 든 컨트롤 → 위치 표시. 그 컨트롤을 품은 문단 바로 뒤에 보여준다."""
_BOX_PARENTS = {"drawText": "글상자", "caption": "캡션"}
"""개체(도형·그림·표) 안에서 문단 목록(``hp:subList``)을 품는 요소 → 위치 표시."""

_HIDDEN_STYLES = frozenset({"바탕글", "본문", "각주", "미주", "Normal", "Body"})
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
        holds: 이 문단에 든 표·각주·미주·글상자·캡션의 이름 (예: ``("표3", "각주 1")``). 보기에서
            ``(표3 자리)`` 로 보여준다. 그 개체의 문단은 이 문단 바로 뒤에 ``(각주 1)`` 같은 위치로 나온다.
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


@dataclass(frozen=True)
class _Cell:
    """표 칸 하나의 격자 자리 (0부터).

    Attributes:
        element: ``hp:tc``.
        row: 시작 행.
        col: 시작 열.
        rows: 합친 행 수.
        cols: 합친 열 수.
    """

    element: etree._Element
    row: int
    col: int
    rows: int
    cols: int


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
        self._marked_total = 0  # 호출을 시작할 때의 문단 수 (``_mark``). 호출 밖이면 0
        # 각주·미주·글상자·캡션 번호 (문단을 훑을 때 문서 전체에서 센다)
        self._objects: dict[str, int] = {}
        self._marking: TextFormat | None = None  # 고친 곳 표시 서식 (``apply_some(mark=...)`` 동안)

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
            self._objects = {}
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
        """문단과, 그 문단에 든 표의 칸·각주·미주·글상자·캡션 문단을 순서대로 ``found`` 에 넣는다.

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
                    self._boxes(child, part, place, holds, found)
                elif _is(child, "ctrl"):
                    for control in child:
                        kind = _local(control)
                        if kind in _NOTE_CTRLS and notes is not None:
                            notes.append((kind, control, part, place.section))
                        elif kind in _INNER_CTRLS:
                            label = self._object_label(_INNER_CTRLS[kind])
                            holds.append(label)
                            self._inner(control, part, place, label, found)
                elif isinstance(child.tag, str) and not (_is(child, "t") or _is(child, "secPr")):
                    self._boxes(child, part, place, holds, found)

    def _object_label(self, kind: str) -> str:
        """다음 개체 번호를 붙인 위치 표시 (예: ``"각주 2"``)."""
        self._objects[kind] = self._objects.get(kind, 0) + 1
        return f"{kind} {self._objects[kind]}"

    def _inner(
        self,
        element: etree._Element,
        part: str,
        place: _Place,
        label: str,
        found: list["_Found"],
    ) -> None:
        """각주·미주·글상자 같은 개체의 문단 목록(``hp:subList``)을 ``label`` 자리로 훑는다."""
        inner = _Place(prefix=label, section=place.section)
        for sub in _children(element, "subList"):
            for paragraph in _children(sub, "p"):
                self._walk(paragraph, part, inner, [0], found, None)

    def _boxes(
        self,
        element: etree._Element,
        part: str,
        place: _Place,
        holds: list[str],
        found: list["_Found"],
    ) -> None:
        """도형·그림·표 안의 글상자와 캡션 문단을 훑는다 (표 칸은 ``_table`` 이 따로 훑는다)."""
        for parent, kind in _text_boxes(element):
            label = self._object_label(kind)
            holds.append(label)
            self._inner(parent, part, place, label, found)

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

    def apply_some(
        self, edits: Sequence[Edit], mark: TextFormat | None = None
    ) -> tuple[list[Change], list[EditError]]:
        """수정을 순서대로 적용하고, 적용할 수 없는 수정은 그 수정만 되돌리고 건너뛴다.

        문단 번호(``paragraph``·``target``)는 이 호출을 시작할 때의 번호다. 앞 수정이 문단을 넣거나 지우거나
        옮겨도 같은 문단을 가리킨다. ``old_text`` 는 앞 수정을 적용한 글자에서 찾는다. 쪽을 넘지 못하는 표의
        글자가 크게 늘면 그 수정의 요약에 알림을 붙인다.

        Args:
            edits: 적용할 수정 (1개 이상).
            mark: 고친 곳 표시 서식 (예: ``MARK_FORMAT``). 주면 바꾸거나 새로 넣은 글자(바꾼 글자, 채운 칸, 새
                문단, 새 행의 값)에 이 서식을 입힌다. 지운 글자는 표시하지 않는다.

        Returns:
            ``(성공한 수정의 바뀐 곳 요약, 실패한 수정의 오류)``.

        Raises:
            EditError: 수정이 없을 때.
        """
        if not edits:
            raise EditError("No edits were given.")
        self._mark()
        self._marking = mark
        try:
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
        finally:
            self._unmark()
            self._marking = None
        return changes, failures

    def apply_edits(self, edits: Sequence[Edit], mark: TextFormat | None = None) -> list[Change]:
        """수정을 순서대로 적용한다. 하나라도 실패하면 아무것도 적용하지 않는다.

        Args:
            edits: 적용할 수정 (1개 이상).
            mark: 고친 곳 표시 서식 (``apply_some`` 참고).

        Returns:
            바뀐 곳 요약.

        Raises:
            EditError: 수정이 없거나, 어느 수정이든 적용할 수 없을 때 (첫 실패의 오류).
        """
        snapshot = self._snapshot()
        changes, failures = self.apply_some(edits, mark)
        if failures:
            self._restore(snapshot)
            self._unmark()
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

    def _mark(self) -> None:
        """문단과 표에 지금 번호를 임시 속성으로 단다. 앞 수정이 구조를 바꿔도 원래 것을 찾는다."""
        self._unmark()
        for paragraph in self.paragraphs:
            paragraph.element.set(_MARK, str(paragraph.number))
        self._marked_total = len(self.paragraphs)
        count = 0
        for part in self._sections:
            for element in self._root(part).iter():
                if _is(element, "tbl"):
                    count += 1
                    element.set(_TABLE_MARK, str(count))

    def _unmark(self) -> None:
        """임시 속성을 모두 지운다 (저장할 XML 에 남지 않게)."""
        for root in self._roots.values():
            for element in root.iter():
                if isinstance(element.tag, str):
                    for name in _TEMPORARY:
                        element.attrib.pop(name, None)
        self._marked_total = 0

    def _number(self, paragraph: Paragraph) -> int:
        """문단의 (호출을 시작할 때의) 번호. 이번 호출에서 새로 생긴 문단이면 지금 번호."""
        mark = paragraph.element.get(_MARK)
        return int(mark) if mark is not None else paragraph.number

    def _dispatch(self, index: int, edit: Edit) -> Change:
        handlers = {
            "replace": self._replace,
            "fill_cell": self._fill_cell,
            "format": self._format,
            "insert_paragraph": self._insert_paragraph,
            "delete_paragraph": self._delete_paragraph,
            "move_paragraph": self._move_paragraph,
            "insert_row": self._insert_row,
            "delete_row": self._delete_row,
        }
        handler = handlers.get(edit.op)
        if handler is None:
            raise EditError(
                f"Edit {index}: op {edit.op!r} is not available for Hangul (HWPX) documents yet. "
                f"Use one of: {', '.join(HWPX_OPS)}.",
                index,
            )
        return handler(index, edit)

    def _paragraph(self, index: int, ref: str | None, name: str = "paragraph") -> Paragraph:
        """수정의 문단 번호(``"p12"``)가 가리키는 문단. 번호는 호출을 시작할 때의 번호다."""
        if not ref or not ref.strip():
            raise EditError(f'Edit {index}: {name} is required (for example "p12").', index)
        match = _PARAGRAPH_REF.fullmatch(ref.strip())
        if not match:
            raise EditError(f'Edit {index}: {name} must look like "p12".', index)
        number = int(match.group(1))
        paragraphs = self.paragraphs
        total = self._marked_total or len(paragraphs)
        if not 1 <= number <= total:
            raise EditError(
                f"Edit {index}: paragraph p{number} does not exist "
                f"(the document has p1 to p{total}).",
                index,
            )
        if not self._marked_total:
            return paragraphs[number - 1]
        for paragraph in paragraphs:
            if paragraph.element.get(_MARK) == str(number):
                return paragraph
        raise EditError(
            f"Edit {index}: paragraph p{number} was removed by an earlier edit in this call.", index
        )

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
            in_urls = [
                self._number(p) for p, s in hits if in_url(url_spans(p.text), s, s + len(old))
            ]
        by_paragraph: dict[int, tuple[Paragraph, list[int]]] = {}
        for paragraph, start in hits:
            _check_editable(index, paragraph, self._number(paragraph))
            _, starts = by_paragraph.setdefault(paragraph.number, (paragraph, []))
            if not starts or start >= starts[-1] + len(old):  # replace_all 은 겹치지 않게
                starts.append(start)
        first = hits[0][0]
        lost, count, places = 0, 0, []
        for paragraph, starts in by_paragraph.values():
            number = self._number(paragraph)
            editor = _Editor(paragraph.element, index, number)
            for start in starts:
                span = editor.glyphs[start : start + len(old)]
                lost += diff.lost_formatting(
                    old, new, [g.key for g in span], [g.wall for g in span]
                )
            # 같은 문단 안에서는 뒤에서부터 고쳐야 앞쪽 글자 위치가 그대로다.
            for start in reversed(starts):
                editor.replace(start, old, new)
            editor.commit()
            for order, start in enumerate(starts):
                self._mark_changed(
                    paragraph.element, start + order * (len(new) - len(old)), old, new
                )
            self._changed(paragraph)
            count += len(starts)
            places.extend([number] * len(starts))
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
            self._number(first),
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
        number = self._number(paragraph)
        if paragraph.text:
            raise EditError(
                f"Edit {index}: old_text is empty, but paragraph p{number} is not empty. "
                "Put the text to change in old_text.",
                index,
            )
        _check_editable(index, paragraph, number)
        _check_new_text(index, new)
        editor = _Editor(paragraph.element, index, number)
        editor.fill(new)
        editor.commit()
        self._mark_text(paragraph.element, 0, len(new))
        self._changed(paragraph)
        where = f" ({paragraph.location})" if paragraph.location else ""
        note = f"filled empty paragraph p{number}{where}"
        return Change(index, number, 1, "", snippets("", new)[1], note=note)

    # --- 글자 서식 ----------------------------------------------------------------------------------

    def _format(self, index: int, edit: Edit) -> Change:
        """``old_text``(없으면 ``paragraph`` 문단 전체)의 글자 서식을 바꾼다.

        범위 경계에서 run 을 나누고, 가운데 run 은 원래 글자 모양을 복사해 고친 새 글자 모양 번호를 쓴다
        (``_derive``). 표·그림 같은 개체(``￼``)는 서식을 바꾸지 않는다.
        """
        wanted = edit.format
        if wanted is None or wanted.is_empty():
            raise EditError(
                f'Edit {index}: format is required for op "format" (for example '
                '{"bold": true} or {"color": "red"}).',
                index,
            )
        _check_format(index, wanted)
        old = edit.old_text.replace("\r\n", "\n")
        if not old:
            if not edit.paragraph:
                raise EditError(
                    f"Edit {index}: set old_text (the text to format), or leave it empty and set "
                    'paragraph (for example "p12") to format the whole paragraph.',
                    index,
                )
            target = self._paragraph(index, edit.paragraph)
            if not target.text.replace(WALL, "").strip():
                raise EditError(
                    f"Edit {index}: paragraph p{self._number(target)} has no text to format.", index
                )
            hits = [(target, 0, len(target.text))]
        else:
            target = self._paragraph(index, edit.paragraph) if edit.paragraph else None
            targets = [target] if target is not None else self.paragraphs
            hits = [(p, s, len(old)) for p in targets for s in diff.find_all(p.text, old)]
            if not hits:
                raise self._not_found(index, old, targets, edit.paragraph)
            if len(hits) > 1 and not edit.replace_all:
                raise EditError(
                    f"Edit {index}: old_text appears {len(hits)} times. Include more surrounding "
                    'text so that it matches exactly one place, set paragraph (for example "p12") '
                    "to search only one paragraph, or set replace_all to format every occurrence.",
                    index,
                )
        by_paragraph: dict[int, tuple[Paragraph, list[tuple[int, int]]]] = {}
        for paragraph, start, length in hits:
            if paragraph.tracked:
                raise EditError(
                    f"Edit {index}: paragraph p{self._number(paragraph)} has tracked changes, so "
                    "its formatting cannot be changed yet.",
                    index,
                )
            _, spans = by_paragraph.setdefault(paragraph.number, (paragraph, []))
            if not spans or start >= spans[-1][0] + spans[-1][1]:
                spans.append((start, length))
        changed = 0
        places: list[int] = []
        for paragraph, spans in by_paragraph.values():
            for start, length in reversed(spans):
                changed += _restyle(
                    paragraph.element, start, length, lambda key: self._derive(index, key, wanted)
                )
            places.extend([self._number(paragraph)] * len(spans))
            self._changed(paragraph)
        if not changed:
            raise EditError(
                f"Edit {index}: the text already has that formatting, so nothing changed.", index
            )
        first, start, length = hits[0]
        sample = first.text[start : start + length]
        where = f"p{places[0]}"
        if len(places) > 1:
            numbers = list(dict.fromkeys(places))
            shown = ", ".join(f"p{n}" for n in numbers[:30])
            more = f" and {len(numbers) - 30} more" if len(numbers) > 30 else ""
            where = f"{len(places)} places in {len(numbers)} paragraphs ({shown}{more})"
        note = f"formatted {where} as {_describe_format(wanted)}: {_shorten(sample)!r}"
        return Change(
            index, places[0], len(places), "", "", kind="format", note=note, places=tuple(places)
        )

    def _mark_changed(self, paragraph: etree._Element, start: int, old: str, new: str) -> None:
        """바꾼 글자 중 달라진 낱말에만 고친 곳 표시를 입힌다.

        모델이 ``old_text`` 에 앞뒤 글자를 넉넉히 넣어도 그대로인 글자는 칠하지 않는다. 낱말 단위는 화면의
        변경이력과 같다 (``compare.word_parts``).

        Args:
            paragraph: 바꾼 문단 (``new`` 가 이미 들어 있다).
            start: 문단 글자에서 ``new`` 가 시작하는 자리.
            old: 바꾸기 전 글자.
            new: 바꾼 글자.
        """
        if self._marking is None:
            return
        position = start
        for part in word_parts(old, new):
            if part.op == "delete":
                continue
            if part.op == "insert" and part.text.strip():
                self._mark_text(paragraph, position, len(part.text))
            position += len(part.text)

    def _mark_text(self, paragraph: etree._Element, start: int, length: int) -> None:
        """고친 곳 표시: 표시 서식이 켜져 있으면 문단 글자 ``[start, start + length)`` 에 입힌다."""
        wanted = self._marking
        if wanted is None or length <= 0:
            return
        _restyle(paragraph, start, length, lambda key: self._derive(0, key, wanted))

    def _char_properties(self, index: int) -> etree._Element:
        """``header.xml`` 의 글자 모양 목록(``hh:charProperties``)."""
        head = self._root(self._header) if self._header is not None else None
        found = (
            next((e for e in head.iter() if _is(e, "charProperties", _HH)), None)
            if head is not None
            else None
        )
        if found is None:
            raise EditError(
                f"Edit {index}: this document has no list of character shapes (header.xml), so "
                "its formatting cannot be changed.",
                index,
            )
        return found

    def _derive(self, index: int, key: str, wanted: TextFormat) -> str:
        """글자 모양 ``key`` 에 ``wanted`` 를 입힌 글자 모양 번호.

        같은 모양이 목록에 이미 있으면 그 번호를 쓰고, 없으면 원래 모양을 복사해 고친 것을 목록 끝에 붙인다.
        한글은 글자 모양을 ``id`` 가 아니라 목록 자리로 찾으므로 새 번호는 목록 길이다.
        """
        props = self._char_properties(index)
        shapes = [e for e in props if _is(e, "charPr", _HH)]
        try:
            base = shapes[int(key)]
        except (ValueError, IndexError):
            raise EditError(
                f"Edit {index}: the text uses a character shape ({key}) that is not in the "
                "document's list, so its formatting cannot be changed.",
                index,
            ) from None
        shape = deepcopy(base)
        shape.tail = None
        _apply_format(shape, wanted)
        wanted_key = _shape_key(shape)
        for position, existing in enumerate(shapes):
            if _shape_key(existing) == wanted_key:
                return str(position)
        shape.set("id", str(len(shapes)))
        if shapes:
            shapes[-1].addnext(shape)
        else:
            props.append(shape)
        props.set("itemCnt", str(len(shapes) + 1))
        assert self._header is not None
        self._dirty.add(self._header)
        return str(len(shapes))

    def _table_sizes(self) -> dict[str, int]:
        """쪽을 넘지 못하는 표마다 지금 글자 수 (넘침 알림의 기준). 열쇠는 표의 임시 번호(``_TABLE_MARK``)."""
        sizes: dict[str, int] = {}
        for paragraph in self.paragraphs:
            key = _table_key(paragraph.element) if paragraph.rigid else None
            if key is not None:
                sizes[key] = sizes.get(key, 0) + len(paragraph.text)
        return sizes

    def _overflow(self, change: Change, baseline: dict[str, int], warned: set[str]) -> Change:
        """바꾼 문단이 든 표가 쪽을 넘지 못하는 표이고 글자가 크게 늘었으면 요약에 알림을 붙인다."""
        sizes = self._table_sizes()
        by_mark = {p.element.get(_MARK): p for p in self.paragraphs}
        grown = []
        for number in dict.fromkeys(change.places or (change.line,)):
            paragraph = by_mark.get(str(number))
            if paragraph is None or not paragraph.rigid or paragraph.table is None:
                continue
            key = _table_key(paragraph.element)
            if key is None or key in warned:
                continue
            before, after = baseline.get(key, 0), sizes.get(key, 0)
            if after > before * _OVERFLOW_RATIO and after - before > _OVERFLOW_CHARS:
                warned.add(key)
                grown.append(paragraph.table)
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

    # --- 이름표 옆 칸 채우기 --------------------------------------------------------------------------

    def _fill_cell(self, index: int, edit: Edit) -> Change:
        """이름표 칸(``target``, 예: ``"성명"``) 옆 칸에 값을 쓴다.

        값 칸은 이름표 칸의 오른쪽 칸이고, 오른쪽에 칸이 없으면 아래 칸이다. 값 칸이 비어 있으면 채우고, 글자가
        든 문단이 하나면 그 글자를 통째로 바꾼다. ``paragraph`` 를 주면 그 문단이 든 표(또는 그 문단이 품은 표)
        안에서만 찾는다.
        """
        label = (edit.target or "").strip()
        if not label or not _label_key(label):
            raise EditError(
                f"Edit {index}: target is required: the label written in the cell next to the "
                'cell to fill, such as "성명".',
                index,
            )
        new = edit.new_text.replace("\r\n", "\n")
        if not new.strip():
            raise EditError(
                f"Edit {index}: new_text is the value to write into the cell and cannot be empty.",
                index,
            )
        _check_new_text(index, new)
        tables = self._tables_for(index, edit.paragraph)
        by_element = {p.element: p for p in self.paragraphs}
        key = _label_key(label)
        found: list[tuple[_Cell, _Cell | None]] = []
        for table in tables:
            cells = _grid(table)
            if cells is None:
                continue
            for cell in cells:
                text = " ".join(by_element[x].text for x in _cell_paragraphs(cell.element))
                if _label_key(text) == key:
                    found.append((cell, _value_cell(cells, cell)))
        where = f"the tables of paragraph {edit.paragraph}" if edit.paragraph else "the tables"
        if not found:
            raise EditError(
                f"Edit {index}: no table cell in {where} has exactly the label {label!r} (spaces "
                "and a trailing colon are ignored). Copy the label from the view, or fill the "
                "cell by its paragraph label (op replace with paragraph and an empty old_text).",
                index,
            )
        if len(found) > 1:
            places = []
            for cell, _ in found[:5]:
                first = by_element[next(_cell_paragraphs(cell.element))]
                places.append(f"p{self._number(first)} ({first.location})")
            raise EditError(
                f"Edit {index}: {len(found)} cells have the label {label!r}: "
                f"{', '.join(places)}. Set paragraph to a paragraph of the right table (for "
                'example "p12") to choose one.',
                index,
            )
        cell, value = found[0]
        label_paragraph = by_element[next(_cell_paragraphs(cell.element))]
        if value is None:
            raise EditError(
                f"Edit {index}: the cell labeled {label!r} ({label_paragraph.location}) has no "
                "cell to its right or below it. Fill a cell by its paragraph label instead (op "
                "replace with paragraph and an empty old_text).",
                index,
            )
        paragraphs = [by_element[x] for x in _cell_paragraphs(value.element)]
        written = [x for x in paragraphs if x.text]
        target = paragraphs[0] if not written else written[0]
        number = self._number(target)
        if len(written) > 1:
            raise EditError(
                f"Edit {index}: the cell next to {label!r} ({target.location}) has several "
                "paragraphs with text. Change them with op replace instead.",
                index,
            )
        _check_editable(index, target, number)
        before = target.text
        editor = _Editor(target.element, index, number)
        if before:
            editor.replace(0, before, new)
        else:
            editor.fill(new)
        editor.commit()
        self._mark_text(target.element, 0, len(new))
        self._changed(target)
        old_snip, new_snip = snippets(before, new)
        note = f"filled the cell next to {label!r}, p{number} ({target.location}): {new_snip!r}"
        if before:
            note += f" (replaced its old value {old_snip!r})"
        return Change(index, number, 1, old_snip, new_snip, kind="fill_cell", note=note)

    def _tables_for(self, index: int, ref: str | None) -> list[etree._Element]:
        """이름표를 찾을 표들. ``ref`` 가 없으면 문서의 모든 표 (구역 순서, 중첩 표 포함)."""
        if not ref:
            return [e for part in self._sections for e in self._root(part).iter() if _is(e, "tbl")]
        paragraph = self._paragraph(index, ref)
        inner = next((a for a in paragraph.element.iterancestors() if _is(a, "tbl")), None)
        if inner is not None:
            return [inner, *(e for e in inner.iter() if _is(e, "tbl") and e is not inner)]
        held = [e for e in paragraph.element.iter() if _is(e, "tbl")]
        if not held:
            raise EditError(
                f"Edit {index}: paragraph {ref} is not in a table and holds no table. Set "
                "paragraph to any paragraph of the table that has the label.",
                index,
            )
        return held

    # --- 문단 넣기·지우기·옮기기 ----------------------------------------------------------------------

    def _insert_paragraph(self, index: int, edit: Edit) -> Change:
        """기준 문단 앞이나 뒤에 새 문단을 넣는다. ``new_text`` 의 줄마다 문단 하나.

        새 문단은 이웃 문단의 모양(문단 모양·스타일 번호, 글자 모양 번호)을 그대로 쓴다. 개조식 기호(``-``,
        ``○``)는 글자이므로 ``new_text`` 에 넣어야 한다.
        """
        reference = self._paragraph(index, edit.paragraph)
        number = self._number(reference)
        position = _position(index, edit)
        text = re.sub(r"\n{2,}", "\n", edit.new_text.replace("\r\n", "\n")).strip("\n")
        lines = text.split("\n")
        if not text.strip() or any(not line.strip() for line in lines):
            raise EditError(
                f"Edit {index}: new_text is the text of the new paragraph and cannot be empty "
                "(empty paragraphs cannot be added).",
                index,
            )
        for line in lines:
            _check_new_text(index, line)
        if position == "before" and _has_section_settings(reference.element):
            raise EditError(
                f"Edit {index}: paragraph p{number} starts a section and holds its page "
                "settings, so nothing can be inserted before it. Insert after it instead.",
                index,
            )
        model = _model_paragraph(reference.element, position)
        key = _text_key(model)
        anchor = reference.element
        for line in lines:
            new = _blank_paragraph(model, key, line)
            self._mark_text(new, 0, len(line))
            if position == "after":
                anchor.addnext(new)
                anchor = new
            else:
                reference.element.addprevious(new)
        self._changed(reference)
        count = f"{len(lines)} paragraphs" if len(lines) > 1 else "a paragraph"
        where = f" ({reference.location})" if reference.location else ""
        note = f"inserted {count} {position} p{number}{where}: {_shorten(text)!r}"
        if model is not reference.element:
            source = next((p for p in self.paragraphs if p.element is model), None)
            if source is not None:
                note += f" (formatted like p{self._number(source)})"
        return Change(index, number, len(lines), "", _shorten(text), kind=edit.op, note=note)

    def _check_movable(self, index: int, paragraph: Paragraph, action: str) -> None:
        """문단을 지우거나 옮겨도 되는지. 구역 설정·머리글·문단 밖으로 이어지는 필드는 거절한다."""
        number = self._number(paragraph)
        element = paragraph.element
        if _has_section_settings(element):
            raise EditError(
                f"Edit {index}: paragraph p{number} starts a section and holds its page "
                f"settings, so it cannot be {action}.",
                index,
            )
        controls = {_local(e) for e in element.iter() if isinstance(e.tag, str)}
        if controls & set(_NOTE_CTRLS):
            raise EditError(
                f"Edit {index}: paragraph p{number} holds the header or footer settings of the "
                f"page, so it cannot be {action}.",
                index,
            )
        begins = {e.get("id", "") for e in element.iter() if _is(e, "fieldBegin")}
        ends = {e.get("beginIDRef", "") for e in element.iter() if _is(e, "fieldEnd")}
        if begins != ends:
            raise EditError(
                f"Edit {index}: paragraph p{number} is part of a field (form field, link or "
                f"memo) that continues into another paragraph, so it cannot be {action}.",
                index,
            )

    def _delete_paragraph(self, index: int, edit: Edit) -> Change:
        """문단을 지운다. 칸·머리글의 마지막 문단이면 글자만 비운다 (한글은 빈 문단 목록을 못 연다)."""
        paragraph = self._paragraph(index, edit.paragraph)
        number = self._number(paragraph)
        self._check_movable(index, paragraph, "deleted")
        if paragraph.tracked:
            raise EditError(
                f"Edit {index}: paragraph p{number} has tracked changes, so it cannot be deleted "
                "yet. Ask the user to accept or reject them in Hangul first.",
                index,
            )
        if paragraph.container:
            tables = ", ".join(paragraph.holds) or "a table"
            raise EditError(
                f"Edit {index}: paragraph p{number} holds {tables}. Deleting a whole table is "
                "not available for Hangul documents yet; delete its rows with delete_row, or "
                "ask the user to delete it in Hangul.",
                index,
            )
        if WALL in paragraph.text:
            raise EditError(
                f"Edit {index}: paragraph p{number} has a picture, footnote or other object "
                f"(shown as {WALL}) that would be deleted with it. Ask the user to delete it in "
                "Hangul, or change only its text with op replace.",
                index,
            )
        element = paragraph.element
        parent = element.getparent()
        assert parent is not None
        note = f"deleted paragraph p{number}: {_shorten(paragraph.text)!r}"
        if _is(parent, "subList") and sum(1 for _ in _children(parent, "p")) == 1:
            _clear_paragraph(element)
            note += (
                " (its text was removed but the empty paragraph stays, because a table cell, "
                "header or footer must keep a paragraph)"
            )
        else:
            parent.remove(element)
        self._changed(paragraph)
        return Change(index, number, 1, _shorten(paragraph.text), "", kind=edit.op, note=note)

    def _move_paragraph(self, index: int, edit: Edit) -> Change:
        """문단을 모양 그대로 ``target`` 문단 앞이나 뒤로 옮긴다 (표를 품은 문단이면 표도 같이)."""
        paragraph = self._paragraph(index, edit.paragraph)
        target = self._paragraph(index, edit.target, "target")
        number, destination = self._number(paragraph), self._number(target)
        position = _position(index, edit)
        element = paragraph.element
        if element is target.element:
            raise EditError(
                f"Edit {index}: target must be a different paragraph from p{number}.", index
            )
        if any(a is element for a in target.element.iterancestors()):
            raise EditError(
                f"Edit {index}: target p{destination} is inside the table held by p{number}, so "
                "the paragraph cannot be moved there.",
                index,
            )
        self._check_movable(index, paragraph, "moved")
        if position == "before" and _has_section_settings(target.element):
            raise EditError(
                f"Edit {index}: target p{destination} starts a section and holds its page "
                "settings, so nothing can be moved before it. Move it after p"
                f"{destination} instead.",
                index,
            )
        source = element.getparent()
        assert source is not None
        if _is(source, "subList") and sum(1 for _ in _children(source, "p")) == 1:
            raise EditError(
                f"Edit {index}: paragraph p{number} is the only paragraph of its table cell, "
                "header or footer, so it cannot be moved away. Insert a copy with "
                "insert_paragraph and clear this one instead.",
                index,
            )
        if position == "after":
            target.element.addnext(element)
        else:
            target.element.addprevious(element)
        _drop_cache(element)
        self._dirty.add(paragraph.part)
        self._changed(target)
        note = f"moved paragraph p{number} {position} p{destination}: {_shorten(paragraph.text)!r}"
        if paragraph.holds:
            note += f" (with {', '.join(paragraph.holds)} it holds)"
        return Change(index, number, 1, _shorten(paragraph.text), "", kind=edit.op, note=note)

    # --- 표 행 넣기·지우기 ---------------------------------------------------------------------------

    def _row_of(self, index: int, edit: Edit) -> tuple[Paragraph, etree._Element, list[_Cell], str]:
        """수정의 ``paragraph`` 가 든 칸과 그 표. ``(문단, 표, 칸 목록, "표1 2행" 같은 위치)``."""
        paragraph = self._paragraph(index, edit.paragraph)
        number = self._number(paragraph)
        cell = next((a for a in paragraph.element.iterancestors() if _is(a, "tc")), None)
        row = cell.getparent() if cell is not None else None
        table = row.getparent() if row is not None else None
        if cell is None or table is None or not _is(table, "tbl"):
            raise EditError(
                f"Edit {index}: paragraph p{number} is not in a table cell. Set paragraph to a "
                "paragraph inside the row, such as one labeled (표1 2행 1열).",
                index,
            )
        cells = _grid(table)
        if cells is None:
            raise EditError(
                f"Edit {index}: the table of p{number} has cell addresses that do not match its "
                "rows, so its rows cannot be changed safely. Ask the user to change it in Hangul.",
                index,
            )
        last = (paragraph.location or "").split(" › ")[-1]
        found = re.search(r"표\d+ [\d~]+행", last)
        label = found.group(0) if found else f"the row of p{number}"
        if any(_local(e) in _TRACK_MARKS for e in row.iter() if isinstance(e.tag, str)):
            raise EditError(
                f"Edit {index}: {label} has tracked changes. Ask the user to accept or reject "
                "them in Hangul first.",
                index,
            )
        return paragraph, table, cells, label

    def _insert_row(self, index: int, edit: Edit) -> Change:
        """표 행 앞이나 뒤에 행을 넣는다. 칸 모양은 이웃 행을 따르고 ``cells`` 값을 왼쪽부터 칸마다 넣는다.

        위아래로 합친 칸 가운데에 넣으면 그 칸을 한 행 늘린다 (새 행에 그 자리 칸은 없다). 합친 칸이 끝나는
        자리에 넣으면 늘리지 않고 새 행이 자기 칸을 갖는다. ``cells`` 는 새 행의 칸 수와 같아야 한다: 모자라면 값이
        왼쪽으로 밀려 다른 열에 들어가도 알 수 없기 때문이다.
        """
        paragraph, table, cells, label = self._row_of(index, edit)
        number = self._number(paragraph)
        position = _position(index, edit)
        cell = next(a for a in paragraph.element.iterancestors() if _is(a, "tc"))
        mine = next(c for c in cells if c.element is cell)
        boundary = mine.row + mine.rows if position == "after" else mine.row
        total = max(c.row + c.rows for c in cells)
        columns = max(c.col + c.cols for c in cells)
        template = boundary - 1 if position == "after" else boundary
        starting = [c for c in cells if c.row == template]
        header = bool(starting) and all(c.element.get("header") == "1" for c in starting)
        if header and position == "after" and template + 1 < total:
            template += 1  # 머리글 행(굵게·배경) 대신 아래 데이터 행의 모양을 따른다
        values = [v.replace("\r\n", "\n") for v in (edit.cells or ())]
        if not any(v.strip() for v in values):
            raise EditError(
                f"Edit {index}: cells must list the values of the new row, from left to right.",
                index,
            )
        for value in values:
            if "\n" in value or _FORBIDDEN_CHARS.search(value) or WALL in value:
                raise EditError(
                    f"Edit {index}: cell values cannot contain line breaks (use {LINE_BREAK}), "
                    f"control characters or {WALL}.",
                    index,
                )
        crossing = [c for c in cells if c.row < boundary < c.row + c.rows]
        covered = {col for c in crossing for col in range(c.col, c.col + c.cols)}
        slots: list[tuple[_Cell, int, int]] = []  # (모양을 따를 칸, 열, 열 수)
        col = 0
        while col < columns:
            source = _cell_at(cells, template, col) if col not in covered else None
            if source is None:
                col += 1
                continue
            stop = col
            while stop < source.col + source.cols and stop not in covered:
                stop += 1
            slots.append((source, col, stop - col))
            col = stop
        if not slots:
            raise EditError(
                f"Edit {index}: every column at that place is part of a cell merged from the "
                "row above, so a row cannot be inserted there.",
                index,
            )
        ended = [c for c in cells if c.rows > 1 and c.row + c.rows == boundary]
        outside = ", ".join(repr(_shorten(_cell_text(c.element))) for c in ended)
        if len(values) != len(slots):
            columns_of = " | ".join(_column_name(cells, col) for _, col, _ in slots)
            message = (
                f"Edit {index}: cells has {len(values)} values, but the new row has {len(slots)} "
                f"cells: {columns_of}. Give one value for each cell from left to right, with an "
                'empty string ("") for a cell to leave empty.'
            )
            if ended:
                message += (
                    f" The merged cell {outside} ends just above the new row, so the new row has "
                    "its own cell in that column."
                )
            raise EditError(message, index)
        height = _row_height(cells, template)
        for c in cells:
            if c in crossing:
                _set_cell(c.element, rows=c.rows + 1)
                _add_height(c.element, "cellSz", height)
            elif c.row >= boundary:
                _set_cell(c.element, row=c.row + 1)
        rows = list(_children(table, "tr"))
        new_row = _make(rows[0], "tr")
        for key, value in rows[0].attrib.items():
            if key not in _TEMPORARY:
                new_row.set(key, value)
        for (source, col, span), value in zip(slots, values, strict=True):
            new_cell = _new_cell(source, boundary, col, span, height, value)
            for written in _cell_paragraphs(new_cell):
                self._mark_text(written, 0, len(_paragraph_text(written)))
            new_row.append(new_cell)
        if boundary < len(rows):
            rows[boundary].addprevious(new_row)
        else:
            rows[-1].addnext(new_row)
        _bump(table, "rowCnt", 1)
        _add_height(table, "sz", height)
        self._changed(paragraph)
        summary = _shorten(" | ".join(values))
        note = f"inserted a table row {position} {label}: {summary!r}"
        if crossing:
            note += (
                f" ({len(crossing)} cell(s) merged across rows were made one row taller, so the "
                "new row has no cell of its own in those columns)"
            )
        if ended:
            note += (
                f"; the merged cell {outside} ends just above the new row and was not extended, so "
                "the new row has its own cell in that column. Tell the user they can merge them "
                "in Hangul if the row belongs to that group"
            )
        if paragraph.rigid:
            note += (
                "; this table cannot break across pages: if it no longer fits on its page, its "
                "bottom may be cut off. Ask the user to open the file in Hangul and check it"
            )
        return Change(index, number, 1, "", summary, kind=edit.op, note=note)

    def _delete_row(self, index: int, edit: Edit) -> Change:
        """``paragraph`` 가 든 표 행을 지운다. 위아래로 합친 칸은 한 행 줄인다 (글자는 남는다)."""
        paragraph, table, cells, label = self._row_of(index, edit)
        number = self._number(paragraph)
        cell = next(a for a in paragraph.element.iterancestors() if _is(a, "tc"))
        mine = next(c for c in cells if c.element is cell)
        if mine.rows > 1:
            raise EditError(
                f"Edit {index}: the cell of p{number} is merged across rows "
                f"{mine.row + 1}~{mine.row + mine.rows}, so it is not clear which row to delete. "
                "Set paragraph to a paragraph in a cell of only that row.",
                index,
            )
        row = mine.row
        rows = list(_children(table, "tr"))
        if len(rows) == 1:
            raise EditError(
                f"Edit {index}: {label} is the only row of its table. Deleting a whole table is "
                "not available for Hangul documents yet.",
                index,
            )
        doomed = [c for c in cells if c.row == row and c.rows == 1]
        for c in doomed:
            fields = [e for e in c.element.iter() if _is(e, "fieldBegin") or _is(e, "fieldEnd")]
            begins = {e.get("id", "") for e in fields if _is(e, "fieldBegin")}
            ends = {e.get("beginIDRef", "") for e in fields if _is(e, "fieldEnd")}
            if begins != ends:
                raise EditError(
                    f"Edit {index}: {label} has a field that continues outside the row, so it "
                    "cannot be deleted.",
                    index,
                )
        by_element = {p.element: p for p in self.paragraphs}
        values = []
        for c in doomed:
            inside = [by_element[x].text for x in _cell_paragraphs(c.element)]
            values.append(" ".join(x for x in inside if x))
        height = _row_height(cells, row)
        following = rows[row + 1] if row + 1 < len(rows) else None
        for c in cells:
            if c.row < row < c.row + c.rows:
                _set_cell(c.element, rows=c.rows - 1)
                _add_height(c.element, "cellSz", -height)
            elif c.row == row and c.rows > 1 and following is not None:
                # 이 행에서 시작해 아래로 합친 칸: 다음 행으로 옮기고 한 행 줄인다 (글자는 그대로).
                _set_cell(c.element, rows=c.rows - 1)
                _add_height(c.element, "cellSz", -height)
                after = next(
                    (x for x in _children(following, "tc") if (_address(x) or (0, 0))[1] > c.col),
                    None,
                )
                if after is not None:
                    after.addprevious(c.element)
                else:
                    following.append(c.element)
            elif c.row > row:
                _set_cell(c.element, row=c.row - 1)
        table.remove(rows[row])
        _bump(table, "rowCnt", -1)
        _add_height(table, "sz", -height)
        self._changed(paragraph)
        summary = _shorten(" | ".join(values))
        note = f"deleted table row {label}: {summary!r}"
        return Change(index, number, 1, summary, "", kind=edit.op, note=note)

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


def _text_boxes(element: etree._Element) -> Iterator[tuple[etree._Element, str]]:
    """개체 안에서 글이 든 요소(글상자 ``hp:drawText``, 캡션 ``hp:caption``)와 그 종류, 나오는 순서대로.

    문단 목록(``hp:subList``)을 만나면 그 안으로 내려가지 않는다 (표 칸이나 글상자 안의 개체는 그 문단을 훑을 때
    따로 찾는다).
    """
    for child in element:
        if not isinstance(child.tag, str):
            continue
        name = _local(child)
        if name in _BOX_PARENTS and next(_children(child, "subList"), None) is not None:
            yield child, _BOX_PARENTS[name]
        elif not _is(child, "subList"):
            yield from _text_boxes(child)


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


def _check_editable(index: int, paragraph: Paragraph, number: int) -> None:
    """이번 단계에서 글자를 고칠 수 없는 문단이면 오류를 올린다 (``number``: 오류에 쓸 문단 번호)."""
    if paragraph.tracked:
        raise EditError(
            f"Edit {index}: paragraph p{number} has tracked changes (recorded "
            "insertions or deletions), which cannot be edited yet. Ask the user to accept or "
            "reject them in Hangul first.",
            index,
        )
    if paragraph.container:
        raise EditError(
            f"Edit {index}: paragraph p{number} holds a table, so its own text cannot "
            "be edited yet. The text inside the table cells is shown as separate paragraphs "
            "and can be edited.",
            index,
        )


def _check_new_text(index: int, text: str) -> None:
    if "\n" in text:
        raise EditError(
            f"Edit {index}: new_text contains a line break. Replacing text cannot split a Hangul "
            f"(HWPX) paragraph: use {LINE_BREAK} for a line break inside the paragraph, or add "
            "new paragraphs with op insert_paragraph.",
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


def _shorten(value: str) -> str:
    return value if len(value) <= SNIPPET_CHARS else value[: SNIPPET_CHARS - 1] + "…"


def _position(index: int, edit: Edit) -> str:
    position = (edit.position or "after").strip().lower()
    if position not in ("after", "before"):
        raise EditError(f'Edit {index}: position must be "after" or "before".', index)
    return position


def _table_key(paragraph: etree._Element) -> str | None:
    """문단이 든 가장 안쪽 표의 임시 번호 (``_TABLE_MARK``). 표 밖이거나 번호가 없으면 ``None``."""
    table = next((a for a in paragraph.iterancestors() if _is(a, "tbl")), None)
    return table.get(_TABLE_MARK) if table is not None else None


def _has_section_settings(paragraph: etree._Element) -> bool:
    """구역 설정(``hp:secPr``)을 든 문단인지 (구역 첫 문단). 표 칸 안의 것은 세지 않는다."""
    return any(_is(child, "secPr") for run in _children(paragraph, "run") for child in run)


def _drop_cache(paragraph: etree._Element) -> None:
    """문단의 줄 배치 캐시를 지운다 (한글이 열 때 다시 배치한다)."""
    for cache in list(_children(paragraph, "linesegarray")):
        paragraph.remove(cache)


def _text_key(paragraph: etree._Element) -> str:
    """새 글자에 쓸 글자 모양 번호: 문단의 첫 글자의 것, 글자가 없으면 첫 run 의 것."""
    for glyph in _layout(paragraph).glyphs:
        if not glyph.wall and glyph.char.strip():
            return str(glyph.key)
    run = next(_children(paragraph, "run"), None)
    return run.get("charPrIDRef", "0") if run is not None else "0"


def _model_paragraph(reference: etree._Element, position: str) -> etree._Element:
    """새 문단이 모양을 따를 문단.

    기준 문단에 글자가 있고 표를 품지 않았으면 그 문단이다. 아니면(빈 줄, 표 자리) 같은 자리(본문·칸)에서 넣는
    쪽부터 가장 가까운 글자 있는 문단을 찾고, 없으면 기준 문단을 쓴다.
    """

    def plain(element: etree._Element) -> bool:
        layout = _layout(element)
        return not layout.container and bool(layout.text.replace(WALL, "").strip())

    if plain(reference):
        return reference
    nearer = reference.itersiblings(preceding=position == "after")
    farther = reference.itersiblings(preceding=position != "after")
    for siblings in (nearer, farther):
        for sibling in siblings:
            if _is(sibling, "p") and plain(sibling):
                return sibling
    return reference


def _blank_paragraph(model: etree._Element, key: str, text: str) -> etree._Element:
    """``model`` 의 문단 속성(문단 모양·스타일 번호)을 따른 새 문단. 글자 모양 ``key`` 인 run 하나에 ``text``."""
    paragraph = _make(model, "p")
    for name, value in model.attrib.items():
        if name not in _TEMPORARY:
            paragraph.set(name, value)
    for name in ("pageBreak", "columnBreak"):
        if paragraph.get(name) is not None:
            paragraph.set(name, "0")
    run = _make(model, "run")
    run.set("charPrIDRef", key)
    paragraph.append(run)
    if text:
        _write_run(run, _new_tokens(run, text))
    return paragraph


def _clear_paragraph(paragraph: etree._Element) -> None:
    """문단의 글자를 모두 비운다. 첫 run 하나(글자 모양 번호)만 빈 채로 남긴다."""
    runs = list(_children(paragraph, "run"))
    for child in list(paragraph):
        if child is not (runs[0] if runs else None):
            paragraph.remove(child)
    if runs:
        for child in list(runs[0]):
            runs[0].remove(child)


# --- 글자 서식 -------------------------------------------------------------------------------------


def _color(value: str) -> str | None:
    """색 이름·코드 → ``#RRGGBB``. 알 수 없으면 ``None``."""
    name = value.strip()
    match = _HEX.fullmatch(name)
    rgb = match.group(1).upper() if match else _COLORS.get(name.lower())
    return f"#{rgb}" if rgb else None


def _check_format(index: int, wanted: TextFormat) -> None:
    """알 수 없는 색 이름이면 오류를 올린다."""
    if (
        wanted.color is not None
        and wanted.color.strip().lower() not in _AUTO_COLORS
        and _color(wanted.color) is None
    ):
        raise EditError(
            f"Edit {index}: unknown color {wanted.color!r}. Use a color name such as red, blue "
            'or 빨강, a code such as "#C00000", or "auto" for the default color.',
            index,
        )
    if (
        wanted.highlight is not None
        and wanted.highlight.strip().lower() not in _NO_HIGHLIGHT
        and _color(wanted.highlight) is None
    ):
        raise EditError(
            f"Edit {index}: unknown highlight {wanted.highlight!r}. Use a color name such as "
            'yellow or 노랑, a code such as "#FFFF00", or "none" to remove it.',
            index,
        )


def _apply_format(shape: etree._Element, wanted: TextFormat) -> None:
    """글자 모양(``hh:charPr``) 사본에 서식을 입힌다. 형광펜은 글자 음영(``shadeColor``)으로 쓴다."""

    def child(name: str) -> etree._Element | None:
        return next((e for e in shape if _is(e, name, _HH)), None)

    def ensure(name: str, **attributes: str) -> etree._Element:
        found = child(name)
        if found is None:
            found = shape.makeelement(f"{{{etree.QName(shape).namespace}}}{name}", attributes)
            shape.append(found)
        return found

    for flag, name in ((wanted.bold, "bold"), (wanted.italic, "italic")):
        if flag is True:
            ensure(name)
        elif flag is False and (found := child(name)) is not None:
            shape.remove(found)
    text_color = shape.get("textColor", "#000000")
    if wanted.underline is not None:
        line = ensure("underline", shape="SOLID", color=text_color)
        line.set("type", "BOTTOM" if wanted.underline else "NONE")
    if wanted.strike is not None:
        strike = ensure("strikeout", color=text_color)
        strike.set("shape", "SOLID" if wanted.strike else "NONE")
    if wanted.color is not None:
        name = wanted.color.strip()
        shape.set("textColor", "#000000" if name.lower() in _AUTO_COLORS else _color(name) or "")
    if wanted.highlight is not None:
        name = wanted.highlight.strip()
        shape.set("shadeColor", "none" if name.lower() in _NO_HIGHLIGHT else _color(name) or "")
    rank = {name: position for position, name in enumerate(_CHAR_PR_ORDER)}
    children = list(shape)
    ordered = sorted(children, key=lambda e: rank.get(_local(e), len(rank)))
    if ordered != children:
        for element in children:
            shape.remove(element)
        shape.extend(ordered)


def _shape_key(shape: etree._Element) -> bytes:
    """``id`` 를 뺀 글자 모양의 비교 열쇠 (같은 모양을 다시 만들지 않으려고)."""
    copy = deepcopy(shape)
    copy.attrib.pop("id", None)
    copy.tail = None
    for element in copy.iter():
        element.tail = None
        if element.text is not None and not element.text.strip():
            element.text = None
    return etree.tostring(copy, method="c14n")


def _restyle(
    paragraph: etree._Element, start: int, length: int, derive: Callable[[str], str]
) -> int:
    """문단 글자 ``[start, start + length)`` 의 글자 모양 번호를 ``derive(옛 번호)`` 로 바꾼다.

    범위가 run 일부에 걸치면 run 을 앞·가운데·뒤로 나눈다. 개체(벽)는 건너뛴다. 바꾼 문단은 줄 배치 캐시를
    지운다 (글자 폭이 달라질 수 있다).

    Returns:
        글자 모양이 실제로 바뀐 run 조각 수.
    """
    layout = _layout(paragraph)
    groups: list[list] = []  # [run, 첫 조각, 마지막 조각]
    for glyph in layout.glyphs[start : start + length]:
        if glyph.wall:
            continue
        if groups and groups[-1][0] is glyph.run:
            groups[-1][2] = glyph.index
        else:
            groups.append([glyph.run, glyph.index, glyph.index])
    changed = 0
    for run, low, high in reversed(groups):
        old = run.get("charPrIDRef", "0")
        new = derive(old)
        if new == old:
            continue
        tokens = layout.tokens[run]
        for key, part in (
            (old, tokens[:low]),
            (new, tokens[low : high + 1]),
            (old, tokens[high + 1 :]),
        ):
            if not part:
                continue
            piece = _make(run, "run")
            for name, value in run.attrib.items():
                if name not in _TEMPORARY:
                    piece.set(name, value)
            piece.set("charPrIDRef", key)
            run.addprevious(piece)
            _write_run(piece, part)
        paragraph.remove(run)
        changed += 1
    if changed:
        _drop_cache(paragraph)
    return changed


# --- 표 격자 ---------------------------------------------------------------------------------------


def _address(cell: etree._Element) -> tuple[int, int] | None:
    """칸 주소 ``(행, 열)`` (0부터). 없거나 숫자가 아니면 ``None``."""
    address = next(_children(cell, "cellAddr"), None)
    if address is None:
        return None
    try:
        return int(address.get("rowAddr", "")), int(address.get("colAddr", ""))
    except ValueError:
        return None


def _grid(table: etree._Element) -> list[_Cell] | None:
    """표의 칸들과 격자 자리. ``hp:tr`` 의 순서가 칸 주소의 행과 맞지 않으면 ``None`` (행을 고치지 않는다)."""
    cells: list[_Cell] = []
    for number, row in enumerate(_children(table, "tr")):
        for element in _children(row, "tc"):
            address = _address(element)
            if address is None or address[0] != number:
                return None
            span = next(_children(element, "cellSpan"), None)
            try:
                rows = int(span.get("rowSpan", "1")) if span is not None else 1
                cols = int(span.get("colSpan", "1")) if span is not None else 1
            except ValueError:
                return None
            if rows < 1 or cols < 1:
                return None
            cells.append(_Cell(element, address[0], address[1], rows, cols))
    return cells or None


def _cell_at(cells: list[_Cell], row: int, col: int) -> _Cell | None:
    """격자 자리 ``(row, col)`` 를 덮는 칸."""
    return next(
        (c for c in cells if c.row <= row < c.row + c.rows and c.col <= col < c.col + c.cols),
        None,
    )


def _value_cell(cells: list[_Cell], label: _Cell) -> _Cell | None:
    """이름표 칸의 값 칸: 오른쪽 칸, 없으면 아래 칸."""
    return _cell_at(cells, label.row, label.col + label.cols) or _cell_at(
        cells, label.row + label.rows, label.col
    )


def _cell_paragraphs(cell: etree._Element) -> Iterator[etree._Element]:
    """칸 자신의 문단들 (중첩 표 안 문단은 빼고)."""
    return (p for sub in _children(cell, "subList") for p in _children(sub, "p"))


def _cell_text(cell: etree._Element) -> str:
    """칸 안 문단 글자를 빈칸으로 이은 것 (안쪽 표의 글자는 빼고)."""
    return " ".join(filter(None, (_paragraph_text(x).strip() for x in _cell_paragraphs(cell))))


def _column_name(cells: list[_Cell], col: int) -> str:
    """오류 메시지에 쓸 열 이름: 열 번호와 첫 행 글자 (``"column 2 '항목'"``)."""
    top = _cell_at(cells, 0, col)
    text = _shorten(_cell_text(top.element)) if top is not None else ""
    return f"column {col + 1} {text!r}" if text else f"column {col + 1}"


def _label_key(text: str) -> str:
    """이름표 비교용 글자: 빈칸(묶음·고정폭 포함)과 끝의 쌍점을 빼고 소문자로 (``"성  명 :"`` → ``"성명"``)."""
    return re.sub(r"[\s\u00a0\u3000]+", "", text).rstrip(":：").lower()


def _row_height(cells: list[_Cell], row: int) -> int:
    """행 높이 (HWPUNIT): 그 행에만 있는 칸의 ``cellSz`` 높이. 모르면 0."""
    heights = []
    for c in cells:
        if c.row <= row < c.row + c.rows:
            size = next(_children(c.element, "cellSz"), None)
            try:
                height = int(size.get("height", "0")) if size is not None else 0
            except ValueError:
                continue
            heights.append((c.rows, height // c.rows))
    return min(heights)[1] if heights else 0


def _set_cell(cell: etree._Element, row: int | None = None, rows: int | None = None) -> None:
    """칸 주소의 행(``rowAddr``)이나 합친 행 수(``rowSpan``)를 바꾼다."""
    if row is not None:
        address = next(_children(cell, "cellAddr"))
        address.set("rowAddr", str(row))
    if rows is not None:
        span = next(_children(cell, "cellSpan"), None)
        if span is None:
            span = _make(cell, "cellSpan")
            span.set("colSpan", "1")
            next(_children(cell, "cellAddr")).addnext(span)
        span.set("rowSpan", str(rows))


def _add_height(element: etree._Element, child: str, delta: int) -> None:
    """``element`` 의 크기 요소(``hp:sz``·``hp:cellSz``) 높이에 ``delta`` 를 더한다. 숫자가 아니면 그대로."""
    size = next(_children(element, child), None)
    if size is None or not delta:
        return
    try:
        size.set("height", str(max(int(size.get("height", "")) + delta, 0)))
    except ValueError:
        return


def _bump(element: etree._Element, name: str, delta: int) -> None:
    """정수 속성 ``name`` 에 ``delta`` 를 더한다. 없거나 숫자가 아니면 그대로."""
    try:
        element.set(name, str(int(element.get(name, "")) + delta))
    except ValueError:
        return


def _new_cell(
    source: _Cell, row: int, col: int, cols: int, height: int, value: str
) -> etree._Element:
    """``source`` 칸의 모양(테두리·여백·문단 모양)을 따른 새 칸. 문단 하나에 ``value``."""
    cell = deepcopy(source.element)
    for element in cell.iter():
        if isinstance(element.tag, str):
            for name in _TEMPORARY:
                element.attrib.pop(name, None)
    if cell.get("header") is not None:
        cell.set("header", "0")
    for sub in _children(cell, "subList"):
        paragraphs = list(_children(sub, "p"))
        model = paragraphs[0] if paragraphs else None
        for paragraph in paragraphs:
            sub.remove(paragraph)
        if model is not None:
            sub.append(_blank_paragraph(model, _text_key(model), value))
        value = ""  # 값은 첫 문단 목록에만
    address = next(_children(cell, "cellAddr"), None)
    if address is not None:
        address.set("rowAddr", str(row))
        address.set("colAddr", str(col))
    span = next(_children(cell, "cellSpan"), None)
    if span is not None:
        span.set("rowSpan", "1")
        span.set("colSpan", str(cols))
    size = next(_children(cell, "cellSz"), None)
    if size is not None:
        try:
            width = int(size.get("width", "0"))
            size.set("width", str(width * cols // source.cols))
        except ValueError:
            pass
        if height:
            size.set("height", str(height))
    return cell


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
