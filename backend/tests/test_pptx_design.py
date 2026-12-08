"""PPTX 6a 디자인 기반 테스트 (설계 ``works/pptx/16-advanced.md``).

글꼴 크기 자동 맞춤(§4), 새 부품 다섯 개와 다듬은 수치(§5), 기존 덱에 부품 넣기(§6), 슬라이드 번호(§3).
만든 파일은 모두 구조 검사(``presentation_problems``)를 통과해야 한다.
"""

import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from lxml import etree

from app.core.config import Settings
from app.documents.editing.pptx import A, P, PptxDocument, presentation_problems
from app.documents.editing.pptx_create import (
    Column,
    Item,
    SlideContent,
    Stat,
    Table,
    build_presentation,
    check_slides,
)
from app.documents.editing.text import Edit, EditError
from app.tools import documents as document_tools

FIXTURE = Path(__file__).parent / "fixtures" / "deck-ko.pptx"
NS = {"a": A, "p": P}


def contents(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def build(*slides: SlideContent, template: bytes | None = None):
    deck = build_presentation(list(slides), template=template, author="검토 봇")
    assert presentation_problems(contents(deck.data)) == set()
    return deck, PptxDocument.from_bytes(deck.data)


def slide_xml(data: bytes, doc: PptxDocument, number: int) -> etree._Element:
    return etree.fromstring(contents(data)[doc.slides[number - 1].part])


def placeholder(root: etree._Element, kind: str) -> etree._Element:
    for shape in root.iterfind(".//p:sp", NS):
        ph = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        if ph is not None and ph.get("type", "obj") == kind:
            return shape
    raise AssertionError(f"no {kind} placeholder")


def sizes(shape: etree._Element) -> list[int]:
    """도형 안 글자 조각의 글꼴 크기 (pt)."""
    return [int(r.get("sz")) // 100 for r in shape.iterfind(".//a:r/a:rPr", NS)]


def shapes(root: etree._Element, prefix: str) -> list[etree._Element]:
    return [
        s
        for s in root.iterfind(".//p:sp", NS)
        if s.find("p:nvSpPr/p:cNvPr", NS).get("name", "").startswith(prefix)
    ]


def text(shape: etree._Element) -> list[str]:
    return ["".join(p.itertext()) for p in shape.iterfind(".//a:p", NS)]


# --- 글꼴 크기 자동 맞춤 (§4) ---------------------------------------------------------------------


def test_short_text_gets_the_largest_size_and_wider_spacing():
    deck, doc = build(SlideContent("bullets", "요약", body="하나\n  둘"))
    root = slide_xml(deck.data, doc, 1)
    assert sizes(placeholder(root, "title")) == [32]
    body = placeholder(root, "obj")
    assert sizes(body) == [28, 24]  # 수준 2는 4pt 작다
    spacing = body.find(".//a:pPr/a:lnSpc/a:spcPct", NS)
    assert spacing is not None and int(spacing.get("val")) == 150000


def test_long_text_shrinks_instead_of_failing():
    body = "\n".join(f"{i}번째 항목은 조금 길게 쓴 설명이다" for i in range(9))
    deck, doc = build(SlideContent("bullets", "목록", body=body))
    size = sizes(placeholder(slide_xml(deck.data, doc, 1), "obj"))[0]
    assert 18 <= size < 28


def test_sizes_are_evened_out_across_the_deck():
    long_body = "\n".join(f"{i}번째 항목은 조금 길게 쓴 설명이다" for i in range(9))
    deck, doc = build(
        SlideContent("bullets", "짧음", body="하나"),
        SlideContent("bullets", "김", body=long_body),
    )
    short = sizes(placeholder(slide_xml(deck.data, doc, 1), "obj"))[0]
    long = sizes(placeholder(slide_xml(deck.data, doc, 2), "obj"))[0]
    assert long < 28 and short == min(28, long + 4)


def test_user_template_keeps_its_sizes_when_the_text_fits():
    deck, doc = build(SlideContent("bullets", "요약", body="하나"), template=FIXTURE.read_bytes())
    body = placeholder(slide_xml(deck.data, doc, 1), "obj")
    assert all(r.get("sz") is None for r in body.iterfind(".//a:rPr", NS))
    assert body.find(".//a:lnSpc", NS) is None


# --- 슬라이드 번호 (§3) ---------------------------------------------------------------------------


def test_content_slides_get_a_slide_number_but_the_cover_does_not():
    deck, doc = build(
        SlideContent("title", "표지", subtitle="부제"),
        SlideContent("bullets", "본문", body="하나"),
        SlideContent("stats", "수치", stats=[Stat("1"), Stat("2")]),
    )
    cover = slide_xml(deck.data, doc, 1)
    assert cover.find(".//p:ph[@type='sldNum']", NS) is None
    for number in (2, 3):
        field = slide_xml(deck.data, doc, number).find(".//a:fld[@type='slidenum']", NS)
        assert field is not None and field.findtext("a:t", namespaces=NS) == str(number)


# --- 부품 (§5) -----------------------------------------------------------------------------------


ITEMS = [
    Item("효율", "토큰당 3B만 계산"),
    Item("성능", "같은 크기보다 높다"),
    Item("개방", "Apache 2.0"),
]


def test_cards_draw_a_card_band_and_text_per_item_in_theme_colors():
    deck, doc = build(SlideContent("cards", "한눈에", items=ITEMS))
    root = slide_xml(deck.data, doc, 1)
    assert [doc.slides[0].layout] == ["제목만"]
    assert len(shapes(root, "카드 바탕")) == len(shapes(root, "카드 띠")) == 3
    cards = shapes(root, "카드 ")
    texts = [text(c) for c in cards if c.find(".//a:t", NS) is not None]
    assert texts == [
        ["효율", "토큰당 3B만 계산"],
        ["성능", "같은 크기보다 높다"],
        ["개방", "Apache 2.0"],
    ]
    bands = [s.find(".//a:solidFill/a:schemeClr", NS).get("val") for s in shapes(root, "카드 띠")]
    assert bands == ["accent1", "accent2", "accent3"]
    assert root.find(".//a:srgbClr", NS) is None  # 색은 모두 테마 색


def test_steps_have_numbered_circles_and_arrows():
    deck, doc = build(SlideContent("steps", "방법", items=ITEMS + [Item("끝")]))
    root = slide_xml(deck.data, doc, 1)
    assert [text(s) for s in shapes(root, "단계 번호")] == [["1"], ["2"], ["3"], ["4"]]
    assert len(shapes(root, "화살표")) == 3
    assert text(shapes(root, "단계 4")[0]) == ["끝"]


def test_timeline_has_a_line_dots_dates_and_events():
    deck, doc = build(
        SlideContent(
            "timeline",
            "일정",
            items=[Item("3월", "발표"), Item("6월", "공개"), Item("9월", "도입")],
        )
    )
    root = slide_xml(deck.data, doc, 1)
    assert len(shapes(root, "연표 선")) == 1 and len(shapes(root, "연표 점")) == 3
    assert [text(s) for s in shapes(root, "연표 날짜")] == [["3월"], ["6월"], ["9월"]]


def test_quote_and_source():
    deck, doc = build(
        SlideContent("quote", "메시지", quote="작게 계산하고 크게 낸다", source="AI팀")
    )
    root = slide_xml(deck.data, doc, 1)
    assert text(shapes(root, "인용")[0]) == ["작게 계산하고 크게 낸다"]
    assert text(shapes(root, "출처")[0]) == ["— AI팀"]


def test_agenda_lists_section_titles_without_their_numbers():
    deck, doc = build(
        SlideContent("agenda", "목차"),
        SlideContent("section", "1. 현황"),
        SlideContent("section", "II) 계획"),
    )
    root = slide_xml(deck.data, doc, 1)
    entries = [text(s) for s in shapes(root, "목차 ") if s.find(".//a:t", NS) is not None]
    assert entries == [["1"], ["현황"], ["2"], ["계획"]]


def test_agenda_without_items_needs_two_sections():
    with pytest.raises(EditError, match="fewer than 2 section slides"):
        build(SlideContent("agenda", "목차"), SlideContent("section", "하나"))


def test_stats_have_accent_rules_and_large_values():
    deck, doc = build(
        SlideContent("stats", "성과", stats=[Stat("42%", "증가"), Stat("1.2만", "가입")])
    )
    root = slide_xml(deck.data, doc, 1)
    assert len(shapes(root, "강조선")) == 2
    first = shapes(root, "수치 1")[0]
    assert text(first) == ["42%", "증가"] and sizes(first)[0] == 48


def test_item_counts_and_fields_are_checked():
    with pytest.raises(EditError) as info:
        check_slides(
            [
                SlideContent("cards", "하나뿐", items=[Item("a")]),
                SlideContent("timeline", "설명 없음", items=[Item("1"), Item("2"), Item("3")]),
                SlideContent("agenda", "설명", items=[Item("a", "b"), Item("c")]),
                SlideContent("quote", "빈 인용"),
                SlideContent("bullets", "엉뚱한 칸", body="a", items=ITEMS),
            ]
        )
    message = str(info.value)
    assert "slide 1 (cards): give 2 to 4 items (got 1)" in message
    assert "slide 2 (timeline): every item needs text" in message
    assert "slide 3 (agenda): agenda items take only heading" in message
    assert "slide 4 (quote): quote is required" in message
    assert "slide 5 (bullets): items cannot be used" in message


def test_too_much_card_text_fails_with_a_cut():
    long = Item("제목", "아주 긴 설명 " * 120)
    with pytest.raises(EditError, match=r"slide 1 \(cards\) items has too much text"):
        build(SlideContent("cards", "많음", items=[long, long]))


def test_user_template_parts_use_its_theme():
    deck, doc = build(SlideContent("cards", "카드", items=ITEMS), template=FIXTURE.read_bytes())
    root = slide_xml(deck.data, doc, 1)
    assert len(shapes(root, "카드 띠")) == 3 and root.find(".//a:srgbClr", NS) is None


def test_two_column_headings_get_a_rule():
    deck, doc = build(
        SlideContent("two_column", "비교", left=Column("전", "a"), right=Column("후", "b"))
    )
    assert len(shapes(slide_xml(deck.data, doc, 1), "소제목 선")) == 2


# --- 기존 덱에 부품 넣기 (§6) ---------------------------------------------------------------------


def test_add_slide_with_slide_spec_draws_it_in_the_deck():
    base, _ = build(SlideContent("title", "표지"), SlideContent("bullets", "본문", body="a"))
    doc = PptxDocument.from_bytes(base.data)
    spec = SlideContent("stats", "점수", stats=[Stat("82.1", "MMLU"), Stat("71%", "코드")])
    (change,) = doc.apply_edits([Edit(op="add_slide", slide=1, position="after", slide_spec=spec)])
    assert change.note == "added a new slide after slide 1 (id 256, '표지'): stats \"점수\""
    data = doc.to_bytes()
    assert doc.check(data) == []
    after = PptxDocument.from_bytes(data)
    assert [s.layout for s in after.slides] == ["표지", "제목만", "제목 및 내용"]
    root = slide_xml(data, after, 2)
    assert text(shapes(root, "수치 1")[0]) == ["82.1", "MMLU"]
    assert root.find(".//a:fld[@type='slidenum']/a:t", NS).text == "2"


def test_add_slide_with_a_long_table_adds_several_slides_in_order():
    doc = PptxDocument.from_bytes(FIXTURE.read_bytes())
    rows = [[f"지역{i}", str(i)] for i in range(60)]
    spec = SlideContent("table", "지역별", table=Table(["지역", "값"], rows))
    (change,) = doc.apply_edits([Edit(op="add_slide", slide=2, slide_spec=spec)])
    added = change.note.split(": ", 1)[1].split("; ")
    assert added[0] == 'table "지역별"' and added[1] == 'table "지역별 (계속)"'
    data = doc.to_bytes()
    assert doc.check(data) == []
    edited = PptxDocument.from_bytes(data)
    titles = [
        next(p.text for p in edited.paragraphs if p.slide == number and p.location == "제목")
        for number in range(3, 3 + len(added))
    ]
    assert titles[0] == "지역별" and all(t == "지역별 (계속)" for t in titles[1:])


def test_slide_spec_errors_name_the_edit():
    doc = PptxDocument.from_bytes(FIXTURE.read_bytes())
    bad = SlideContent("stats", "하나", stats=[Stat("1")])
    with pytest.raises(EditError, match=r"Edit 1: slide_spec \(stats\): give 2 to 4 stats"):
        doc.apply_edits([Edit(op="add_slide", slide_spec=bad)])
    both = SlideContent("quote", "q", quote="말")
    with pytest.raises(EditError, match="either slide_spec or layout"):
        doc.apply_edits([Edit(op="add_slide", layout="Title Slide", slide_spec=both)])


# --- 도구 스키마 ----------------------------------------------------------------------------------


def test_schemas_offer_the_new_kinds_and_slide_spec():
    create = document_tools.make_create_presentation(
        Settings()
    ).tool_call_schema.model_json_schema()
    spec = create["$defs"]["SlideSpec"]
    assert {"items", "quote", "source"} <= set(spec["properties"])
    kinds = spec["properties"]["kind"]["enum"]
    assert {"cards", "steps", "timeline", "quote", "agenda"} <= set(kinds)
    edit = document_tools.make_edit_document(Settings()).tool_call_schema.model_json_schema()
    assert "slide_spec" in edit["$defs"]["DocumentEdit"]["properties"]
    op = edit["$defs"]["DocumentEdit"]["properties"]["op"]["description"]
    assert "use insert_paragraph instead" in op and "add_slide [slide_spec" in op


def test_slide_spec_argument_becomes_slide_content():
    edit = document_tools.DocumentEdit.model_validate(
        {
            "op": "add_slide",
            "slide_spec": {
                "kind": "steps",
                "title": "방법",
                "items": [{"heading": "a", "text": "x"}, {"heading": "b"}, {"heading": "c"}],
            },
        }
    )
    assert edit.slide_spec is not None
    content = edit.slide_spec.content()
    assert content.kind == "steps" and content.items == [Item("a", "x"), Item("b"), Item("c")]
