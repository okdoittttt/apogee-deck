"""PowerPoint(PPTX) 발표자료를 슬라이드 종류와 칸별 글로 새로 만든다.

설계: ``works/pptx/15-create.md``.

- 모델은 슬라이드마다 **종류**(``title``, ``section``, ``bullets``, ``two_column``, ``table``, ``stats``,
  ``closing``)와 칸별 글만 준다. 템플릿의 어느 레이아웃을 쓸지는 여기서 정한다 (§2.1).
- 템플릿은 기본 템플릿(``assets/deck-default.pptx``)이나 사용자 PPTX 다. 둘 다 레이아웃의 자리표시자 종류·
  개수·위치로 분석한다 (§4). 사용자 템플릿의 기존 슬라이드는 모두 지운다.
- 칸마다 들어갈 글자 양을 어림해서, 넘치면 파일을 만들지 않고 넘친 칸을 알려 준다 (§6).
- 표는 코드가 그린다. 행이 많으면 "(계속)" 슬라이드로 나눈다 (§7).

조립은 3단계 부품(``PptxDocument`` 의 슬라이드 등록·노트 만들기·부분 정리)을 쓴다.
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import math
import posixpath
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from lxml import etree

from app.documents.editing.pptx import (
    _HIDDEN_PLACEHOLDERS,
    _P14,
    _R,
    _TABLE_URI,
    PptxDocument,
    _a,
    _check_new_text,
    _notes_body,
    _outline,
    _p,
    _slide_from_layout,
    _snip,
    _write_lines,
)
from app.documents.editing.text import EditError

DEFAULT_TEMPLATE = Path(__file__).parent / "assets" / "deck-default.pptx"
"""기본 템플릿. ``scripts/build_pptx_template.py`` 로 만들었다."""

SLIDE_KINDS = ("title", "section", "bullets", "two_column", "table", "stats", "closing")
"""모델이 고르는 슬라이드 종류 (설계 15 §2.1)."""

_KIND_SLOTS = {
    "title": {"subtitle"},
    "section": {"subtitle"},
    "bullets": {"body"},
    "two_column": {"left", "right"},
    "table": {"table"},
    "stats": {"stats"},
    "closing": {"subtitle"},
}
"""종류마다 쓸 수 있는 칸 (``title``·``notes`` 는 모든 종류에 쓴다)."""

_SLOTS = ("subtitle", "body", "left", "right", "table", "stats")

MAX_SLIDES = 60
"""한 번에 만들 수 있는 슬라이드 수 (표가 나뉘어 늘어난 슬라이드 포함)."""
MAX_COLUMNS = 7
MAX_TABLE_SLIDES = 10
"""표 하나가 나뉘어 차지할 수 있는 슬라이드 수."""

_TABLE_STYLE = "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"
"""PowerPoint 기본 표 스타일 "보통 스타일 2 - 강조 1" (머리 행 색, 줄무늬)."""

_EMU_PER_PT = 12700
_EMU_PER_INCH = 914400
_LINE = 1.2
"""줄 높이 = 글꼴 크기 × 이 값."""
_PARAGRAPH_GAP = 0.3
"""문단 앞 간격 = 글꼴 크기 × 이 값 (글머리 문단)."""
_BULLET_INDENT_PT = 21.6
_LEVEL_INDENT_PT = 25.2
_DEFAULT_INSETS = (91440, 45720, 91440, 45720)

_TITLE_TYPES = ("title", "ctrTitle")
_TEXT_TYPES = ("title", "ctrTitle", "subTitle", "body", "obj")
_NUMBER = re.compile(
    r"^[+\-−]?[₩$€£¥]?\s*[+\-−]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*"
    r"(?:%|%p|원|개|명|건|배|억|만|천|조|달러|위|점|회|일|시간|분|초|kg|km|GB|MB|x)?$",
    re.IGNORECASE,
)


# --- 입력 ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Column:
    """2단 슬라이드의 한쪽.

    Attributes:
        heading: 소제목.
        body: 본문 (줄마다 글머리, 앞 공백 2칸 = 한 수준).
    """

    heading: str = ""
    body: str = ""


@dataclass(frozen=True)
class Stat:
    """핵심 수치 하나.

    Attributes:
        value: 큰 글씨로 보일 수치 (예: ``"42%"``).
        label: 수치 설명.
    """

    value: str
    label: str = ""


@dataclass(frozen=True)
class Table:
    """표. 첫 행은 ``columns`` 이고 ``rows`` 는 본문 행이다.

    Attributes:
        columns: 머리 행.
        rows: 본문 행. 행마다 칸 수가 ``columns`` 보다 적으면 빈 칸으로 채운다.
    """

    columns: list[str]
    rows: list[list[str]]


@dataclass(frozen=True)
class TableSource:
    """대화에 붙은 CSV 문서에서 가져올 표. 서비스가 ``Table`` 로 풀어서 넘긴다 (모델이 숫자를 옮겨 쓰지 않게).

    Attributes:
        document_id: CSV 문서 ID (모델이 넘긴 값).
        columns: 가져올 열 이름. 비면 모든 열.
    """

    document_id: str
    columns: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SlideContent:
    """만들 슬라이드 하나 (모델이 쓴 것).

    Attributes:
        kind: 슬라이드 종류 (``SLIDE_KINDS``).
        title: 제목.
        subtitle: 부제 (``title``·``section``·``closing``). 줄마다 문단.
        body: 글머리 본문 (``bullets``).
        left: 왼쪽 (``two_column``).
        right: 오른쪽 (``two_column``).
        table: 표 (``table``). ``TableSource`` 는 ``build_presentation`` 전에 ``Table`` 로 풀어야 한다.
        stats: 핵심 수치 2~4개 (``stats``).
        notes: 발표자 노트.
    """

    kind: str
    title: str = ""
    subtitle: str | None = None
    body: str | None = None
    left: Column | None = None
    right: Column | None = None
    table: Table | TableSource | None = None
    stats: list[Stat] | None = None
    notes: str | None = None


@dataclass(frozen=True)
class CreatedDeck:
    """새로 만든 발표자료.

    Attributes:
        data: PPTX 파일 내용.
        slides: 만든 슬라이드마다 한 줄 (예: ``'3 bullets "추진 일정"'``).
        notes: 결과에 덧붙일 설명 (영어, 레이아웃 대체·표 나눔 등).
    """

    data: bytes
    slides: list[str]
    notes: list[str] = field(default_factory=list)


def check_slides(slides: Sequence[SlideContent]) -> None:
    """종류와 칸이 맞는지 확인한다 (템플릿과 상관없는 검사).

    Args:
        slides: 만들 슬라이드.

    Raises:
        EditError: 슬라이드가 없거나 너무 많을 때, 종류를 모를 때, 종류에 맞지 않는 칸이 있거나 꼭 필요한
            칸이 없을 때, 제목이 비었을 때, 수치가 2~4개가 아닐 때, 표 모양이 잘못됐을 때, 제어 문자가
            있을 때. 문제를 모두 모아 한 번에 알린다.
    """
    if not slides:
        raise EditError("slides is empty. Give at least one slide.")
    if len(slides) > MAX_SLIDES:
        raise EditError(f"At most {MAX_SLIDES} slides can be created at once.")
    problems: list[str] = []
    for number, slide in enumerate(slides, 1):
        where = f"slide {number}"
        if slide.kind not in _KIND_SLOTS:
            problems.append(f"{where}: unknown kind {slide.kind!r} (use {', '.join(SLIDE_KINDS)})")
            continue
        allowed = _KIND_SLOTS[slide.kind]
        given = [name for name in _SLOTS if getattr(slide, name) not in (None, "", [])]
        for name in given:
            if name not in allowed:
                problems.append(
                    f"{where} ({slide.kind}): {name} cannot be used; this kind takes "
                    f"{', '.join(sorted(allowed | {'title', 'notes'}))}"
                )
        if not slide.title.strip():
            problems.append(f"{where} ({slide.kind}): title is empty")
        problems.extend(_missing(where, slide))
        for text in _texts(slide):
            try:
                _check_new_text(number, text)
            except EditError:
                problems.append(f"{where}: the text contains control characters")
                break
    if problems:
        raise EditError("The slides cannot be created: " + "; ".join(problems) + ".")


def _missing(where: str, slide: SlideContent) -> list[str]:
    """종류에 꼭 필요한 칸이 빠졌거나 모양이 잘못된 것."""
    kind = f"{where} ({slide.kind})"
    if slide.kind == "bullets" and not (slide.body or "").strip():
        return [f"{kind}: body is required"]
    if slide.kind == "two_column":
        if slide.left is None or slide.right is None:
            return [f"{kind}: both left and right are required"]
        empty = [n for n, c in (("left", slide.left), ("right", slide.right)) if not c.body.strip()]
        return [f"{kind}: {n}.body is empty" for n in empty]
    if slide.kind == "stats":
        count = len(slide.stats or [])
        if not 2 <= count <= 4:
            return [f"{kind}: give 2 to 4 stats (got {count})"]
        return [f"{kind}: a stat value is empty" for s in slide.stats or [] if not s.value.strip()][
            :1
        ]
    if slide.kind == "table":
        table = slide.table
        if isinstance(table, TableSource):
            return []  # 서비스가 CSV 를 읽어 Table 로 바꾼 뒤 다시 검사한다
        if table is None or not table.columns:
            return [f"{kind}: table with columns is required"]
        if len(table.columns) > MAX_COLUMNS:
            return [
                (
                    f"{kind}: the table has {len(table.columns)} columns; at most {MAX_COLUMNS} fit "
                    "on a slide, so choose the important columns"
                )
            ]
        if not table.rows:
            return [f"{kind}: the table has no rows"]
        wide = [i for i, row in enumerate(table.rows, 1) if len(row) > len(table.columns)]
        if wide:
            return [
                f"{kind}: table row {wide[0]} has more cells than the {len(table.columns)} columns"
            ]
    return []


def _texts(slide: SlideContent) -> list[str]:
    texts = [slide.title, slide.subtitle or "", slide.body or "", slide.notes or ""]
    for column in (slide.left, slide.right):
        if column is not None:
            texts += [column.heading, column.body]
    for stat in slide.stats or []:
        texts += [stat.value, stat.label]
    if isinstance(slide.table, Table):
        texts += slide.table.columns + [cell for row in slide.table.rows for cell in row]
    return texts


# --- 템플릿 분석 -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Box:
    """자리표시자의 위치·크기 (EMU)와 글자 서식."""

    x: int
    y: int
    w: int
    h: int
    size: float  # 첫 수준 글꼴 크기 (pt)
    insets: tuple[int, int, int, int] = _DEFAULT_INSETS  # 왼·위·오른·아래 (EMU)

    @property
    def area(self) -> int:
        return self.w * self.h

    @property
    def width_pt(self) -> float:
        return (self.w - self.insets[0] - self.insets[2]) / _EMU_PER_PT

    @property
    def height_pt(self) -> float:
        return (self.h - self.insets[1] - self.insets[3]) / _EMU_PER_PT


@dataclass(frozen=True)
class _Ph:
    """레이아웃의 글자 자리표시자 하나."""

    type: str  # title, ctrTitle, subTitle, body, obj
    idx: str | None
    box: _Box


@dataclass(frozen=True)
class _Layout:
    part: str
    name: str
    type: str  # 레이아웃 종류 (p:sldLayout/@type)
    title: _Ph | None
    bodies: list[_Ph]


@dataclass(frozen=True)
class _Choice:
    """슬라이드 종류 하나를 그릴 방법.

    ``mode``:
        ``"plain"``: 칸을 자리표시자에 바로 쓴다.
        ``"four"``: 2단을 소제목 둘 + 본문 둘 자리표시자에.
        ``"two"``: 2단을 본문 둘에 (소제목은 첫 문단, 굵게).
        ``"merged"``: 2단을 본문 하나에 (소제목 아래에 들여 쓴 목록).
        ``"area"``: 표·수치를 ``area`` 에 코드가 그린다.
        ``"body"``: 부제를 본문 자리표시자에 (표지 레이아웃이 없을 때).
    """

    layout: _Layout
    mode: str
    slots: dict[str, _Ph]
    area: _Box | None = None
    note: str = ""


@dataclass(frozen=True)
class _Plan:
    width: int
    height: int
    choices: dict[str, _Choice]
    skipped: list[str]


def _analyse(doc: PptxDocument) -> _Plan:
    """템플릿 레이아웃을 읽고 슬라이드 종류마다 쓸 레이아웃을 고른다 (설계 15 §4).

    Raises:
        EditError: 제목과 본문 자리가 있는 레이아웃이 하나도 없을 때.
    """
    size = doc._root(doc._main).find(_p("sldSz"))
    width = int(size.get("cx", "12192000")) if size is not None else 12192000
    height = int(size.get("cy", "6858000")) if size is not None else 6858000
    layouts: list[_Layout] = []
    skipped: list[str] = []
    for name, part in doc._layouts():
        layout = _read_layout(doc, part, name)
        if layout is None:
            continue
        boxes = ([layout.title] if layout.title else []) + layout.bodies
        if not all(_fits_slide(ph.box, width, height) for ph in boxes):
            skipped.append(name or posixpath.basename(part))
            continue
        layouts.append(layout)
    slide_area = width * height
    plain = [lay for lay in layouts if lay.title is not None and lay.title.type == "title"]
    centered = [lay for lay in layouts if lay.title is not None and lay.title.type == "ctrTitle"]

    bullets = _bullets_choice(plain, slide_area)
    if bullets is None:
        raise EditError(
            "The template has no usable layout with a title and a text area, so slides cannot "
            "be made from it. Use another template or none (the default design)."
        )
    body_box = bullets.slots["body"].box
    choices = {"bullets": bullets}
    with_sub = [lay for lay in centered if lay.bodies]
    if with_sub:
        choices["title"] = _subtitled(with_sub[0])
        closing = with_sub[-1] if len(with_sub) > 1 else with_sub[0]
        choices["closing"] = _subtitled(closing)
    else:
        fallback = _Choice(
            bullets.layout,
            "body",
            bullets.slots,
            note="no title-slide layout, so the content layout is used",
        )
        choices["title"] = choices["closing"] = fallback
    section = next((lay for lay in plain if lay.type == "secHead"), None) or next(
        (
            lay
            for lay in plain
            if len(lay.bodies) == 1 and lay.bodies[0].box.area < slide_area * 0.2
        ),
        None,
    )
    choices["section"] = _subtitled(section) if section is not None else choices["title"]
    choices["two_column"] = _two_column(plain, width) or _Choice(
        bullets.layout,
        "merged",
        bullets.slots,
        note="no two-column layout, so both sides are written as one list",
    )
    title_only = sorted(
        (lay for lay in plain if not lay.bodies), key=lambda lay: lay.type != "titleOnly"
    )
    if title_only:
        area = _Choice(title_only[0], "area", {"title": title_only[0].title}, area=body_box)
    else:
        area = _Choice(bullets.layout, "area", {"title": bullets.slots["title"]}, area=body_box)
    choices["table"] = choices["stats"] = area
    return _Plan(width, height, choices, skipped)


def _bullets_choice(plain: list[_Layout], slide_area: int) -> _Choice | None:
    """제목 + 큰 본문 하나인 레이아웃. 없으면 본문이 가장 큰 레이아웃."""
    single = [
        lay for lay in plain if len(lay.bodies) == 1 and lay.bodies[0].box.area >= slide_area / 4
    ]
    single.sort(key=lambda lay: lay.type not in ("obj", "tx"))
    if single:
        layout = single[0]
        body = layout.bodies[0]
    else:
        candidates = [lay for lay in plain if lay.bodies]
        if not candidates:
            return None
        layout = max(candidates, key=lambda lay: max(b.box.area for b in lay.bodies))
        body = max(layout.bodies, key=lambda b: b.box.area)
    assert layout.title is not None
    return _Choice(layout, "plain", {"title": layout.title, "body": body})


def _subtitled(layout: _Layout) -> _Choice:
    assert layout.title is not None
    slots = {"title": layout.title}
    if layout.bodies:
        slots["subtitle"] = next(
            (b for b in layout.bodies if b.type == "subTitle"), layout.bodies[0]
        )
    return _Choice(layout, "plain", slots)


def _two_column(plain: list[_Layout], width: int) -> _Choice | None:
    """2단 레이아웃: 소제목 둘 + 본문 둘이 먼저, 없으면 본문 둘이 나란한 것."""
    middle = width / 2
    for layout in plain:
        if len(layout.bodies) < 4:
            continue
        left = [b for b in layout.bodies if b.box.x + b.box.w / 2 < middle]
        right = [b for b in layout.bodies if b.box.x + b.box.w / 2 >= middle]
        if len(left) < 2 or len(right) < 2:
            continue
        slots: dict[str, _Ph] = {"title": layout.title} if layout.title else {}
        for side, group in (("left", left), ("right", right)):
            heading = min(group, key=lambda b: b.box.y)
            content = max((b for b in group if b is not heading), key=lambda b: b.box.area)
            if content.box.y < heading.box.y + heading.box.h / 2:
                break
            slots[f"{side}_heading"], slots[side] = heading, content
        else:
            return _Choice(layout, "four", slots)
    for layout in plain:
        if len(layout.bodies) != 2:
            continue
        first, second = sorted(layout.bodies, key=lambda b: b.box.x)
        side_by_side = first.box.x + first.box.w / 2 < middle <= second.box.x + second.box.w / 2
        similar = min(first.box.area, second.box.area) >= 0.6 * max(first.box.area, second.box.area)
        if side_by_side and similar:
            assert layout.title is not None
            return _Choice(layout, "two", {"title": layout.title, "left": first, "right": second})
    return None


def _fits_slide(box: _Box, width: int, height: int) -> bool:
    """자리표시자가 쓸 만한 위치·크기인지 (크기 0, 슬라이드 밖이면 아니다)."""
    slack_w, slack_h = width * 0.02, height * 0.02
    return (
        box.w > 0
        and box.h > 0
        and box.x >= -slack_w
        and box.y >= -slack_h
        and box.x + box.w <= width + slack_w
        and box.y + box.h <= height + slack_h
        and box.width_pt > 0
        and box.height_pt > 0
    )


def _read_layout(doc: PptxDocument, part: str, name: str) -> _Layout | None:
    """레이아웃의 글자 자리표시자와 그 위치·글꼴 크기 (없으면 마스터에서 물려받는 값)."""
    root = doc._root(part)
    if root.get("type", "").startswith("vert") or any(
        "vert" in props.get("vert", "horz") for props in root.iter(_a("bodyPr"))
    ):
        return None  # 세로 쓰기 레이아웃은 쓰지 않는다
    master_part = next(
        (t for k, t in doc._relations(part).values() if k == "slideMaster" and doc._exists(t)),
        None,
    )
    master = doc._root(master_part) if master_part else None
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    if tree is None:
        return None
    title: _Ph | None = None
    bodies: list[_Ph] = []
    for shape in tree.findall(_p("sp")):
        ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if ph is None:
            continue
        kind = ph.get("type", "obj")
        if kind in _HIDDEN_PLACEHOLDERS or kind not in _TEXT_TYPES:
            continue
        inherited = _master_shape(master, kind) if master is not None else None
        box = _box(shape, inherited, master, kind)
        if box is None:
            continue
        found = _Ph(kind, ph.get("idx"), box)
        if kind in _TITLE_TYPES:
            title = title or found
        else:
            bodies.append(found)
    return _Layout(part, name, root.get("type", ""), title, bodies)


def _master_shape(master: etree._Element, kind: str) -> etree._Element | None:
    wanted = "title" if kind in _TITLE_TYPES else "body"
    for shape in master.iter(_p("sp")):
        ph = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if ph is not None and ph.get("type", "obj") == wanted:
            return shape
    return None


def _box(
    shape: etree._Element,
    inherited: etree._Element | None,
    master: etree._Element | None,
    kind: str,
) -> _Box | None:
    geometry = _xfrm(shape) or (_xfrm(inherited) if inherited is not None else None)
    if geometry is None:
        return None
    size = _font_size(shape)
    if size is None and inherited is not None:
        size = _font_size(inherited)
    if size is None and master is not None:
        style = "titleStyle" if kind in _TITLE_TYPES else "bodyStyle"
        found = master.find(f"{_p('txStyles')}/{_p(style)}/{_a('lvl1pPr')}/{_a('defRPr')}")
        if found is not None and found.get("sz", "").isdigit():
            size = int(found.get("sz", "")) / 100
    if size is None:
        size = 44.0 if kind in _TITLE_TYPES else 18.0
    insets = _insets(shape, inherited)
    return _Box(*geometry, size=size, insets=insets)


def _xfrm(shape: etree._Element) -> tuple[int, int, int, int] | None:
    xfrm = shape.find(f"{_p('spPr')}/{_a('xfrm')}")
    if xfrm is None:
        return None
    off, ext = xfrm.find(_a("off")), xfrm.find(_a("ext"))
    if off is None or ext is None:
        return None
    try:
        return (
            int(off.get("x", "0")),
            int(off.get("y", "0")),
            int(ext.get("cx")),
            int(ext.get("cy")),
        )
    except (TypeError, ValueError):
        return None


def _font_size(shape: etree._Element) -> float | None:
    found = shape.find(f"{_p('txBody')}/{_a('lstStyle')}/{_a('lvl1pPr')}/{_a('defRPr')}")
    value = found.get("sz", "") if found is not None else ""
    return int(value) / 100 if value.isdigit() else None


def _insets(shape: etree._Element, inherited: etree._Element | None) -> tuple[int, int, int, int]:
    result = list(_DEFAULT_INSETS)
    for source in (inherited, shape):
        props = source.find(f"{_p('txBody')}/{_a('bodyPr')}") if source is not None else None
        if props is None:
            continue
        for i, name in enumerate(("lIns", "tIns", "rIns", "bIns")):
            if props.get(name, "").isdigit():
                result[i] = int(props.get(name, ""))
    return result[0], result[1], result[2], result[3]


# --- 글자 양 어림 --------------------------------------------------------------------------------


def _text_width(text: str, size: float) -> float:
    """글자 폭 어림 (pt). 한글·한자 등 넓은 글자는 글꼴 크기, 영문·숫자는 0.55배, 띄어쓰기는 0.3배."""
    width = 0.0
    for char in text:
        if char == " ":
            width += 0.3
        elif unicodedata.east_asian_width(char) in ("W", "F"):
            width += 1.0
        else:
            width += 0.55
    return width * size


def _wrapped(text: str, size: float, width_pt: float) -> int:
    """한 문단이 차지하는 줄 수 (단어가 줄 끝에서 넘어가는 손실 5% 포함)."""
    if width_pt <= 0:
        return 99
    return max(1, math.ceil(_text_width(text, size) * 1.05 / width_pt))


def _height(lines: list[tuple[int, str]], box: _Box, *, bullets: bool) -> float:
    """문단들이 차지하는 높이 (pt). ``bullets`` 면 수준마다 들여 쓴다."""
    total = 0.0
    for i, (level, text) in enumerate(lines):
        indent = (_BULLET_INDENT_PT + _LEVEL_INDENT_PT * level) if bullets else 0.0
        rows = _wrapped(text, box.size, box.width_pt - indent)
        total += rows * box.size * _LINE + (box.size * _PARAGRAPH_GAP if bullets and i else 0.0)
    return total


def _overflow(where: str, lines: list[tuple[int, str]], box: _Box, *, bullets: bool) -> str:
    """넘치면 설명, 아니면 빈 글자."""
    need = _height(lines, box, bullets=bullets)
    room = box.height_pt
    if need <= room:
        return ""
    line = box.size * _LINE
    cut = max(5, round((1 - room / need) * 100 / 5) * 5)
    return (
        f"{where} needs about {math.ceil(need / line)} lines but has room for about "
        f"{max(1, math.floor(room / line))}; shorten it by about {cut}%"
    )


def _subtitle_lines(text: str | None) -> list[tuple[int, str]]:
    return [(0, line.strip()) for line in (text or "").splitlines() if line.strip()]


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _two_column_lines(slide: SlideContent) -> list[tuple[int, str]]:
    """2단을 목록 하나로 (소제목은 수준 0, 내용은 한 수준 아래)."""
    lines: list[tuple[int, str]] = []
    for column in (slide.left, slide.right):
        if column is None:
            continue
        if column.heading.strip():
            lines.append((0, _one_line(column.heading)))
            lines += [(min(level + 1, 8), text) for level, text in _outline(column.body)]
        else:
            lines += _outline(column.body)
    return lines


def _fit_problems(number: int, slide: SlideContent, choice: _Choice) -> list[str]:
    """슬라이드 하나의 칸마다 넘침 검사."""
    where = f"slide {number} ({slide.kind})"
    slots = choice.slots
    found = [
        _overflow(
            f"{where} title", [(0, _one_line(slide.title))], slots["title"].box, bullets=False
        )
    ]
    if slide.subtitle and (box := slots.get("subtitle") or slots.get("body")):
        found.append(
            _overflow(f"{where} subtitle", _subtitle_lines(slide.subtitle), box.box, bullets=False)
        )
    if slide.kind == "bullets":
        found.append(
            _overflow(f"{where} body", _outline(slide.body or ""), slots["body"].box, bullets=True)
        )
    if slide.kind == "two_column":
        if choice.mode == "merged":
            found.append(
                _overflow(
                    f"{where} left and right together",
                    _two_column_lines(slide),
                    slots["body"].box,
                    bullets=True,
                )
            )
        else:
            for side in ("left", "right"):
                column: Column | None = getattr(slide, side)
                assert column is not None
                lines = _outline(column.body)
                if choice.mode == "four":
                    if column.heading.strip():
                        found.append(
                            _overflow(
                                f"{where} {side}.heading",
                                [(0, _one_line(column.heading))],
                                slots[f"{side}_heading"].box,
                                bullets=False,
                            )
                        )
                elif column.heading.strip():
                    lines = [(0, _one_line(column.heading)), *lines]
                found.append(
                    _overflow(f"{where} {side}.body", lines, slots[side].box, bullets=True)
                )
    if slide.kind == "stats" and choice.area is not None:
        found += _stats_problems(where, slide.stats or [], choice.area)
    return [problem for problem in found if problem]


# --- 표 -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class _TableLayout:
    size: int  # 글꼴 크기 (pt)
    widths: list[int]  # 열 너비 (EMU)
    heights: list[int]  # 행 높이 (EMU), 머리 행 포함
    numeric: list[bool]
    pages: list[list[int]]  # 슬라이드마다 본문 행 번호 (0부터)


def _table_layout(table: Table, area: _Box) -> _TableLayout:
    """열 너비·행 높이를 어림하고 슬라이드 높이에 맞게 행을 나눈다.

    Raises:
        EditError: 행 하나가 표 자리보다 높을 때 (``where`` 는 호출한 쪽이 붙인다).
    """
    count = len(table.columns)
    size = 14 if count <= 5 else 12
    rows = [row + [""] * (count - len(row)) for row in table.rows]
    weights = []
    for j in range(count):
        longest = max(
            (_text_width(_one_line(r[j]), size) for r in [table.columns, *rows]), default=0.0
        )
        weights.append(min(max(longest, 40.0), 320.0))
    total = sum(weights)
    widths = [int(area.w * w / total) for w in weights]
    widths[-1] += area.w - sum(widths)
    inner = [w / _EMU_PER_PT - 14.4 for w in widths]  # 셀 좌우 여백 0.1in 씩

    def height(row: list[str]) -> int:
        lines = max(
            sum(_wrapped(part, size, inner[j]) for part in (row[j] or " ").splitlines() or [" "])
            for j in range(count)
        )
        return round((lines * size * _LINE + 7.2) * _EMU_PER_PT)

    heights = [height(table.columns), *(height(r) for r in rows)]
    room = area.h
    pages: list[list[int]] = []
    current: list[int] = []
    used = heights[0]
    for i, h in enumerate(heights[1:]):
        if heights[0] + h > room:
            raise EditError(f"table row {i + 1} is too long to fit on a slide; shorten its cells")
        if current and used + h > room:
            pages.append(current)
            current, used = [], heights[0]
        current.append(i)
        used += h
    if current:
        pages.append(current)
    numeric = [
        bool(cells := [r[j].strip() for r in rows if r[j].strip()])
        and all(_NUMBER.match(c) for c in cells)
        for j in range(count)
    ]
    return _TableLayout(size, widths, heights, numeric, pages)


# --- 수치 -----------------------------------------------------------------------------------------

_STAT_GAP = int(0.3 * _EMU_PER_INCH)
_STAT_HEIGHT = int(2.4 * _EMU_PER_INCH)
_STAT_INSET_PT = 7.2
_STAT_VALUE_SIZES = (40, 32, 28)
_STAT_LABEL_SIZE = 16


def _stat_boxes(count: int, area: _Box) -> list[tuple[int, int, int, int]]:
    width = (area.w - _STAT_GAP * (count - 1)) // count
    height = min(area.h, _STAT_HEIGHT)
    top = area.y + (area.h - height) // 2
    return [(area.x + i * (width + _STAT_GAP), top, width, height) for i in range(count)]


def _stat_value_size(value: str, width: int) -> int | None:
    room = width / _EMU_PER_PT - 2 * _STAT_INSET_PT
    return next((s for s in _STAT_VALUE_SIZES if _text_width(value, s) * 1.1 <= room), None)


def _stats_problems(where: str, stats: list[Stat], area: _Box) -> list[str]:
    problems = []
    boxes = _stat_boxes(len(stats), area)
    for i, (stat, (_, _, width, height)) in enumerate(zip(stats, boxes, strict=True), 1):
        if _stat_value_size(_one_line(stat.value), width) is None:
            problems.append(
                f"{where} stat {i} value {stat.value!r} is too long; use a short number"
            )
            continue
        room = width / _EMU_PER_PT - 2 * _STAT_INSET_PT
        lines = _wrapped(_one_line(stat.label), _STAT_LABEL_SIZE, room) if stat.label else 0
        free = height / _EMU_PER_PT - 2 * _STAT_INSET_PT - _STAT_VALUE_SIZES[0] * _LINE
        if lines * _STAT_LABEL_SIZE * _LINE > free:
            problems.append(f"{where} stat {i} label is too long; keep it to a few words")
    return problems


# --- 조립 -----------------------------------------------------------------------------------------


_Put = Callable[..., etree._Element]
"""칸 하나를 채우는 함수 (``_add_slide`` 안의 ``put``)."""


def default_template() -> bytes:
    """기본 템플릿 파일 내용."""
    return DEFAULT_TEMPLATE.read_bytes()


def build_presentation(
    slides: Sequence[SlideContent],
    *,
    template: bytes | None = None,
    author: str = "",
    now: datetime | None = None,
) -> CreatedDeck:
    """슬라이드 목록으로 새 PPTX 를 만든다.

    Args:
        slides: 만들 슬라이드 (모델이 쓴 것, 표 ``source`` 는 이미 풀어 둔 것).
        template: 디자인으로 쓸 PPTX. ``None`` 이면 기본 템플릿. 기존 슬라이드는 모두 지운다.
        author: 문서 속성의 만든 이.
        now: 문서 속성의 만든 시각 (시험용). ``None`` 이면 지금.

    Returns:
        만든 파일과 결과 요약.

    Raises:
        EditError: 칸이 잘못됐을 때 (``check_slides``), 템플릿을 쓸 수 없을 때, 글이 칸에 넘칠 때,
            표가 너무 길 때, 만든 파일의 구조가 잘못됐을 때.
    """
    check_slides(slides)
    doc = PptxDocument.from_bytes(template if template is not None else default_template())
    plan = _analyse(doc)
    problems: list[str] = []
    pages: list[tuple[SlideContent, _Choice, _TableLayout | None, list[int] | None]] = []
    notes: list[str] = []
    for number, slide in enumerate(slides, 1):
        choice = plan.choices[slide.kind]
        problems += _fit_problems(number, slide, choice)
        if slide.kind != "table":
            pages.append((slide, choice, None, None))
            continue
        if not isinstance(slide.table, Table):
            raise EditError(f"slide {number}: the table source was not read.")
        assert choice.area is not None
        try:
            layout = _table_layout(slide.table, choice.area)
        except EditError as exc:
            problems.append(f"slide {number} (table): {exc}")
            continue
        if len(layout.pages) > MAX_TABLE_SLIDES:
            problems.append(
                f"slide {number} (table): {len(slide.table.rows)} rows would need "
                f"{len(layout.pages)} slides (at most {MAX_TABLE_SLIDES}); summarize the data or "
                "choose fewer rows"
            )
            continue
        if len(layout.pages) > 1:
            notes.append(
                f"The table of slide {number} ({len(slide.table.rows)} rows) was split over "
                f"{len(layout.pages)} slides, repeating the header row."
            )
        pages += [(slide, choice, layout, rows) for rows in layout.pages]
    if problems:
        raise EditError(
            "Some text does not fit, so no file was made. Shorten only these parts and call "
            "again with all the slides: " + "; ".join(problems) + "."
        )
    if len(pages) > MAX_SLIDES:
        raise EditError(f"The deck would have {len(pages)} slides (at most {MAX_SLIDES}).")

    _clear(doc)
    used = {slide.kind for slide, *_ in pages}
    for kind in SLIDE_KINDS:
        if kind in used and (note := plan.choices[kind].note):
            notes.append(f"{kind} slides: {note}.")
    if plan.skipped and template is not None:
        notes.append(
            "Template layouts skipped because their placeholders have no size or lie outside "
            f"the slide: {', '.join(plan.skipped)}."
        )
    summary: list[str] = []
    notes_lost = False
    for slide, choice, table, rows in pages:
        continued = bool(table is not None and rows and table.pages.index(rows) > 0)
        part = _add_slide(doc, slide, choice, table, rows, continued=continued)
        number = len(summary) + 1
        title = slide.title + (" (계속)" if continued else "")
        summary.append(f'{number} {slide.kind} "{_snip(_one_line(title))}"')
        if slide.notes and slide.notes.strip() and not continued:
            notes_lost |= not _write_notes(doc, part, slide.notes)
    if notes_lost:
        notes.append("The template has no notes master, so the speaker notes were not added.")
    first = _one_line(slides[0].title)
    _set_core(doc, first, author, now or datetime.now(UTC))
    data = doc.to_bytes()
    broken = doc.check(data)
    if broken:
        raise EditError(
            "The presentation could not be built correctly (" + "; ".join(broken) + ")."
        )
    return CreatedDeck(data, summary, notes)


def _clear(doc: PptxDocument) -> None:
    """템플릿의 슬라이드·구역·재구성 쇼를 모두 지우고 그 슬라이드만 쓰던 부분도 지운다."""
    presentation = doc._root(doc._main)
    slide_list = presentation.find(_p("sldIdLst"))
    if slide_list is None:
        slide_list = presentation.makeelement(_p("sldIdLst"))
        anchor = None
        for tag in ("handoutMasterIdLst", "notesMasterIdLst", "sldMasterIdLst"):
            anchor = presentation.find(_p(tag))
            if anchor is not None:
                break
        if anchor is not None:
            anchor.addnext(slide_list)
        else:
            presentation.insert(0, slide_list)
    parts = []
    for element in list(slide_list):
        rel_id = element.get(f"{{{_R}}}id", "")
        kind, target = doc._relations(doc._main).get(rel_id, ("", ""))
        slide_list.remove(element)
        doc._unrelate(doc._main, rel_id)
        if kind == "slide":
            parts.append(target)
    for shows in presentation.findall(_p("custShowLst")):
        presentation.remove(shows)
    for sections in presentation.findall(f".//{{{_P14}}}sectionLst"):
        ext = sections.getparent()
        if ext is not None and (holder := ext.getparent()) is not None:
            holder.remove(ext)
            if len(holder) == 0 and (outer := holder.getparent()) is not None:
                outer.remove(holder)
    doc._changed(doc._main)
    if parts:
        doc._collect(parts)
    doc._reload()


def _add_slide(
    doc: PptxDocument,
    slide: SlideContent,
    choice: _Choice,
    table: _TableLayout | None,
    rows: list[int] | None,
    *,
    continued: bool,
) -> str:
    """슬라이드 하나를 만들어 끝에 붙이고 그 부분 이름을 돌려준다."""
    root = _slide_from_layout(doc._root(choice.layout.part))
    slots = choice.slots
    filled: set[etree._Element] = set()

    def put(ph: _Ph, lines: list[tuple[int, str]], *, plain: bool = False) -> etree._Element:
        shape = _shape_for(root, ph)
        body = shape.find(_p("txBody"))
        assert body is not None
        _write_lines(body, lines)
        if plain:
            for paragraph in body.findall(_a("p")):
                _no_bullet(paragraph)
        _autofit(body)
        filled.add(shape)
        return body

    title = _one_line(slide.title) + (" (계속)" if continued else "")
    put(slots["title"], [(0, title)])
    if slide.subtitle and slide.subtitle.strip():
        target = slots.get("subtitle") or slots.get("body")
        if target is not None:
            put(target, _subtitle_lines(slide.subtitle), plain=True)
    if slide.kind == "bullets":
        put(slots["body"], _outline(slide.body or ""))
    elif slide.kind == "two_column":
        _fill_columns(slide, choice, put)
    elif slide.kind == "table" and table is not None and rows is not None and choice.area:
        assert isinstance(slide.table, Table)
        _table_frame(root, slide.table, table, rows, choice.area)
    elif slide.kind == "stats" and choice.area is not None:
        _stat_shapes(root, slide.stats or [], choice.area)
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    assert tree is not None
    for shape in list(tree):
        if (
            shape.tag == _p("sp")
            and shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}") is not None
        ) and shape not in filled:
            tree.remove(shape)  # 안 쓴 자리표시자 ("텍스트를 입력하십시오" 가 보이지 않게)
    folder = posixpath.dirname(doc.slides[0].part) if doc.slides else "ppt/slides"
    part = doc._new_name(posixpath.join(folder, "slide1.xml"))
    doc._new_xml(part, root)
    doc._relate(part, "slideLayout", choice.layout.part)
    doc._register_slide(part, None, "after")
    doc._reload()
    return part


def _fill_columns(slide: SlideContent, choice: _Choice, put: _Put) -> None:
    """2단 칸을 그 레이아웃 방식(``four``·``two``·``merged``)으로 채운다."""
    if choice.mode == "merged":
        body = put(choice.slots["body"], _two_column_lines(slide))
        headings = {_one_line(c.heading) for c in (slide.left, slide.right) if c and c.heading}
        for paragraph in body.findall(_a("p")):
            if paragraph.find(f"{_a('pPr')}[@lvl]") is None and _plain_text(paragraph) in headings:
                _bold(paragraph)
        return
    for side in ("left", "right"):
        column: Column | None = getattr(slide, side)
        assert column is not None
        heading = _one_line(column.heading)
        if choice.mode == "four":
            if heading:
                put(choice.slots[f"{side}_heading"], [(0, heading)], plain=True)
            put(choice.slots[side], _outline(column.body))
        else:
            lines = ([(0, heading)] if heading else []) + _outline(column.body)
            body = put(choice.slots[side], lines)
            if heading:
                first = body.find(_a("p"))
                assert first is not None
                _no_bullet(first)
                _bold(first)


def _shape_for(root: etree._Element, ph: _Ph) -> etree._Element:
    """새 슬라이드에서 레이아웃 자리표시자 ``ph`` 에 해당하는 도형."""
    for shape in root.iter(_p("sp")):
        found = shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")
        if found is None:
            continue
        if found.get("type", "obj") == ph.type and found.get("idx") == ph.idx:
            return shape
    raise EditError("The template layout changed while the slide was being built.")


def _no_bullet(paragraph: etree._Element) -> None:
    props = paragraph.find(_a("pPr"))
    if props is None:
        props = paragraph.makeelement(_a("pPr"))
        paragraph.insert(0, props)
    props.set("marL", "0")
    props.set("indent", "0")
    for child in list(props):
        if child.tag in (_a("buNone"), _a("buChar"), _a("buAutoNum"), _a("buBlip")):
            props.remove(child)
    props.append(props.makeelement(_a("buNone")))


def _bold(paragraph: etree._Element) -> None:
    for props in paragraph.iter(_a("rPr")):
        props.set("b", "1")


def _plain_text(paragraph: etree._Element) -> str:
    return "".join(t.text or "" for t in paragraph.iter(_a("t")))


def _autofit(body: etree._Element) -> None:
    """넘치면 PowerPoint 가 글꼴을 줄이도록 (``normAutofit``). 어림이 빗나갈 때의 안전망."""
    props = body.find(_a("bodyPr"))
    if props is None:
        props = body.makeelement(_a("bodyPr"))
        body.insert(0, props)
    for tag in ("noAutofit", "spAutoFit", "normAutofit"):
        for child in props.findall(_a(tag)):
            props.remove(child)
    props.append(props.makeelement(_a("normAutofit")))


def _next_id(root: etree._Element) -> int:
    ids = [int(v) for v in (e.get("id", "") for e in root.iter(_p("cNvPr"))) if v.isdigit()]
    return max(ids, default=1) + 1


def _run(
    paragraph: etree._Element, text: str, size: int, *, bold: bool = False, color: str = ""
) -> None:
    run = etree.SubElement(paragraph, _a("r"))
    props = etree.SubElement(
        run, _a("rPr"), {"lang": "ko-KR", "altLang": "en-US", "sz": str(size * 100)}
    )
    if bold:
        props.set("b", "1")
    if color:
        fill = etree.SubElement(props, _a("solidFill"))
        etree.SubElement(fill, _a("schemeClr"), {"val": color})
    etree.SubElement(run, _a("t")).text = text


def _table_frame(
    root: etree._Element, table: Table, layout: _TableLayout, rows: list[int], area: _Box
) -> None:
    """표(``graphicFrame``)를 표 자리 위쪽에 그린다. 머리 행은 슬라이드마다 반복한다."""
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    assert tree is not None
    count = len(table.columns)
    body_rows = [table.rows[i] + [""] * (count - len(table.rows[i])) for i in rows]
    heights = [layout.heights[0], *(layout.heights[i + 1] for i in rows)]
    frame = etree.SubElement(tree, _p("graphicFrame"))
    nv = etree.SubElement(frame, _p("nvGraphicFramePr"))
    etree.SubElement(nv, _p("cNvPr"), {"id": str(_next_id(root)), "name": "표"})
    etree.SubElement(
        etree.SubElement(nv, _p("cNvGraphicFramePr")), _a("graphicFrameLocks"), {"noGrp": "1"}
    )
    etree.SubElement(nv, _p("nvPr"))
    xfrm = etree.SubElement(frame, _p("xfrm"))
    etree.SubElement(xfrm, _a("off"), {"x": str(area.x), "y": str(area.y)})
    etree.SubElement(xfrm, _a("ext"), {"cx": str(area.w), "cy": str(sum(heights))})
    data = etree.SubElement(
        etree.SubElement(frame, _a("graphic")), _a("graphicData"), {"uri": _TABLE_URI}
    )
    tbl = etree.SubElement(data, _a("tbl"))
    props = etree.SubElement(tbl, _a("tblPr"), {"firstRow": "1", "bandRow": "1"})
    etree.SubElement(props, _a("tableStyleId")).text = _TABLE_STYLE
    grid = etree.SubElement(tbl, _a("tblGrid"))
    for width in layout.widths:
        etree.SubElement(grid, _a("gridCol"), {"w": str(width)})
    for cells, height in zip([table.columns, *body_rows], heights, strict=True):
        tr = etree.SubElement(tbl, _a("tr"), {"h": str(height)})
        for j, cell in enumerate(cells):
            tc = etree.SubElement(tr, _a("tc"))
            body = etree.SubElement(tc, _a("txBody"))
            etree.SubElement(body, _a("bodyPr"))
            etree.SubElement(body, _a("lstStyle"))
            for part in (cell or "").splitlines() or [""]:
                paragraph = etree.SubElement(body, _a("p"))
                if layout.numeric[j]:
                    etree.SubElement(paragraph, _a("pPr"), {"algn": "r"})
                if part.strip():
                    _run(paragraph, part.strip(), layout.size)
                else:
                    etree.SubElement(
                        paragraph, _a("endParaRPr"), {"lang": "ko-KR", "sz": str(layout.size * 100)}
                    )
            etree.SubElement(tc, _a("tcPr"), {"anchor": "ctr"})


def _stat_shapes(root: etree._Element, stats: list[Stat], area: _Box) -> None:
    """핵심 수치 상자 2~4개를 본문 자리에 나란히 그린다."""
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    assert tree is not None
    inset = str(round(_STAT_INSET_PT * _EMU_PER_PT))
    for i, (stat, (x, y, w, h)) in enumerate(
        zip(stats, _stat_boxes(len(stats), area), strict=True), 1
    ):
        shape = etree.SubElement(tree, _p("sp"))
        nv = etree.SubElement(shape, _p("nvSpPr"))
        etree.SubElement(nv, _p("cNvPr"), {"id": str(_next_id(root)), "name": f"수치 {i}"})
        etree.SubElement(nv, _p("cNvSpPr"))
        etree.SubElement(nv, _p("nvPr"))
        sp_pr = etree.SubElement(shape, _p("spPr"))
        xfrm = etree.SubElement(sp_pr, _a("xfrm"))
        etree.SubElement(xfrm, _a("off"), {"x": str(x), "y": str(y)})
        etree.SubElement(xfrm, _a("ext"), {"cx": str(w), "cy": str(h)})
        geometry = etree.SubElement(sp_pr, _a("prstGeom"), {"prst": "roundRect"})
        etree.SubElement(
            etree.SubElement(geometry, _a("avLst")), _a("gd"), {"name": "adj", "fmla": "val 8000"}
        )
        fill = etree.SubElement(sp_pr, _a("solidFill"))
        etree.SubElement(fill, _a("schemeClr"), {"val": "bg2"})
        etree.SubElement(etree.SubElement(sp_pr, _a("ln")), _a("noFill"))
        body = etree.SubElement(shape, _p("txBody"))
        etree.SubElement(
            body,
            _a("bodyPr"),
            {
                "wrap": "square",
                "lIns": inset,
                "tIns": inset,
                "rIns": inset,
                "bIns": inset,
                "anchor": "ctr",
            },
        )
        etree.SubElement(body, _a("lstStyle"))
        value = _one_line(stat.value)
        first = etree.SubElement(body, _a("p"))
        etree.SubElement(first, _a("pPr"), {"algn": "ctr"})
        _run(
            first,
            value,
            _stat_value_size(value, w) or _STAT_VALUE_SIZES[-1],
            bold=True,
            color="accent1",
        )
        if stat.label.strip():
            second = etree.SubElement(body, _a("p"))
            props = etree.SubElement(second, _a("pPr"), {"algn": "ctr"})
            etree.SubElement(etree.SubElement(props, _a("spcBef")), _a("spcPts"), {"val": "600"})
            _run(second, _one_line(stat.label), _STAT_LABEL_SIZE, color="tx1")


def _write_notes(doc: PptxDocument, part: str, text: str) -> bool:
    """슬라이드에 발표자 노트를 쓴다. 노트 마스터가 없으면 ``False``."""
    slide = next(s for s in doc.slides if s.part == part)
    try:
        notes = doc._create_notes(0, slide)
    except EditError:
        return False
    body = _notes_body(doc._root(notes))
    if body is None:
        return False
    lines = [(0, line.strip()) for line in text.splitlines() if line.strip()]
    _write_lines(body, lines)
    doc._reload()
    return True


_CORE = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC = "http://purl.org/dc/elements/1.1/"
_DCTERMS = "http://purl.org/dc/terms/"
_XSI = "http://www.w3.org/2001/XMLSchema-instance"


def _set_core(doc: PptxDocument, title: str, author: str, now: datetime) -> None:
    """문서 속성(제목·만든 이·날짜)을 새 문서에 맞게 바꾼다. 속성 부분이 없으면 그대로 둔다."""
    core = next(
        (
            t
            for k, t in doc._relations("").values()
            if k.endswith("/core-properties") and doc._exists(t)
        ),
        None,
    )
    if core is None:
        return
    root = doc._root(core)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    values = [
        (f"{{{_DC}}}title", title),
        (f"{{{_DC}}}creator", author),
        (f"{{{_CORE}}}lastModifiedBy", author),
        (f"{{{_DCTERMS}}}created", stamp),
        (f"{{{_DCTERMS}}}modified", stamp),
        (f"{{{_CORE}}}revision", "1"),
    ]
    for tag, value in values:
        element = root.find(tag)
        if element is None:
            element = etree.SubElement(root, tag)
        element.text = value
        if tag.startswith(f"{{{_DCTERMS}}}"):
            element.set(f"{{{_XSI}}}type", "dcterms:W3CDTF")
    for tag in (f"{{{_DC}}}subject", f"{{{_DC}}}description", f"{{{_CORE}}}keywords"):
        for element in root.findall(tag):
            root.remove(element)
    doc._changed(core)
