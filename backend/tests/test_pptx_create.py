"""PPTX 생성 테스트 (5단계, 설계 ``works/pptx/15-create.md``).

기본 템플릿(``assets/deck-default.pptx``)과 사용자 템플릿 대신 시험 문서(``fixtures/deck-ko.pptx``)로 만든다.
시험 문서는 레이아웃 몇 개의 자리표시자 크기가 0 이라(설계 14 §2.1) 분석에서 빠지는 경우도 같이 본다.
만든 파일은 모두 구조 검사(``presentation_problems``)를 통과해야 한다.
"""

import asyncio
import json
import re
import zipfile
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

import pytest
from editing_fakes import CONVERSATION, USER, FakeSession, FakeStorage, install_tools, source_doc
from lxml import etree

from app.agents import chat
from app.core.config import Settings
from app.core.errors import ToolError
from app.documents.editing import ooxml
from app.documents.editing import service as editing
from app.documents.editing.pptx import A, P, PptxDocument, presentation_problems
from app.documents.editing.pptx_create import (
    DEFAULT_TEMPLATE,
    Column,
    SlideContent,
    Stat,
    Table,
    TableSource,
    build_presentation,
    check_slides,
)
from app.documents.editing.service import create_new_document, create_new_presentation
from app.documents.editing.text import EditError
from app.orchestration.tooling import handle_tool_error
from app.tools import build_tools, registry
from app.tools import documents as document_tools

FIXTURE = Path(__file__).parent / "fixtures" / "deck-ko.pptx"
CONFIG = {"configurable": {"thread_id": str(CONVERSATION)}}
NOW = datetime(2026, 12, 8, 9, 0, tzinfo=UTC)
NS = {"a": A, "p": P}


def contents(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def build(*slides: SlideContent, template: bytes | None = None):
    deck = build_presentation(list(slides), template=template, author="검토 봇", now=NOW)
    assert presentation_problems(contents(deck.data)) == set()
    return deck, PptxDocument.from_bytes(deck.data)


def texts(doc: PptxDocument, slide: int) -> list[tuple[str, int, str]]:
    """슬라이드의 ``(위치, 수준, 글자)`` (빈 문단 제외)."""
    return [
        (p.location, p.level, p.text) for p in doc.paragraphs if p.slide == slide and p.text.strip()
    ]


def slide_xml(data: bytes, doc: PptxDocument, number: int) -> etree._Element:
    return etree.fromstring(contents(data)[doc.slides[number - 1].part])


def empty_placeholders(data: bytes, doc: PptxDocument) -> int:
    count = 0
    for slide in doc.slides:
        root = etree.fromstring(contents(data)[slide.part])
        for shape in root.iterfind(".//p:sp", NS):
            if (
                shape.find("p:nvSpPr/p:nvPr/p:ph", NS) is not None
                and not "".join(shape.itertext()).strip()
            ):
                count += 1
    return count


BULLETS = SlideContent(
    "bullets",
    "핵심 요약",
    body="이용 42% 증가\n  출퇴근 집중\n    7~9시\n신규 가입 1.2만 명",
    notes="30초 안에 요약\n숫자 강조",
)


# --- 기본 템플릿 ------------------------------------------------------------------------------------


def test_default_template_has_six_layouts_and_no_slides():
    doc = PptxDocument.from_bytes(DEFAULT_TEMPLATE.read_bytes())
    assert doc.slides == []
    assert doc.layouts() == ["표지", "구역 머리글", "제목 및 내용", "비교", "제목만", "끝맺음"]
    assert presentation_problems(contents(DEFAULT_TEMPLATE.read_bytes())) == set()


def test_builds_every_kind_with_its_layout():
    deck, doc = build(
        SlideContent("title", "따릉이 이용 분석", subtitle="2026년 3분기\n데이터팀"),
        SlideContent("section", "1. 현황", subtitle="이용 추이"),
        BULLETS,
        SlideContent(
            "two_column",
            "도입 전후",
            left=Column("도입 전", "수기 집계\n  주 1회"),
            right=Column("도입 후", "자동 집계"),
        ),
        SlideContent("table", "지역별", table=Table(["지역", "대여"], [["강남", "1,200"]])),
        SlideContent("stats", "성과", stats=[Stat("42%", "이용 증가"), Stat("1.2만", "신규")]),
        SlideContent("closing", "감사합니다", subtitle="질문은 데이터팀으로"),
    )
    assert [s.layout for s in doc.slides] == [
        "표지",
        "구역 머리글",
        "제목 및 내용",
        "비교",
        "제목만",
        "제목만",
        "끝맺음",
    ]
    assert deck.slides[0] == '1 title "따릉이 이용 분석"' and len(deck.slides) == 7
    assert deck.notes == []
    assert texts(doc, 1) == [
        ("제목", 0, "따릉이 이용 분석"),
        ("부제목", 0, "2026년 3분기"),
        ("부제목", 0, "데이터팀"),
    ]
    assert texts(doc, 2) == [("제목", 0, "1. 현황"), ("본문", 0, "이용 추이")]
    assert texts(doc, 4) == [
        ("제목", 0, "도입 전후"),
        ("본문", 0, "도입 전"),
        ("본문", 0, "수기 집계"),
        ("본문", 1, "주 1회"),
        ("본문", 0, "도입 후"),
        ("본문", 0, "자동 집계"),
    ]
    assert ("표1 2행 2열", 0, "1,200") in texts(doc, 5)
    assert [t for _, _, t in texts(doc, 6)] == ["성과", "42%", "이용 증가", "1.2만", "신규"]
    # 안 쓴 자리표시자가 남지 않는다 ("텍스트를 입력하십시오" 가 보이지 않게)
    assert empty_placeholders(deck.data, doc) == 0


def test_bullets_levels_notes_and_autofit():
    deck, doc = build(BULLETS)
    assert texts(doc, 1) == [
        ("제목", 0, "핵심 요약"),
        ("본문", 0, "이용 42% 증가"),
        ("본문", 1, "출퇴근 집중"),
        ("본문", 2, "7~9시"),
        ("본문", 0, "신규 가입 1.2만 명"),
        ("노트", 0, "30초 안에 요약"),
        ("노트", 0, "숫자 강조"),
    ]
    root = slide_xml(deck.data, doc, 1)
    assert len(root.findall(".//a:bodyPr/a:normAutofit", NS)) == 2  # 제목·본문


def test_document_properties_follow_the_new_deck():
    deck, _ = build(BULLETS)
    core = contents(deck.data)["docProps/core.xml"].decode()
    assert "<dc:title>핵심 요약</dc:title>" in core and "<dc:creator>검토 봇</dc:creator>" in core
    assert "2026-12-08T09:00:00Z" in core and "okdoit 기본 템플릿" not in core


def test_section_subtitle_has_no_bullet():
    deck, doc = build(SlideContent("section", "1. 현황", subtitle="이용 추이"))
    root = slide_xml(deck.data, doc, 1)
    (paragraph,) = [p for p in root.iterfind(".//a:p", NS) if "".join(p.itertext()) == "이용 추이"]
    assert paragraph.find("a:pPr/a:buNone", NS) is not None


# --- 표 --------------------------------------------------------------------------------------------


def test_long_table_is_split_with_the_header_repeated():
    rows = [[f"지역{i}", f"{1000 + i:,}", f"{i}%"] for i in range(1, 41)]
    deck, doc = build(
        SlideContent("table", "지역별 이용", table=Table(["지역", "대여", "증감"], rows))
    )
    assert len(doc.slides) > 2
    assert deck.notes == [
        (
            f"The table of slide 1 (40 rows) was split over {len(doc.slides)} slides, repeating the "
            "header row."
        )
    ]
    assert doc.slide_title(doc.slides[1]) == "지역별 이용 (계속)"
    cells = [
        t for s in range(1, len(doc.slides) + 1) for loc, _, t in texts(doc, s) if "1열" in loc
    ]
    assert cells.count("지역") == len(doc.slides)  # 머리 행 반복
    assert [c for c in cells if c != "지역"] == [f"지역{i}" for i in range(1, 41)]  # 빠짐·겹침 없음


def test_numeric_columns_are_right_aligned():
    deck, doc = build(
        SlideContent(
            "table",
            "매출",
            table=Table(
                ["지점", "매출", "증감"], [["강남", "1,200억", "+3.5%"], ["종로", "", "-1%"]]
            ),
        )
    )
    root = slide_xml(deck.data, doc, 1)
    first_row = root.findall(".//a:tr", NS)[1]
    aligns = [tc.find("a:txBody/a:p/a:pPr", NS) for tc in first_row.iterfind("a:tc", NS)]
    assert [a.get("algn") if a is not None else None for a in aligns] == [None, "r", "r"]
    assert root.find(".//a:tableStyleId", NS).text == "{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"


def test_short_rows_are_padded():
    _, doc = build(SlideContent("table", "표", table=Table(["a", "b"], [["1"]])))
    assert ("표1 2행 1열", 0, "1") in texts(doc, 1)


# --- 검사 ------------------------------------------------------------------------------------------


def test_check_slides_lists_every_problem():
    with pytest.raises(EditError) as info:
        check_slides(
            [
                SlideContent("chart", "차트"),
                SlideContent("bullets", "목록", stats=[Stat("1")]),
                SlideContent("stats", "수치", stats=[Stat("1")]),
                SlideContent("title", " "),
                SlideContent("two_column", "비교", left=Column("가", "")),
                SlideContent("table", "표", table=Table(list("abcdefgh"), [["1"]])),
            ]
        )
    message = str(info.value)
    for part in (
        "slide 1: unknown kind 'chart'",
        "slide 2 (bullets): stats cannot be used",
        "slide 2 (bullets): body is required",
        "slide 3 (stats): give 2 to 4 stats (got 1)",
        "slide 4 (title): title is empty",
        "slide 5 (two_column): both left and right are required",
        "slide 6 (table): the table has 8 columns; at most 7",
    ):
        assert part in message


def test_check_slides_empty_and_control_characters():
    with pytest.raises(EditError, match="slides is empty"):
        check_slides([])
    with pytest.raises(EditError, match="control characters"):
        check_slides([SlideContent("bullets", "제목", body="글\x07")])


def test_overflow_makes_nothing_and_names_the_parts():
    long_body = "\n".join(
        f"{i}번째 항목은 아주 길게 써서 한 줄에 다 들어가지 않는 설명이다" for i in range(14)
    )
    with pytest.raises(EditError) as info:
        build(
            SlideContent("bullets", "괜찮은 제목", body="짧은 줄"),
            SlideContent("bullets", "목록", body=long_body),
            SlideContent("title", "제목 " * 40),
        )
    message = str(info.value)
    assert message.startswith(
        "Some text does not fit even in the smallest font, so no file was made."
    )
    assert "slide 2 (bullets) body needs about" in message and "shorten it by about" in message
    assert "slide 3 (title) title needs about" in message
    assert "slide 1" not in message


def test_stat_value_too_long():
    with pytest.raises(EditError, match=r"stat 1 value .* is too long"):
        build(
            SlideContent(
                "stats",
                "수치",
                stats=[Stat("1,234,567,890,123원"), Stat("2"), Stat("3"), Stat("4")],
            )
        )


def test_table_row_taller_than_the_slide():
    with pytest.raises(EditError, match="table row 1 is too long"):
        build(SlideContent("table", "표", table=Table(["설명"], [["아주 긴 설명 " * 400]])))


def test_too_many_table_slides():
    rows = [[str(i)] for i in range(400)]
    with pytest.raises(EditError, match=r"400 rows would need \d+ slides \(at most 10\)"):
        build(SlideContent("table", "표", table=Table(["번호"], rows)))


# --- 사용자 템플릿 ---------------------------------------------------------------------------------


def test_user_template_keeps_the_design_and_drops_its_slides():
    original = contents(FIXTURE.read_bytes())
    deck, doc = build(
        SlideContent("title", "새 발표", subtitle="부제"),
        BULLETS,
        SlideContent("two_column", "비교", left=Column("전", "가"), right=Column("후", "나")),
        template=FIXTURE.read_bytes(),
    )
    saved = contents(deck.data)
    assert [doc.slide_title(s) for s in doc.slides] == ["새 발표", "핵심 요약", "비교"]
    # 테마·마스터는 바이트 그대로, 원래 슬라이드의 차트·SmartArt·노트는 남지 않는다
    assert saved["ppt/theme/theme1.xml"] == original["ppt/theme/theme1.xml"]
    assert (
        saved["ppt/slideMasters/slideMaster1.xml"] == original["ppt/slideMasters/slideMaster1.xml"]
    )
    assert not any(n.startswith(("ppt/charts/", "ppt/diagrams/", "ppt/embeddings/")) for n in saved)
    assert len([n for n in saved if re.fullmatch(r"ppt/notesSlides/notesSlide\d+\.xml", n)]) == 1
    # 크기 0 레이아웃은 빠지고, 세로 쓰기 레이아웃은 쓰지 않는다
    assert "Vertical" not in " ".join(s.layout for s in doc.slides)
    assert any("Template layouts skipped" in n and "Title and Content" in n for n in deck.notes)
    assert (
        "two_column slides: no two-column layout, so both sides are written as one list."
        in deck.notes
    )
    assert texts(doc, 3)[1:] == [
        ("본문", 0, "전"),
        ("본문", 1, "가"),
        ("본문", 0, "후"),
        ("본문", 1, "나"),
    ]


def test_user_template_sections_are_removed():
    sections = (
        '<p:extLst><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}">'
        '<p14:sectionLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
        '<p14:section name="전부" id="{11111111-1111-1111-1111-111111111111}"><p14:sldIdLst>'
        '<p14:sldId id="256"/></p14:sldIdLst></p14:section></p14:sectionLst></p:ext></p:extLst>'
    )
    presentation = contents(FIXTURE.read_bytes())["ppt/presentation.xml"].decode()
    entries = ooxml.read_entries(FIXTURE.read_bytes(), "test")
    template = ooxml.write_entries(
        entries,
        changed={
            "ppt/presentation.xml": presentation.replace(
                "</p:presentation>", sections + "</p:presentation>"
            ).encode()
        },
    )
    deck, _ = build(BULLETS, template=template)
    assert b"sectionLst" not in contents(deck.data)["ppt/presentation.xml"]


def test_template_without_notes_master_drops_notes_with_a_note():
    raw = contents(FIXTURE.read_bytes())
    changed = {
        "ppt/_rels/presentation.xml.rels": re.sub(
            r'<Relationship Id="rId12" [^>]*/>', "", raw["ppt/_rels/presentation.xml.rels"].decode()
        ),
        "ppt/presentation.xml": re.sub(
            r"<p:notesMasterIdLst>.*?</p:notesMasterIdLst>",
            "",
            raw["ppt/presentation.xml"].decode(),
        ),
    }
    template = ooxml.write_entries(
        ooxml.read_entries(FIXTURE.read_bytes(), "test"),
        changed={k: v.encode() for k, v in changed.items()},
    )
    deck, doc = build(BULLETS, template=template)
    assert "The template has no notes master, so the speaker notes were not added." in deck.notes
    assert doc.slides[0].notes is None


# --- 서비스·도구 ----------------------------------------------------------------------------------


def immediate_parse(monkeypatch):
    def schedule(*args):
        future = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future

    monkeypatch.setattr(editing.documents, "schedule_parse", schedule)


CSV = '지역,대여,메모\n강남,"1,234",첫 줄\n종로,987.5,\n'


async def test_service_copies_csv_cells_exactly(monkeypatch):
    immediate_parse(monkeypatch)
    csv_doc = source_doc(kind="csv", filename="대여.csv")
    session = FakeSession(csv_doc, later=[USER, "ready"])
    storage = FakeStorage({csv_doc.storage_key: CSV.encode()})
    created = await create_new_presentation(
        session,
        storage,
        conversation_id=str(CONVERSATION),
        filename="보고",
        slides=[
            SlideContent("table", "지역별", table=TableSource(str(csv_doc.id), ["대여", "지역"]))
        ],
        max_bytes=1_000_000,
        parse_wait=5,
    )
    (doc,) = session.added
    assert created.filename == "보고.pptx" and doc.kind == "pptx" and created.status == "ready"
    assert created.slides == ['1 table "지역별"']
    deck = PptxDocument.from_bytes(storage.objects[doc.storage_key])
    assert [t for _, _, t in texts(deck, 1)] == [
        "지역별",
        "대여",
        "지역",
        "1,234",
        "강남",
        "987.5",
        "종로",
    ]


async def test_service_reports_unknown_csv_columns():
    csv_doc = source_doc(kind="csv")
    session = FakeSession(csv_doc)
    storage = FakeStorage({csv_doc.storage_key: CSV.encode()})
    with pytest.raises(EditError, match=r"no column '반납'\. Its columns are: 지역, 대여, 메모"):
        await create_new_presentation(
            session,
            storage,
            conversation_id=str(CONVERSATION),
            filename="a.pptx",
            slides=[SlideContent("table", "표", table=TableSource(str(csv_doc.id), ["반납"]))],
            max_bytes=1_000_000,
        )
    assert session.added == []


async def test_service_source_must_be_csv_and_template_pptx():
    md = source_doc(kind="md")
    storage = FakeStorage({md.storage_key: b"# x\n"})
    with pytest.raises(EditError, match="table.source must be a CSV document"):
        await create_new_presentation(
            FakeSession(md),
            storage,
            conversation_id=str(CONVERSATION),
            filename="a.pptx",
            slides=[SlideContent("table", "표", table=TableSource(str(md.id)))],
            max_bytes=1_000_000,
        )
    with pytest.raises(EditError, match="template must be a PowerPoint"):
        await create_new_presentation(
            FakeSession(md),
            storage,
            conversation_id=str(CONVERSATION),
            filename="a.pptx",
            slides=[BULLETS],
            max_bytes=1_000_000,
            template_document_id=str(md.id),
        )


async def test_create_document_points_to_create_presentation():
    with pytest.raises(EditError, match="use create_presentation"):
        await create_new_document(
            FakeSession(USER),
            FakeStorage(),
            conversation_id=str(CONVERSATION),
            filename="발표.pptx",
            content="x",
            max_bytes=1000,
        )


SLIDES = [
    {"kind": "title", "title": "주간 보고", "subtitle": "12월 2주"},
    {"kind": "bullets", "title": "진행", "body": "설계 끝\n  구현 시작", "notes": "짧게"},
    {
        "kind": "stats",
        "title": "숫자",
        "stats": [{"value": "3건", "label": "완료"}, {"value": "1건"}],
    },
]


async def test_create_tool_result_and_artifact(monkeypatch):
    immediate_parse(monkeypatch)
    session, storage = install_tools(monkeypatch, document_tools)
    session.found = USER
    session.later = ["ready"]
    tool = document_tools.make_create_presentation(Settings())
    call = {
        "name": "create_presentation",
        "args": {"filename": "주간 보고.pptx", "slides": SLIDES},
        "id": "c1",
        "type": "tool_call",
    }
    message = await tool.ainvoke(call, config=CONFIG)
    (doc,) = session.added
    head = message.content[:400]
    assert f"document_id: {doc.id}" in head and "주간 보고.pptx (3 slides" in head
    assert 'Slides: 1 title "주간 보고"; 2 bullets "진행"; 3 stats "숫자".' in message.content
    assert message.artifact["documents"][0] | {"size_bytes": 0} == {
        "document_id": str(doc.id),
        "filename": "주간 보고.pptx",
        "revision": 1,
        "source_document_id": None,
        "kind": "pptx",
        "size_bytes": 0,
    }
    deck = PptxDocument.from_bytes(storage.objects[doc.storage_key])
    assert texts(deck, 2)[-1] == ("노트", 0, "짧게")


async def test_create_tool_failure_says_nothing_was_created_once(monkeypatch):
    session, _ = install_tools(monkeypatch, document_tools)
    session.found = USER
    tool = document_tools.make_create_presentation(Settings())
    with pytest.raises(ToolError) as info:
        await tool.ainvoke(
            {"filename": "a.pptx", "slides": [{"kind": "bullets", "title": "제목"}]}, config=CONFIG
        )
    message = handle_tool_error(info.value)
    assert "slide 1 (bullets): body is required" in message
    assert message.endswith("No file was created.")
    with pytest.raises(ToolError) as info:
        await tool.ainvoke(
            {"filename": "a.pptx", "slides": [{"kind": "title", "title": "제목 " * 60}]},
            config=CONFIG,
        )
    message = handle_tool_error(info.value)
    assert "no file was made" in message and "No file was created" not in message


def test_create_presentation_tool_is_registered():
    built = build_tools(Settings(), ["create_presentation"])
    assert [t.name for t in built] == ["create_presentation"]
    assert registry.tool_group("create_presentation") == "documents"
    assert registry.TOOLS["create_presentation"].label.done == "발표자료 만듦"
    assert "presentation" in registry.GROUPS["documents"].question
    assert "create_presentation" in chat.TOOL_NAMES
    schema = built[0].tool_call_schema.model_json_schema()
    assert set(schema["properties"]) == {"filename", "slides", "template_document_id"}


# --- E2E (fake 모델) ----------------------------------------------------------------------------


async def test_create_presentation_then_edit_it(monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver

    from app.orchestration import runtime
    from app.orchestration.events import ToolFinished

    immediate_parse(monkeypatch)
    session, storage = install_tools(monkeypatch, document_tools)
    session.found = USER
    graph = chat.build_graph(Settings(llm_provider="fake"), InMemorySaver())
    monkeypatch.setitem(runtime._graphs, "chat", graph)
    args = {"filename": "주간 보고.pptx", "slides": SLIDES}
    text = f"주간 보고 슬라이드 [[call:create_presentation]] {json.dumps(args, ensure_ascii=False)}"
    events = [e async for e in runtime.stream_reply(str(CONVERSATION), text)]
    finished = next(e for e in events if isinstance(e, ToolFinished))
    assert finished.status == "done" and finished.documents[0]["kind"] == "pptx"
    (doc,) = session.added

    # 만든 발표자료를 같은 대화에서 고친다 (2·3단계 기능 그대로)
    session.found = doc
    doc.status = "ready"
    edit = {
        "document_id": str(doc.id),
        "edits": [
            {"old_text": "설계 끝", "new_text": "설계·검토 끝"},
            {"op": "duplicate_slide", "slide": 2},
        ],
    }
    text = f"고쳐줘 [[call:edit_document]] {json.dumps(edit, ensure_ascii=False)}"
    events = [e async for e in runtime.stream_reply(str(CONVERSATION), text)]
    finished = next(e for e in events if isinstance(e, ToolFinished))
    assert finished.status == "done"
    revised = PptxDocument.from_bytes(storage.objects[session.added[1].storage_key])
    assert len(revised.slides) == 4
    assert ("본문", 0, "설계·검토 끝") in texts(revised, 2)
