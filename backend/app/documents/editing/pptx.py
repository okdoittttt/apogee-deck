"""PowerPoint(PPTX) 발표자료를 열고, 슬라이드·문단 번호를 붙여 보여준다.

1단계(기반)는 **읽기와 보기**만 한다. 고치기는 2단계에서 이 위에 올린다 (설계: ``works/pptx/11-foundation.md``).

- 슬라이드 순서는 ``presentation.xml`` 의 슬라이드 목록(``sldIdLst``) 순서다. 파일 이름의 번호와 다를 수 있다.
- 슬라이드 안의 도형은 ``spTree`` 순서(PowerPoint 의 읽기 순서)로 읽는다. 그룹 안의 도형도 같은 순서로 들어간다.
- 문단 번호는 덱 전체에 이어 매긴다 (``[p7]``). 노트 문단은 그 슬라이드 도형 뒤에 온다.
- 날짜·바닥글·슬라이드 번호 자리표시자는 보여주지 않고 번호도 매기지 않는다.
- 차트·SmartArt·그림처럼 고칠 글자가 없는 개체는 번호 없는 설명 줄로 보여준다.

저장(``to_bytes``)은 고친 부분만 다시 쓰고 나머지 ZIP 항목은 원래 바이트 그대로 복사한다 (``ooxml``).
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import re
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


class PptxDocument:
    """읽을(2단계부터 고칠) PPTX 파일 하나. ``from_bytes`` 로 열고 ``to_bytes`` 로 저장한다."""

    def __init__(self, entries: ooxml.Entries, main: str, slides: list[Slide]) -> None:
        """열린 패키지로 발표자료를 만든다. 직접 부르지 말고 ``from_bytes`` 를 쓴다.

        Args:
            entries: ZIP 항목과 (압축을 푼) 내용, 원래 순서대로.
            main: 본문(``presentation.xml``)의 ZIP 항목 이름.
            slides: 화면 순서대로 본 슬라이드.
        """
        self._entries = entries
        self._data = {info.filename: data for info, data in entries}
        self._main = main
        self._slides = slides
        self._roots: dict[str, etree._Element] = {}
        self._dirty: set[str] = set()
        self._rows: list[_Row] | None = None
        self._original = b""
        self._marked_total = 0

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
        document = cls(entries, main, cls._read_slides(main, contents))
        document._original = data
        return document

    @staticmethod
    def _read_slides(main: str, contents: dict[str, bytes]) -> list[Slide]:
        """슬라이드 목록(``sldIdLst``)을 화면 순서대로 읽는다."""
        presentation = ooxml.parse_xml(contents[main], _NOUN)
        if presentation.tag != _p("presentation"):
            raise EditError(
                "This file does not look like a PowerPoint presentation, so it cannot be edited."
            )
        rels = ooxml.relationships(main, contents, _NOUN)
        slides = []
        for sld_id in presentation.iterfind(f"{_p('sldIdLst')}/{_p('sldId')}"):
            kind, part = rels.get(sld_id.get(f"{{{_R}}}id", ""), ("", ""))
            if kind != "slide" or part not in contents:
                raise ooxml.damaged(_NOUN)
            root = ooxml.parse_xml(contents[part], _NOUN)
            layout, notes = "", None
            for rel_kind, target in ooxml.relationships(part, contents, _NOUN).values():
                if rel_kind == "slideLayout" and target in contents:
                    c_sld = ooxml.parse_xml(contents[target], _NOUN).find(_p("cSld"))
                    layout = c_sld.get("name", "") if c_sld is not None else ""
                elif rel_kind == "notesSlide" and target in contents:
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
        """발표자료 정보: 슬라이드 수(``slides``)와 크기(``size``, 예: ``"16:9"``)."""
        result = {"slides": str(len(self._slides))}
        size = self._root(self._main).find(_p("sldSz"))
        if size is not None:
            try:
                cx, cy = int(size.get("cx", "")), int(size.get("cy", ""))
            except ValueError:
                return result
            result["size"] = _aspect(cx, cy)
        return result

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

        수정 안의 문단 번호(``paragraph``)는 모두 **이 호출을 시작할 때의 번호**다. 앞 수정이 문단을 나누거나
        지워도 뒤 수정의 ``p7`` 은 원래 p7 문단을 가리킨다. ``old_text`` 는 앞 수정을 적용한 글자에서 찾는다.
        글자 상자의 글자가 크게 늘면 그 수정의 요약에 넘침 경고를 붙인다.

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
        baseline = self._body_sizes()
        warned: set[tuple[str, str]] = set()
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

    def _snapshot(self) -> tuple[dict[str, bytes], set[str]]:
        return {n: etree.tostring(r) for n, r in self._roots.items()}, set(self._dirty)

    def _restore(self, snapshot: tuple[dict[str, bytes], set[str]]) -> None:
        roots, dirty = snapshot
        self._roots = {n: ooxml.parse_xml(data, _NOUN) for n, data in roots.items()}
        self._dirty = set(dirty)
        self._rows = None

    def _mark(self) -> None:
        """문단에 지금 번호를 임시 속성으로 단다. 앞 수정이 문단을 나누거나 지워도 원래 문단을 찾는다."""
        self._unmark()
        paragraphs = self.paragraphs
        for paragraph in paragraphs:
            paragraph.element.set(_MARK, str(paragraph.number))
        self._marked_total = len(paragraphs)

    def _unmark(self) -> None:
        for root in self._roots.values():
            for element in root.iter(_a("p")):
                if _MARK in element.attrib:
                    del element.attrib[_MARK]

    def _changed(self, part: str) -> None:
        self._dirty.add(part)
        self._rows = None

    def _dispatch(self, index: int, edit: Edit) -> Change:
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
        """결과에 보여줄 위치 (예: ``"슬라이드 3 · 제목"``)."""
        return f"슬라이드 {paragraph.slide} · {paragraph.location}"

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

    def _body_sizes(self) -> dict[tuple[str, str], int]:
        """글자 상자(``txBody``)마다 글자 수. 열쇠는 ``(부분, XML 경로)``."""
        sizes: dict[tuple[str, str], int] = {}
        for paragraph in self.paragraphs:
            body = paragraph.element.getparent()
            if body is None:
                continue
            key = (paragraph.part, body.getroottree().getpath(body))
            sizes[key] = sizes.get(key, 0) + len(paragraph.text)
        return sizes

    def _overflow(
        self, change: Change, baseline: dict[tuple[str, str], int], warned: set[tuple[str, str]]
    ) -> Change:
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
                    if p.part == key[0]
                    and p.element.getparent() is not None
                    and p.element.getparent().getroottree().getpath(p.element.getparent()) == key[1]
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

    # --- 저장 ------------------------------------------------------------------------------------

    def to_bytes(self) -> bytes:
        """고친 XML 부분만 다시 쓰고 나머지 항목은 내용 그대로 복사한 PPTX 파일 내용.

        ZIP 항목의 순서·이름·날짜·압축 방식은 원본을 따른다.

        Returns:
            저장할 PPTX 파일 내용.
        """
        changed = {
            name: ooxml.serialize(self._roots[name], self._data[name]) for name in self._dirty
        }
        return ooxml.write_entries(self._entries, changed=changed)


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

PPTX_OPS = ("replace", "insert_paragraph", "delete_paragraph", "merge", "set_style")
"""PowerPoint 에서 지금 할 수 있는 수정 종류."""

KOREAN_LANG = True
"""넣는 글자에 한글이 있고 따를 글자의 언어가 한국어가 아니면, 넣는 글자만 ``lang="ko-KR"`` 로 둘지.

PowerPoint 는 맞춤법 검사 언어와 (테마에 따라) 한글 글꼴을 ``lang`` 으로 고른다 (설계 12 결정 4).
"""

_MARK = "okdoit-paragraph"
"""수정하는 동안 문단(``a:p``)에 다는 호출 시작 때의 번호. 저장 전에 뗀다."""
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
