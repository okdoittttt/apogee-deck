"""PPTX 글자 수정 테스트 (2단계).

시험 문서는 ``fixtures/deck-ko.pptx`` (``test_pptx_view.py`` 참고). 모든 수정 결과는 구조 검사(``check``)를
통과해야 하고, 고친 부분 말고는 바뀌지 않아야 한다.
"""

import re
import zipfile
from io import BytesIO
from pathlib import Path

import pytest
from lxml import etree

from app.documents.editing import ooxml, pptx
from app.documents.editing.pptx import A, PptxDocument
from app.documents.editing.text import Edit, EditError

FIXTURE = Path(__file__).parent / "fixtures" / "deck-ko.pptx"


def deck() -> PptxDocument:
    return PptxDocument.from_bytes(FIXTURE.read_bytes())


def part(name: str, data: bytes | None = None) -> bytes:
    with zipfile.ZipFile(BytesIO(data or FIXTURE.read_bytes())) as zf:
        return zf.read(name)


def patched(changes: dict[str, bytes]) -> PptxDocument:
    entries = ooxml.read_entries(FIXTURE.read_bytes(), "test")
    return PptxDocument.from_bytes(ooxml.write_entries(entries, changed=changes))


def saved(document: PptxDocument) -> bytes:
    data = document.to_bytes()
    assert document.check(data) == []
    return data


def text_of(data: bytes) -> str:
    return PptxDocument.from_bytes(data).view(1, 9999).text


def runs(data: bytes, slide: int, contains: str) -> list[tuple[str, dict[str, str]]]:
    """슬라이드에서 ``contains`` 가 든 문단의 run 들 ``(글자, rPr 속성)``."""
    root = etree.fromstring(part(f"ppt/slides/slide{slide}.xml", data))
    for p in root.iter(f"{{{A}}}p"):
        if contains in "".join(p.itertext()):
            result = []
            for r in p.iterfind(f"{{{A}}}r"):
                props = r.find(f"{{{A}}}rPr")
                attrs = dict(props.attrib) if props is not None else {}
                if props is not None and props.find(f"{{{A}}}hlinkClick") is not None:
                    attrs["link"] = "yes"
                result.append(("".join(r.itertext()), attrs))
            return result
    raise AssertionError(contains)


# --- 글자 바꾸기 -----------------------------------------------------------------------------------


def test_only_the_edited_slide_changes():
    document = deck()
    document.apply_edits([Edit("평일과 주말 비교", "주중과 주말 비교")])
    data = saved(document)
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(BytesIO(data)) as b:
        changed = [i.filename for i in a.infolist() if a.read(i) != b.read(i.filename)]
    assert changed == ["ppt/slides/slide3.xml"]
    before, after = part("ppt/slides/slide3.xml"), part("ppt/slides/slide3.xml", data)
    assert before.replace("평일과 주말 비교".encode(), "주중과 주말 비교".encode()) == after


def test_changing_bold_text_keeps_it_bold():
    document = deck()
    document.apply_edits([Edit("128만 건", "135만 건", paragraph="p6")])
    pieces = runs(saved(document), 2, "135만")
    assert [(t, a.get("b")) for t, a in pieces] == [
        ("연간 대여 건수 ", None),
        ("135만 건", "1"),
        (", 지난해보다 늘었다", None),
    ]


def test_rewriting_a_sentence_keeps_the_bold_piece():
    document = deck()
    (change,) = document.apply_edits(
        [Edit("연간 대여 건수 128만 건, 지난해보다 늘었다", "올해 대여는 128만 건으로 크게 늘었다")]
    )
    pieces = runs(saved(document), 2, "올해 대여는")
    assert [(t, a.get("b")) for t, a in pieces] == [
        ("올해 대여는 ", None),
        ("128만 건", "1"),
        ("으로 크게 늘었다", None),
    ]
    assert change.note == "슬라이드 2 · 본문"


def test_lost_formatting_is_reported():
    document = deck()
    (change,) = document.apply_edits(
        [Edit("고장 신고는 평균 1.8일 안에 처리", "신고하면 이틀 안에 고친다")]
    )
    assert "1 formatted piece" in change.note


def test_inserted_text_follows_the_link_inside_old_text():
    document = deck()
    document.apply_edits([Edit("열린 데이터", "열린 데이터 포털")])
    pieces = runs(saved(document), 2, "포털")
    assert pieces[-1] == ("공공 자전거 열린 데이터 포털", pieces[-1][1])
    assert pieces[-1][1]["link"] == "yes"


def test_edit_across_a_link_edge_fails():
    with pytest.raises(EditError, match="crosses the edge of a link"):
        deck().apply_edits([Edit(": 공공", "")])


def test_edit_touching_a_field_fails():
    with pytest.raises(EditError, match="touches a field"):
        deck().apply_edits([Edit("2026. 12. 7.", "오늘", paragraph="p12")])


def test_replace_all_lists_places_without_one_location():
    document = deck()
    (change,) = document.apply_edits([Edit("대여소", "정류소", replace_all=True)])
    assert change.count == 8 and len(set(change.places)) == 8
    assert "슬라이드" not in change.note
    assert "정류소 위치" in text_of(saved(document))


def test_table_cell_and_notes():
    document = deck()
    document.apply_edits([Edit("61,900", "62,400"), Edit("발표 시간은 10분.", "발표 시간은 15분.")])
    text = text_of(saved(document))
    assert "(표1 6행 4열) 62,400" in text
    assert "(노트) 발표 시간은 15분." in text


def test_numbers_refer_to_the_start_of_the_call():
    document = deck()
    document.apply_edits(
        [
            Edit("발표 시간은 10분.", "발표 시간은 10분.\n질문은 5분."),  # p4 가 둘로 나뉜다
            Edit("올해", "2026년", paragraph="p5"),
        ]
    )
    assert "[p6] (제목) 2026년 이용 요약" in text_of(saved(document))


def test_unknown_and_word_only_ops_fail():
    with pytest.raises(EditError, match="op 'insert_row' is not available for PowerPoint"):
        deck().apply_edits([Edit(op="insert_row", paragraph="p29")])


def test_apply_some_keeps_the_good_edits():
    document = deck()
    changes, failures = document.apply_some(
        [Edit("다음 단계", "앞으로 할 일"), Edit("없는 글자", "x")]
    )
    assert len(changes) == 1 and len(failures) == 1
    assert "(제목) 앞으로 할 일" in text_of(saved(document))
    assert b"okdoit" not in part("ppt/slides/slide10.xml", document.to_bytes())


# --- 줄바꿈·문단 나누기 ----------------------------------------------------------------------------


def test_line_break_in_new_text_splits_the_run_with_the_same_format():
    document = deck()
    document.apply_edits([Edit("128만 건", "128만⏎건", paragraph="p6")])
    data = saved(document)
    assert "(본문) 연간 대여 건수 128만⏎건, 지난해보다 늘었다" in text_of(data)
    slide = part("ppt/slides/slide2.xml", data).decode()
    assert re.search(r'<a:t>128만</a:t></a:r><a:br><a:rPr [^>]*b="1"', slide)


def test_line_break_can_be_removed():
    slide = part("ppt/slides/slide2.xml").decode()
    broken = slide.replace(
        "<a:t>올해 이용 요약</a:t></a:r>",
        '<a:t>올해</a:t></a:r><a:br><a:rPr lang="ko-KR"/></a:br><a:r><a:rPr lang="ko-KR"/>'
        "<a:t>이용 요약</a:t></a:r>",
    )
    document = patched({"ppt/slides/slide2.xml": broken.encode()})
    document.apply_edits([Edit("올해⏎이용", "올해 이용")])
    data = saved(document)
    assert "(제목) 올해 이용 요약" in text_of(data)
    assert "<a:br>" not in part("ppt/slides/slide2.xml", data).decode().split("</p:sp>")[0]


def test_newline_splits_the_paragraph_and_keeps_the_bullet_level():
    document = deck()
    (change,) = document.apply_edits(
        [Edit("주말 이용은 한강 주변 대여소에 몰린다", "주말 이용은\n한강 주변 대여소에 몰린다")]
    )
    text = text_of(saved(document))
    assert "(본문 · 수준 2) 주말 이용은\n" in text
    assert "(본문 · 수준 2) 한강 주변 대여소에 몰린다" in text
    assert "split into 2 paragraphs" in change.note


# --- 문단 ------------------------------------------------------------------------------------------


def test_insert_paragraph_copies_paragraph_and_text_format():
    document = deck()
    document.apply_edits(
        [
            Edit(op="insert_paragraph", paragraph="p10", new_text="배터리 고장도 늘었다"),
            Edit(op="insert_paragraph", paragraph="p5", position="before", new_text="요약"),
        ]
    )
    data = saved(document)
    text = text_of(data)
    assert (
        "(본문 · 수준 2) 타이어·체인 고장이 가장 많다\n[p12] (본문 · 수준 2) 배터리 고장도" in text
    )
    assert "[p5] (제목) 요약\n[p6] (제목) 올해 이용 요약" in text
    assert runs(data, 2, "배터리")[0][1] == {"lang": "ko-KR", "altLang": "en-US", "sz": "1800"}


def test_insert_paragraph_with_level_and_without_link():
    document = deck()
    document.apply_edits(
        [Edit(op="insert_paragraph", paragraph="p11", new_text="출처 확인", style="수준 2")]
    )
    data = saved(document)
    assert "(본문 · 수준 2) 출처 확인" in text_of(data)
    assert "link" not in runs(data, 2, "출처 확인")[0][1]


def test_delete_paragraph_and_the_last_one_in_a_box():
    document = deck()
    changes = document.apply_edits(
        [Edit(op="delete_paragraph", paragraph="p8"), Edit(op="delete_paragraph", paragraph="p1")]
    )
    text = text_of(saved(document))
    assert "주말 이용은 한강" not in text
    assert "(제목, 비어 있음)" in text  # 제목 상자에는 문단이 하나 남는다
    assert "empty paragraph stays" in changes[1].note


def test_merge_adds_a_space_between_words():
    document = deck()
    document.apply_edits([Edit(op="merge", paragraph="p54")])
    data = saved(document)
    assert '(텍스트 상자 "설명 상자") 중앙 대여소 거치대 40대, 하루 평균 대여 620건' in text_of(
        data
    )


def test_merge_needs_a_following_paragraph_in_the_same_box():
    with pytest.raises(EditError, match="no paragraph right after it"):
        deck().apply_edits([Edit(op="merge", paragraph="p1")])


def test_set_level():
    document = deck()
    document.apply_edits(
        [
            Edit(op="set_style", paragraph="p9", style="수준 2"),
            Edit(op="set_style", paragraph="p7", style="수준 1"),
        ]
    )
    text = text_of(saved(document))
    assert "(본문 · 수준 2) 고장 신고는" in text
    assert "[p7] (본문) 출퇴근 시간대" in text
    with pytest.raises(EditError, match="bullet level"):
        deck().apply_edits([Edit(op="set_style", paragraph="p9", style="제목 1")])


# --- 빈 자리 채우기 --------------------------------------------------------------------------------


def test_fill_an_empty_placeholder_with_end_format():
    slide = part("ppt/slides/slide9.xml").decode()
    emptied = re.sub(
        r'(<p:cNvPr id="2" name="Title 1"/>.*?<p:txBody>.*?)<a:p>.*?</a:p>',
        r'\1<a:p><a:endParaRPr lang="ko-KR" altLang="en-US" b="1"/></a:p>',
        slide,
        count=1,
        flags=re.DOTALL,
    )
    document = patched({"ppt/slides/slide9.xml": emptied.encode()})
    (change,) = document.apply_edits([Edit("", "집계 기준", paragraph="p85")])
    data = saved(document)
    assert "(제목) 집계 기준" in text_of(data)
    assert runs(data, 9, "집계 기준")[0][1]["b"] == "1"
    assert change.note.startswith("filled empty paragraph p85")


def test_fill_needs_an_empty_paragraph():
    with pytest.raises(EditError, match="is not empty"):
        deck().apply_edits([Edit("", "x", paragraph="p1")])


# --- 한글 lang -------------------------------------------------------------------------------------


def _english_title() -> PptxDocument:
    slide = part("ppt/slides/slide10.xml").decode()
    english = slide.replace(
        '<a:rPr lang="ko-KR" altLang="en-US" sz="3400" b="1">',
        '<a:rPr lang="en-US" sz="3400" b="1">',
        1,
    )
    english = english.replace("<a:t>다음 단계</a:t>", "<a:t>Next steps</a:t>", 1)
    assert "Next steps" in english and 'lang="en-US" sz="3400"' in english
    return patched({"ppt/slides/slide10.xml": english.encode()})


def test_korean_text_in_an_english_run_gets_korean_language():
    document = _english_title()
    document.apply_edits([Edit("Next steps", "Next steps 다음 단계")])
    pieces = runs(saved(document), 10, "Next steps")
    assert pieces == [
        ("Next steps", {"lang": "en-US", "sz": "3400", "b": "1"}),
        (" 다음 단계", {"lang": "ko-KR", "sz": "3400", "b": "1"}),  # 넣은 조각째로
    ]


def test_korean_language_can_be_turned_off(monkeypatch):
    monkeypatch.setattr(pptx, "KOREAN_LANG", False)
    document = _english_title()
    document.apply_edits([Edit("Next steps", "Next steps 다음 단계")])
    assert runs(saved(document), 10, "Next steps") == [
        ("Next steps 다음 단계", {"lang": "en-US", "sz": "3400", "b": "1"})
    ]


# --- 넘침 경고 -------------------------------------------------------------------------------------


def test_overflow_warning_when_a_box_grows_a_lot():
    document = deck()
    (change,) = document.apply_edits(
        [
            Edit(
                "강변 대여소 거치대 20대 증설",
                "강변 대여소 거치대 20대 증설과 야간 조명 개선, 고장 신고 앱 개편을 함께 추진",
            )
        ]
    )
    assert "grew from 17 to 46 characters" in change.note
    assert "slide 10" in change.note


def test_no_overflow_warning_for_small_changes():
    (change,) = deck().apply_edits([Edit("다음 단계", "앞으로 할 일")])
    assert "grew" not in change.note
