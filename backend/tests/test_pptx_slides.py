"""PPTX 슬라이드 구조 수정 테스트 (3단계).

시험 문서는 ``fixtures/deck-ko.pptx`` (``test_pptx_view.py`` 참고). 모든 수정본은 구조 검사(``check``)를
통과해야 한다. 구역(sections)이 있는 덱은 시험 문서의 ``presentation.xml`` 에 구역 목록을 손으로 넣어 만든다.
"""

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from app.documents.editing import ooxml, pptx
from app.documents.editing.pptx import PptxDocument
from app.documents.editing.text import Edit, EditError

FIXTURE = Path(__file__).parent / "fixtures" / "deck-ko.pptx"
ORIGINAL_IDS = [256, 257, 260, 259, 261, 263, 258, 264, 265, 262]


def deck(data: bytes | None = None) -> PptxDocument:
    return PptxDocument.from_bytes(data or FIXTURE.read_bytes())


def names(data: bytes) -> set[str]:
    with zipfile.ZipFile(BytesIO(data)) as zf:
        return set(zf.namelist())


def part(name: str, data: bytes | None = None) -> str:
    with zipfile.ZipFile(BytesIO(data or FIXTURE.read_bytes())) as zf:
        return zf.read(name).decode()


def patched(changes: dict[str, str]) -> bytes:
    entries = ooxml.read_entries(FIXTURE.read_bytes(), "test")
    return ooxml.write_entries(entries, changed={k: v.encode() for k, v in changes.items()})


def apply(document: PptxDocument, *edits: Edit) -> tuple[list[str], bytes]:
    """수정을 모두 적용하고 (실패가 있으면 테스트 실패) 바뀐 곳 설명과 저장한 내용을 돌려준다."""
    changes = document.apply_edits(list(edits))
    data = document.to_bytes()
    assert document.check(data) == []
    return [c.note for c in changes], data


def ids(data: bytes) -> list[int]:
    return [s.id for s in deck(data).slides]


def text_of(data: bytes, slide: int) -> str:
    return deck(data).view(1, 9999, slide=slide).text.split("\n\n=== ")[0]


# --- 추가 ------------------------------------------------------------------------------------


def test_add_slide_copies_the_layout_placeholders_empty():
    notes, data = apply(deck(), Edit(op="add_slide", layout="title and content"))
    assert notes == ['added a new slide (id 266, layout "Title and Content") at the end']
    assert ids(data) == [*ORIGINAL_IDS, 266]
    new = deck(data).slides[-1]
    assert (new.part, new.layout, new.notes) == (
        "ppt/slides/slide11.xml",
        "Title and Content",
        None,
    )
    xml = part("ppt/slides/slide11.xml", data)
    assert '<p:ph type="title"/>' in xml and '<p:ph idx="1"/>' in xml
    assert 'type="dt"' not in xml and 'type="sldNum"' not in xml
    assert '<a:endParaRPr lang="ko-KR" altLang="en-US"/>' in xml
    assert "slide11.xml" in part("[Content_Types].xml", data)
    assert "(제목, 비어 있음)" in text_of(data, 11) and "(본문, 비어 있음)" in text_of(data, 11)


def test_add_slide_fills_title_and_body_levels():
    edit = Edit(
        op="add_slide", layout="Title and Content", new_text="질문\n- 첫째\n  - 둘째\n\n셋째"
    )
    notes, data = apply(deck(), edit)
    assert notes[0].endswith("at the end: '질문' + 3 paragraphs")
    lines = text_of(data, 11).split("\n")
    assert lines[1:] == [
        "[p102] (제목) 질문",
        "[p103] (본문) 첫째",
        "[p104] (본문 · 수준 2) 둘째",
        "[p105] (본문) 셋째",
    ]
    assert '<a:rPr lang="ko-KR"' in part("ppt/slides/slide11.xml", data)


def test_add_slide_before_a_slide_and_subtitle_as_body():
    edit = Edit(
        op="add_slide", layout="Title Slide", slide=2, position="before", new_text="2부\n오후"
    )
    notes, data = apply(deck(), edit)
    assert notes[0].startswith(
        'added a new slide (id 266, layout "Title Slide") before slide 2 (id 257, '
    )
    assert ids(data)[:3] == [256, 266, 257]
    assert "(제목) 2부" in text_of(data, 2) and "(부제목) 오후" in text_of(data, 2)


def test_add_slide_errors():
    document = deck()
    with pytest.raises(EditError, match="no layout named 'Agenda'. Use one of: Title Slide, "):
        document.apply_edits([Edit(op="add_slide", layout="Agenda")])
    with pytest.raises(EditError, match="layout is required"):
        document.apply_edits([Edit(op="add_slide")])
    with pytest.raises(EditError, match="'Blank' has no body text placeholder for the text"):
        document.apply_edits([Edit(op="add_slide", layout="Blank", new_text="제목")])
    with pytest.raises(EditError, match="'Title Only' has no body .* lines after the title"):
        document.apply_edits([Edit(op="add_slide", layout="Title Only", new_text="제목\n본문")])
    assert len(document.slides) == 10


# --- 복제 ------------------------------------------------------------------------------------


def test_duplicate_copies_chart_and_notes_but_shares_the_layout():
    notes, data = apply(deck(), Edit(op="duplicate_slide", slide=7))
    assert notes == [
        (
            "duplicated slide 7 (id 258, '월별 대여 건수') as a new slide right after it (id 266); "
            "also copied its chart2.xml, Microsoft_Excel_____1.xlsx, notesSlide11.xml"
        )
    ]
    assert ids(data)[6:8] == [258, 266]
    copy = deck(data).slides[7]
    assert (copy.part, copy.notes) == ("ppt/slides/slide11.xml", "ppt/notesSlides/notesSlide11.xml")
    rels = part("ppt/slides/_rels/slide11.xml.rels", data)
    assert "../charts/chart2.xml" in rels and "../slideLayouts/slideLayout6.xml" in rels
    assert "../notesSlides/notesSlide11.xml" in rels
    assert "../embeddings/Microsoft_Excel_____1.xlsx" in part(
        "ppt/charts/_rels/chart2.xml.rels", data
    )
    assert "../slides/slide11.xml" in part("ppt/notesSlides/_rels/notesSlide11.xml.rels", data)
    # 원본 슬라이드·차트는 그대로, 사본의 글자는 같다
    for name in (
        "ppt/slides/slide7.xml",
        "ppt/charts/chart1.xml",
        "ppt/slides/_rels/slide7.xml.rels",
    ):
        assert part(name, data) == part(name)
    original = [re.sub(r"\[p\d+\] ", "", x) for x in text_of(data, 7).split("\n")[1:]]
    duplicate = [re.sub(r"\[p\d+\] ", "", x) for x in text_of(data, 8).split("\n")[1:]]
    assert original == duplicate


def test_duplicate_shares_pictures_and_copies_smartart():
    _, data = apply(
        deck(), Edit(op="duplicate_slide", slide=5), Edit(op="duplicate_slide", slide=8)
    )
    assert "../media/image1.png" in part("ppt/slides/_rels/slide11.xml.rels", data)
    assert not any(n.startswith("ppt/media/image2") for n in names(data))
    smartart = part("ppt/slides/_rels/slide12.xml.rels", data)
    for copied in ("data2.xml", "layout2.xml", "quickStyle2.xml", "colors2.xml", "drawing2.xml"):
        assert f"../diagrams/{copied}" in smartart
    assert ids(data) == [256, 257, 260, 259, 261, 266, 263, 258, 264, 267, 265, 262]


def test_duplicate_gets_a_new_creation_id():
    source = part("ppt/slides/slide1.xml").replace(
        "</p:clrMapOvr>",
        '</p:clrMapOvr><p:extLst><p:ext uri="{BB962C8B-B14F-4D97-AF65-F5344CB8AC3E}">'
        '<p14:creationId xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" '
        'val="1234"/></p:ext></p:extLst>',
    )
    data = patched({"ppt/slides/slide1.xml": source})
    document = deck(data)
    document.apply_edits([Edit(op="duplicate_slide", slide=1)])
    saved = document.to_bytes()
    assert 'val="1234"' in part("ppt/slides/slide1.xml", saved)
    assert 'val="1234"' not in part("ppt/slides/slide11.xml", saved)
    assert "creationId" in part("ppt/slides/slide11.xml", saved)


# --- 지우기 ----------------------------------------------------------------------------------


def test_delete_removes_notes_chart_and_embedding():
    notes, data = apply(deck(), Edit(op="delete_slide", slide=7))
    assert notes == [
        (
            "deleted slide 7 (id 258, '월별 대여 건수'); also removed the parts only it used "
            "(notesSlide7.xml, chart1.xml, Microsoft_Excel_____.xlsx)"
        )
    ]
    gone = names(FIXTURE.read_bytes()) - names(data)
    assert gone == {
        "ppt/slides/slide7.xml",
        "ppt/slides/_rels/slide7.xml.rels",
        "ppt/notesSlides/notesSlide7.xml",
        "ppt/notesSlides/_rels/notesSlide7.xml.rels",
        "ppt/charts/chart1.xml",
        "ppt/charts/_rels/chart1.xml.rels",
        "ppt/embeddings/Microsoft_Excel_____.xlsx",
    }
    assert "chart1.xml" not in part("[Content_Types].xml", data)
    assert 258 not in ids(data) and len(ids(data)) == 9


def test_delete_keeps_a_picture_another_slide_uses():
    document = deck()
    notes, data = apply(
        document, Edit(op="duplicate_slide", slide=5), Edit(op="delete_slide", slide=5)
    )
    assert (
        notes[1]
        == "deleted slide 5 (id 261, '대여소 위치'); also removed the parts only it used (notesSlide5.xml)"
    )
    assert "ppt/media/image1.png" in names(data)
    _, data = apply(deck(), Edit(op="delete_slide", slide=5))
    assert "ppt/media/image1.png" not in names(data)


def test_delete_smartart_slide_and_keep_layouts():
    _, data = apply(deck(), Edit(op="delete_slide", slide=8))
    assert not any(n.startswith("ppt/diagrams/") for n in names(data))
    assert "ppt/slideLayouts/slideLayout6.xml" in names(data)


def test_cannot_delete_the_last_slide():
    document = deck()
    edits = [Edit(op="delete_slide", slide=n) for n in range(1, 11)]
    changes, failures = document.apply_some(edits)
    assert len(changes) == 9
    assert [str(f) for f in failures] == [
        "Edit 10: slide 10 is the only slide left, and a presentation must keep at least one slide."
    ]
    data = document.to_bytes()
    assert document.check(data) == [] and ids(data) == [262]


def test_delete_drops_jump_links_and_custom_show_entries():
    slide3 = part("ppt/slides/slide3.xml").replace(
        "</a:rPr><a:t>평일과 주말 비교",
        '<a:hlinkClick r:id="rId9" action="ppaction://hlinksldjump"/></a:rPr><a:t>평일과 주말 비교',
    )
    rels3 = part("ppt/slides/_rels/slide3.xml.rels").replace(
        "</Relationships>",
        '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        'relationships/slide" Target="slide5.xml"/></Relationships>',
    )
    presentation = part("ppt/presentation.xml").replace(
        "<p:sldSz",
        '<p:custShowLst><p:custShow name="짧게" id="0"><p:sldLst><p:sld r:id="rId6"/>'
        '<p:sld r:id="rId2"/></p:sldLst></p:custShow><p:custShow name="지도만" id="1">'
        '<p:sldLst><p:sld r:id="rId6"/></p:sldLst></p:custShow></p:custShowLst><p:sldSz',
    )
    data = patched(
        {
            "ppt/slides/slide3.xml": slide3,
            "ppt/slides/_rels/slide3.xml.rels": rels3,
            "ppt/presentation.xml": presentation,
        }
    )
    assert "hlinksldjump" in part("ppt/slides/slide3.xml", data)
    notes, saved = apply(deck(data), Edit(op="delete_slide", slide=5))
    assert notes[0].endswith("removed 1 link to it from other slides (the linked text stays)")
    assert "hlinksldjump" not in part("ppt/slides/slide3.xml", saved)
    assert "slide5.xml" not in part("ppt/slides/_rels/slide3.xml.rels", saved)
    assert "평일과 주말 비교" in part("ppt/slides/slide3.xml", saved)
    shows = part("ppt/presentation.xml", saved)
    assert '<p:custShow name="짧게" id="0"><p:sldLst><p:sld r:id="rId2"/></p:sldLst>' in shows
    assert "지도만" not in shows


# --- 옮기기·숨기기 ------------------------------------------------------------------------------


def test_move_hide_and_show():
    notes, data = apply(
        deck(),
        Edit(op="move_slide", slide=2, target="슬라이드 5", position="after"),
        Edit(op="move_slide", slide=10, target="1", position="before"),
        Edit(op="hide_slide", slide=1),
        Edit(op="show_slide", slide=9),
        Edit(op="hide_slide", slide=1),
    )
    assert (
        notes[0] == "moved slide 2 (id 257, '올해 이용 요약') after slide 5 (id 261, '대여소 위치')"
    )
    assert notes[2].startswith("hid slide 1 (id 256, ")
    assert notes[3].startswith("showed slide 9 (id 265, ")
    assert notes[4].endswith("was already hidden; nothing changed")
    assert ids(data) == [262, 256, 260, 259, 261, 257, 263, 258, 264, 265]
    hidden = [s.id for s in deck(data).slides if s.hidden]
    assert hidden == [256]
    assert "<p:sld " in part("ppt/slides/slide1.xml", data) and 'show="0"' in part(
        "ppt/slides/slide1.xml", data
    )


def test_move_errors():
    document = deck()
    with pytest.raises(EditError, match="target must be another slide"):
        document.apply_edits([Edit(op="move_slide", slide=2, target="2")])
    with pytest.raises(EditError, match="target must be the number of the slide"):
        document.apply_edits([Edit(op="move_slide", slide=2, target="p3")])
    with pytest.raises(EditError, match="there is no slide 11"):
        document.apply_edits([Edit(op="move_slide", slide=2, target="11")])
    with pytest.raises(EditError, match="slide is required"):
        document.apply_edits([Edit(op="hide_slide")])


# --- 노트 ------------------------------------------------------------------------------------


def test_set_notes_replaces_and_clears():
    notes, data = apply(
        deck(),
        Edit(op="set_notes", slide=1, new_text="첫 줄\n\n둘째 줄"),
        Edit(op="set_notes", slide=2, new_text=""),
    )
    assert notes[0] == (
        "replaced the speaker notes of slide 1 (id 256, '우리 동네 공공 자전거 이용 현황') "
        "(2 paragraphs): '첫 줄 / 둘째 줄'"
    )
    assert notes[1].startswith("cleared the speaker notes of slide 2")
    view = text_of(data, 1)
    assert view.endswith("(노트) 첫 줄\n[p4] (노트) 둘째 줄")
    assert "(노트)" not in text_of(data, 2)
    xml = part("ppt/notesSlides/notesSlide1.xml", data)
    assert xml.count('<a:rPr lang="ko-KR" altLang="en-US"/>') == 2


def test_set_notes_creates_missing_notes():
    _, data = apply(deck(), Edit(op="add_slide", layout="Title Only", new_text="끝"))
    notes, data = apply(deck(data), Edit(op="set_notes", slide=11, new_text="새 노트"))
    assert notes[0].startswith("wrote new speaker notes for slide 11 (id 266, '끝')")
    new = deck(data).slides[-1]
    assert new.notes == "ppt/notesSlides/notesSlide11.xml"
    rels = part("ppt/notesSlides/_rels/notesSlide11.xml.rels", data)
    assert "../notesMasters/notesMaster1.xml" in rels and "../slides/slide11.xml" in rels
    xml = part(new.notes, data)
    assert (
        '<p:ph type="sldImg" idx="2"/>' in xml and '<p:ph type="body" sz="quarter" idx="3"/>' in xml
    )
    assert text_of(data, 11).endswith("(노트) 새 노트")


def test_set_notes_without_a_notes_master_fails():
    rels = re.sub(
        r'<Relationship Id="rId2" [^>]*notesSlide"[^>]*/>',
        "",
        part("ppt/slides/_rels/slide1.xml.rels"),
    )
    main_rels = re.sub(
        r'<Relationship Id="rId12" [^>]*/>', "", part("ppt/_rels/presentation.xml.rels")
    )
    presentation = re.sub(
        r"<p:notesMasterIdLst>.*?</p:notesMasterIdLst>", "", part("ppt/presentation.xml")
    )
    data = patched(
        {
            "ppt/slides/_rels/slide1.xml.rels": rels,
            "ppt/_rels/presentation.xml.rels": main_rels,
            "ppt/presentation.xml": presentation,
        }
    )
    with pytest.raises(EditError, match="has no notes master"):
        deck(data).apply_edits([Edit(op="set_notes", slide=1, new_text="노트")])


# --- 도형 ------------------------------------------------------------------------------------


def test_delete_picture_by_name_removes_the_unused_image():
    notes, data = apply(deck(), Edit(op="delete_shape", slide=5, target="대여소 지도"))
    assert notes == [
        "deleted picture '대여소 지도' from slide 5 (id 261, '대여소 위치'); also removed image1.png"
    ]
    assert "ppt/media/image1.png" not in names(data)
    assert "rId3" not in part("ppt/slides/_rels/slide5.xml.rels", data)
    assert '(그림 "대여소 지도"' not in text_of(data, 5)


def test_delete_shape_by_paragraph_chart_and_smartart():
    document = deck()
    p = next(p for p in document.paragraphs if p.location == '텍스트 상자 "설명 상자"')
    notes, data = apply(
        document,
        Edit(op="delete_shape", paragraph=f"p{p.number}"),
        Edit(op="delete_shape", slide=7, target="월별 대여 차트"),
        Edit(op="delete_shape", slide=8, target="대여 순서 SmartArt"),
    )
    assert notes[0] == "deleted shape '설명 상자' from slide 5 (id 261, '대여소 위치')"
    assert notes[1].endswith("also removed chart1.xml, Microsoft_Excel_____.xlsx")
    assert not any(n.startswith(("ppt/charts/", "ppt/diagrams/")) for n in names(data))
    assert "diagram" not in part("ppt/slides/_rels/slide8.xml.rels", data)


def test_delete_shape_inside_a_group():
    notes, _ = apply(deck(), Edit(op="delete_shape", slide=6, target="QR 설명"))
    assert notes[0].startswith("deleted shape 'QR 설명' from slide 6")


def test_delete_shape_refusals():
    document = deck()
    with pytest.raises(EditError, match="'Title 1' is a layout placeholder"):
        document.apply_edits([Edit(op="delete_shape", paragraph="p1")])
    with pytest.raises(EditError, match="is in the speaker notes. .* set_notes"):
        document.apply_edits([Edit(op="delete_shape", paragraph="p3")])
    with pytest.raises(
        EditError,
        match="slide 5 has no shape named '지도'. Shapes that can be deleted there: "
        "'날짜', '대여소 지도', '설명 상자', '슬라이드 번호'.",
    ):
        document.apply_edits([Edit(op="delete_shape", slide=5, target="지도")])
    with pytest.raises(EditError, match="set paragraph .* or slide and target"):
        document.apply_edits([Edit(op="delete_shape", slide=5)])


def test_animated_shape_is_not_deleted():
    timing = (
        '<p:timing><p:tnLst><p:par><p:cTn id="1" dur="indefinite" restart="never" '
        'nodeType="tmRoot"/></p:par></p:tnLst><p:bldLst><p:bldP spid="4" grpId="0"/>'
        "</p:bldLst></p:timing>"
    )
    slide5 = part("ppt/slides/slide5.xml").replace("</p:clrMapOvr>", "</p:clrMapOvr>" + timing)
    document = deck(patched({"ppt/slides/slide5.xml": slide5}))
    with pytest.raises(EditError, match="'설명 상자' has an animation"):
        document.apply_edits([Edit(op="delete_shape", slide=5, target="설명 상자")])
    notes, _ = apply(document, Edit(op="delete_shape", slide=5, target="대여소 지도"))
    assert notes[0].startswith("deleted picture")


# --- 번호 ------------------------------------------------------------------------------------


def test_numbers_refer_to_the_start_of_the_call():
    document = deck()
    title5 = next(p for p in document.paragraphs if p.slide == 5 and p.location == "제목")
    notes, data = apply(
        document,
        Edit(op="delete_slide", slide=2),
        Edit(op="add_slide", layout="Blank", slide=1, position="before"),
        Edit(op="hide_slide", slide=5),
        Edit(
            op="replace",
            old_text="대여소 위치",
            new_text="대여소 자리",
            paragraph=f"p{title5.number}",
        ),
        Edit(op="duplicate_slide", slide=5),
    )
    assert notes[2].startswith("hid slide 5 (id 261, '대여소 위치')")
    assert notes[3] == "슬라이드 5 · 제목"
    assert notes[4].startswith("duplicated slide 5 (id 261, '대여소 자리')")
    assert ids(data) == [266, 256, 260, 259, 261, 267, 263, 258, 264, 265, 262]


def test_deleted_slide_and_its_paragraphs_cannot_be_used_later():
    document = deck()
    changes, failures = document.apply_some(
        [
            Edit(op="delete_slide", slide=2),
            Edit(op="hide_slide", slide=2),
            Edit(op="replace", old_text="자전거", new_text="따릉이", paragraph="p5"),
        ]
    )
    assert len(changes) == 1
    assert [str(f) for f in failures] == [
        "Edit 2: slide 2 was deleted by an earlier edit in this call.",
        "Edit 3: paragraph p5 was removed by an earlier edit in this call.",
    ]


def test_failed_edit_rolls_back_only_itself():
    document = deck()
    changes, failures = document.apply_some(
        [
            Edit(op="duplicate_slide", slide=1),
            Edit(op="add_slide", layout="Blank", new_text="글자"),
            Edit(op="delete_slide", slide=3),
        ]
    )
    assert len(changes) == 2 and len(failures) == 1
    data = document.to_bytes()
    assert document.check(data) == []
    assert ids(data) == [256, 266, 257, 259, 261, 263, 258, 264, 265, 262]
    assert "ppt/slides/slide12.xml" not in names(data)


def test_apply_edits_restores_everything_on_failure():
    document = deck()
    with pytest.raises(EditError):
        document.apply_edits(
            [Edit(op="duplicate_slide", slide=7), Edit(op="delete_slide", slide=99)]
        )
    assert [s.id for s in document.slides] == ORIGINAL_IDS
    assert document.to_bytes() == ooxml.write_entries(
        ooxml.read_entries(FIXTURE.read_bytes(), "test"), changed={}
    )


def test_no_false_overflow_warning_after_deleting_a_shape():
    notes, _ = apply(
        deck(),
        Edit(op="delete_shape", slide=10, target="단계 번호 1"),
        Edit(op="replace", old_text="고장 신고 처리", new_text="고장 신고 접수·처리"),
    )
    assert "grew" not in notes[1]


# --- 구역 ------------------------------------------------------------------------------------

_SECTIONS = (
    '<p:extLst><p:ext uri="{521415D9-36F7-43E2-AB2F-B90AF26B5E84}">'
    '<p14:sectionLst xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
    '<p14:section name="소개" id="{11111111-1111-1111-1111-111111111111}"><p14:sldIdLst>'
    '<p14:sldId id="256"/><p14:sldId id="257"/><p14:sldId id="260"/></p14:sldIdLst></p14:section>'
    '<p14:section name="본론" id="{22222222-2222-2222-2222-222222222222}"><p14:sldIdLst>'
    '<p14:sldId id="259"/><p14:sldId id="261"/><p14:sldId id="263"/><p14:sldId id="258"/>'
    '<p14:sldId id="264"/><p14:sldId id="265"/><p14:sldId id="262"/></p14:sldIdLst>'
    "</p14:section></p14:sectionLst></p:ext></p:extLst>"
)


def sectioned(sections: str = _SECTIONS) -> bytes:
    presentation = part("ppt/presentation.xml").replace(
        "</p:presentation>", sections + "</p:presentation>"
    )
    return patched({"ppt/presentation.xml": presentation})


def sections(data: bytes) -> list[list[str]]:
    xml = part("ppt/presentation.xml", data)
    return [
        re.findall(r'<p14:sldId id="(\d+)"/>', body)
        for body in re.findall(r"<p14:sldIdLst>(.*?)</p14:sldIdLst>", xml)
    ]


def test_sections_follow_slide_changes():
    data = sectioned()
    assert (
        pptx.presentation_problems({i.filename: d for i, d in ooxml.read_entries(data, "test")})
        == set()
    )
    _, saved = apply(
        deck(data),
        Edit(op="duplicate_slide", slide=2),
        Edit(op="delete_slide", slide=5),
        Edit(op="move_slide", slide=10, target="1", position="after"),
        Edit(op="add_slide", layout="Blank"),
        Edit(op="add_slide", layout="Blank", slide=4, position="before"),
    )
    assert sections(saved) == [
        ["256", "262", "257", "266", "260"],
        ["268", "259", "263", "258", "264", "265", "267"],
    ]
    assert [str(i) for i in ids(saved)] == [x for s in sections(saved) for x in s]


def test_structure_check_finds_section_mismatch():
    broken = sectioned(_SECTIONS.replace('<p14:sldId id="262"/>', '<p14:sldId id="999"/>'))
    contents = {i.filename: d for i, d in ooxml.read_entries(broken, "test")}
    assert pptx.presentation_problems(contents) == {
        "the section list has slide id 999, which is not in the slide list",
        "slides ['262'] are not in any section",
    }


def test_new_slide_does_not_reuse_a_deleted_slide_id():
    document = deck()
    changes, failures = document.apply_some(
        [
            Edit(op="delete_slide", slide=10),
            Edit(op="add_slide", layout="Blank"),
            Edit(op="hide_slide", slide=10),
        ]
    )
    assert "(id 266," in changes[1].note
    assert [str(f) for f in failures] == [
        "Edit 3: slide 10 was deleted by an earlier edit in this call."
    ]
