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
from collections.abc import Iterator
from dataclasses import dataclass, field

from lxml import etree

from app.documents.editing import ooxml
from app.documents.editing.docx import LINE_BREAK, WALL, ParagraphView
from app.documents.editing.text import EditError, matches_query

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
        return cls(entries, main, cls._read_slides(main, contents))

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
