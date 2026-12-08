"""PowerPoint(PPTX) 발표자료를 슬라이드 종류와 칸별 글로 새로 만든다.

설계: ``works/pptx/15-create.md``.

- 모델은 슬라이드마다 **종류**(``SLIDE_KINDS``)와 칸별 글만 준다. 템플릿의 어느 레이아웃을 쓸지는 여기서
  정한다 (§2.1).
- 템플릿은 기본 템플릿(``assets/deck-default.pptx``)이나 사용자 PPTX 다. 둘 다 레이아웃의 자리표시자 종류·
  개수·위치로 분석한다 (§4). 사용자 템플릿의 기존 슬라이드는 모두 지운다.
- 칸마다 들어갈 글자 양을 어림해서 **들어가는 가장 큰 글꼴 크기**를 고른다. 가장 작은 크기로도 넘치면 파일을
  만들지 않고 넘친 칸을 알려 준다 (설계 15 §6, 16 §4).
- 표는 코드가 그린다. 행이 많으면 "(계속)" 슬라이드로 나눈다 (§7).
- 수치·카드·단계·연표·인용·목차는 "제목만" 레이아웃 위에 코드가 테마 색 도형으로 그린다 (설계 16 §5).
  그래서 어떤 템플릿에서도 그 템플릿의 색으로 그려진다.

조립은 3단계 부품(``PptxDocument`` 의 슬라이드 등록·노트 만들기·부분 정리)을 쓴다.
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import math
import posixpath
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from lxml import etree

from app.documents.editing.pptx import (
    _HIDDEN_PLACEHOLDERS,
    _P14,
    _R,
    _TABLE_URI,
    PptxDocument,
    Slide,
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

SLIDE_KINDS = (
    "title",
    "section",
    "bullets",
    "two_column",
    "table",
    "stats",
    "cards",
    "steps",
    "timeline",
    "quote",
    "agenda",
    "closing",
)
"""모델이 고르는 슬라이드 종류 (설계 15 §2.1, 16 §5)."""

_AREA_KINDS = ("table", "stats", "cards", "steps", "timeline", "quote", "agenda")
"""본문 자리에 코드가 도형을 그리는 종류 ("제목만" 레이아웃)."""

ITEM_COUNTS = {"cards": (2, 4), "steps": (3, 5), "timeline": (3, 6), "agenda": (2, 8)}
"""``items`` 를 쓰는 종류마다 항목 수의 범위."""

_KIND_SLOTS = {
    "title": {"subtitle"},
    "section": {"subtitle"},
    "bullets": {"body"},
    "two_column": {"left", "right"},
    "table": {"table"},
    "stats": {"stats"},
    "cards": {"items"},
    "steps": {"items"},
    "timeline": {"items"},
    "quote": {"quote", "source"},
    "agenda": {"items"},
    "closing": {"subtitle"},
}
"""종류마다 쓸 수 있는 칸 (``title``·``notes`` 는 모든 종류에 쓴다)."""

_SLOTS = ("subtitle", "body", "left", "right", "table", "stats", "items", "quote", "source")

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
class Item:
    """카드·단계·연표·목차의 항목 하나.

    Attributes:
        heading: 굵은 머리 (카드·단계의 이름, 연표의 날짜, 목차의 항목).
        text: 짧은 설명 (목차는 쓰지 않는다).
    """

    heading: str
    text: str = ""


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
        items: 항목 (``cards``·``steps``·``timeline``·``agenda``, 개수는 ``ITEM_COUNTS``). 목차는 비우면
            덱의 구역 슬라이드 제목으로 채운다.
        quote: 인용문 (``quote``).
        source: 인용의 출처 (``quote``).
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
    items: list[Item] | None = None
    quote: str | None = None
    source: str | None = None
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
    if slide.kind in ITEM_COUNTS:
        return _item_problems(kind, slide)
    if slide.kind == "quote" and not (slide.quote or "").strip():
        return [f"{kind}: quote is required"]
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


def _item_problems(kind: str, slide: SlideContent) -> list[str]:
    """``items`` 의 개수와 칸 (목차는 비워도 된다: 구역 제목으로 채운다)."""
    items = slide.items or []
    low, high = ITEM_COUNTS[slide.kind]
    if slide.kind == "agenda" and not items:
        return []
    if not low <= len(items) <= high:
        return [f"{kind}: give {low} to {high} items (got {len(items)})"]
    if any(not item.heading.strip() for item in items):
        return [f"{kind}: an item heading is empty"]
    if slide.kind == "timeline" and any(not item.text.strip() for item in items):
        return [f"{kind}: every item needs text (heading is the date or label)"]
    if slide.kind == "agenda" and any(item.text.strip() for item in items):
        return [f"{kind}: agenda items take only heading"]
    return []


def _texts(slide: SlideContent) -> list[str]:
    texts = [slide.title, slide.subtitle or "", slide.body or "", slide.notes or ""]
    texts += [slide.quote or "", slide.source or ""]
    for item in slide.items or []:
        texts += [item.heading, item.text]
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
    default: bool = False  # 기본 템플릿이면 글꼴 크기를 템플릿보다 크게 시작한다 (설계 16 §4)


def _analyse(doc: PptxDocument, *, default: bool = False) -> _Plan:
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
    for kind in _AREA_KINDS:
        choices[kind] = area
    return _Plan(width, height, choices, skipped, default)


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


# --- 글자 양 어림과 글꼴 크기 고르기 ----------------------------------------------------------------

_TITLE_RANGE = (32, 24)
"""내용 슬라이드 제목의 글꼴 크기 범위 (기본 템플릿, pt)."""
_BODY_RANGE = (28, 18)
"""글머리 본문의 범위. 수준 2는 4pt, 수준 3부터는 6pt 작다 (``_level_size``)."""
_COLUMN_RANGE = (24, 16)
"""2단 본문의 범위."""
_SMALL_FLOOR = 14
"""부제·2단 소제목이 줄어들 수 있는 가장 작은 크기."""
_COVER_SHRINK = 12
"""표지·구역·끝맺음 제목이 템플릿 크기에서 줄어들 수 있는 양."""
_DECK_SLACK = 4
"""같은 칸의 글꼴은 덱에서 가장 작은 슬라이드보다 이만큼까지만 크게 둔다 (들쭉날쭉하지 않게)."""
_MAX_SPACING = 1.5
"""글이 칸의 절반도 안 찰 때 줄 간격을 넓히는 최대 배수."""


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


def _ladder(top: float, floor: float) -> list[int]:
    """``top`` 부터 2pt 씩 줄인 글꼴 크기들 (``floor`` 까지, ``floor`` 가 더 크면 ``top`` 하나)."""
    high = round(top)
    low = min(round(floor), high)
    return list(range(high, low - 1, -2)) or [high]


def _level_size(size: int, level: int) -> int:
    """글머리 수준별 글꼴 크기 (수준 2는 -4pt, 수준 3부터 -6pt, 10pt 아래로는 줄이지 않는다)."""
    return max(10, size - (0 if level == 0 else 4 if level == 1 else 6))


def _height(
    lines: list[tuple[int, str]], box: _Box, *, bullets: bool, size: float | None = None
) -> float:
    """문단들이 차지하는 높이 (pt). ``bullets`` 면 수준마다 들여 쓰고 글꼴을 줄인다."""
    base = size if size is not None else box.size
    total = 0.0
    for i, (level, text) in enumerate(lines):
        current = _level_size(round(base), level) if bullets and size is not None else base
        indent = (_BULLET_INDENT_PT + _LEVEL_INDENT_PT * level) if bullets else 0.0
        rows = _wrapped(text, current, box.width_pt - indent)
        total += rows * current * _LINE + (current * _PARAGRAPH_GAP if bullets and i else 0.0)
    return total


def _overflow(
    where: str, lines: list[tuple[int, str]], box: _Box, *, bullets: bool, size: float
) -> str:
    """``size`` 로 넘치면 설명, 아니면 빈 글자."""
    need = _height(lines, box, bullets=bullets, size=size)
    room = box.height_pt
    if need <= room:
        return ""
    line = size * _LINE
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


@dataclass(frozen=True)
class _Slot:
    """글꼴 크기를 고를 칸 하나."""

    key: str  # title, subtitle, body, left, right, left_heading, right_heading
    where: str  # 오류에 쓸 이름 (예: "slide 3 (bullets) body")
    box: _Box
    lines: list[tuple[int, str]]
    bullets: bool
    sizes: list[int]  # 시도할 크기 (큰 것부터)
    group: str = ""  # 덱에서 크기를 맞출 무리 (title·body·column), 없으면 이 칸만


@dataclass
class _Fitted:
    """슬라이드 하나의 칸별 글꼴 크기와 줄 간격 (``build_presentation`` 이 덱 전체로 맞춘 뒤 쓴다)."""

    sizes: dict[str, int] = field(default_factory=dict)
    spacing: dict[str, float] = field(default_factory=dict)
    groups: dict[str, str] = field(default_factory=dict)  # 칸 → 무리


def _slots(number: int, slide: SlideContent, choice: _Choice, plan: _Plan) -> list[_Slot]:
    """슬라이드의 자리표시자 칸마다 글꼴 크기 후보 (설계 16 §4)."""
    where = f"slide {number} ({slide.kind})"
    slots = choice.slots
    content = slide.kind not in ("title", "section", "closing")
    title_box = slots["title"].box
    if content:
        top = _TITLE_RANGE[0] if plan.default else title_box.size
        title_sizes = _ladder(top, _TITLE_RANGE[1])
    else:
        title_sizes = _ladder(title_box.size, max(title_box.size - _COVER_SHRINK, 20))
    found = [
        _Slot(
            "title",
            f"{where} title",
            title_box,
            [(0, _one_line(slide.title))],
            False,
            title_sizes,
            "title" if content else "",
        )
    ]
    if slide.subtitle and (ph := slots.get("subtitle") or slots.get("body")):
        found.append(
            _Slot(
                "subtitle",
                f"{where} subtitle",
                ph.box,
                _subtitle_lines(slide.subtitle),
                False,
                _ladder(ph.box.size, _SMALL_FLOOR),
            )
        )
    if slide.kind == "bullets":
        box = slots["body"].box
        top = _BODY_RANGE[0] if plan.default else box.size
        found.append(
            _Slot(
                "body",
                f"{where} body",
                box,
                _outline(slide.body or ""),
                True,
                _ladder(top, _BODY_RANGE[1]),
                "body",
            )
        )
    if slide.kind == "two_column":
        found += _column_slots(where, slide, choice, plan)
    return found


def _column_slots(where: str, slide: SlideContent, choice: _Choice, plan: _Plan) -> list[_Slot]:
    """2단의 칸들. 양쪽 본문은 같은 무리(``column``)라 한 슬라이드 안에서도 같은 크기가 된다."""
    slots = choice.slots
    if choice.mode == "merged":
        box = slots["body"].box
        top = _COLUMN_RANGE[0] if plan.default else box.size
        return [
            _Slot(
                "body",
                f"{where} left and right together",
                box,
                _two_column_lines(slide),
                True,
                _ladder(top, _COLUMN_RANGE[1]),
                "column",
            )
        ]
    found: list[_Slot] = []
    for side in ("left", "right"):
        column: Column | None = getattr(slide, side)
        assert column is not None
        lines = _outline(column.body)
        heading = _one_line(column.heading)
        if choice.mode == "four" and heading:
            box = slots[f"{side}_heading"].box
            found.append(
                _Slot(
                    f"{side}_heading",
                    f"{where} {side}.heading",
                    box,
                    [(0, heading)],
                    False,
                    _ladder(box.size, _SMALL_FLOOR),
                )
            )
        elif heading:
            lines = [(0, heading), *lines]
        box = slots[side].box
        top = _COLUMN_RANGE[0] if plan.default else box.size
        found.append(
            _Slot(
                side,
                f"{where} {side}.body",
                box,
                lines,
                True,
                _ladder(top, _COLUMN_RANGE[1]),
                "column",
            )
        )
    return found


def _fit(slots: list[_Slot]) -> tuple[_Fitted, list[str]]:
    """칸마다 들어가는 가장 큰 크기. 가장 작은 크기로도 넘치는 칸은 문제로 돌려준다."""
    fitted = _Fitted()
    problems: list[str] = []
    for slot in slots:
        size = next(
            (
                s
                for s in slot.sizes
                if _height(slot.lines, slot.box, bullets=slot.bullets, size=s) <= slot.box.height_pt
            ),
            None,
        )
        if size is None:
            problems.append(
                _overflow(
                    slot.where, slot.lines, slot.box, bullets=slot.bullets, size=slot.sizes[-1]
                )
            )
            continue
        fitted.sizes[slot.key] = size
        if slot.group:
            fitted.groups[slot.key] = slot.group
    if {"left", "right"} <= fitted.sizes.keys():
        both = min(fitted.sizes["left"], fitted.sizes["right"])
        fitted.sizes["left"] = fitted.sizes["right"] = both
    return fitted, problems


def _even_out(pages: Sequence[_Fitted]) -> None:
    """같은 무리의 글꼴을 덱 전체에서 맞춘다: 가장 작은 슬라이드보다 ``_DECK_SLACK`` 까지만 크게."""
    smallest: dict[str, int] = {}
    for fitted in pages:
        for key, group in fitted.groups.items():
            size = fitted.sizes[key]
            smallest[group] = min(smallest.get(group, size), size)
    for fitted in pages:
        for key, group in fitted.groups.items():
            fitted.sizes[key] = min(fitted.sizes[key], smallest[group] + _DECK_SLACK)


def _spread(fitted: _Fitted, slots: list[_Slot]) -> None:
    """본문이 칸의 절반도 안 차면 줄 간격을 넓힌다 (최대 ``_MAX_SPACING`` 배, 60% 쯤 차게)."""
    for slot in slots:
        if slot.key not in ("body", "left", "right") or slot.key not in fitted.sizes:
            continue
        need = _height(slot.lines, slot.box, bullets=slot.bullets, size=fitted.sizes[slot.key])
        room = slot.box.height_pt
        if need > 0 and need * 2 < room:
            fitted.spacing[slot.key] = round(min(_MAX_SPACING, 0.6 * room / need), 2)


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
    sizes = _TABLE_SIZES if len(table.columns) <= 5 else _WIDE_TABLE_SIZES
    for size in sizes[:-1]:
        try:
            layout = _table_pages(table, area, size)
        except EditError:
            continue
        if len(layout.pages) == 1:
            return layout
    return _table_pages(table, area, sizes[-1])


_TABLE_SIZES = (20, 18, 16, 14)
"""표 글꼴 크기: 한 장에 들어가는 가장 큰 크기. 어느 크기로도 여러 장이면 마지막 크기로 나눈다."""
_WIDE_TABLE_SIZES = (16, 14, 12)
"""열이 6개 이상인 표의 글꼴 크기."""


def _table_pages(table: Table, area: _Box, size: int) -> _TableLayout:
    """글꼴 ``size`` 로 열 너비·행 높이를 어림하고 슬라이드 높이에 맞게 행을 나눈다."""
    count = len(table.columns)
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


# --- 부품: 코드가 그리는 도형 (설계 16 §5) ------------------------------------------------------------

_ACCENTS = ("accent1", "accent2", "accent3")
"""항목마다 돌아가며 쓰는 강조 색 (테마 색이라 사용자 템플릿에서는 그 회사 색이 된다)."""

_STAT_VALUE_SIZES = (48, 40, 32, 28)
_STAT_LABEL_SIZES = (18, 16, 14)
_STAT_INSET_PT = 7.2
_CARD_SIZES = (
    (28, 20),
    (26, 20),
    (24, 18),
    (22, 16),
    (20, 16),
    (20, 14),
    (18, 14),
    (18, 12),
    (16, 12),
)
"""카드의 ``(머리, 설명)`` 글꼴 크기 (큰 것부터)."""
_STEP_SIZES = ((24, 18), (22, 18), (22, 16), (20, 16), (18, 14), (16, 14), (16, 12), (14, 12))
"""단계·연표의 ``(머리, 설명)`` 글꼴 크기."""
_QUOTE_SIZES = (32, 30, 28, 26, 24, 22, 20)
_SOURCE_SIZE = 18
_AGENDA_SIZES = (28, 26, 24, 22, 20, 18, 16)


def _pt(emu: int) -> float:
    return emu / _EMU_PER_PT


def _emu_pt(points: float) -> int:
    return round(points * _EMU_PER_PT)


def _emu_in(inches: float) -> int:
    return round(inches * _EMU_PER_INCH)


@dataclass(frozen=True)
class _Para:
    """도형 안 문단 하나."""

    text: str
    size: int
    bold: bool = False
    color: str = "tx1"
    align: str = "l"
    before: float = 0.0  # 문단 앞 간격 (pt)


@dataclass(frozen=True)
class _Prim:
    """슬라이드에 그릴 도형 하나 (EMU). ``fill``·``line`` 은 테마 색 이름, ``None`` 이면 없음."""

    name: str
    x: int
    y: int
    w: int
    h: int
    geometry: str = "rect"
    fill: str | None = None
    line: str | None = None
    line_pt: float = 0.0
    paragraphs: tuple[_Para, ...] = ()
    anchor: str = "t"
    inset: int = 0


def _block(paragraphs: Sequence[_Para], width_pt: float) -> float:
    """문단들의 높이 (pt)."""
    return sum(_wrapped(p.text, p.size, width_pt) * p.size * _LINE + p.before for p in paragraphs)


def _too_much(where: str, need: float, room: float) -> str:
    cut = max(5, round((1 - room / need) * 100 / 5) * 5)
    return f"{where} has too much text for the slide; shorten it by about {cut}%"


def _lines_of(text: str, size: int, **style: object) -> list[_Para]:
    """여러 줄 설명을 줄마다 문단으로 (첫 줄 앞에 6pt, 다음 줄 앞에 2pt)."""
    lines = [_one_line(line) for line in text.splitlines() if line.strip()]
    return [
        _Para(line, size, before=6.0 if i == 0 else 2.0, **style)  # type: ignore[arg-type]
        for i, line in enumerate(lines)
    ]


def _parts(where: str, slide: SlideContent, area: _Box) -> tuple[list[str], list[_Prim]]:
    """본문 자리에 그릴 부품. 넘치면 ``(문제, [])``."""
    items = slide.items or []
    if slide.kind == "stats":
        return _stats_parts(where, slide.stats or [], area)
    if slide.kind == "cards":
        return _cards_parts(where, items, area)
    if slide.kind == "steps":
        return _steps_parts(where, items, area)
    if slide.kind == "timeline":
        return _timeline_parts(where, items, area)
    if slide.kind == "quote":
        return _quote_parts(where, slide.quote or "", slide.source or "", area)
    if slide.kind == "agenda":
        return _agenda_parts(where, items, area)
    return [], []


def _columns(count: int, area: _Box, gap: int) -> tuple[int, list[int]]:
    """칸 너비와 칸마다 왼쪽 x."""
    width = (area.w - gap * (count - 1)) // count
    return width, [area.x + i * (width + gap) for i in range(count)]


def _stats_parts(where: str, stats: list[Stat], area: _Box) -> tuple[list[str], list[_Prim]]:
    """수치 2~4개: 위 강조선, 큰 숫자(48pt 부터), 아래 설명."""
    width, xs = _columns(len(stats), area, _emu_in(0.3))
    inner = _pt(width) - 2 * _STAT_INSET_PT
    problems: list[str] = []
    value_size = _STAT_VALUE_SIZES[0]
    for i, stat in enumerate(stats, 1):
        value = _one_line(stat.value)
        size = next((s for s in _STAT_VALUE_SIZES if _text_width(value, s) * 1.1 <= inner), None)
        if size is None:
            problems.append(
                f"{where} stat {i} value {stat.value!r} is too long; use a short number"
            )
        else:
            value_size = min(value_size, size)
    if problems:
        return problems, []
    band = _emu_in(0.06)
    room = _pt(area.h - band) - 2 * _STAT_INSET_PT

    def paragraphs(i: int, stat: Stat, label_size: int) -> list[_Para]:
        color = _ACCENTS[i % len(_ACCENTS)]
        found = [_Para(_one_line(stat.value), value_size, bold=True, color=color, align="ctr")]
        if stat.label.strip():
            found.append(_Para(_one_line(stat.label), label_size, align="ctr", before=6.0))
        return found

    chosen = next(
        (
            s
            for s in _STAT_LABEL_SIZES
            if max(_block(paragraphs(i, st, s), inner) for i, st in enumerate(stats)) <= room
        ),
        None,
    )
    if chosen is None:
        longest = max(range(len(stats)), key=lambda i: len(stats[i].label))
        return [f"{where} stat {longest + 1} label is too long; keep it to a few words"], []
    need = max(_block(paragraphs(i, st, chosen), inner) for i, st in enumerate(stats))
    height = min(area.h - band, max(_emu_pt(need + 2 * _STAT_INSET_PT), _emu_in(1.8)))
    top = area.y + (area.h - band - height) // 2
    prims: list[_Prim] = []
    for i, (stat, x) in enumerate(zip(stats, xs, strict=True)):
        color = _ACCENTS[i % len(_ACCENTS)]
        prims.append(_Prim(f"강조선 {i + 1}", x, top, width, band, fill=color))
        prims.append(
            _Prim(
                f"수치 {i + 1}",
                x,
                top + band,
                width,
                height,
                paragraphs=tuple(paragraphs(i, stat, chosen)),
                anchor="ctr",
                inset=_emu_pt(_STAT_INSET_PT),
            )
        )
    return [], prims


def _cards_parts(where: str, items: list[Item], area: _Box) -> tuple[list[str], list[_Prim]]:
    """카드 2~4개 가로: 위 강조 색 띠, 굵은 머리, 짧은 설명."""
    width, xs = _columns(len(items), area, _emu_in(0.3))
    inset = 14.4
    band = _emu_in(0.08)
    inner = _pt(width) - 2 * inset
    room = _pt(area.h - band) - 2 * inset

    def paragraphs(item: Item, heading: int, text: int) -> list[_Para]:
        found = [_Para(_one_line(item.heading), heading, bold=True, color="tx2")]
        return found + _lines_of(item.text, text)

    need = 0.0
    for heading, text in _CARD_SIZES:
        need = max(_block(paragraphs(item, heading, text), inner) for item in items)
        if need <= room:
            break
    else:
        return [_too_much(f"{where} items", need, room)], []
    height = min(area.h - band, max(_emu_pt(need + 2 * inset), int(area.h * 0.6)))
    top = area.y + (area.h - band - height) // 2
    prims: list[_Prim] = []
    for i, (item, x) in enumerate(zip(items, xs, strict=True)):
        color = _ACCENTS[i % len(_ACCENTS)]
        prims.append(_Prim(f"카드 바탕 {i + 1}", x, top, width, band + height, fill="bg2"))
        prims.append(_Prim(f"카드 띠 {i + 1}", x, top, width, band, fill=color))
        prims.append(
            _Prim(
                f"카드 {i + 1}",
                x,
                top + band,
                width,
                height,
                paragraphs=tuple(paragraphs(item, heading, text)),
                inset=_emu_pt(inset),
            )
        )
    return [], prims


def _steps_parts(where: str, items: list[Item], area: _Box) -> tuple[list[str], list[_Prim]]:
    """단계 3~5개: 번호 원을 화살표로 잇고, 원 아래에 단계 이름과 설명."""
    count = len(items)
    column = area.w // count
    circle = _emu_in(1.0)
    gap = 12.0
    inset = 7.2
    inner = _pt(column) - 2 * inset
    room = _pt(area.h - circle) - gap - 2 * inset

    def paragraphs(item: Item, heading: int, text: int) -> list[_Para]:
        found = [_Para(_one_line(item.heading), heading, bold=True, color="tx2", align="ctr")]
        return found + _lines_of(item.text, text, align="ctr")

    need = 0.0
    for heading, text in _STEP_SIZES:
        need = max(_block(paragraphs(item, heading, text), inner) for item in items)
        if need <= room:
            break
    else:
        return [_too_much(f"{where} items", need, room)], []
    block = circle + _emu_pt(gap + need + 2 * inset)
    top = area.y + (area.h - block) // 2
    centers = [area.x + column * i + column // 2 for i in range(count)]
    prims: list[_Prim] = []
    for i in range(count - 1):
        start, end = centers[i] + circle // 2, centers[i + 1] - circle // 2
        width = min(_emu_in(0.5), int((end - start) * 0.6))
        height = _emu_in(0.25)
        prims.append(
            _Prim(
                f"화살표 {i + 1}",
                start + (end - start - width) // 2,
                top + (circle - height) // 2,
                width,
                height,
                geometry="rightArrow",
                fill="accent5",
            )
        )
    text_top = top + circle + _emu_pt(gap)
    for i, (item, center) in enumerate(zip(items, centers, strict=True)):
        prims.append(
            _Prim(
                f"단계 번호 {i + 1}",
                center - circle // 2,
                top,
                circle,
                circle,
                geometry="ellipse",
                fill=_ACCENTS[0],
                paragraphs=(_Para(str(i + 1), 28, bold=True, color="bg1", align="ctr"),),
                anchor="ctr",
            )
        )
        prims.append(
            _Prim(
                f"단계 {i + 1}",
                area.x + column * i,
                text_top,
                column,
                area.y + area.h - text_top,
                paragraphs=tuple(paragraphs(item, heading, text)),
                inset=_emu_pt(inset),
            )
        )
    return [], prims


def _timeline_parts(where: str, items: list[Item], area: _Box) -> tuple[list[str], list[_Prim]]:
    """연표 3~6개: 가로선 위 점, 점 위에 날짜(머리), 아래에 사건(설명)."""
    count = len(items)
    column = area.w // count
    dot = _emu_in(0.3)
    gap = 10.0
    inset = 5.0
    inner = _pt(column) - 2 * inset
    room = _pt(area.h - dot) - 2 * gap - 4 * inset

    def label(item: Item, size: int) -> list[_Para]:
        return [_Para(_one_line(item.heading), size, bold=True, color=_ACCENTS[0], align="ctr")]

    def text(item: Item, size: int) -> list[_Para]:
        return _lines_of(item.text, size, align="ctr")

    label_h = text_h = 0.0
    for label_size, text_size in _STEP_SIZES:
        label_h = max(_block(label(item, label_size), inner) for item in items)
        text_h = max(_block(text(item, text_size), inner) for item in items)
        if label_h + text_h <= room:
            break
    else:
        return [_too_much(f"{where} items", label_h + text_h, room)], []
    label_box = _emu_pt(label_h + 2 * inset)
    block = label_box + dot + _emu_pt(2 * gap + text_h + 2 * inset)
    top = area.y + (area.h - block) // 2
    center = top + label_box + _emu_pt(gap) + dot // 2
    thick = _emu_in(0.05)
    prims = [_Prim("연표 선", area.x, center - thick // 2, area.w, thick, fill="accent5")]
    text_top = center + dot // 2 + _emu_pt(gap)
    for i, item in enumerate(items):
        x = area.x + column * i
        middle = x + column // 2
        prims.append(
            _Prim(
                f"연표 날짜 {i + 1}",
                x,
                top,
                column,
                label_box,
                paragraphs=tuple(label(item, label_size)),
                anchor="b",
                inset=_emu_pt(inset),
            )
        )
        prims.append(
            _Prim(
                f"연표 점 {i + 1}",
                middle - dot // 2,
                center - dot // 2,
                dot,
                dot,
                geometry="ellipse",
                fill=_ACCENTS[0],
                line="bg1",
                line_pt=2.0,
            )
        )
        prims.append(
            _Prim(
                f"연표 {i + 1}",
                x,
                text_top,
                column,
                area.y + area.h - text_top,
                paragraphs=tuple(text(item, text_size)),
                inset=_emu_pt(inset),
            )
        )
    return [], prims


def _quote_parts(where: str, quote: str, source: str, area: _Box) -> tuple[list[str], list[_Prim]]:
    """인용: 큰 따옴표, 인용문, 오른쪽 아래 출처."""
    margin = _emu_in(1.2)
    width = area.w - 2 * margin
    inner = _pt(width)
    lines = [_one_line(line) for line in quote.splitlines() if line.strip()]
    source_paragraph = (
        (_Para(f"— {_one_line(source)}", _SOURCE_SIZE, color="accent5", align="r"),)
        if source.strip()
        else ()
    )
    source_h = _block(source_paragraph, inner)
    room = _pt(area.h) - source_h - 12.0
    need = 0.0
    for size in _QUOTE_SIZES:
        paragraphs = tuple(
            _Para(line, size, color="tx2", before=4.0 if i else 0.0) for i, line in enumerate(lines)
        )
        need = _block(paragraphs, inner)
        if need <= room:
            break
    else:
        return [_too_much(f"{where} quote", need, room)], []
    quote_h = _emu_pt(need)
    block = quote_h + (_emu_pt(12.0 + source_h) if source_paragraph else 0)
    top = area.y + (area.h - block) // 2
    prims = [
        _Prim(
            "따옴표",
            area.x + _emu_in(0.15),
            max(area.y, top - _emu_in(0.5)),
            _emu_in(1.0),
            _emu_in(1.3),
            paragraphs=(_Para("“", 96, bold=True, color=_ACCENTS[0]),),
        ),
        _Prim("인용", area.x + margin, top, width, quote_h, paragraphs=paragraphs),
    ]
    if source_paragraph:
        prims.append(
            _Prim(
                "출처",
                area.x + margin,
                top + quote_h + _emu_pt(12.0),
                width,
                _emu_pt(source_h),
                paragraphs=source_paragraph,
            )
        )
    return [], prims


def _agenda_parts(where: str, items: list[Item], area: _Box) -> tuple[list[str], list[_Prim]]:
    """목차: 번호 배지 + 항목. 6개부터는 두 단."""
    count = len(items)
    columns = 1 if count <= 5 else 2
    per = math.ceil(count / columns)
    width, xs = _columns(columns, area, _emu_in(0.5))
    row = min(_emu_in(1.1), area.h // per)
    badge = min(_emu_in(0.65), int(row * 0.7))
    shift = badge + _emu_in(0.25)
    inner = _pt(width - shift) - 2 * 3.6
    chosen = next(
        (
            size
            for size in _AGENDA_SIZES
            if max(_block([_Para(_one_line(i.heading), size)], inner) for i in items)
            <= _pt(row) - 4
        ),
        None,
    )
    if chosen is None:
        need = max(_block([_Para(_one_line(i.heading), _AGENDA_SIZES[-1])], inner) for i in items)
        return [_too_much(f"{where} items", need, _pt(row) - 4)], []
    top = area.y + (area.h - row * per) // 2
    thin = _emu_in(0.015)
    prims: list[_Prim] = []
    for index, item in enumerate(items):
        column, place = divmod(index, per)
        x, y = xs[column], top + place * row
        prims.append(
            _Prim(
                f"목차 번호 {index + 1}",
                x,
                y + (row - badge) // 2,
                badge,
                badge,
                geometry="ellipse",
                fill=_ACCENTS[0],
                paragraphs=(
                    _Para(
                        str(index + 1),
                        max(12, round(_pt(badge) * 0.42)),
                        bold=True,
                        color="bg1",
                        align="ctr",
                    ),
                ),
                anchor="ctr",
            )
        )
        prims.append(
            _Prim(
                f"목차 {index + 1}",
                x + shift,
                y,
                width - shift,
                row,
                paragraphs=(_Para(_one_line(item.heading), chosen),),
                anchor="ctr",
                inset=_emu_pt(3.6),
            )
        )
        if place < per - 1 and index < count - 1:
            prims.append(
                _Prim(
                    f"목차 구분선 {index + 1}",
                    x + shift,
                    y + row - thin,
                    width - shift,
                    thin,
                    fill="bg2",
                )
            )
    return [], prims


_AGENDA_NUMBER = re.compile(r"^(?:\d+|[IVXivx]+)[.)]\s+")
"""구역 제목 앞 번호 ("1. 현황"): 목차는 번호 배지를 따로 그리므로 뗀다."""


def _fill_agenda(slides: Sequence[SlideContent]) -> list[SlideContent]:
    """항목이 빈 목차를 덱의 구역 슬라이드 제목으로 채운다.

    Raises:
        EditError: 목차가 비었는데 구역 슬라이드가 2개보다 적을 때.
    """
    sections = [
        Item(_AGENDA_NUMBER.sub("", _one_line(s.title)) or _one_line(s.title))
        for s in slides
        if s.kind == "section"
    ]
    filled: list[SlideContent] = []
    for number, slide in enumerate(slides, 1):
        if slide.kind == "agenda" and not slide.items:
            if len(sections) < ITEM_COUNTS["agenda"][0]:
                raise EditError(
                    f"slide {number} (agenda): items is empty and the deck has fewer than 2 "
                    "section slides to list; give items."
                )
            slide = replace(slide, items=sections[: ITEM_COUNTS["agenda"][1]])
        filled.append(slide)
    return filled


def _draw(root: etree._Element, prims: Sequence[_Prim]) -> None:
    """부품 도형을 슬라이드 도형 목록 끝에 그린다."""
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    assert tree is not None
    for prim in prims:
        shape = etree.SubElement(tree, _p("sp"))
        nv = etree.SubElement(shape, _p("nvSpPr"))
        etree.SubElement(nv, _p("cNvPr"), {"id": str(_next_id(root)), "name": prim.name})
        etree.SubElement(nv, _p("cNvSpPr"))
        etree.SubElement(nv, _p("nvPr"))
        sp_pr = etree.SubElement(shape, _p("spPr"))
        xfrm = etree.SubElement(sp_pr, _a("xfrm"))
        etree.SubElement(xfrm, _a("off"), {"x": str(prim.x), "y": str(prim.y)})
        etree.SubElement(xfrm, _a("ext"), {"cx": str(max(prim.w, 0)), "cy": str(max(prim.h, 0))})
        etree.SubElement(
            etree.SubElement(sp_pr, _a("prstGeom"), {"prst": prim.geometry}), _a("avLst")
        )
        if prim.fill:
            fill = etree.SubElement(sp_pr, _a("solidFill"))
            etree.SubElement(fill, _a("schemeClr"), {"val": prim.fill})
        else:
            etree.SubElement(sp_pr, _a("noFill"))
        line = etree.SubElement(sp_pr, _a("ln"))
        if prim.line:
            line.set("w", str(_emu_pt(prim.line_pt)))
            etree.SubElement(
                etree.SubElement(line, _a("solidFill")), _a("schemeClr"), {"val": prim.line}
            )
        else:
            etree.SubElement(line, _a("noFill"))
        if not prim.paragraphs:
            continue
        body = etree.SubElement(shape, _p("txBody"))
        inset = str(prim.inset)
        etree.SubElement(
            body,
            _a("bodyPr"),
            {
                "wrap": "square",
                "lIns": inset,
                "tIns": inset,
                "rIns": inset,
                "bIns": inset,
                "anchor": prim.anchor,
            },
        )
        etree.SubElement(body, _a("lstStyle"))
        for para in prim.paragraphs:
            paragraph = etree.SubElement(body, _a("p"))
            props = etree.SubElement(paragraph, _a("pPr"), {"algn": para.align})
            if para.before:
                etree.SubElement(
                    etree.SubElement(props, _a("spcBef")),
                    _a("spcPts"),
                    {"val": str(round(para.before * 100))},
                )
            _run(paragraph, para.text, para.size, bold=para.bold, color=para.color)


# --- 조립 -----------------------------------------------------------------------------------------


_Put = Callable[..., etree._Element]
"""칸 하나를 채우는 함수 (``_add_slide`` 안의 ``put``)."""


@dataclass
class _Page:
    """만들 슬라이드 한 장 (표가 나뉘면 같은 ``SlideContent`` 가 여러 장)."""

    slide: SlideContent
    choice: _Choice
    slots: list[_Slot]
    fitted: _Fitted
    prims: list[_Prim] = field(default_factory=list)
    table: _TableLayout | None = None
    rows: list[int] | None = None

    @property
    def continued(self) -> bool:
        return bool(self.table is not None and self.rows and self.table.pages.index(self.rows) > 0)


def _pages(
    slides: Sequence[SlideContent], plan: _Plan, first: int = 1
) -> tuple[list[_Page], list[str], list[str]]:
    """슬라이드마다 칸 크기·부품·표 나누기를 계산한다.

    Args:
        slides: 만들 슬라이드.
        plan: 템플릿 분석 결과.
        first: 오류에 쓸 첫 슬라이드 번호.

    Returns:
        ``(장, 넘친 곳, 결과에 덧붙일 설명)``.

    Raises:
        EditError: 표의 CSV 를 아직 풀지 않았을 때.
    """
    problems: list[str] = []
    pages: list[_Page] = []
    notes: list[str] = []
    for number, slide in enumerate(slides, first):
        choice = plan.choices[slide.kind]
        slots = _slots(number, slide, choice, plan)
        fitted, found = _fit(slots)
        problems += found
        if slide.kind != "table":
            prims: list[_Prim] = []
            if slide.kind in _AREA_KINDS:
                assert choice.area is not None
                found, prims = _parts(f"slide {number} ({slide.kind})", slide, choice.area)
                problems += found
            pages.append(_Page(slide, choice, slots, fitted, prims))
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
        pages += [_Page(slide, choice, slots, fitted, [], layout, rows) for rows in layout.pages]
    _even_out([page.fitted for page in pages])
    if plan.default:
        for page in pages:
            _spread(page.fitted, page.slots)
    return pages, problems, notes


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
        EditError: 칸이 잘못됐을 때 (``check_slides``), 템플릿을 쓸 수 없을 때, 가장 작은 글꼴로도
            글이 칸에 넘칠 때, 표가 너무 길 때, 만든 파일의 구조가 잘못됐을 때.
    """
    check_slides(slides)
    slides = _fill_agenda(slides)
    doc = PptxDocument.from_bytes(template if template is not None else default_template())
    plan = _analyse(doc, default=template is None)
    pages, problems, notes = _pages(slides, plan)
    if problems:
        raise EditError(
            "Some text does not fit even in the smallest font, so no file was made. Shorten "
            "only these parts and call again with all the slides: " + "; ".join(problems) + "."
        )
    if len(pages) > MAX_SLIDES:
        raise EditError(f"The deck would have {len(pages)} slides (at most {MAX_SLIDES}).")

    _clear(doc)
    used = {page.slide.kind for page in pages}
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
    for page in pages:
        number = len(summary) + 1
        part = _add_slide(doc, page, plan, number=number)
        title = page.slide.title + (" (계속)" if page.continued else "")
        summary.append(f'{number} {page.slide.kind} "{_snip(_one_line(title))}"')
        if page.slide.notes and page.slide.notes.strip() and not page.continued:
            notes_lost |= not _write_notes(doc, part, page.slide.notes)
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


def add_designed_slide(
    doc: PptxDocument,
    index: int,
    slide: SlideContent,
    near: Slide | None,
    position: str,
) -> list[str]:
    """이미 있는 발표자료에 생성 도구의 슬라이드 종류로 슬라이드를 넣는다 (``add_slide`` + ``slide_spec``).

    그 덱의 레이아웃·테마를 템플릿처럼 분석해서 그린다 (설계 16 §6). 표가 길면 여러 장이 된다.

    Args:
        doc: 고칠 발표자료.
        index: 수정 번호 (오류 메시지용).
        slide: 넣을 슬라이드 (표 ``source`` 는 이미 풀어 둔 것).
        near: 기준 슬라이드. ``None`` 이면 맨 끝.
        position: 기준의 ``"before"`` / ``"after"``.

    Returns:
        넣은 슬라이드마다 ``'stats "성과"'`` 같은 한 줄.

    Raises:
        EditError: 칸이 잘못됐을 때, 덱에 쓸 만한 레이아웃이 없을 때, 가장 작은 글꼴로도 넘칠 때.
    """
    try:
        check_slides([slide])
        (slide,) = _fill_agenda([slide])
    except EditError as exc:
        raise EditError(f"Edit {index}: {_without_slide_number(str(exc))}", index) from exc
    plan = _analyse(doc)
    pages, problems, _ = _pages([slide], plan)
    if problems:
        raise EditError(
            f"Edit {index}: some text does not fit even in the smallest font: "
            + _without_slide_number("; ".join(problems))
            + ".",
            index,
        )
    order = [s.part for s in doc.slides]
    start = order.index(near.part) + (1 if position == "after" else 0) if near else len(order)
    added: list[str] = []
    anchor, where = near, position
    for offset, page in enumerate(pages):
        part = _add_slide(doc, page, plan, number=start + offset + 1, near=anchor, position=where)
        anchor, where = next(s for s in doc.slides if s.part == part), "after"
        title = page.slide.title + (" (계속)" if page.continued else "")
        added.append(f'{page.slide.kind} "{_snip(_one_line(title))}"')
        if page.slide.notes and page.slide.notes.strip() and not page.continued:
            _write_notes(doc, part, page.slide.notes)
    return added


def _without_slide_number(message: str) -> str:
    """생성 도구의 오류에서 ``slide 1 (stats)`` 를 ``slide_spec (stats)`` 로 (수정 하나에 슬라이드 하나)."""
    message = re.sub(r"^The slides cannot be created: ", "", message)
    return re.sub(r"\bslide 1 \(", "slide_spec (", message)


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
    page: _Page,
    plan: _Plan,
    *,
    number: int,
    near: Slide | None = None,
    position: str = "after",
) -> str:
    """슬라이드 하나를 만들어 ``near`` 의 앞·뒤(없으면 끝)에 넣고 그 부분 이름을 돌려준다.

    Args:
        doc: 발표자료.
        page: 만들 장.
        plan: 템플릿 분석 결과.
        number: 이 슬라이드의 번호 (슬라이드 번호 칸에 미리 적어 둘 값, PowerPoint 는 열 때 다시 센다).
        near: 기준 슬라이드.
        position: 기준의 ``"before"`` / ``"after"``.
    """
    slide, choice = page.slide, page.choice
    layout_root = doc._root(choice.layout.part)
    root = _slide_from_layout(layout_root)
    slots = choice.slots
    filled: set[etree._Element] = set()

    def put(
        ph: _Ph, lines: list[tuple[int, str]], key: str, *, plain: bool = False
    ) -> etree._Element:
        shape = _shape_for(root, ph)
        body = shape.find(_p("txBody"))
        assert body is not None
        _write_lines(body, lines)
        if plain:
            for paragraph in body.findall(_a("p")):
                _no_bullet(paragraph)
        size = page.fitted.sizes.get(key)
        if size is not None and (plan.default or size < ph.box.size):
            _set_sizes(body, size, bullets=key in ("body", "left", "right") and not plain)
        if (spacing := page.fitted.spacing.get(key)) is not None and spacing > 1:
            _set_spacing(body, spacing)
        _autofit(body)
        filled.add(shape)
        return body

    title = _one_line(slide.title) + (" (계속)" if page.continued else "")
    put(slots["title"], [(0, title)], "title")
    if slide.subtitle and slide.subtitle.strip():
        target = slots.get("subtitle") or slots.get("body")
        if target is not None:
            put(target, _subtitle_lines(slide.subtitle), "subtitle", plain=True)
    if slide.kind == "bullets":
        put(slots["body"], _outline(slide.body or ""), "body")
    elif slide.kind == "two_column":
        _fill_columns(slide, choice, put)
        if choice.mode == "four":
            _draw(root, _heading_rules(slide, choice))
    elif slide.kind == "table" and page.table is not None and page.rows is not None:
        assert isinstance(slide.table, Table) and choice.area is not None
        _table_frame(root, slide.table, page.table, page.rows, choice.area)
    _draw(root, page.prims)
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    assert tree is not None
    for shape in list(tree):
        if (
            shape.tag == _p("sp")
            and shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}") is not None
        ) and shape not in filled:
            tree.remove(shape)  # 안 쓴 자리표시자 ("텍스트를 입력하십시오" 가 보이지 않게)
    _slide_number(root, layout_root, number)
    folder = posixpath.dirname(doc.slides[0].part) if doc.slides else "ppt/slides"
    part = doc._new_name(posixpath.join(folder, "slide1.xml"))
    doc._new_xml(part, root)
    doc._relate(part, "slideLayout", choice.layout.part)
    doc._register_slide(part, near, position)
    doc._reload()
    return part


def _set_sizes(body: etree._Element, size: int, *, bullets: bool) -> None:
    """글자 상자의 모든 글자 크기를 ``size`` 로 적는다 (``bullets`` 면 수준마다 줄인다)."""
    for paragraph in body.findall(_a("p")):
        props = paragraph.find(_a("pPr"))
        level = int(props.get("lvl", "0")) if props is not None else 0
        current = _level_size(size, level) if bullets else size
        for run_props in (*paragraph.iter(_a("rPr")), *paragraph.iter(_a("endParaRPr"))):
            run_props.set("sz", str(current * 100))


def _set_spacing(body: etree._Element, spacing: float) -> None:
    """문단마다 줄 간격을 ``spacing`` 배로 (``a:lnSpc`` 는 ``a:pPr`` 의 첫 자식이어야 한다)."""
    for paragraph in body.findall(_a("p")):
        props = paragraph.find(_a("pPr"))
        if props is None:
            props = paragraph.makeelement(_a("pPr"))
            paragraph.insert(0, props)
        for old in props.findall(_a("lnSpc")):
            props.remove(old)
        line = props.makeelement(_a("lnSpc"))
        etree.SubElement(line, _a("spcPct"), {"val": str(round(spacing * 100000))})
        props.insert(0, line)


def _heading_rules(slide: SlideContent, choice: _Choice) -> list[_Prim]:
    """2단 소제목 아래의 강조선 (소제목 자리표시자가 따로 있는 레이아웃만)."""
    rules: list[_Prim] = []
    for side in ("left", "right"):
        column: Column | None = getattr(slide, side)
        if column is None or not column.heading.strip():
            continue
        box = choice.slots[f"{side}_heading"].box
        thick = _emu_in(0.03)
        rules.append(
            _Prim(
                f"소제목 선 {side}",
                box.x + box.insets[0],
                box.y + box.h,
                box.w - box.insets[0] - box.insets[2],
                thick,
                fill=_ACCENTS[0],
            )
        )
    return rules


_SLIDE_NUMBER_FIELD = "{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}"


def _slide_number(root: etree._Element, layout: etree._Element, number: int) -> None:
    """레이아웃에 슬라이드 번호 자리가 있으면 새 슬라이드에도 번호 칸(``slidenum`` 필드)을 둔다."""
    tree = root.find(f"{_p('cSld')}/{_p('spTree')}")
    layout_tree = layout.find(f"{_p('cSld')}/{_p('spTree')}")
    if tree is None or layout_tree is None:
        return
    ph = next(
        (
            found
            for shape in layout_tree.findall(_p("sp"))
            if (found := shape.find(f"{_p('nvSpPr')}/{_p('nvPr')}/{_p('ph')}")) is not None
            and found.get("type") == "sldNum"
        ),
        None,
    )
    if ph is None:
        return
    shape = etree.SubElement(tree, _p("sp"))
    nv = etree.SubElement(shape, _p("nvSpPr"))
    etree.SubElement(nv, _p("cNvPr"), {"id": str(_next_id(root)), "name": "슬라이드 번호"})
    etree.SubElement(etree.SubElement(nv, _p("cNvSpPr")), _a("spLocks"), {"noGrp": "1"})
    attributes = {k: v for k, v in ph.attrib.items() if k != "hasCustomPrompt"}
    etree.SubElement(etree.SubElement(nv, _p("nvPr")), _p("ph"), attributes)
    etree.SubElement(shape, _p("spPr"))
    body = etree.SubElement(shape, _p("txBody"))
    etree.SubElement(body, _a("bodyPr"))
    etree.SubElement(body, _a("lstStyle"))
    paragraph = etree.SubElement(body, _a("p"))
    field_ = etree.SubElement(paragraph, _a("fld"), {"id": _SLIDE_NUMBER_FIELD, "type": "slidenum"})
    etree.SubElement(field_, _a("rPr"), {"lang": "ko-KR", "altLang": "en-US"})
    etree.SubElement(field_, _a("t")).text = str(number)


def _fill_columns(slide: SlideContent, choice: _Choice, put: _Put) -> None:
    """2단 칸을 그 레이아웃 방식(``four``·``two``·``merged``)으로 채운다."""
    if choice.mode == "merged":
        body = put(choice.slots["body"], _two_column_lines(slide), "body")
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
                put(choice.slots[f"{side}_heading"], [(0, heading)], f"{side}_heading", plain=True)
            put(choice.slots[side], _outline(column.body), side)
        else:
            lines = ([(0, heading)] if heading else []) + _outline(column.body)
            body = put(choice.slots[side], lines, side)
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
