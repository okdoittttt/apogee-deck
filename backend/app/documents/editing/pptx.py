"""PowerPoint(PPTX) 발표자료를 열고, 슬라이드·문단 번호를 붙여 보여주고 고친다.

설계: ``works/pptx/11-foundation.md`` (보기), ``12-text-edit.md`` (글자), ``13-slides.md`` (슬라이드 구조).

- 슬라이드 순서는 ``presentation.xml`` 의 슬라이드 목록(``sldIdLst``) 순서다. 파일 이름의 번호와 다를 수 있다.
- 슬라이드 안의 도형은 ``spTree`` 순서(PowerPoint 의 읽기 순서)로 읽는다. 그룹 안의 도형도 같은 순서로 들어간다.
- 문단 번호는 덱 전체에 이어 매긴다 (``[p7]``). 노트 문단은 그 슬라이드 도형 뒤에 온다.
- 날짜·바닥글·슬라이드 번호 자리표시자는 보여주지 않고 번호도 매기지 않는다.
- 차트·SmartArt·그림처럼 고칠 글자가 없는 개체는 번호 없는 설명 줄로 보여준다.
- 슬라이드를 추가·복제·지우면 관계(rels)·Content Types·구역 목록을 같이 고치고, 쓰지 않게 된 부분은 지운다.

저장(``to_bytes``)은 고친 부분만 다시 쓰고 나머지 ZIP 항목은 원래 바이트 그대로 복사한다 (``ooxml``).
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import posixpath
import re
import secrets
from collections.abc import Hashable, Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Literal

from lxml import etree

from app.documents.editing import diff, ooxml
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

P = "http://schemas.openxmlformats.org/presentationml/2006/main"
"""PresentationML 네임스페이스."""
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
"""DrawingML 네임스페이스 (글자·표)."""
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_CHART_URI = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_DIAGRAM_URI = "http://schemas.openxmlformats.org/drawingml/2006/diagram"
_TABLE_URI = "http://schemas.openxmlformats.org/drawingml/2006/table"
_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
"""PowerPoint 2010 확장 네임스페이스 (구역 목록 ``p14:sectionLst``)."""
_CONTENT_TYPES_PART = "[Content_Types].xml"
_SLIDE_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
_NOTES_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
_MC_BRANCHES = (f"{{{_MC}}}Choice", f"{{{_MC}}}Fallback")

_SHARED_KINDS = frozenset(
    {
        "slideLayout",
        "slideMaster",
        "notesMaster",
        "theme",
        "image",
        "media",
        "video",
        "audio",
        "hdphoto",
        "slide",
        "hyperlink",
        "font",
        "commentAuthors",
    }
)
"""슬라이드를 복제할 때 새로 만들지 않고 같이 쓰는 관계 종류 (종류 주소의 마지막 조각).

나머지(노트, 차트, SmartArt, 포함된 개체, 메모 등)는 그 안의 관계까지 따라가며 새 사본을 만든다 (설계 13 결정 4).
"""

_NOUN = "PowerPoint presentation"
"""오류 메시지에 쓰는 형식 이름."""


def _p(tag: str) -> str:
    return f"{{{P}}}{tag}"


def _a(tag: str) -> str:
    return f"{{{A}}}{tag}"


_HIDDEN_PLACEHOLDERS = frozenset({"dt", "ftr", "sldNum"})
"""보기에서 숨기는 자리표시자 (날짜·바닥글·슬라이드 번호). 고칠 일이 거의 없고 모델을 헷갈리게 한다."""

_PLACEHOLDER_LABELS = {
    "title": "제목",
    "ctrTitle": "제목",
    "subTitle": "부제목",
}
"""자리표시자 종류(``p:ph/@type``) → 보기 표시. 나머지(없음, ``body``, ``obj`` 등)는 ``본문``."""

_NOTES_BODY = "body"
"""노트 슬라이드에서 노트 글자가 든 자리표시자 종류."""

_ASPECTS = {(16, 9): "16:9", (4, 3): "4:3", (16, 10): "16:10"}
"""슬라이드 크기 비율 → 보기 표시."""

_EMU_PER_CM = 360000


@dataclass(frozen=True)
class Slide:
    """화면 순서대로 본 슬라이드 하나.

    Attributes:
        number: 화면 순서 번호 (1부터).
        id: 슬라이드 ID (``sldId/@id``, 256 이상). 슬라이드를 옮겨도 바뀌지 않는다.
        part: 슬라이드 XML 의 ZIP 항목 이름 (예: ``ppt/slides/slide3.xml``).
        layout: 레이아웃 이름 (예: ``"Title and Content"``). 알 수 없으면 빈 글자.
        hidden: 슬라이드 쇼에서 건너뛰는 숨긴 슬라이드인지 (``show="0"``).
        notes: 노트 슬라이드의 ZIP 항목 이름. 없으면 ``None``.
    """

    number: int
    id: int
    part: str
    layout: str
    hidden: bool
    notes: str | None


@dataclass
class Paragraph:
    """번호를 붙인 문단 하나 (``a:p``).

    Attributes:
        number: 덱 전체에서의 문단 번호 (1부터).
        slide: 문단이 있는 슬라이드의 화면 순서 번호.
        location: 위치 표시 (예: ``"제목"``, ``"표1 2행 3열"``, ``"노트"``, ``'도형 "설명 상자"'``).
        level: 글머리 수준 (0부터, ``a:pPr/@lvl``).
        text: 문단 글자. 줄바꿈(``a:br``)은 ``LINE_BREAK``, 수식처럼 고칠 수 없는 개체는 ``WALL`` 이다.
        element: 문단 XML 요소.
        part: 문단이 든 XML 의 ZIP 항목 이름.
        placeholder: 빈 자리표시자처럼 글자가 없어도 보여줄 문단인지 (채울 수 있게).
    """

    number: int
    slide: int
    location: str
    level: int
    text: str
    element: etree._Element = field(repr=False)
    part: str
    placeholder: bool = False


@dataclass(frozen=True)
class _Extra:
    """번호 없이 보여주는 줄 (그림·차트·표 설명, 빈 슬라이드).

    Attributes:
        slide: 줄이 속한 슬라이드의 화면 순서 번호.
        text: 보여줄 줄 (괄호 포함).
    """

    slide: int
    text: str


_Row = Paragraph | _Extra
"""보기 순서대로 늘어놓은 줄: 문단 또는 번호 없는 설명 줄."""


@dataclass(frozen=True)
class _State:
    """수정 하나를 되돌리기 위해 기억하는 상태 (``PptxDocument._snapshot``)."""

    roots: dict[str, bytes]
    dirty: set[str]
    blobs: dict[str, bytes]
    removed: set[str]
    slides: list[Slide]


class PptxDocument:
    """보고 고칠 PPTX 파일 하나. ``from_bytes`` 로 열고 ``to_bytes`` 로 저장한다."""

    def __init__(self, entries: ooxml.Entries, main: str) -> None:
        """열린 패키지로 발표자료를 만든다. 직접 부르지 말고 ``from_bytes`` 를 쓴다.

        Args:
            entries: ZIP 항목과 (압축을 푼) 내용, 원래 순서대로.
            main: 본문(``presentation.xml``)의 ZIP 항목 이름.
        """
        self._entries = entries
        self._data = {info.filename: data for info, data in entries}
        self._main = main
        self._roots: dict[str, etree._Element] = {}  # 읽은 XML 부분 (새로 만든 부분 포함)
        self._dirty: set[str] = set()  # 다시 쓸 XML 부분
        self._blobs: dict[str, bytes] = {}  # 새로 만든 XML 이 아닌 부분 (복제한 엑셀 등)
        self._removed: set[str] = set()  # 지운 원래 부분
        self._slides: list[Slide] = []
        self._rows: list[_Row] | None = None
        self._original = b""
        self._marked_total = 0
        self._start_ids: list[int] = []  # 호출을 시작할 때의 슬라이드 ID, 화면 순서대로

    @classmethod
    def from_bytes(cls, data: bytes) -> "PptxDocument":
        """PPTX 파일 내용을 연다.

        Args:
            data: PPTX 파일 내용.

        Returns:
            열린 발표자료.

        Raises:
            EditError: ZIP·XML 이 깨졌거나, 발표자료 본문·슬라이드를 찾을 수 없거나, 매크로가 든
                발표자료(``.pptm``)일 때.
        """
        entries = ooxml.read_entries(data, _NOUN)
        contents = {info.filename: body for info, body in entries}
        if ooxml.has_macros(contents):
            raise EditError(
                "This PowerPoint presentation contains macros (.pptm), which cannot be edited "
                "for safety."
            )
        main = ooxml.main_part(contents, _NOUN)
        if main is None and "ppt/presentation.xml" in contents:
            main = "ppt/presentation.xml"
        if main is None:
            raise EditError(
                "This file does not look like a PowerPoint presentation, so it cannot be edited."
            )
        document = cls(entries, main)
        document._slides = document._read_slides()
        document._original = data
        return document

    def _read_slides(self) -> list[Slide]:
        """슬라이드 목록(``sldIdLst``)을 화면 순서대로 읽는다 (지금 상태에서)."""
        presentation = self._root(self._main)
        if presentation.tag != _p("presentation"):
            raise EditError(
                "This file does not look like a PowerPoint presentation, so it cannot be edited."
            )
        rels = self._relations(self._main)
        slides = []
        for sld_id in presentation.iterfind(f"{_p('sldIdLst')}/{_p('sldId')}"):
            kind, part = rels.get(sld_id.get(f"{{{_R}}}id", ""), ("", ""))
            if kind != "slide" or not self._exists(part):
                raise ooxml.damaged(_NOUN)
            root = self._root(part)
            layout, notes = "", None
            for rel_kind, target in self._relations(part).values():
                if rel_kind == "slideLayout" and self._exists(target):
                    layout = self._layout_name(target)
                elif rel_kind == "notesSlide" and self._exists(target):
                    notes = target
            try:
                number = int(sld_id.get("id", ""))
            except ValueError as exc:
                raise ooxml.damaged(_NOUN) from exc
            hidden = root.get("show") in ("0", "false")
            slides.append(Slide(len(slides) + 1, number, part, layout, hidden, notes))
        return slides

    # --- 읽기 ------------------------------------------------------------------------------------

    @property
    def slides(self) -> list[Slide]:
        """화면 순서대로 본 슬라이드."""
        return list(self._slides)

    @property
    def paragraphs(self) -> list[Paragraph]:
        """덱 전체의 문단, 번호 순서대로 (빈 문단 포함, 날짜·바닥글·슬라이드 번호 자리표시자 제외)."""
        return [row for row in self._all_rows() if isinstance(row, Paragraph)]

    def properties(self) -> dict[str, str]:
        """발표자료 정보: 슬라이드 수(``slides``), 크기(``size``, 예: ``"16:9"``), 레이아웃 이름(``layouts``)."""
        result = {"slides": str(len(self._slides))}
        size = self._root(self._main).find(_p("sldSz"))
        if size is not None:
            try:
                cx, cy = int(size.get("cx", "")), int(size.get("cy", ""))
                result["size"] = _aspect(cx, cy)
            except ValueError:
                pass
        if layouts := self.layouts():
            result["layouts"] = ", ".join(layouts)
        return result

    def layouts(self) -> list[str]:
        """새 슬라이드(``add_slide``)에 쓸 수 있는 레이아웃 이름. 마스터·레이아웃 순서대로, 겹치지 않게."""
        return list(dict.fromkeys(name for name, _ in self._layouts() if name))

    def _layouts(self) -> list[tuple[str, str]]:
        """``(레이아웃 이름, ZIP 항목 이름)``, 마스터의 레이아웃 목록(``sldLayoutIdLst``) 순서대로."""
        presentation = self._root(self._main)
        main_rels = self._relations(self._main)
        result = []
        for master_id in presentation.iterfind(f"{_p('sldMasterIdLst')}/{_p('sldMasterId')}"):
            kind, master = main_rels.get(master_id.get(f"{{{_R}}}id", ""), ("", ""))
            if kind != "slideMaster" or not self._exists(master):
                continue
            master_rels = self._relations(master)
            for layout_id in self._root(master).iterfind(
                f"{_p('sldLayoutIdLst')}/{_p('sldLayoutId')}"
            ):
                kind, layout = master_rels.get(layout_id.get(f"{{{_R}}}id", ""), ("", ""))
                if kind == "slideLayout" and self._exists(layout):
                    result.append((self._layout_name(layout), layout))
        return result

    def slide_title(self, slide: Slide) -> str:
        """슬라이드 제목: 제목 자리표시자의 글자, 없으면 첫 글자 문단 (60자까지). 글자가 없으면 빈 글자."""
        rows = [p for p in self.paragraphs if p.part == slide.part and p.text.strip()]
        titles = [p for p in rows if p.location == "제목"] or rows
        return _snip(titles[0].text) if titles else ""

    def slide_fingerprint(self, slide: Slide) -> bytes:
        """두 버전의 같은 슬라이드(같은 ID)가 달라졌는지 비교할 값: 슬라이드와 노트의 정규화한 XML.

        글자뿐 아니라 도형·숨김(``show``)·노트가 바뀌어도 달라진다. 관계 파일은 넣지 않는다.
        """
        parts = [slide.part] + ([slide.notes] if slide.notes else [])
        return b"\0".join(etree.tostring(self._root(part), method="c14n") for part in parts)

    def _layout_name(self, layout: str) -> str:
        c_sld = self._root(layout).find(_p("cSld"))
        return (c_sld.get("name", "") if c_sld is not None else "").strip()

    def _root(self, part: str) -> etree._Element:
        if part not in self._roots:
            self._roots[part] = ooxml.parse_xml(self._data[part], _NOUN)
        return self._roots[part]

    def _all_rows(self) -> list[_Row]:
        """보기 순서대로 늘어놓은 문단과 설명 줄. 문단 번호는 여기서 매긴다."""
        if self._rows is None:
            rows: list[_Row] = []
            counter = [0]
            for slide in self._slides:
                start = len(rows)
                tree = self._root(slide.part).find(f"{_p('cSld')}/{_p('spTree')}")
                if tree is not None:
                    walker = _Walker(slide, slide.part, counter, rows)
                    walker.shapes(tree, group="")
                if slide.notes is not None:
                    _Walker(slide, slide.notes, counter, rows).notes(self._root(slide.notes))
                if len(rows) == start:
                    rows.append(_Extra(slide.number, "(빈 슬라이드)"))
            self._rows = rows
        return self._rows

    # --- 보기 ------------------------------------------------------------------------------------

    def view(
        self,
        first: int,
        limit: int,
        max_chars: int | None = None,
        query: str | None = None,
        slide: int | None = None,
    ) -> ParagraphView:
        """문단에 번호를 붙여 일부를 슬라이드별로 보여준다.

        슬라이드마다 머리 줄(``=== 슬라이드 2 [id 259] · 레이아웃 "…" ===``)을 그 슬라이드의 첫 줄 앞에
        붙인다. 빈 문단은 번호만 차지하고 보여주지 않는다 (빈 자리표시자는 ``비어 있음`` 으로 보여준다).
        번호 없는 설명 줄(그림·차트 등)은 그 뒤에 오는 문단과 함께 보여준다. 그래서 나눠 볼 때 같은 줄이 두 번
        나오지 않는다. ``max_chars`` 를 주면 결과가 그 글자 수를 넘기 전에 멈춘다. 그래도 첫 문단은 길어도
        보여준다. ``query`` 를 주면 그 글자가 든 문단만 보여준다.

        Args:
            first: 보여줄 첫 문단 번호 (1부터). 1보다 작으면 1로 본다.
            limit: 보여줄 최대 문단 수 (1 이상, 빈 문단은 세지 않는다).
            max_chars: 결과 글자 수의 상한. ``None`` 이면 문단 수로만 자른다.
            query: 찾을 글자 (대소문자 무시). ``None`` 이나 빈 글자면 모든 문단.
            slide: 이 슬라이드(화면 순서 번호)부터 보기. ``first`` 가 더 뒤면 ``first`` 부터.

        Returns:
            번호를 붙인 줄들과 범위, 전체 문단 수 (찾았으면 맞는 문단 수).

        Raises:
            EditError: ``slide`` 가 없는 슬라이드 번호일 때.
        """
        rows = self._all_rows()
        paragraphs = [row for row in rows if isinstance(row, Paragraph)]
        first = max(first, 1)
        begin = self._row_after(rows, first - 1)
        if slide is not None:
            if not 1 <= slide <= len(self._slides):
                raise EditError(
                    f"There is no slide {slide}; the presentation has {len(self._slides)} slides."
                )
            slide_begin = next(i for i, row in enumerate(rows) if row.slide == slide)
            if slide_begin > begin:
                begin = slide_begin
                first = next(
                    (r.number for r in rows[begin:] if isinstance(r, Paragraph)),
                    len(paragraphs) + 1,
                )
        query = query.strip() if query and query.strip() else None
        if query is not None:
            return self._search(rows[begin:], first, limit, max_chars, query, len(paragraphs))
        return self._page(rows[begin:], first, limit, max_chars, len(paragraphs))

    @staticmethod
    def _row_after(rows: list[_Row], number: int) -> int:
        """문단 ``number`` 바로 뒤 줄의 위치 (``number`` 가 0 이면 처음)."""
        if number <= 0:
            return 0
        for index, row in enumerate(rows):
            if isinstance(row, Paragraph) and row.number == number:
                return index + 1
        return len(rows)

    def _page(
        self, rows: list[_Row], first: int, limit: int, max_chars: int | None, total: int
    ) -> ParagraphView:
        """``query`` 없이 나눠 보기. 설명 줄은 뒤따르는 문단과 함께 넣거나 함께 뺀다."""
        shown: list[str] = []
        pending: list[_Row] = []  # 아직 넣지 않은 설명 줄과 빈 문단
        size, count, last = 0, 0, first - 1
        current = 0  # 마지막으로 머리 줄을 붙인 슬라이드
        for row in rows:
            if isinstance(row, _Extra) or not _visible(row):
                pending.append(row)
                continue
            if count >= max(limit, 1):
                pending = []
                break
            lines, slide_after = self._lines([*pending, row], current)
            added = sum(len(x) + 1 for x in lines) - (0 if shown else 1)
            if shown and max_chars is not None and size + added > max_chars:
                pending = []
                break
            shown += lines
            size += added
            current = slide_after
            count += 1
            last = row.number
            pending = []
        else:  # 끝까지 왔으면 남은 설명 줄(마지막 슬라이드의 그림 등)도 보여준다
            lines, _ = self._lines(pending, current)
            shown += lines
            last = total
        return ParagraphView("\n".join(shown), first, last, total, None, count)

    def _search(
        self,
        rows: list[_Row],
        first: int,
        limit: int,
        max_chars: int | None,
        query: str,
        total: int,
    ) -> ParagraphView:
        """``query`` 가 든 문단만 슬라이드 머리 줄과 함께 보여준다."""
        shown: list[str] = []
        size, count, matches, last = 0, 0, 0, first - 1
        current = 0
        full = False
        for row in rows:
            if not isinstance(row, Paragraph):
                continue
            if not matches_query(row.text, query):
                if not full:
                    last = row.number
                continue
            matches += 1
            if full:
                continue
            if count >= max(limit, 1):
                full = True
                continue
            lines, slide_after = self._lines([row], current)
            added = sum(len(x) + 1 for x in lines) - (0 if shown else 1)
            if shown and max_chars is not None and size + added > max_chars:
                full = True
                continue
            shown += lines
            size += added
            current = slide_after
            count += 1
            last = row.number
        return ParagraphView("\n".join(shown), first, last, total, matches, count)

    def _lines(self, rows: list[_Row], current: int) -> tuple[list[str], int]:
        """줄들을 보기 글자로. 슬라이드가 바뀌는 곳에 머리 줄을 붙인다.

        Returns:
            ``(보기 줄들, 마지막으로 머리 줄을 붙인 슬라이드)``.
        """
        lines: list[str] = []
        for row in rows:
            if isinstance(row, Paragraph) and not _visible(row):
                continue
            if row.slide != current:
                if lines or current:
                    lines.append("")
                lines.append(self._header(self._slides[row.slide - 1]))
                current = row.slide
            lines.append(row.text if isinstance(row, _Extra) else _format_paragraph(row))
        return lines, current

    @staticmethod
    def _header(slide: Slide) -> str:
        parts = [f"슬라이드 {slide.number} [id {slide.id}]"]
        if slide.layout:
            parts.append(f'레이아웃 "{slide.layout}"')
        if slide.hidden:
            parts.append("숨김")
        return f"=== {' · '.join(parts)} ==="

    # --- 수정 ------------------------------------------------------------------------------------

    def apply_some(self, edits: Sequence[Edit]) -> tuple[list[Change], list[EditError]]:
        """수정을 순서대로 적용하고, 적용할 수 없는 수정은 그 수정만 되돌리고 건너뛴다.

        수정 안의 문단 번호(``paragraph``)와 슬라이드 번호(``slide``, ``move_slide`` 의 ``target``)는 모두
        **이 호출을 시작할 때의 번호**다. 앞 수정이 문단을 나누거나 슬라이드를 지우고 옮겨도 뒤 수정의 ``p7``·
        슬라이드 5 는 원래 것을 가리킨다 (설계 13 결정 1). 그래서 구조 수정과 글자 수정을 섞어도 주어진 순서대로
        적용한다. ``old_text`` 는 앞 수정을 적용한 글자에서 찾는다. 이번 호출에서 새로 생긴 슬라이드(추가·복제)는
        번호로 가리킬 수 없다. 글자 상자의 글자가 크게 늘면 그 수정의 요약에 넘침 경고를 붙인다.

        Args:
            edits: 적용할 수정 (1개 이상).

        Returns:
            ``(성공한 수정의 바뀐 곳 요약, 실패한 수정의 오류)``.

        Raises:
            EditError: 수정이 없을 때.
        """
        if not edits:
            raise EditError("No edits were given.")
        self._mark()
        self._start_ids = [slide.id for slide in self._slides]
        baseline = self._body_sizes()
        warned: set[str] = set()
        changes: list[Change] = []
        failures: list[EditError] = []
        try:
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
        return _State(
            {n: etree.tostring(r) for n, r in self._roots.items()},
            set(self._dirty),
            dict(self._blobs),
            set(self._removed),
            list(self._slides),
        )

    def _restore(self, state: _State) -> None:
        self._roots = {n: ooxml.parse_xml(data, _NOUN) for n, data in state.roots.items()}
        self._dirty = set(state.dirty)
        self._blobs = dict(state.blobs)
        self._removed = set(state.removed)
        self._slides = list(state.slides)
        self._rows = None

    def _mark(self) -> None:
        """문단과 글자 상자에 지금 번호를 임시 속성으로 단다.

        앞 수정이 문단을 나누거나 지우고 도형·슬라이드를 지워도 원래 문단과 글자 상자를 찾는다.
        """
        self._unmark()
        paragraphs = self.paragraphs
        bodies = 0
        for paragraph in paragraphs:
            paragraph.element.set(_MARK, str(paragraph.number))
            body = paragraph.element.getparent()
            if body is not None and body.get(_BODY) is None:
                bodies += 1
                body.set(_BODY, str(bodies))
        self._marked_total = len(paragraphs)

    def _unmark(self) -> None:
        for root in self._roots.values():
            _strip_marks(root)

    def _changed(self, part: str) -> None:
        self._dirty.add(part)
        self._rows = None

    def _dispatch(self, index: int, edit: Edit) -> Change:
        if edit.op in _SLIDE_HANDLERS:
            return _SLIDE_HANDLERS[edit.op](self, index, edit)
        if edit.op == "replace":
            return self._replace(index, edit)
        if edit.op == "insert_paragraph":
            return self._insert_paragraph(index, edit)
        if edit.op == "delete_paragraph":
            return self._delete_paragraph(index, edit)
        if edit.op == "merge":
            return self._merge(index, edit)
        if edit.op == "set_style":
            return self._set_level(index, edit)
        raise EditError(
            f"Edit {index}: op {edit.op!r} is not available for PowerPoint presentations yet. "
            f"Use one of: {', '.join(PPTX_OPS)}.",
            index,
        )

    def _paragraph(self, index: int, ref: str | None) -> Paragraph:
        """수정의 문단 번호(``"p12"``)가 가리키는 문단. 번호는 호출을 시작할 때의 번호다."""
        if not ref or not ref.strip():
            raise EditError(f'Edit {index}: paragraph is required (for example "p12").', index)
        match = _PARAGRAPH_REF.fullmatch(ref.strip())
        if not match:
            raise EditError(f'Edit {index}: paragraph must look like "p12".', index)
        number = int(match.group(1))
        if not 1 <= number <= self._marked_total:
            raise EditError(
                f"Edit {index}: paragraph p{number} does not exist "
                f"(the presentation has p1 to p{self._marked_total}).",
                index,
            )
        for paragraph in self.paragraphs:
            if paragraph.element.get(_MARK) == str(number):
                return paragraph
        raise EditError(
            f"Edit {index}: paragraph p{number} was removed by an earlier edit in this call.", index
        )

    @staticmethod
    def _number(paragraph: Paragraph) -> int:
        """호출을 시작할 때의 문단 번호 (이번 호출에서 새로 생긴 문단이면 지금 번호)."""
        mark = paragraph.element.get(_MARK)
        return int(mark) if mark else paragraph.number

    def _where(self, paragraph: Paragraph) -> str:
        """결과에 보여줄 위치 (예: ``"슬라이드 3 · 제목"``). 슬라이드 번호는 호출을 시작할 때의 번호다."""
        number = self._start_number(self._slides[paragraph.slide - 1])
        slide = f"슬라이드 {number}" if number else "새 슬라이드"
        return f"{slide} · {paragraph.location}"

    # --- 글자 바꾸기 ------------------------------------------------------------------------------

    def _replace(self, index: int, edit: Edit) -> Change:
        old = edit.old_text.replace("\r\n", "\n")
        new = edit.new_text.replace("\r\n", "\n")
        if "\n" not in old:
            new = re.sub(r"\n{2,}", "\n", new)  # 빈 줄은 문단 나누기 하나로 본다
        if not old:
            if edit.paragraph and new:
                return self._fill(index, self._paragraph(index, edit.paragraph), new)
            raise EditError(
                f"Edit {index}: old_text is empty. To put text into an empty placeholder or "
                'table cell, also set paragraph (for example "p12").',
                index,
            )
        if old == new:
            raise EditError(f"Edit {index}: old_text and new_text are the same.", index)
        if _FORBIDDEN_CHARS.search(new):
            raise EditError(f"Edit {index}: new_text contains control characters.", index)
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
        in_urls: list[int] = []
        if edit.replace_all and not targets_url(old):
            in_urls = [
                self._number(p) for p, s in hits if in_url(url_spans(p.text), s, s + len(old))
            ]
        if len(hits) > 1 and not edit.replace_all:
            raise EditError(
                f"Edit {index}: old_text appears {len(hits)} times. Include more surrounding text "
                'so that it matches exactly one place, set paragraph (for example "p12") to '
                "search only one paragraph, or set replace_all to change every occurrence.",
                index,
            )
        lost = 0
        by_paragraph: dict[int, tuple[Paragraph, list[int]]] = {}
        for paragraph, start in hits:
            _, starts = by_paragraph.setdefault(id(paragraph.element), (paragraph, []))
            if not starts or start >= starts[-1] + len(old):  # replace_all 은 겹치지 않게
                starts.append(start)
        first = hits[0][0]
        number = self._number(first)
        where = self._where(first)
        count, places, added = 0, [], 0
        for paragraph, starts in by_paragraph.values():
            editor = _Editor(paragraph.element, index, self._number(paragraph))
            for start in starts:
                span = editor.glyphs[start : start + len(old)]
                lost += diff.lost_formatting(
                    old, new, [g.key for g in span], [g.wall for g in span]
                )
            # 같은 문단 안에서는 뒤에서부터 고쳐야 앞쪽 글자 위치가 그대로다.
            for start in reversed(starts):
                editor.replace(start, old, new)
            editor.commit()
            pieces = _split(paragraph.element)
            added += len(pieces) - 1
            count += len(starts)
            places.extend([self._number(paragraph)] * len(starts))
            self._changed(paragraph.part)
        notes = [where] if len(by_paragraph) == 1 else []
        if added:
            notes.append(
                f"split into {added + 1} paragraphs"
                if len(by_paragraph) == 1
                else f"{added} new paragraphs from line breaks"
            )
        if lost:
            notes.append(
                f"{lost} formatted piece{'s' if lost > 1 else ''} (such as bold words or links) "
                "did not appear unchanged in new_text, so that text now has the formatting of "
                "the text around it"
            )
        before, after = snippets(old, new)
        return Change(
            index,
            number,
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
        where = f"paragraph {ref}" if ref is not None else "the presentation"
        message = f"Edit {index}: old_text was not found in {where}."
        joined = "\n".join(p.text for p in targets)
        if ref is None and "\n" in old and old in joined:
            message += (
                " It spans more than one paragraph; edit each paragraph separately, or "
                'merge them first with op "merge".'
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
        """빈 문단(빈 자리표시자·표 칸·노트)에 글자를 넣는다. 서식은 문단 끝 서식(``a:endParaRPr``)."""
        number = self._number(paragraph)
        if paragraph.text:
            raise EditError(
                f"Edit {index}: old_text is empty, but paragraph p{number} is not empty. Put the "
                "text to change in old_text.",
                index,
            )
        _check_new_text(index, new)
        element = paragraph.element
        for child in list(element):  # 빈 run·줄바꿈만 남은 문단이면 비운다
            if child.tag in (_a("r"), _a("br")):
                element.remove(child)
        run = element.makeelement(_a("r"))
        run.append(_props_from_end(element))
        end = element.find(_a("endParaRPr"))
        if end is not None:
            end.addprevious(run)
        else:
            element.append(run)
        _write_run(run, _text_tokens(new, _needs_korean(run, new)))
        pieces = _split(element)
        self._changed(paragraph.part)
        added = len(pieces) - 1
        note = f"filled empty paragraph p{number} ({self._where(paragraph)})"
        if added:
            note += f", split into {added + 1}"
        return Change(index, number, 1, "", _snip(new), note=note)

    # --- 문단 ------------------------------------------------------------------------------------

    def _insert_paragraph(self, index: int, edit: Edit) -> Change:
        """기준 문단 앞이나 뒤(같은 글자 상자 안)에 새 문단을 넣는다. ``new_text`` 의 줄마다 문단 하나."""
        reference = self._paragraph(index, edit.paragraph)
        number = self._number(reference)
        position = edit.position
        if position not in ("before", "after"):
            raise EditError(f'Edit {index}: position must be "before" or "after".', index)
        text = re.sub(r"\n{2,}", "\n", edit.new_text.replace("\r\n", "\n")).strip("\n")
        lines = text.split("\n")
        if not text.strip() or any(not line.strip() for line in lines):
            raise EditError(
                f"Edit {index}: new_text is the text of the new paragraph and cannot be empty "
                "(empty paragraphs cannot be added).",
                index,
            )
        _check_new_text(index, text)
        level = _level(index, edit.style) if edit.style and edit.style.strip() else None
        anchor = reference.element
        for line in lines:
            new = anchor.makeelement(_a("p"))
            props = reference.element.find(_a("pPr"))
            if props is not None:
                new.append(deepcopy(props))
            run = etree.SubElement(new, _a("r"))
            run.append(_props_like(reference.element))
            _write_run(run, _text_tokens(line, _needs_korean(run, line)))
            end = reference.element.find(_a("endParaRPr"))
            if end is not None:
                new.append(deepcopy(end))
            if level is not None:
                _set_lvl(new, level)
            if position == "after":
                anchor.addnext(new)
                anchor = new
            else:
                reference.element.addprevious(new)
        self._changed(reference.part)
        count = f"{len(lines)} paragraphs" if len(lines) > 1 else "a paragraph"
        note = f"inserted {count} {position} p{number} ({self._where(reference)}): {_snip(text)!r}"
        return Change(index, number, len(lines), "", _snip(text), kind=edit.op, note=note)

    def _delete_paragraph(self, index: int, edit: Edit) -> Change:
        """문단을 지운다. 글자 상자의 마지막 문단이면 글자만 비운다 (상자에는 문단이 하나는 있어야 한다)."""
        paragraph = self._paragraph(index, edit.paragraph)
        number = self._number(paragraph)
        element = paragraph.element
        parent = element.getparent()
        assert parent is not None
        note = f"deleted paragraph p{number} ({self._where(paragraph)}): {_snip(paragraph.text)!r}"
        if len(parent.findall(_a("p"))) > 1:
            parent.remove(element)
        else:
            for child in list(element):
                if child.tag not in (_a("pPr"), _a("endParaRPr")):
                    element.remove(child)
            note += (
                " (its text was removed but the empty paragraph stays, because a text box or "
                "table cell must keep one paragraph)"
            )
        self._changed(paragraph.part)
        return Change(index, number, 1, _snip(paragraph.text), "", kind=edit.op, note=note)

    def _merge(self, index: int, edit: Edit) -> Change:
        """문단과 바로 다음 문단(같은 글자 상자 안)을 합친다. 앞 문단의 문단 서식을 쓴다."""
        first = self._paragraph(index, edit.paragraph)
        number = self._number(first)
        sibling = first.element.getnext()
        second = next((x for x in self.paragraphs if x.element is sibling), None)
        if second is None:
            raise EditError(
                f"Edit {index}: paragraph p{number} has no paragraph right after it in the same "
                "text box or table cell. Only a paragraph and the one right after it can be "
                "merged.",
                index,
            )
        left, right = first.text, second.text
        if left and right and not left[-1].isspace() and not right[0].isspace():
            editor = _Editor(first.element, index, number)
            try:
                editor.insert_end(" ")
                editor.commit()
            except EditError:
                pass  # 끝이 필드라 따를 글자가 없으면 띄어쓰기 없이 붙인다
        end = first.element.find(_a("endParaRPr"))
        if end is not None:
            first.element.remove(end)
        for child in list(second.element):
            if child.tag != _a("pPr"):
                first.element.append(child)
        parent = second.element.getparent()
        assert parent is not None
        parent.remove(second.element)
        self._changed(first.part)
        merged = next(x for x in self.paragraphs if x.element is first.element)
        return Change(
            index,
            number,
            1,
            "",
            "",
            kind="merge",
            note=f"merged paragraph p{number} with the next paragraph "
            f"(p{self._number(second)}, {self._where(first)}): {_snip(merged.text)!r}",
        )

    def _set_level(self, index: int, edit: Edit) -> Change:
        """문단의 글머리 수준을 바꾼다 (``style`` 에 ``"수준 2"`` 처럼)."""
        paragraph = self._paragraph(index, edit.paragraph)
        number = self._number(paragraph)
        level = _level(index, edit.style)
        _set_lvl(paragraph.element, level)
        self._changed(paragraph.part)
        return Change(
            index,
            number,
            1,
            "",
            "",
            kind=edit.op,
            note=f"set paragraph p{number} ({self._where(paragraph)}) to bullet level {level + 1}",
        )

    # --- 넘침 경고 ---------------------------------------------------------------------------------

    def _body_sizes(self) -> dict[str, int]:
        """호출을 시작할 때 있던 글자 상자(``txBody``)마다 글자 수. 열쇠는 상자의 임시 번호(``_BODY``)."""
        sizes: dict[str, int] = {}
        for paragraph in self.paragraphs:
            body = paragraph.element.getparent()
            key = body.get(_BODY) if body is not None else None
            if key is None:
                continue  # 이번 호출에서 새로 생긴 상자 (추가한 슬라이드)
            sizes[key] = sizes.get(key, 0) + len(paragraph.text)
        return sizes

    def _overflow(self, change: Change, baseline: dict[str, int], warned: set[str]) -> Change:
        """글자 상자의 글자가 처음보다 크게 늘었으면 그 수정의 요약에 넘침 경고를 붙인다."""
        notes = []
        for key, size in self._body_sizes().items():
            before = baseline.get(key)
            if before is None or key in warned:
                continue
            if size > before * _OVERFLOW_RATIO and size - before > _OVERFLOW_CHARS:
                warned.add(key)
                first = next(
                    p
                    for p in self.paragraphs
                    if p.element.getparent() is not None and p.element.getparent().get(_BODY) == key
                )
                notes.append(
                    f"the text box of p{first.number} (slide {first.slide}) grew from {before} to "
                    f"{size} characters; it may no longer fit, so ask the user to open the file "
                    "and check"
                )
        if not notes:
            return change
        note = "; ".join([change.note, *notes]) if change.note else "; ".join(notes)
        return replace(change, note=note)

    # --- 패키지 부분 ------------------------------------------------------------------------------

    def _exists(self, name: str) -> bool:
        """지금 패키지에 있는 부분인지 (이번에 새로 만든 부분 포함, 지운 부분 제외)."""
        if name in self._removed:
            return False
        return name in self._roots or name in self._blobs or name in self._data

    def _parts(self) -> list[str]:
        """지금 패키지에 있는 모든 부분 이름."""
        names = [n for n in self._data if n not in self._removed]
        names += [n for n in (*self._roots, *self._blobs) if n not in self._data]
        return list(dict.fromkeys(names))

    def _new_xml(self, name: str, root: etree._Element) -> None:
        self._roots[name] = root
        self._dirty.add(name)

    def _new_name(self, like: str) -> str:
        """``like`` 와 같은 폴더·모양의 새 부분 이름 (``slide7.xml`` → 가장 큰 번호 + 1).

        지운 부분의 이름은 다시 쓰지 않는다 (원래 ZIP 항목과 겹치지 않게).
        """
        folder, base = posixpath.split(like)
        stem, dot, ext = base.rpartition(".")
        if not dot:
            stem, ext = base, ""
        prefix = re.sub(r"\d+$", "", stem)
        suffix = f"{dot}{ext}"
        pattern = re.compile(re.escape(prefix) + r"(\d+)" + re.escape(suffix))
        taken = {*self._data, *self._roots, *self._blobs}
        numbers = [
            int(match.group(1))
            for name in taken
            if posixpath.dirname(name) == folder
            and (match := pattern.fullmatch(posixpath.basename(name)))
        ]
        number = max(numbers, default=0) + 1
        while (name := posixpath.join(folder, f"{prefix}{number}{suffix}")) in taken:
            number += 1
        return name

    def _remove_part(self, name: str) -> None:
        """부분과 그 관계 파일을 지우고 Content Types 의 Override 도 뺀다."""
        for target in (name, ooxml.rels_name(name)):
            self._roots.pop(target, None)
            self._dirty.discard(target)
            self._blobs.pop(target, None)
            if target in self._data:
                self._removed.add(target)
        self._set_content_type(name, None)

    def _rels_root(self, part: str, *, create: bool = False) -> etree._Element | None:
        """부분의 관계 파일 XML. 없으면 ``create`` 일 때 새로 만들고, 아니면 ``None``."""
        name = ooxml.rels_name(part)
        if self._exists(name):
            return self._root(name)
        if not create:
            return None
        root = etree.Element(f"{{{ooxml.PKG_REL}}}Relationships", nsmap={None: ooxml.PKG_REL})
        self._new_xml(name, root)
        return root

    def _relations(self, part: str) -> dict[str, tuple[str, str]]:
        """부분의 관계 ``{rId: (종류, ZIP 항목 이름)}``, 지금 상태로 (``ooxml.relationships`` 와 같은 모양)."""
        root = self._rels_root(part)
        result: dict[str, tuple[str, str]] = {}
        if root is None:
            return result
        for rel in root.iter(f"{{{ooxml.PKG_REL}}}Relationship"):
            if rel.get("TargetMode") == "External":
                continue
            kind = rel.get("Type", "").removeprefix(ooxml.REL_BASE)
            result[rel.get("Id", "")] = (kind, ooxml.resolve(part, rel.get("Target", "")))
        return result

    def _relate(self, part: str, kind: str, target: str) -> str:
        """``part`` 에서 ``target`` 으로 가는 관계를 더하고 그 rId 를 돌려준다."""
        root = self._rels_root(part, create=True)
        assert root is not None
        used = {rel.get("Id") for rel in root}
        number = len(used) + 1
        while f"rId{number}" in used:
            number += 1
        rel_id = f"rId{number}"
        etree.SubElement(
            root,
            f"{{{ooxml.PKG_REL}}}Relationship",
            {
                "Id": rel_id,
                "Type": kind if "://" in kind else ooxml.REL_BASE + kind,
                "Target": _relative(part, target),
            },
        )
        self._dirty.add(ooxml.rels_name(part))
        return rel_id

    def _unrelate(self, part: str, rel_id: str) -> None:
        root = self._rels_root(part)
        if root is None:
            return
        for rel in list(root):
            if rel.get("Id") == rel_id:
                root.remove(rel)
                self._dirty.add(ooxml.rels_name(part))

    def _content_type(self, name: str) -> str | None:
        for override in self._root(_CONTENT_TYPES_PART).iter(f"{{{ooxml.CONTENT_TYPES}}}Override"):
            if override.get("PartName") == f"/{name}":
                return override.get("ContentType")
        return None

    def _set_content_type(self, name: str, value: str | None) -> None:
        """부분의 Override 를 ``value`` 로 바꾸거나 넣는다. ``None`` 이면 뺀다."""
        types = self._root(_CONTENT_TYPES_PART)
        for override in list(types.iter(f"{{{ooxml.CONTENT_TYPES}}}Override")):
            if override.get("PartName") == f"/{name}":
                if value is None:
                    types.remove(override)
                else:
                    override.set("ContentType", value)
                self._dirty.add(_CONTENT_TYPES_PART)
                return
        if value is not None:
            etree.SubElement(
                types,
                f"{{{ooxml.CONTENT_TYPES}}}Override",
                {"PartName": f"/{name}", "ContentType": value},
            )
            self._dirty.add(_CONTENT_TYPES_PART)

    def _copy_part(self, part: str, copies: dict[str, str]) -> str:
        """부분을 그 관계까지 따라가며 복사하고 새 이름을 돌려준다.

        ``_SHARED_KINDS`` 관계(레이아웃·그림 등)는 같은 대상을 가리키게 두고, 나머지는 대상도 복사한다.
        ``copies`` (원래 이름 → 새 이름)에 있는 대상은 그 사본을 가리킨다. 노트가 원래 슬라이드 대신 복제본을
        가리키는 것도 이것으로 한다. 사본은 원래 부분과 같은 폴더에 만들므로 같이 쓰는 대상의 상대 경로는 그대로다.
        """
        if part in copies:
            return copies[part]
        new = self._new_name(part)
        copies[part] = new
        if part.endswith(".xml"):
            root = deepcopy(self._root(part))
            _strip_marks(root)
            self._new_xml(new, root)
        else:
            self._blobs[new] = self._blobs[part] if part in self._blobs else self._data[part]
        if content_type := self._content_type(part):
            self._set_content_type(new, content_type)
        source = self._rels_root(part)
        if source is not None:
            rels = deepcopy(source)
            for rel in rels:
                if rel.get("TargetMode") == "External":
                    continue
                target = ooxml.resolve(part, rel.get("Target", ""))
                kind = rel.get("Type", "").rsplit("/", 1)[-1]
                if target in copies:
                    rel.set("Target", _relative(new, copies[target]))
                elif kind not in _SHARED_KINDS and self._exists(target):
                    rel.set("Target", _relative(new, self._copy_part(target, copies)))
            self._new_xml(ooxml.rels_name(new), rels)
        return new

    def _reachable(self) -> set[str]:
        """패키지 관계(``_rels/.rels``)에서 관계를 따라 닿는 모든 부분."""
        seen: set[str] = set()
        stack = [target for _, target in self._relations("").values()]
        while stack:
            name = stack.pop()
            if name in seen or not self._exists(name):
                continue
            seen.add(name)
            stack.extend(target for _, target in self._relations(name).values())
        return seen

    def _collect(self, starts: Sequence[str]) -> list[str]:
        """``starts`` 와 거기서 관계로 닿는 부분 중, 이제 어디서도 쓰지 않는 부분을 지운다.

        Returns:
            지운 부분 이름.
        """
        subtree: list[str] = []
        stack = list(starts)
        while stack:
            name = stack.pop()
            if name in subtree or not self._exists(name):
                continue
            subtree.append(name)
            stack.extend(target for _, target in self._relations(name).values())
        reachable = self._reachable()
        removed = [name for name in subtree if name not in reachable]
        for name in removed:
            self._remove_part(name)
        return removed

    # --- 슬라이드 ----------------------------------------------------------------------------------

    def _reload(self) -> None:
        """슬라이드 목록을 다시 읽는다 (구조를 바꾼 뒤)."""
        self._slides = self._read_slides()
        self._rows = None

    def _slide(self, index: int, number: int | None, name: str = "slide") -> Slide:
        """수정의 슬라이드 번호가 가리키는 슬라이드. 번호는 호출을 시작할 때의 화면 번호다."""
        total = len(self._start_ids)
        if number is None:
            raise EditError(
                f"Edit {index}: {name} is required (a slide number from the view, such as 3).",
                index,
            )
        if not 1 <= number <= total:
            raise EditError(
                f"Edit {index}: there is no slide {number} (the presentation has slides 1 to "
                f"{total}).",
                index,
            )
        wanted = self._start_ids[number - 1]
        for slide in self._slides:
            if slide.id == wanted:
                return slide
        raise EditError(
            f"Edit {index}: slide {number} was deleted by an earlier edit in this call.", index
        )

    def _start_number(self, slide: Slide) -> int | None:
        """호출을 시작할 때의 화면 번호. 이번 호출에서 새로 생긴 슬라이드면 ``None``."""
        if not self._start_ids:
            return slide.number
        try:
            return self._start_ids.index(slide.id) + 1
        except ValueError:
            return None

    def _describe(self, slide: Slide) -> str:
        """결과에 보여줄 슬라이드 (예: ``"slide 3 (id 260, '대여소 위치')"``)."""
        number = self._start_number(slide)
        title = f", {name!r}" if (name := self.slide_title(slide)) else ""
        return f"{f'slide {number}' if number else 'a new slide'} (id {slide.id}{title})"

    def _slide_list(self) -> etree._Element:
        found = self._root(self._main).find(_p("sldIdLst"))
        if found is None:
            raise ooxml.damaged(_NOUN)
        return found

    def _sld_id(self, slide: Slide) -> etree._Element:
        for element in self._slide_list():
            if element.get("id") == str(slide.id):
                return element
        raise ooxml.damaged(_NOUN)

    def _section_entry(self, slide_id: int) -> etree._Element | None:
        """구역 목록(``p14:sectionLst``)에서 슬라이드의 자리. 구역이 없으면 ``None``."""
        for entry in self._root(self._main).iter(f"{{{_P14}}}sldId"):
            if entry.get("id") == str(slide_id):
                return entry
        return None

    def _leave_section(self, slide_id: int) -> None:
        entry = self._section_entry(slide_id)
        if entry is not None and (parent := entry.getparent()) is not None:
            parent.remove(entry)

    def _join_section(self, slide_id: int, near: int | None, position: str) -> None:
        """구역이 있으면 슬라이드를 ``near`` 슬라이드와 같은 구역의 앞/뒤에 넣는다 (없으면 마지막 구역 끝)."""
        sections = self._root(self._main).find(f".//{{{_P14}}}sectionLst")
        if sections is None:
            return
        entry = sections.makeelement(f"{{{_P14}}}sldId", {"id": str(slide_id)})
        reference = self._section_entry(near) if near is not None else None
        if reference is not None:
            if position == "before":
                reference.addprevious(entry)
            else:
                reference.addnext(entry)
            return
        lists = sections.findall(f"{{{_P14}}}section/{{{_P14}}}sldIdLst")
        if lists:
            lists[-1].append(entry)

    def _register_slide(self, part: str, near: Slide | None, position: str) -> int:
        """새 슬라이드 부분을 발표자료에 넣는다 (관계, Content Types, 슬라이드 목록, 구역).

        Returns:
            새 슬라이드 ID.
        """
        rel_id = self._relate(self._main, "slide", part)
        self._set_content_type(part, _SLIDE_TYPE)
        slide_list = self._slide_list()
        # 이번 호출에서 지운 슬라이드의 ID 도 다시 쓰지 않는다 (뒤 수정이 그 번호를 가리키면 "지웠다" 고 알려야 한다).
        ids = {int(x.get("id", "0")) for x in slide_list if x.get("id", "").isdigit()}
        ids.update(self._start_ids)
        new_id = max(ids, default=_MIN_SLIDE_ID - 1) + 1
        if new_id > _MAX_SLIDE_ID:
            new_id = next(i for i in range(_MIN_SLIDE_ID, _MAX_SLIDE_ID) if i not in ids)
        element = slide_list.makeelement(_p("sldId"), {"id": str(new_id), f"{{{_R}}}id": rel_id})
        if near is None:
            slide_list.append(element)
        elif position == "before":
            self._sld_id(near).addprevious(element)
        else:
            self._sld_id(near).addnext(element)
        self._join_section(new_id, near.id if near is not None else None, position)
        self._dirty.add(self._main)
        return new_id

    def _slide_change(self, index: int, edit: Edit, number: int, note: str) -> Change:
        self._reload()
        return Change(index, number, 1, "", "", kind=edit.op, note=note)

    def _hide_slide(self, index: int, edit: Edit) -> Change:
        return self._set_hidden(index, edit, hidden=True)

    def _show_slide(self, index: int, edit: Edit) -> Change:
        return self._set_hidden(index, edit, hidden=False)

    def _set_hidden(self, index: int, edit: Edit, *, hidden: bool) -> Change:
        slide = self._slide(index, edit.slide)
        label = self._describe(slide)
        if slide.hidden == hidden:
            state = "hidden" if hidden else "shown in the slide show"
            return self._slide_change(
                index, edit, edit.slide or 0, f"{label} was already {state}; nothing changed"
            )
        root = self._root(slide.part)
        if hidden:
            root.set("show", "0")
            note = f"hid {label}: it stays in the file but the slide show skips it"
        else:
            root.attrib.pop("show", None)
            note = f"showed {label} in the slide show again"
        self._changed(slide.part)
        return self._slide_change(index, edit, edit.slide or 0, note)

    def _move_slide(self, index: int, edit: Edit) -> Change:
        """슬라이드를 ``target`` 슬라이드 앞/뒤로 옮긴다 (슬라이드 목록과 구역 목록)."""
        slide = self._slide(index, edit.slide)
        position = _position(index, edit.position)
        target = self._slide(index, _slide_number(index, edit.target), "target")
        if target.id == slide.id:
            raise EditError(
                f"Edit {index}: target must be another slide (the slide to move next to).", index
            )
        element = self._sld_id(slide)
        self._slide_list().remove(element)
        reference = self._sld_id(target)
        if position == "before":
            reference.addprevious(element)
        else:
            reference.addnext(element)
        if self._section_entry(slide.id) is not None:
            self._leave_section(slide.id)
            self._join_section(slide.id, target.id, position)
        self._changed(self._main)
        note = f"moved {self._describe(slide)} {position} {self._describe(target)}"
        return self._slide_change(index, edit, edit.slide or 0, note)

    def _delete_slide(self, index: int, edit: Edit) -> Change:
        """슬라이드를 지우고, 그 슬라이드만 쓰던 부분(노트·차트·그림 등)도 지운다 (설계 13 §4)."""
        slide = self._slide(index, edit.slide)
        if len(self._slides) == 1:
            raise EditError(
                f"Edit {index}: slide {edit.slide} is the only slide left, and a presentation "
                "must keep at least one slide.",
                index,
            )
        label = self._describe(slide)
        presentation = self._root(self._main)
        element = self._sld_id(slide)
        rel_id = element.get(f"{{{_R}}}id", "")
        self._slide_list().remove(element)
        self._leave_section(slide.id)
        shows = presentation.find(_p("custShowLst"))
        if shows is not None:  # 재구성 쇼는 presentation.xml 의 관계로 슬라이드를 가리킨다
            for show in list(shows):
                for entry in show.iterfind(f"{_p('sldLst')}/{_p('sld')}"):
                    if (
                        entry.get(f"{{{_R}}}id") == rel_id
                        and (parent := entry.getparent()) is not None
                    ):
                        parent.remove(entry)
                if show.find(f"{_p('sldLst')}/{_p('sld')}") is None:
                    shows.remove(show)
            if len(shows) == 0:
                presentation.remove(shows)
        self._unrelate(self._main, rel_id)
        self._changed(self._main)
        links = self._drop_links(slide.part)
        removed = [n for n in self._collect([slide.part]) if n != slide.part]
        notes = [f"deleted {label}"]
        if removed:
            names = ", ".join(posixpath.basename(n) for n in removed)
            notes.append(f"also removed the parts only it used ({names})")
        if links:
            notes.append(
                f"removed {links} link{'s' if links > 1 else ''} to it from other slides "
                "(the linked text stays)"
            )
        return self._slide_change(index, edit, edit.slide or 0, "; ".join(notes))

    def _drop_links(self, slide_part: str) -> int:
        """다른 부분의 "이 슬라이드로 이동" 링크를 뗀다 (글자는 남긴다).

        Returns:
            뗀 링크 수.
        """
        own = {t for k, t in self._relations(slide_part).values() if k == "notesSlide"}
        count = 0
        for part in self._parts():
            if not part.endswith(".xml") or part == slide_part or part in own:
                continue
            if not self._exists(ooxml.rels_name(part)):
                continue
            ids = [
                rel_id
                for rel_id, (kind, target) in self._relations(part).items()
                if kind == "slide" and target == slide_part
            ]
            if not ids:
                continue
            for element in list(self._root(part).iter(*_LINK_TAGS)):
                if (
                    element.get(f"{{{_R}}}id") in ids
                    and (parent := element.getparent()) is not None
                ):
                    parent.remove(element)
                    count += 1
            for rel_id in ids:
                self._unrelate(part, rel_id)
            self._changed(part)
        return count

    def _duplicate_slide(self, index: int, edit: Edit) -> Change:
        """슬라이드를 바로 뒤에 복제한다. 노트·차트·SmartArt 는 새 사본, 그림·레이아웃은 같이 쓴다."""
        slide = self._slide(index, edit.slide)
        label = self._describe(slide)
        copies: dict[str, str] = {}
        part = self._copy_part(slide.part, copies)
        for creation in self._root(part).iter(f"{{{_P14}}}creationId"):
            creation.set("val", str(secrets.randbelow(2**31 - 1) + 1))
        new_id = self._register_slide(part, slide, "after")
        note = f"duplicated {label} as a new slide right after it (id {new_id})"
        extra = [posixpath.basename(new) for old, new in copies.items() if old != slide.part]
        if extra:
            note += f"; also copied its {', '.join(extra)}"
        return self._slide_change(index, edit, edit.slide or 0, note)

    def _add_slide(self, index: int, edit: Edit) -> Change:
        """레이아웃으로 새 슬라이드를 만든다. ``new_text`` 의 첫 줄은 제목, 나머지 줄은 본문 문단이다.

        ``slide_spec`` 이 있으면 생성 도구의 슬라이드 종류로 그린다 (``_add_designed_slide``).
        """
        if edit.slide_spec is not None:
            return self._add_designed_slide(index, edit)
        layouts = self._layouts()
        names = ", ".join(self.layouts())
        wanted = (edit.layout or "").strip()
        if not wanted:
            raise EditError(f"Edit {index}: layout is required. Use one of: {names}.", index)
        layout = next((p for n, p in layouts if n.casefold() == wanted.casefold()), None)
        if layout is None:
            raise EditError(
                f"Edit {index}: there is no layout named {wanted!r}. Use one of: {names}.", index
            )
        near = self._slide(index, edit.slide) if edit.slide is not None else None
        position = _position(index, edit.position)
        lines = _outline(edit.new_text)
        for _, line in lines:
            _check_new_text(index, line)
        root = _slide_from_layout(self._root(layout))
        filled = _fill_new_slide(index, root, lines, wanted)
        folder = posixpath.dirname(self._slides[0].part) if self._slides else "ppt/slides"
        part = self._new_name(posixpath.join(folder, "slide1.xml"))
        self._new_xml(part, root)
        self._relate(part, "slideLayout", layout)
        new_id = self._register_slide(part, near, position)
        where = f"{position} {self._describe(near)}" if near is not None else "at the end"
        note = f'added a new slide (id {new_id}, layout "{self._layout_name(layout)}") {where}'
        if filled:
            note += f": {filled}"
        return self._slide_change(index, edit, edit.slide or len(self._start_ids) + 1, note)

    def _add_designed_slide(self, index: int, edit: Edit) -> Change:
        """생성 도구의 슬라이드 종류(수치·표·카드 …)로 새 슬라이드를 만든다 (설계 16 §6).

        이 덱의 레이아웃·테마를 생성 도구처럼 분석해서 그리므로 덱의 색·글꼴을 따른다.
        """
        # 생성 모듈이 이 모듈을 가져오므로 여기서 가져온다 (순환 import 를 피한다).
        from app.documents.editing.pptx_create import add_designed_slide

        assert edit.slide_spec is not None
        if (edit.layout or "").strip() or edit.new_text.strip():
            raise EditError(
                f"Edit {index}: give either slide_spec or layout with new_text, not both.", index
            )
        near = self._slide(index, edit.slide) if edit.slide is not None else None
        position = _position(index, edit.position)
        added = add_designed_slide(self, index, edit.slide_spec, near, position)
        where = f"{position} {self._describe(near)}" if near is not None else "at the end"
        count = f"{len(added)} new slides" if len(added) > 1 else "a new slide"
        note = f"added {count} {where}: {'; '.join(added)}"
        return self._slide_change(index, edit, edit.slide or len(self._start_ids) + 1, note)

    def _set_notes(self, index: int, edit: Edit) -> Change:
        """슬라이드 노트 전체를 ``new_text`` 로 바꾼다 (줄마다 문단). 노트가 없으면 만든다."""
        slide = self._slide(index, edit.slide)
        text = re.sub(r"\n{2,}", "\n", edit.new_text.replace("\r\n", "\n")).strip("\n")
        _check_new_text(index, text)
        lines = text.split("\n") if text.strip() else []
        created = slide.notes is None
        notes = self._create_notes(index, slide) if slide.notes is None else slide.notes
        body = _notes_body(self._root(notes))
        if body is None:
            raise EditError(
                f"Edit {index}: the speaker notes of slide {edit.slide} have no notes text box, "
                "so they cannot be written.",
                index,
            )
        template = body.find(_a("p"))
        if template is None:
            template = body.makeelement(_a("p"))
        old = [p for p in body.findall(_a("p"))]
        before = "\n".join(_text(p) for p in old if _text(p).strip())
        for line in lines or [""]:
            body.append(_paragraph_like(template, line))
        for paragraph in old:
            body.remove(paragraph)
        self._changed(notes)
        label = self._describe(slide)
        if not lines:
            note = f"cleared the speaker notes of {label}"
        else:
            verb = (
                "wrote new speaker notes for"
                if created or not before
                else "replaced the speaker notes of"
            )
            count = f"{len(lines)} paragraph{'s' if len(lines) > 1 else ''}"
            note = f"{verb} {label} ({count}): {_snip(' / '.join(lines))!r}"
        self._reload()
        return Change(
            index, edit.slide or 0, 1, _snip(before), _snip(text), kind=edit.op, note=note
        )

    def _create_notes(self, index: int, slide: Slide) -> str:
        """노트 마스터를 따라 빈 노트 슬라이드를 만들어 슬라이드에 잇는다."""
        master = next(
            (t for k, t in self._relations(self._main).values() if k == "notesMaster"), None
        )
        if master is None or not self._exists(master):
            raise EditError(
                f"Edit {index}: this presentation has no notes master, so speaker notes cannot "
                "be added to a slide that has none.",
                index,
            )
        part = self._new_name("ppt/notesSlides/notesSlide1.xml")
        self._new_xml(part, _notes_from_master(self._root(master)))
        self._relate(part, "notesMaster", master)
        self._relate(part, "slide", slide.part)
        self._relate(slide.part, "notesSlide", part)
        self._set_content_type(part, _NOTES_TYPE)
        return part

    def _delete_shape(self, index: int, edit: Edit) -> Change:
        """도형(글자 상자·그림·표·차트 등)을 지운다. 자리표시자와 애니메이션이 걸린 도형은 거절한다."""
        if edit.paragraph:
            paragraph = self._paragraph(index, edit.paragraph)
            slide = self._slides[paragraph.slide - 1]
            if paragraph.part != slide.part:
                raise EditError(
                    f"Edit {index}: paragraph {edit.paragraph} is in the speaker notes. To change "
                    "the notes, use op set_notes (an empty new_text clears them).",
                    index,
                )
            shape = _owning_shape(paragraph.element)
        else:
            slide = self._slide(index, edit.slide)
            shape = self._shape_named(index, slide, edit)
        name = _name(shape)
        if shape.find(f"*/{_p('nvPr')}/{_p('ph')}") is not None:
            raise EditError(
                f"Edit {index}: {name!r} is a layout placeholder, which cannot be deleted. To "
                "empty it, delete its paragraphs (op delete_paragraph) instead.",
                index,
            )
        root = self._root(slide.part)
        ids = {c.get("id") for c in shape.iter(_p("cNvPr"))}
        timing = root.find(_p("timing"))
        if timing is not None and any(e.get("spid") in ids for e in timing.iter() if e.get("spid")):
            raise EditError(
                f"Edit {index}: {name!r} has an animation, so it cannot be deleted here. Ask the "
                "user to delete it in PowerPoint.",
                index,
            )
        parent = shape.getparent()
        removing = shape
        if parent is not None and parent.tag in _MC_BRANCHES and parent.getparent() is not None:
            removing = parent.getparent()  # mc:AlternateContent 통째로
        rel_ids = _rel_ids(removing)
        holder = removing.getparent()
        assert holder is not None
        holder.remove(removing)
        relations = self._relations(slide.part)
        # SmartArt 의 그림 부분(diagramDrawing)은 슬라이드가 아니라 데이터 부분이 슬라이드의 rId 로 가리킨다.
        for rel_id in list(rel_ids):
            kind, target = relations.get(rel_id, ("", ""))
            if kind == "diagramData" and self._exists(target):
                for element in self._root(target).iter():
                    if isinstance(element.tag, str) and element.get("relId"):
                        rel_ids.add(element.get("relId", ""))
        rel_ids -= _rel_ids(root)
        targets = [relations[r][1] for r in rel_ids if r in relations]
        for rel_id in rel_ids:
            self._unrelate(slide.part, rel_id)
        self._changed(slide.part)
        removed = self._collect(targets)
        note = f"deleted {_shape_noun(shape)} {name!r} from {self._describe(slide)}"
        if removed:
            note += f"; also removed {', '.join(posixpath.basename(n) for n in removed)}"
        number = self._start_number(slide) or 0
        return self._slide_change(index, edit, number, note)

    def _shape_named(self, index: int, slide: Slide, edit: Edit) -> etree._Element:
        """슬라이드에서 ``target`` 이름의 도형 하나."""
        wanted = (edit.target or "").strip()
        if not wanted:
            raise EditError(
                f"Edit {index}: set paragraph (a paragraph inside the shape), or slide and "
                "target (the shape name shown in the view).",
                index,
            )
        tree = self._root(slide.part).find(f"{_p('cSld')}/{_p('spTree')}")
        shapes = [
            e
            for e in (tree.iter(*_SHAPE_TAGS) if tree is not None else [])
            if (_c_nv_pr(e).get("name") or "").strip() == wanted
        ]
        if len(shapes) > 1:
            raise EditError(
                f"Edit {index}: {len(shapes)} shapes on slide {edit.slide} are named {wanted!r}. "
                "Set paragraph to a paragraph inside the one to delete instead.",
                index,
            )
        if not shapes:
            names = sorted(
                {
                    n
                    for e in (tree.iter(*_SHAPE_TAGS) if tree is not None else [])
                    if (n := (_c_nv_pr(e).get("name") or "").strip())
                    and e.find(f"*/{_p('nvPr')}/{_p('ph')}") is None
                }
            )
            shown = ", ".join(repr(n) for n in names[:20]) or "none"
            raise EditError(
                f"Edit {index}: slide {edit.slide} has no shape named {wanted!r}. Shapes that "
                f"can be deleted there: {shown}.",
                index,
            )
        return shapes[0]

    # --- 저장 ------------------------------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """고친 XML 부분만 다시 쓰고 나머지 항목은 내용 그대로 복사한 PPTX 파일 내용.

        ZIP 항목의 순서·이름·날짜·압축 방식은 원본을 따른다.

        Returns:
            저장할 PPTX 파일 내용.
        """
        changed: dict[str, bytes] = {}
        added: list[tuple[str, bytes]] = []
        for name in sorted(self._dirty):
            data = ooxml.serialize(self._roots[name], self._data.get(name, ooxml.NEW_DECLARATION))
            if name in self._data:
                changed[name] = data
            else:
                added.append((name, data))
        added.extend(self._blobs.items())
        return ooxml.write_entries(
            self._entries, changed=changed, removed=self._removed, added=added
        )


_SLIDE_HANDLERS = {
    "add_slide": PptxDocument._add_slide,
    "duplicate_slide": PptxDocument._duplicate_slide,
    "delete_slide": PptxDocument._delete_slide,
    "move_slide": PptxDocument._move_slide,
    "hide_slide": PptxDocument._hide_slide,
    "show_slide": PptxDocument._show_slide,
    "set_notes": PptxDocument._set_notes,
    "delete_shape": PptxDocument._delete_shape,
}
"""슬라이드 구조 수정 종류 → 처리 메서드 (설계 13 §3)."""


class _Walker:
    """슬라이드(또는 노트) 하나의 도형을 ``spTree`` 순서로 훑어 문단과 설명 줄을 만든다."""

    def __init__(self, slide: Slide, part: str, counter: list[int], rows: list[_Row]) -> None:
        self.slide = slide
        self.part = part
        self.counter = counter  # 덱 전체 문단 번호 (여러 슬라이드가 같이 쓴다)
        self.rows = rows
        self.tables = 0

    def shapes(self, container: etree._Element, group: str) -> None:
        """도형 묶음(``spTree``·``grpSp``) 안의 도형을 순서대로 읽는다.

        Args:
            container: ``p:spTree`` 나 ``p:grpSp``.
            group: 바로 바깥 그룹의 이름 (그룹 밖이면 빈 글자).
        """
        for child in _children(container):
            tag = etree.QName(child).localname if isinstance(child.tag, str) else ""
            if tag == "sp":
                self._shape(child, group)
            elif tag == "grpSp":
                self.shapes(child, _name(child))
            elif tag == "graphicFrame":
                self._frame(child, group)
            elif tag == "pic":
                self._picture(child, group)

    def notes(self, root: etree._Element) -> None:
        """노트 슬라이드에서 노트 글자(본문 자리표시자)만 읽는다."""
        tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
        if tree is None:
            return
        for shape in tree.iter(_p("sp")):
            ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
            if ph is not None and ph.get("type") == _NOTES_BODY:
                body = shape.find(_p("txBody"))
                if body is not None:
                    self._paragraphs(body, "노트", placeholder=False)

    def _shape(self, shape: etree._Element, group: str) -> None:
        body = shape.find(_p("txBody"))
        if body is None:
            return
        ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if ph is not None:
            kind = ph.get("type", "body")
            if kind in _HIDDEN_PLACEHOLDERS:
                return
            label = _PLACEHOLDER_LABELS.get(kind, "본문")
        else:
            text_box = shape.find(f"{_p('nvSpPr')}/{_p('cNvSpPr')}")
            noun = (
                "텍스트 상자" if text_box is not None and text_box.get("txBox") == "1" else "도형"
            )
            label = f'{noun} "{_name(shape)}"'
        if group:
            label += f' · 그룹 "{group}"'
        self._paragraphs(body, label, placeholder=ph is not None)

    def _frame(self, frame: etree._Element, group: str) -> None:
        data = frame.find(f"{_a('graphic')}/{_a('graphicData')}")
        uri = data.get("uri", "") if data is not None else ""
        where = f' · 그룹 "{group}"' if group else ""
        name = _name(frame)
        if uri == _TABLE_URI and data is not None and (table := data.find(_a("tbl"))) is not None:
            self.tables += 1
            rows = table.findall(_a("tr"))
            columns = len(table.findall(f"{_a('tblGrid')}/{_a('gridCol')}"))
            self._extra(f'(표{self.tables} "{name}"{where}: {len(rows)}행 {columns}열)')
            for r, tr in enumerate(rows, 1):
                for c, tc in enumerate(tr.findall(_a("tc")), 1):
                    if tc.get("hMerge") in ("1", "true") or tc.get("vMerge") in ("1", "true"):
                        continue  # 병합으로 가려진 칸 (글자는 병합을 시작한 칸에 있다)
                    body = tc.find(_a("txBody"))
                    if body is not None:
                        self._paragraphs(body, f"표{self.tables} {r}행 {c}열", placeholder=True)
            return
        description = _description(frame)
        if uri == _CHART_URI:
            self._extra(f'(차트 "{name}"{where}{description}: 아직 고칠 수 없음)')
        elif uri == _DIAGRAM_URI:
            self._extra(f'(SmartArt "{name}"{where}{description}: 아직 고칠 수 없음)')
        else:
            self._extra(f'(개체 "{name}"{where}{description}: 아직 고칠 수 없음)')

    def _picture(self, picture: etree._Element, group: str) -> None:
        where = f' · 그룹 "{group}"' if group else ""
        media = picture.find(f"{_p('nvPicPr')}/{_p('nvPr')}")
        video = media is not None and (
            media.find(_a("videoFile")) is not None or media.find(_a("audioFile")) is not None
        )
        noun = "동영상" if video else "그림"
        descr = (_c_nv_pr(picture).get("descr") or "").strip()
        alt = _shorten(descr) if descr else "대체 글자 없음"
        self._extra(f'({noun} "{_name(picture)}"{where}: {alt})')

    def _paragraphs(self, body: etree._Element, location: str, *, placeholder: bool) -> None:
        """글자 상자(``txBody``)의 문단에 번호를 매긴다.

        Args:
            body: ``p:txBody`` 나 ``a:txBody``.
            location: 위치 표시.
            placeholder: 글자가 없을 때 ``비어 있음``·``빈 칸`` 으로 보여줄지 (자리표시자, 표 칸).
        """
        paragraphs = body.findall(_a("p"))
        empty = all(not _text(p).strip() for p in paragraphs)
        for index, p in enumerate(paragraphs):
            self.counter[0] += 1
            ppr = p.find(_a("pPr"))
            try:
                level = int(ppr.get("lvl", "0")) if ppr is not None else 0
            except ValueError:
                level = 0
            self.rows.append(
                Paragraph(
                    self.counter[0],
                    self.slide.number,
                    location,
                    level,
                    _text(p),
                    p,
                    self.part,
                    placeholder=placeholder and empty and index == 0,
                )
            )

    def _extra(self, text: str) -> None:
        self.rows.append(_Extra(self.slide.number, text))


def _children(container: etree._Element) -> Iterator[etree._Element]:
    """도형 묶음의 자식. ``mc:AlternateContent`` 는 첫 ``mc:Choice`` (없으면 ``mc:Fallback``)만 본다."""
    for child in container:
        if child.tag == f"{{{_MC}}}AlternateContent":
            chosen = child.find(f"{{{_MC}}}Choice")
            if chosen is None:
                chosen = child.find(f"{{{_MC}}}Fallback")
            if chosen is not None:
                yield from chosen
        else:
            yield child


def _text(paragraph: etree._Element) -> str:
    """문단 글자. 줄바꿈은 ``LINE_BREAK``, 수식 등 글자가 아닌 개체는 ``WALL``."""
    parts = []
    for child in paragraph:
        if not isinstance(child.tag, str):
            continue
        tag = etree.QName(child)
        if tag.namespace == A and tag.localname in ("r", "fld"):
            t = child.find(_a("t"))
            parts.append(t.text or "" if t is not None else "")
        elif tag.namespace == A and tag.localname == "br":
            parts.append(LINE_BREAK)
        elif tag.namespace == _MC and tag.localname == "AlternateContent":
            parts.append(WALL)  # 수식(a14:m) 등
    return "".join(parts)


def _c_nv_pr(shape: etree._Element) -> etree._Element:
    """도형의 이름·설명이 든 ``p:cNvPr``. 없으면 빈 요소."""
    found = shape.find(f"*/{_p('cNvPr')}")
    return found if found is not None else etree.Element(_p("cNvPr"))


def _name(shape: etree._Element) -> str:
    return (_c_nv_pr(shape).get("name") or "").strip() or "이름 없음"


def _description(shape: etree._Element) -> str:
    """개체의 대체 글자를 ``": 설명"`` 모양으로 (없으면 빈 글자)."""
    descr = (_c_nv_pr(shape).get("descr") or "").strip()
    return f": {_shorten(descr)}" if descr else ""


def _shorten(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _aspect(cx: int, cy: int) -> str:
    """슬라이드 크기(EMU)를 ``"16:9"`` 처럼. 흔한 비율이 아니면 ``"25.4×19.1cm"``."""
    for (w, h), label in _ASPECTS.items():
        if cy and abs(cx / cy - w / h) < 0.01:
            return label
    return f"{cx / _EMU_PER_CM:.1f}×{cy / _EMU_PER_CM:.1f}cm"


def _visible(paragraph: Paragraph) -> bool:
    """``query`` 없이 볼 때 보여줄 문단인지 (글자가 있거나, 빈 자리표시자·빈 칸)."""
    return bool(paragraph.text.strip()) or paragraph.placeholder


def _format_paragraph(paragraph: Paragraph) -> str:
    labels = [paragraph.location]
    if paragraph.level:
        labels[0] += f" · 수준 {paragraph.level + 1}"
    if not paragraph.text.strip():
        labels[0] += ", 빈 칸" if paragraph.location.startswith("표") else ", 비어 있음"
    return f"[p{paragraph.number}] ({labels[0]}) {paragraph.text}".rstrip(" ")


# --- 구조 검사 -------------------------------------------------------------------------------------

_MIN_SLIDE_ID = 256
_MAX_SLIDE_ID = 2147483647  # PowerPoint 는 이보다 큰 슬라이드 ID 를 받지 않는다


def presentation_problems(contents: dict[str, bytes]) -> set[str]:
    """PPTX 구조 문제를 찾는다 (패키지 공통 검사 ``ooxml.package_problems`` 포함).

    PowerPoint 는 LibreOffice·Keynote 가 너그럽게 여는 파일도 "복구가 필요하다" 며 거부한다. 그래서 수정본을
    저장하기 전에 아래를 확인한다 (XSD 스키마 검사는 하지 않는다).

    - 슬라이드 목록(``sldIdLst``), ``presentation.xml.rels``, 슬라이드 파일이 서로 맞는지.
    - 슬라이드 ID 가 겹치지 않고 256 이상인지.
    - 슬라이드마다 도형 ID(``p:cNvPr/@id``)가 겹치지 않는지.
    - 슬라이드 → 레이아웃 → 마스터 연결이 있는지.
    - 노트와 슬라이드가 서로를 가리키는지.
    - 구역이 있으면, 구역 목록의 슬라이드 ID 가 모두 슬라이드 목록에 있고 모든 슬라이드가 한 구역에 있는지.

    Args:
        contents: ZIP 항목 이름 → 내용.

    Returns:
        문제 설명 (영어). 같은 문제면 늘 같은 글자다.
    """
    problems = ooxml.package_problems(contents)
    main = ooxml.main_part(contents, _NOUN) if "_rels/.rels" in contents else None
    if main is None:
        return problems | {"the package does not point to a presentation part"}

    def rels(part: str) -> dict[str, tuple[str, str]]:
        try:
            return ooxml.relationships(part, contents, _NOUN)
        except EditError:
            return {}  # 깨진 관계 파일은 공통 검사가 이미 알렸다

    def root(part: str) -> etree._Element | None:
        try:
            return ooxml.parse_xml(contents[part], _NOUN) if part in contents else None
        except EditError:
            return None

    presentation = root(main)
    if presentation is None:
        return problems
    main_rels = rels(main)
    listed: set[str] = set()
    ids: list[int] = []
    for sld_id in presentation.iterfind(f"{_p('sldIdLst')}/{_p('sldId')}"):
        rel_id = sld_id.get(f"{{{_R}}}id", "")
        kind, target = main_rels.get(rel_id, ("", ""))
        if kind != "slide":
            problems.add(f"slide list entry {rel_id} has no slide relationship")
            continue
        listed.add(target)
        try:
            ids.append(int(sld_id.get("id", "")))
        except ValueError:
            problems.add(f"slide list entry {rel_id} has no numeric id")
    for kind, target in main_rels.values():
        if kind == "slide" and target not in listed:
            problems.add(f"{target} is related to the presentation but not in the slide list")
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        problems.add(f"slide ids are repeated: {duplicates}")
    for value in ids:
        if not _MIN_SLIDE_ID <= value <= _MAX_SLIDE_ID:
            problems.add(f"slide id {value} is out of range (256 or more)")

    notes_owner: dict[str, list[str]] = {}
    for slide in sorted(listed):
        slide_root = root(slide)
        if slide_root is None:
            continue
        shape_ids = [c.get("id", "") for c in slide_root.iter(_p("cNvPr"))]
        repeated = sorted({i for i in shape_ids if shape_ids.count(i) > 1})
        if repeated:
            problems.add(f"{slide} has repeated shape ids: {repeated}")
        slide_rels = rels(slide)
        layouts = [t for k, t in slide_rels.values() if k == "slideLayout"]
        if not layouts:
            problems.add(f"{slide} has no slide layout")
        for layout in layouts:
            if layout in contents and not any(k == "slideMaster" for k, _ in rels(layout).values()):
                problems.add(f"{layout} has no slide master")
        for kind, notes in slide_rels.values():
            if kind == "notesSlide":
                notes_owner.setdefault(notes, []).append(slide)
    for notes, owners in notes_owner.items():
        if len(owners) > 1:
            problems.add(f"{notes} is shared by several slides: {owners}")
        back = [t for k, t in rels(notes).values() if k == "slide"]
        if back != owners[:1]:
            problems.add(f"{notes} does not point back to {owners[0]}")

    sections = presentation.find(f".//{{{_P14}}}sectionLst")
    if sections is not None:
        in_sections = [e.get("id", "") for e in sections.iter(f"{{{_P14}}}sldId")]
        listed_ids = {str(i) for i in ids}
        for value in sorted(set(in_sections) - listed_ids):
            problems.add(f"the section list has slide id {value}, which is not in the slide list")
        repeated = sorted({i for i in in_sections if in_sections.count(i) > 1})
        if repeated:
            problems.add(f"slide ids are repeated in the section list: {repeated}")
        missing = sorted(listed_ids - set(in_sections), key=int)
        if missing:
            problems.add(f"slides {missing} are not in any section")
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
    before = {i.filename: d for i, d in ooxml.read_entries(original, _NOUN)}
    after = {i.filename: d for i, d in ooxml.read_entries(saved, _NOUN)}
    return sorted(presentation_problems(after) - presentation_problems(before))


# --- 글자 수정 도우미 ------------------------------------------------------------------------------

PPTX_OPS = (
    "replace",
    "insert_paragraph",
    "delete_paragraph",
    "merge",
    "set_style",
    "add_slide",
    "duplicate_slide",
    "delete_slide",
    "move_slide",
    "hide_slide",
    "show_slide",
    "set_notes",
    "delete_shape",
)
"""PowerPoint 에서 지금 할 수 있는 수정 종류."""

KOREAN_LANG = True
"""넣는 글자에 한글이 있고 따를 글자의 언어가 한국어가 아니면, 넣는 글자만 ``lang="ko-KR"`` 로 둘지.

PowerPoint 는 맞춤법 검사 언어와 (테마에 따라) 한글 글꼴을 ``lang`` 으로 고른다 (설계 12 결정 4).
"""

_MARK = "okdoit-paragraph"
"""수정하는 동안 문단(``a:p``)에 다는 호출 시작 때의 번호. 저장 전에 뗀다."""
_BODY = "okdoit-body"
"""수정하는 동안 글자 상자(``txBody``)에 다는 호출 시작 때의 번호 (넘침 경고에 쓴다). 저장 전에 뗀다."""
_SPLIT = "okdoit-split"
"""문단을 나눌 자리에 잠깐 넣는 ``a:br`` 의 표시 속성. 바꾸기를 마친 뒤 그 자리에서 문단을 나눈다."""

_FORBIDDEN_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_PARAGRAPH_REF = re.compile(r"\[?\s*p?(\d+)\s*\]?", re.IGNORECASE)
_PARAGRAPH_PREFIX = re.compile(r"\s*\[p\d+\]", re.IGNORECASE)
_LEVEL = re.compile(r"(?:수준|level|lvl)\s*(\d)|^\s*(\d)\s*(?:수준)?\s*$", re.IGNORECASE)
_HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]")

_OVERFLOW_RATIO = 1.3
_OVERFLOW_CHARS = 20
"""글자 상자의 글자가 처음보다 이 비율과 글자 수를 모두 넘게 늘면 넘침 경고를 붙인다 (설계 12 결정 5)."""

_KEY_IGNORED = frozenset({"lang", "altLang", "dirty", "err", "noProof", "smtClean", "smtId", "bmk"})
"""서식 열쇠에서 빼는 ``a:rPr`` 속성. 보이는 모양과 상관없는 표시(언어, 맞춤법 오류 표시 등)다."""

_LINK_TAGS = (f"{{{A}}}hlinkClick", f"{{{A}}}hlinkMouseOver")


@dataclass(frozen=True)
class _Glyph:
    """문단 보기 글자 하나와 그 출처.

    Attributes:
        char: 보기 글자 (``_text`` 와 같은 글자).
        node: 글자가 든 요소 (``a:r``, ``a:br``, 또는 벽 요소).
        index: ``a:r`` 글자 안의 위치.
        wall: 고칠 수 없는 글자인지 (필드 결과, 수식 등).
        key: 서식 열쇠 (같은 서식이면 같은 값).
        scope: 글자가 든 링크의 관계 ID (링크가 아니면 ``None``).
    """

    char: str
    node: etree._Element
    index: int
    wall: bool
    key: Hashable
    scope: str | None


def _glyphs(paragraph: etree._Element) -> list[_Glyph]:
    """문단을 보기 글자 목록으로 펼친다 (``_text`` 와 글자 하나하나가 맞는다)."""
    glyphs: list[_Glyph] = []
    for child in paragraph:
        if not isinstance(child.tag, str):
            continue
        if child.tag == _a("r"):
            props = child.find(_a("rPr"))
            t = child.find(_a("t"))
            key, scope = _format_key(props), _link(props)
            for i, ch in enumerate((t.text or "") if t is not None else ""):
                glyphs.append(_Glyph(ch, child, i, False, key, scope))
        elif child.tag == _a("br"):
            glyphs.append(
                _Glyph(LINE_BREAK, child, 0, False, _format_key(child.find(_a("rPr"))), None)
            )
        elif child.tag == _a("fld"):
            t = child.find(_a("t"))
            for i, ch in enumerate((t.text or "") if t is not None else ""):
                glyphs.append(_Glyph(ch, child, i, True, ("field",), None))
        elif child.tag == f"{{{_MC}}}AlternateContent":
            glyphs.append(_Glyph(WALL, child, 0, True, ("object",), None))
    return glyphs


def _format_key(props: etree._Element | None) -> Hashable:
    """글자 서식 열쇠: 보이는 모양과 상관없는 속성을 뺀 ``a:rPr`` (링크 포함)."""
    if props is None:
        return b""
    copied = deepcopy(props)
    for name in _KEY_IGNORED:
        copied.attrib.pop(name, None)
    return etree.tostring(copied, method="c14n")


def _link(props: etree._Element | None) -> str | None:
    if props is None:
        return None
    link = props.find(_a("hlinkClick"))
    return link.get(f"{{{_R}}}id", "") if link is not None else None


@dataclass
class _Token:
    """다시 쓸 run 내용의 한 조각.

    Attributes:
        kind: ``"c"`` 글자, ``"br"`` 줄바꿈, ``"split"`` 문단을 나눌 자리.
        char: ``"c"`` 의 글자.
        korean: 새로 넣은 한글 글자라 ``lang="ko-KR"`` 로 둘지.
    """

    kind: Literal["c", "br", "split"]
    char: str = ""
    korean: bool = False


def _text_tokens(text: str, korean: bool) -> list[_Token]:
    r"""넣을 글자를 토큰으로. ``⏎`` 는 줄바꿈, ``\n`` 은 문단을 나눌 자리."""
    tokens = []
    for ch in text:
        if ch == LINE_BREAK:
            tokens.append(_Token("br"))
        elif ch == "\n":
            tokens.append(_Token("split"))
        else:
            tokens.append(_Token("c", ch, korean))
    return tokens


def _needs_korean(run: etree._Element, text: str) -> bool:
    """``run`` 의 서식을 따라 ``text`` 를 넣을 때 언어를 한국어로 따로 둘지."""
    if not KOREAN_LANG or not _HANGUL.search(text):
        return False
    props = run.find(_a("rPr"))
    lang = props.get("lang", "") if props is not None else ""
    return not lang.lower().startswith("ko")


def _write_run(run: etree._Element, tokens: list[_Token]) -> None:
    """토큰을 run 으로 다시 쓴다.

    글자는 원래 run 에 남기고, 줄바꿈은 run 을 나눠 사이에 ``a:br`` 을 넣는다 (같은 서식). 새로 넣은 한글은
    언어만 바꾼 run 으로 나눈다. 남은 내용이 없으면 run 을 지운다.
    """
    props = run.find(_a("rPr"))
    sequence: list[etree._Element] = []
    used = False
    text: list[str] = []
    korean = False

    def flush() -> None:
        nonlocal used
        if not text:
            return
        if not korean and not used:
            target, used = run, True
        else:
            target = run.makeelement(_a("r"))
            target.append(deepcopy(props) if props is not None else target.makeelement(_a("rPr")))
            if korean:
                target[0].set("lang", "ko-KR")
        t = target.find(_a("t"))
        if t is None:
            t = etree.SubElement(target, _a("t"))
        t.text = "".join(text)
        sequence.append(target)
        text.clear()

    for token in tokens:
        if token.kind == "c":
            if text and token.korean != korean:
                flush()
            korean = token.korean
            text.append(token.char)
            continue
        flush()
        brk = run.makeelement(_a("br"))
        if token.kind == "split":
            brk.set(_SPLIT, "1")
        elif props is not None:
            brk.append(deepcopy(props))
        sequence.append(brk)
    flush()
    parent = run.getparent()
    assert parent is not None
    if run in sequence:
        k = sequence.index(run)
        for element in sequence[:k]:
            run.addprevious(element)
        previous = run
        for element in sequence[k + 1 :]:
            previous.addnext(element)
            previous = element
    else:
        for element in sequence:
            run.addprevious(element)
        parent.remove(run)


class _Editor:
    """문단 하나의 글자를 run 단위로 고친다.

    한 문단 안의 여러 바꾸기는 **뒤에서부터** 적용해야 한다 (앞쪽 글자의 위치가 그대로 남도록).
    ``commit`` 이 바뀐 run 만 XML 로 다시 쓴다.
    """

    def __init__(self, paragraph: etree._Element, index: int, number: int) -> None:
        self.glyphs = _glyphs(paragraph)
        self._index = index
        self._number = number
        self._runs: dict[etree._Element, list[_Token]] = {}
        self._breaks: list[etree._Element] = []  # 지울 a:br

    def _error(self, message: str) -> EditError:
        return EditError(f"Edit {self._index}: {message}", self._index)

    def _tokens(self, run: etree._Element) -> list[_Token]:
        if run not in self._runs:
            t = run.find(_a("t"))
            self._runs[run] = [_Token("c", ch) for ch in ((t.text or "") if t is not None else "")]
        return self._runs[run]

    def replace(self, start: int, old: str, new: str) -> None:
        """``start`` 에서 시작하는 ``old`` 를 ``new`` 로 바꾼다. 달라진 부분만 고친다.

        Raises:
            EditError: 필드·수식이나 링크 경계에 걸리거나, ``￼`` 를 새로 넣을 때.
        """
        span = self.glyphs[start : start + len(old)]
        ops = diff.diff_ops(old, new, [g.key for g in span], [g.wall for g in span])
        for _, i1, i2, j1, j2 in reversed(ops):
            self._change(start + i1, start + i2, new[j1:j2], (start, start + len(old)))

    def insert_end(self, text: str) -> None:
        """문단 끝에 글자를 넣는다. 마지막 글자의 서식을 따른다."""
        size = len(self.glyphs)
        self._change(size, size, text, (0, size))

    def _change(self, begin: int, end: int, text: str, match: tuple[int, int]) -> None:
        """보기 글자 ``[begin, end)`` 를 ``text`` 로 바꾼다 (``begin == end`` 면 넣기)."""
        if WALL in text:
            raise self._error(
                f"new_text contains {WALL}, which stands for an equation or other object. "
                "Objects cannot be added."
            )
        removed = self.glyphs[begin:end]
        if any(g.wall for g in removed):
            raise self._error(
                f"the text to change in paragraph p{self._number} touches a field (such as a "
                f"date or slide number) or an object (shown as {WALL}) that cannot be edited. "
                "Narrow old_text so that it changes only plain text around it."
            )
        if len({g.scope for g in removed}) > 1:
            raise self._error(
                f"the text to change in paragraph p{self._number} crosses the edge of a link. "
                "Change the text inside and outside the link separately."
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
            if glyph.node.tag == _a("br"):
                self._breaks.append(glyph.node)
            else:
                drop.setdefault(glyph.node, set()).add(glyph.index)
        inserted = _text_tokens(text, _needs_korean(run, text))
        for target in {run, *drop}:
            tokens = self._tokens(target)
            gone = drop.get(target, set())
            rebuilt: list[_Token] = []
            for i, token in enumerate(tokens):
                if target is run and i == position:
                    rebuilt.extend(inserted)
                if i not in gone:
                    rebuilt.append(token)
            if target is run and position >= len(tokens):
                rebuilt.extend(inserted)
            self._runs[target] = rebuilt

    def _anchor(
        self, begin: int, end: int, match: tuple[int, int]
    ) -> tuple[etree._Element, int] | None:
        """새 글자를 넣을 ``(run, 글자 위치)``. 넣은 글자는 그 run 의 서식을 따른다.

        바꾸기면 바뀌는 첫 글자의 run 에 넣는다 (그 글자가 줄바꿈이면 다음 후보). 넣기면 ``old_text`` 안의
        이웃 글자를 먼저 따르고 (바로 앞, 없으면 바로 뒤), 없으면 밖의 바로 앞, 바로 뒤 글자 순서로 본다.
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
            if not glyph.wall and glyph.node.tag == _a("r"):
                return glyph.node, glyph.index + offset
        return None

    def commit(self) -> None:
        """바뀐 run 을 XML 로 다시 쓰고, 지운 줄바꿈을 뺀다. 비게 된 run 은 지운다."""
        for brk in self._breaks:
            parent = brk.getparent()
            if parent is not None:
                parent.remove(brk)
        for run, tokens in self._runs.items():
            _write_run(run, tokens)


def _split(paragraph: etree._Element) -> list[etree._Element]:
    """바꾸기가 남긴 나눌 자리(``_SPLIT``)에서 문단을 나눈다. 나눈 조각들 (첫 조각은 원래 요소).

    새 문단은 원래 문단의 문단 서식(``a:pPr``)과 문단 끝 서식(``a:endParaRPr``)을 복사한다.
    """
    pieces = [paragraph]
    while True:
        current = pieces[-1]
        marker = next((c for c in current if c.tag == _a("br") and c.get(_SPLIT)), None)
        if marker is None:
            return pieces
        new = current.makeelement(_a("p"))
        props = current.find(_a("pPr"))
        if props is not None:
            new.append(deepcopy(props))
        following = []
        sibling = marker.getnext()
        while sibling is not None:
            following.append(sibling)
            sibling = sibling.getnext()
        current.remove(marker)
        for element in following:
            new.append(element)
        end = new.find(_a("endParaRPr"))
        if end is not None:
            current.append(deepcopy(end))
        current.addnext(new)
        pieces.append(new)


def _props_from_end(paragraph: etree._Element) -> etree._Element:
    """빈 문단에 넣을 run 서식: 문단 끝 서식(``a:endParaRPr``)을 ``a:rPr`` 로 복사한다."""
    end = paragraph.find(_a("endParaRPr"))
    props = paragraph.makeelement(_a("rPr"))
    if end is not None:
        props.attrib.update(end.attrib)
        for child in end:
            props.append(deepcopy(child))
    return props


def _props_like(paragraph: etree._Element) -> etree._Element:
    """새 문단의 run 서식: 기준 문단의 첫 run 서식 (링크는 빼고), 없으면 문단 끝 서식."""
    run = paragraph.find(_a("r"))
    props = run.find(_a("rPr")) if run is not None else None
    if props is None:
        return _props_from_end(paragraph)
    copied = deepcopy(props)
    for child in list(copied):
        if child.tag in _LINK_TAGS:
            copied.remove(child)
    return copied


def _check_new_text(index: int, text: str) -> None:
    if _FORBIDDEN_CHARS.search(text):
        raise EditError(f"Edit {index}: new_text contains control characters.", index)
    if WALL in text:
        raise EditError(
            f"Edit {index}: new_text contains {WALL}, which stands for an equation or other "
            "object. Objects cannot be added.",
            index,
        )


def _level(index: int, style: str | None) -> int:
    """``style`` 의 글머리 수준 (``"수준 2"`` → 1, 0부터)."""
    match = _LEVEL.search(style or "")
    value = int(match.group(1) or match.group(2)) if match else 0
    if not 1 <= value <= 9:
        raise EditError(
            f'Edit {index}: in PowerPoint, style sets only the bullet level, such as "수준 2" '
            "(1 to 9).",
            index,
        )
    return value - 1


def _set_lvl(paragraph: etree._Element, level: int) -> None:
    props = paragraph.find(_a("pPr"))
    if props is None:
        if level == 0:
            return
        props = paragraph.makeelement(_a("pPr"))
        paragraph.insert(0, props)
    if level == 0:
        props.attrib.pop("lvl", None)
    else:
        props.set("lvl", str(level))


def _snip(text: str) -> str:
    return _shorten(text, 60)


# --- 슬라이드 구조 도우미 ---------------------------------------------------------------------------

_SHAPE_TAGS = (_p("sp"), _p("pic"), _p("graphicFrame"), _p("grpSp"), _p("cxnSp"))
"""지울 수 있는 도형 요소."""

_SLIDE_REF = re.compile(r"\s*(?:slide|슬라이드)?\s*(\d+)\s*(?:번)?\s*", re.IGNORECASE)
_OUTLINE_LINE = re.compile(r"^([ \t]*)(?:[-•*][ \t]+)?(.*)$")


def _strip_marks(root: etree._Element) -> None:
    """수정하는 동안 단 임시 속성(문단·글자 상자 번호)을 뗀다."""
    for element in root.iter():
        if isinstance(element.tag, str):
            element.attrib.pop(_MARK, None)
            element.attrib.pop(_BODY, None)


def _relative(source: str, target: str) -> str:
    """``source`` 부분의 관계에 쓸 ``target`` 의 상대 경로 (예: ``../slideLayouts/slideLayout2.xml``)."""
    return posixpath.relpath(target, posixpath.dirname(source) or ".")


def _position(index: int, position: str) -> str:
    if position not in ("before", "after"):
        raise EditError(f'Edit {index}: position must be "before" or "after".', index)
    return position


def _slide_number(index: int, value: str | None) -> int:
    """``target`` 의 슬라이드 번호 (``"3"``, ``"slide 3"``, ``"슬라이드 3"``)."""
    match = _SLIDE_REF.fullmatch(value or "")
    if not match:
        raise EditError(
            f'Edit {index}: target must be the number of the slide to move next to, such as "3".',
            index,
        )
    return int(match.group(1))


def _outline(text: str) -> list[tuple[int, str]]:
    """``add_slide`` 의 ``new_text`` 를 ``(글머리 수준, 글자)`` 줄들로. 빈 줄은 뺀다.

    줄 앞의 ``- `` 는 떼고, 그 앞의 띄어쓰기 두 칸마다 수준을 하나 내린다 (``"  - 가"`` → 수준 2).
    """
    lines = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if not raw.strip():
            continue
        match = _OUTLINE_LINE.match(raw)
        assert match is not None
        indent = len(match.group(1).expandtabs(2))
        lines.append((min(indent // 2, 8), match.group(2).rstrip()))
    return lines


def _empty_tree(root: etree._Element) -> etree._Element:
    """빈 도형 묶음(``p:cSld/p:spTree``)을 ``root`` 에 만들어 돌려준다."""
    tree = etree.SubElement(etree.SubElement(root, _p("cSld")), _p("spTree"))
    group = etree.SubElement(tree, _p("nvGrpSpPr"))
    etree.SubElement(group, _p("cNvPr"), {"id": "1", "name": ""})
    etree.SubElement(group, _p("cNvGrpSpPr"))
    etree.SubElement(group, _p("nvPr"))
    xfrm = etree.SubElement(etree.SubElement(tree, _p("grpSpPr")), _a("xfrm"))
    etree.SubElement(xfrm, _a("off"), {"x": "0", "y": "0"})
    etree.SubElement(xfrm, _a("ext"), {"cx": "0", "cy": "0"})
    etree.SubElement(xfrm, _a("chOff"), {"x": "0", "y": "0"})
    etree.SubElement(xfrm, _a("chExt"), {"cx": "0", "cy": "0"})
    return tree


def _placeholder(
    tree: etree._Element, shape_id: int, name: str, ph: etree._Element, *, locks: dict[str, str]
) -> etree._Element:
    """빈 자리표시자 도형을 ``tree`` 끝에 넣는다. 위치·크기·글꼴은 레이아웃(마스터)에서 물려받는다."""
    shape = etree.SubElement(tree, _p("sp"))
    nv = etree.SubElement(shape, _p("nvSpPr"))
    etree.SubElement(nv, _p("cNvPr"), {"id": str(shape_id), "name": name})
    etree.SubElement(etree.SubElement(nv, _p("cNvSpPr")), _a("spLocks"), locks)
    attributes = {k: v for k, v in ph.attrib.items() if k != "hasCustomPrompt"}
    etree.SubElement(etree.SubElement(nv, _p("nvPr")), _p("ph"), attributes)
    etree.SubElement(shape, _p("spPr"))
    return shape


def _empty_body(shape: etree._Element) -> None:
    body = etree.SubElement(shape, _p("txBody"))
    etree.SubElement(body, _a("bodyPr"))
    etree.SubElement(body, _a("lstStyle"))
    end = etree.SubElement(etree.SubElement(body, _a("p")), _a("endParaRPr"))
    if KOREAN_LANG:
        end.attrib.update({"lang": "ko-KR", "altLang": "en-US"})


def _slide_from_layout(layout: etree._Element) -> etree._Element:
    """레이아웃의 자리표시자(날짜·바닥글·번호 제외)를 빈 채로 가진 새 슬라이드 XML.

    PowerPoint 의 "새 슬라이드" 와 같다 (설계 13 §2.2).
    """
    root = etree.Element(_p("sld"), nsmap={"a": A, "r": _R, "p": P})
    tree = _empty_tree(root)
    shape_id = 1
    layout_tree = layout.find(f"{_p('cSld')}/{_p('spTree')}")
    for shape in layout_tree if layout_tree is not None else []:
        ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if shape.tag != _p("sp") or ph is None or ph.get("type") in _HIDDEN_PLACEHOLDERS:
            continue
        shape_id += 1
        name = (_c_nv_pr(shape).get("name") or "").strip() or f"Placeholder {shape_id - 1}"
        new = _placeholder(tree, shape_id, name, ph, locks={"noGrp": "1"})
        _empty_body(new)
    etree.SubElement(etree.SubElement(root, _p("clrMapOvr")), _a("masterClrMapping"))
    return root


_TITLE_TYPES = ("title", "ctrTitle")
_BODY_TYPES = ("body", "obj", "subTitle")


def _fill_new_slide(
    index: int, root: etree._Element, lines: list[tuple[int, str]], layout: str
) -> str:
    """새 슬라이드의 제목(첫 줄)과 본문(나머지 줄)을 채운다.

    Returns:
        결과에 보여줄 요약 (예: ``"'질문' + 2 paragraphs"``). 채운 것이 없으면 빈 글자.

    Raises:
        EditError: 줄을 넣을 자리표시자가 레이아웃에 없을 때.
    """
    if not lines:
        return ""
    title = body = None
    for shape in root.iter(_p("sp")):
        kind = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        kind_name = kind.get("type", "body") if kind is not None else ""
        if title is None and kind_name in _TITLE_TYPES:
            title = shape.find(_p("txBody"))
        elif body is None and kind_name in _BODY_TYPES:
            body = shape.find(_p("txBody"))
    rest = lines[1:] if title is not None else lines
    if rest and body is None:
        what = "lines after the title" if title is not None else "text"
        raise EditError(
            f"Edit {index}: layout {layout!r} has no body text placeholder for the {what}. "
            "Choose a layout with a body (such as one with Content or Text in its name), or "
            "give only a title.",
            index,
        )
    summary = []
    if title is not None:
        _write_lines(title, lines[:1])
        summary.append(repr(_snip(lines[0][1])))
    if rest and body is not None:
        _write_lines(body, rest)
        summary.append(f"{len(rest)} paragraph{'s' if len(rest) > 1 else ''}")
    return " + ".join(summary)


def _write_lines(body: etree._Element, lines: list[tuple[int, str]]) -> None:
    """빈 글자 상자의 문단을 ``lines`` 로 바꾼다 (줄마다 문단, 수준은 ``a:pPr/@lvl``)."""
    template = body.find(_a("p"))
    if template is None:
        template = body.makeelement(_a("p"))
    for paragraph in body.findall(_a("p")):
        body.remove(paragraph)
    for level, line in lines:
        new = _paragraph_like(template, line)
        _set_lvl(new, level)
        body.append(new)


def _paragraph_like(template: etree._Element, line: str) -> etree._Element:
    """``template`` 문단의 문단·글자 서식을 따른 새 문단. ``line`` 이 비면 빈 문단."""
    new = template.makeelement(_a("p"))
    props = template.find(_a("pPr"))
    if props is not None:
        new.append(deepcopy(props))
    if line:
        run = etree.SubElement(new, _a("r"))
        run.append(_props_like(template))
        _write_run(run, _text_tokens(line, _needs_korean(run, line)))
    end = template.find(_a("endParaRPr"))
    if end is not None:
        new.append(deepcopy(end))
    return new


def _notes_from_master(master: etree._Element) -> etree._Element:
    """노트 마스터의 슬라이드 그림·노트 자리표시자를 가진 빈 노트 슬라이드 XML."""
    root = etree.Element(_p("notes"), nsmap={"a": A, "r": _R, "p": P})
    tree = _empty_tree(root)
    found = {
        ph.get("type"): ph for ph in master.iter(_p("ph")) if ph.get("type") in ("sldImg", "body")
    }
    image = found.get("sldImg", etree.Element(_p("ph"), {"type": "sldImg"}))
    body = found.get("body", etree.Element(_p("ph"), {"type": "body", "idx": "1"}))
    _placeholder(
        tree,
        2,
        "Slide Image Placeholder 1",
        image,
        locks={"noGrp": "1", "noRot": "1", "noChangeAspect": "1"},
    )
    _empty_body(_placeholder(tree, 3, "Notes Placeholder 2", body, locks={"noGrp": "1"}))
    etree.SubElement(etree.SubElement(root, _p("clrMapOvr")), _a("masterClrMapping"))
    return root


def _notes_body(root: etree._Element) -> etree._Element | None:
    """노트 슬라이드에서 노트 글자 상자(본문 자리표시자의 ``p:txBody``)."""
    for shape in root.iter(_p("sp")):
        ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if ph is not None and ph.get("type") == _NOTES_BODY:
            return shape.find(_p("txBody"))
    return None


def _owning_shape(element: etree._Element) -> etree._Element:
    """요소를 품은 도형 (도형 묶음 ``spTree``·``grpSp`` 의 바로 아래 요소)."""
    node = element
    while (parent := node.getparent()) is not None and parent.tag not in (
        _p("spTree"),
        _p("grpSp"),
        *_MC_BRANCHES,
    ):
        node = parent
    return node


def _rel_ids(element: etree._Element) -> set[str]:
    """요소 안에서 관계 ID 로 쓰는 값 (``r:id``·``r:embed``·``r:link`` 등)."""
    prefix = f"{{{_R}}}"
    return {
        value
        for node in element.iter()
        if isinstance(node.tag, str)
        for key, value in node.attrib.items()
        if key.startswith(prefix)
    }


def _shape_noun(shape: etree._Element) -> str:
    if shape.tag == _p("pic"):
        return "picture"
    if shape.tag == _p("grpSp"):
        return "group"
    if shape.tag == _p("graphicFrame"):
        data = shape.find(f"{_a('graphic')}/{_a('graphicData')}")
        uri = data.get("uri", "") if data is not None else ""
        return {_TABLE_URI: "table", _CHART_URI: "chart", _DIAGRAM_URI: "SmartArt"}.get(
            uri, "object"
        )
    return "shape"
