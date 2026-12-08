"""PPTX 열기·보기 테스트 (1단계: 읽기만).

시험 문서 ``fixtures/deck-ko.pptx`` 는 PowerPoint 로 저장한 10장짜리 덱이다: 표(병합 칸), 그림(대체 글자),
3겹 그룹, 차트, SmartArt, 숨긴 슬라이드(9번째), 모든 슬라이드의 노트, 날짜·번호 필드가 든 텍스트 상자.
"""

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from app.documents.editing import ooxml
from app.documents.editing.pptx import PptxDocument, check_saved, presentation_problems
from app.documents.editing.text import EditError

FIXTURE = Path(__file__).parent / "fixtures" / "deck-ko.pptx"


def deck_bytes() -> bytes:
    return FIXTURE.read_bytes()


def patched(changes: dict[str, bytes], added: list[tuple[str, bytes]] | None = None) -> bytes:
    """시험 문서의 일부 ZIP 항목만 바꾼 파일."""
    entries = ooxml.read_entries(deck_bytes(), "test")
    return ooxml.write_entries(entries, changed=changes, added=added or [])


def part(name: str) -> bytes:
    with zipfile.ZipFile(FIXTURE) as zf:
        return zf.read(name)


def full_view(document: PptxDocument) -> str:
    return document.view(1, 10_000).text


# --- 열기·저장 --------------------------------------------------------------------------------


def test_roundtrip_keeps_every_entry_byte_for_byte():
    original = deck_bytes()
    saved = PptxDocument.from_bytes(original).to_bytes()
    with zipfile.ZipFile(BytesIO(original)) as a, zipfile.ZipFile(BytesIO(saved)) as b:
        assert [i.filename for i in a.infolist()] == [i.filename for i in b.infolist()]
        for before, after in zip(a.infolist(), b.infolist(), strict=True):
            assert a.read(before) == b.read(after), before.filename
            assert before.date_time == after.date_time
            assert before.compress_type == after.compress_type


def test_slides_follow_presentation_order_with_ids_layouts_and_hidden():
    slides = PptxDocument.from_bytes(deck_bytes()).slides
    assert [s.id for s in slides] == [256, 257, 260, 259, 261, 263, 258, 264, 265, 262]
    assert [s.number for s in slides] == list(range(1, 11))
    assert slides[0].layout == "Title Slide"
    assert slides[2].layout == "Comparison"
    assert [s.hidden for s in slides] == [False] * 8 + [True, False]
    assert all(s.notes is not None for s in slides)


def test_screen_order_differs_from_file_names():
    # PowerPoint 는 저장할 때 파일 이름을 화면 순서대로 다시 매기므로, 목록 순서를 바꿔 다른 경우를 만든다.
    presentation = part("ppt/presentation.xml")
    swapped = presentation.replace(b'r:id="rId2"', b'r:id="TMP"')
    swapped = swapped.replace(b'r:id="rId3"', b'r:id="rId2"').replace(b'r:id="TMP"', b'r:id="rId3"')
    document = PptxDocument.from_bytes(patched({"ppt/presentation.xml": swapped}))
    assert [s.part for s in document.slides[:2]] == [
        "ppt/slides/slide2.xml",
        "ppt/slides/slide1.xml",
    ]
    text = full_view(document)
    assert text.index("올해 이용 요약") < text.index("우리 동네 공공 자전거 이용 현황")
    assert text.startswith('=== 슬라이드 1 [id 256] · 레이아웃 "Title and Content" ===')


def test_properties_show_slide_count_aspect_and_layouts():
    properties = PptxDocument.from_bytes(deck_bytes()).properties()
    assert (properties["slides"], properties["size"]) == ("10", "16:9")
    assert properties["layouts"].startswith("Title Slide, Title and Content, Section Header")
    assert properties["layouts"].count(", ") == 10


# --- 도형 -----------------------------------------------------------------------------------


def test_placeholders_are_labeled_by_kind():
    text = full_view(PptxDocument.from_bytes(deck_bytes()))
    assert "[p1] (제목) 우리 동네 공공 자전거 이용 현황" in text
    assert "[p2] (부제목) 2026년 연간 보고 · 생활교통팀" in text
    assert "(본문) 연간 대여 건수 128만 건, 지난해보다 늘었다" in text
    assert "(본문 · 수준 2) 출퇴근 시간대(7~9시, 18~20시)가 전체의 41%" in text


def test_notes_follow_slide_shapes_and_slide_number_placeholders_are_hidden():
    document = PptxDocument.from_bytes(deck_bytes())
    first = [p for p in document.paragraphs if p.slide == 1]
    assert [(p.location, p.text) for p in first] == [
        ("제목", "우리 동네 공공 자전거 이용 현황"),
        ("부제목", "2026년 연간 보고 · 생활교통팀"),
        ("노트", "인사하고 발표 목적을 한 문장으로 말한다."),
        ("노트", "발표 시간은 10분."),
    ]
    assert first[2].part == "ppt/notesSlides/notesSlide1.xml"


def test_table_cells_skip_merged_cells_and_describe_the_table():
    text = full_view(PptxDocument.from_bytes(deck_bytes()))
    assert '(표1 "구별 대여 표": 6행 4열)' in text
    assert "(표1 1행 3열) 2026년" in text
    assert "(표1 1행 4열)" not in text  # 왼쪽 칸과 병합
    assert "(표1 2행 1열)" not in text  # 위 칸과 병합
    assert "(표1 6행 4열) 61,900" in text


def test_nested_groups_are_read_in_order_with_innermost_group():
    document = PptxDocument.from_bytes(deck_bytes())
    sixth = [p for p in document.paragraphs if p.slide == 6 and p.text]
    assert [p.text for p in sixth[1:9]] == [
        "관리 단말기",
        "거치대 1",
        "거치대 2",
        "거치대 3",
        "거치대 4",
        "충전 레일",
        "안내판",
        "QR",
    ]
    assert sixth[8].location == '도형 "QR 그림" · 그룹 "QR 코드 (셋째 겹 그룹)"'


def test_pictures_charts_and_smartart_are_unnumbered_lines():
    text = full_view(PptxDocument.from_bytes(deck_bytes()))
    assert '(그림 "대여소 지도": 강을 따라 대여소 아홉 곳이' in text
    assert '(차트 "월별 대여 차트": 아직 고칠 수 없음)' in text
    assert '(SmartArt "대여 순서 SmartArt": 앱 열기, QR 스캔' in text
    for line in text.splitlines():
        if line.startswith(("(그림", "(차트", "(SmartArt", "(표")):
            assert not re.match(r"\[p\d+\]", line)


def test_empty_paragraphs_keep_their_number_but_are_not_shown():
    document = PptxDocument.from_bytes(deck_bytes())
    empty = next(p for p in document.paragraphs if p.slide == 5 and not p.text)
    assert f"[p{empty.number}]" not in full_view(document)


def test_empty_placeholder_is_shown_so_it_can_be_filled():
    slide = part("ppt/slides/slide2.xml")
    emptied = re.sub(
        rb"(<p:sp><p:nvSpPr><p:cNvPr id=\"2\" name=\"Title 1\"/>.*?<p:txBody>.*?)<a:p>.*?</a:p>(</p:txBody>)",
        rb"\1<a:p/>\2",
        slide,
        count=1,
        flags=re.DOTALL,
    )
    assert emptied != slide
    text = full_view(PptxDocument.from_bytes(patched({"ppt/slides/slide2.xml": emptied})))
    assert "(제목, 비어 있음)" in text


def test_line_breaks_fields_and_alternate_content():
    slide = part("ppt/slides/slide2.xml")
    with_break = slide.replace(
        "<a:t>올해 이용 요약</a:t></a:r>".encode(),
        "<a:t>올해</a:t></a:r><a:br/><a:r><a:t>이용 요약</a:t></a:r>".encode(),
    )
    assert with_break != slide
    # mc:AlternateContent 로 감싼 도형은 Choice 쪽만 한 번 읽는다.
    shape = (
        '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        '<mc:Choice Requires="p14"><p:sp><p:nvSpPr><p:cNvPr id="90" name="새 상자"/><p:cNvSpPr txBox="1"/>'
        "<p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:p><a:r><a:t>선택된 쪽</a:t></a:r></a:p>"
        '</p:txBody></p:sp></mc:Choice><mc:Fallback><p:sp><p:nvSpPr><p:cNvPr id="91" name="옛 상자"/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr><p:spPr/><p:txBody><a:bodyPr/><a:p><a:r>'
        "<a:t>대체 쪽</a:t></a:r></a:p></p:txBody></p:sp></mc:Fallback></mc:AlternateContent>"
    ).encode()
    with_break = with_break.replace(b"</p:spTree>", shape + b"</p:spTree>")
    text = full_view(PptxDocument.from_bytes(patched({"ppt/slides/slide2.xml": with_break})))
    assert "(제목) 올해⏎이용 요약" in text
    assert '(텍스트 상자 "새 상자") 선택된 쪽' in text
    assert "대체 쪽" not in text
    assert '(텍스트 상자 "날짜") 2026. 12. 7.' in text  # 필드 결과 글자


# --- 보기 -----------------------------------------------------------------------------------


def test_header_marks_hidden_slide():
    text = full_view(PptxDocument.from_bytes(deck_bytes()))
    assert '=== 슬라이드 9 [id 265] · 레이아웃 "Title and Content" · 숨김 ===' in text


def test_pages_do_not_repeat_or_skip_lines_and_repeat_the_slide_header():
    document = PptxDocument.from_bytes(deck_bytes())
    whole = [x for x in full_view(document).splitlines() if x and not x.startswith("===")]
    pieces: list[str] = []
    start = 1
    while True:
        view = document.view(start, 4)
        assert view.shown <= 4
        assert view.text.startswith("=== 슬라이드 ")  # 머리 줄은 그 슬라이드 첫 줄과 함께
        pieces += [x for x in view.text.splitlines() if x and not x.startswith("===")]
        if view.last >= view.total:
            break
        start = view.last + 1
    assert pieces == whole


def test_unnumbered_lines_go_with_the_following_paragraph():
    document = PptxDocument.from_bytes(deck_bytes())
    title = next(p for p in document.paragraphs if p.text == "대여소 위치")
    first_page = document.view(title.number - 1, 2)  # 앞 슬라이드 노트 + 제목에서 끊긴다
    assert "그림" not in first_page.text
    second = document.view(first_page.last + 1, 1)
    assert second.text.splitlines()[1].startswith('(그림 "대여소 지도"')


def test_max_chars_stops_before_the_limit_but_shows_the_first_paragraph():
    document = PptxDocument.from_bytes(deck_bytes())
    view = document.view(1, 100, max_chars=10)
    assert view.shown == 1
    assert view.last == 1


def test_slide_argument_starts_at_that_slide():
    document = PptxDocument.from_bytes(deck_bytes())
    view = document.view(1, 3, slide=5)
    assert view.text.startswith('=== 슬라이드 5 [id 261] · 레이아웃 "Title Only" ===')
    assert "(제목) 대여소 위치" in view.text
    assert view.first == next(p.number for p in document.paragraphs if p.text == "대여소 위치")
    later = document.view(
        view.last + 1, 3, slide=5
    )  # 이어 보기에서 slide 를 그대로 줘도 앞으로 간다
    assert later.first == view.last + 1


def test_slide_argument_out_of_range():
    with pytest.raises(EditError, match="There is no slide 11; the presentation has 10 slides"):
        PptxDocument.from_bytes(deck_bytes()).view(1, 5, slide=11)


def test_query_shows_matching_paragraphs_with_headers():
    view = PptxDocument.from_bytes(deck_bytes()).view(1, 100, query="반납")
    lines = view.text.splitlines()
    assert view.matches == view.shown == len([x for x in lines if x.startswith("[p")])
    assert '=== 슬라이드 9 [id 265] · 레이아웃 "Title and Content" · 숨김 ===' in lines
    assert all("반납" in x for x in lines if x.startswith("[p"))
    assert not any(x.startswith("(") for x in lines)


def test_query_counts_all_matches_beyond_limit():
    view = PptxDocument.from_bytes(deck_bytes()).view(1, 1, query="대여소")
    assert view.shown == 1
    assert view.matches is not None and view.matches > 1


# --- 방어 -----------------------------------------------------------------------------------


def test_macro_presentation_is_rejected():
    data = patched({}, added=[("ppt/vbaProject.bin", b"macro")])
    with pytest.raises(EditError, match=r"contains macros \(\.pptm\)"):
        PptxDocument.from_bytes(data)


def test_broken_zip_and_xml():
    with pytest.raises(EditError, match="This PowerPoint presentation is damaged"):
        PptxDocument.from_bytes(b"not a zip")
    broken = patched({"ppt/slides/slide3.xml": b"<p:sld"})
    with pytest.raises(EditError, match="This PowerPoint presentation is damaged"):
        PptxDocument.from_bytes(broken)


def test_word_document_is_not_a_presentation():
    docx = (Path(__file__).parent / "fixtures" / "sales-report.docx").read_bytes()
    with pytest.raises(EditError, match="does not look like a PowerPoint presentation"):
        PptxDocument.from_bytes(docx)


# --- 구조 검사 -----------------------------------------------------------------------------------

CT_SLIDE = (
    b'<Override PartName="/ppt/slides/slide11.xml" ContentType="application/'
    b'vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
)


def _replace(name: str, old: bytes, new: bytes) -> dict[str, bytes]:
    data = part(name)
    assert old in data, (name, old)
    return {name: data.replace(old, new, 1)}


BROKEN: dict[str, tuple[dict[str, bytes], list[tuple[str, bytes]], str]] = {
    "xml": ({"ppt/slides/slide3.xml": b"<p:sld"}, [], "slide3.xml is not well-formed XML"),
    "relationship target": (
        _replace(
            "ppt/slides/_rels/slide5.xml.rels", b"../media/image1.png", b"../media/image9.png"
        ),
        [],
        "points to a missing part ppt/media/image9.png",
    ),
    "content type": (
        {},
        [("ppt/media/extra.webp", b"x")],
        "ppt/media/extra.webp has no content type",
    ),
    "slide list": (
        _replace("ppt/presentation.xml", b'<p:sldId id="262" r:id="rId11"/>', b""),
        [],
        "ppt/slides/slide10.xml is related to the presentation but not in the slide list",
    ),
    "slide id": (
        _replace("ppt/presentation.xml", b'<p:sldId id="262"', b'<p:sldId id="256"'),
        [],
        "slide ids are repeated: [256]",
    ),
    "shape id": (
        _replace("ppt/slides/slide1.xml", b'<p:cNvPr id="3"', b'<p:cNvPr id="2"'),
        [],
        "ppt/slides/slide1.xml has repeated shape ids: ['2']",
    ),
    "layout": (
        {
            "ppt/slides/_rels/slide2.xml.rels": re.sub(
                rb'<Relationship [^>]*relationships/slideLayout"[^>]*/>',
                b"",
                part("ppt/slides/_rels/slide2.xml.rels"),
            )
        },
        [],
        "ppt/slides/slide2.xml has no slide layout",
    ),
    "notes": (
        {
            "ppt/slides/_rels/slide2.xml.rels": part("ppt/slides/_rels/slide2.xml.rels").replace(
                b"notesSlide2.xml", b"notesSlide1.xml"
            )
        },
        [],
        "ppt/notesSlides/notesSlide1.xml is shared by several slides",
    ),
    "marker": (
        _replace("ppt/slides/slide1.xml", b"<a:p>", b'<a:p okdoit-paragraph="1">'),
        [],
        "slide1.xml still has a temporary editing attribute",
    ),
}


@pytest.mark.parametrize("case", BROKEN)
def test_checker_catches_each_broken_structure(case):
    changes, added, expected = BROKEN[case]
    problems = check_saved(deck_bytes(), patched(changes, added))
    assert any(expected in p for p in problems), problems


def test_checker_passes_the_original_and_an_unchanged_save():
    original = deck_bytes()
    assert (
        presentation_problems({i.filename: d for i, d in ooxml.read_entries(original, "test")})
        == set()
    )
    assert check_saved(original, PptxDocument.from_bytes(original).to_bytes()) == []


def test_checker_ignores_problems_already_in_the_original():
    broken = patched(*BROKEN["shape id"][:2])
    assert check_saved(broken, broken) == []
    worse = ooxml.write_entries(
        ooxml.read_entries(broken, "test"),
        changed={},
        added=[("ppt/media/extra.webp", b"x")],
    )
    assert check_saved(broken, worse) == [
        "ppt/media/extra.webp has no content type in [Content_Types].xml"
    ]


def test_new_slide_without_content_type_override_is_caught():
    # 새 슬라이드를 붙이면서 Override 를 빠뜨린 경우 (3단계에서 생길 수 있는 실수).
    slide = part("ppt/slides/slide1.xml")
    rels = part("ppt/slides/_rels/slide1.xml.rels").replace(b"notesSlide1.xml", b"notesSlide1.xml")
    rels = re.sub(rb'<Relationship [^>]*notesSlide"[^>]*/>', b"", rels)
    presentation = part("ppt/presentation.xml").replace(
        b"</p:sldIdLst>", b'<p:sldId id="266" r:id="rId99"/></p:sldIdLst>'
    )
    main_rels = part("ppt/_rels/presentation.xml.rels").replace(
        b"</Relationships>",
        b'<Relationship Id="rId99" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        b'relationships/slide" Target="slides/slide11.xml"/></Relationships>',
    )
    changes = {"ppt/presentation.xml": presentation, "ppt/_rels/presentation.xml.rels": main_rels}
    added = [("ppt/slides/slide11.xml", slide), ("ppt/slides/_rels/slide11.xml.rels", rels)]
    problems = check_saved(deck_bytes(), patched(changes, added))
    assert problems == ["ppt/slides/slide11.xml has no content type in [Content_Types].xml"]
    types = part("[Content_Types].xml").replace(b"</Types>", CT_SLIDE + b"</Types>")
    fixed = patched({**changes, "[Content_Types].xml": types}, added)
    assert check_saved(deck_bytes(), fixed) == []
    assert len(PptxDocument.from_bytes(fixed).slides) == 11
