"""HWPX 각주·미주·글상자·캡션 글 고치기, HWP 변환 테스트.

설계 ``works/hwpx/06-hwp-notes-format.md``. 모든 결과는 우리 구조 검사와 python-hwpx 검사를 통과해야 한다
(``test_hwpx_edit.saved``).
"""

import pytest
from hwpx_fixture import cell, p, r, simple, t, table, to_hwp
from test_hwpx_edit import edit, open_doc

from app.documents.editing import hwp
from app.documents.editing.hwpx import HwpxDocument
from app.documents.editing.text import Edit, EditError
from app.documents.editing.versions import units_of


def located(data: bytes) -> list[tuple[str | None, str]]:
    return [(x.location, x.text) for x in open_doc(data).paragraphs]


def note(kind: str, *paragraphs: str) -> str:
    """각주(``footNote``)·미주(``endNote``) 컨트롤 XML. 첫 문단 앞에 자동 번호가 붙는다."""
    return (
        f'<hp:ctrl><hp:{kind} number="1"><hp:subList>{"".join(paragraphs)}</hp:subList>'
        f"</hp:{kind}></hp:ctrl>"
    )


_SHAPE_PARTS = (
    '<hp:offset x="0" y="0"/><hp:orgSz width="8000" height="4000"/>'
    '<hp:curSz width="8000" height="4000"/><hp:flip horizontal="0" vertical="0"/>'
    '<hp:rotationInfo angle="0" centerX="4000" centerY="2000" rotateimage="1"/>'
    "<hp:renderingInfo>"
    '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    '<hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
    "</hp:renderingInfo>"
)
_SHAPE_TAIL = (
    '<hc:pt0 x="0" y="0"/><hc:pt1 x="8000" y="0"/><hc:pt2 x="8000" y="4000"/>'
    '<hc:pt3 x="0" y="4000"/>'
    '<hp:sz width="8000" widthRelTo="ABSOLUTE" height="4000" heightRelTo="ABSOLUTE" protect="0"/>'
    '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" '
    'holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" '
    'vertOffset="0" horzOffset="0"/>'
)


def text_box(*paragraphs: str) -> str:
    """글자를 품은 사각형 도형 (글상자)과 캡션. 한글이 여는 데 필요한 자식을 갖춘다."""
    return (
        f'<hp:rect id="5" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" ratio="0">'
        f"{_SHAPE_PARTS}"
        '<hp:drawText lastWidth="8000" name="" editable="0"><hp:subList>'
        f"{''.join(paragraphs)}</hp:subList></hp:drawText>"
        f"{_SHAPE_TAIL}"
        '<hp:caption side="BOTTOM"><hp:subList>'
        f"{p(r(t('그림 1. 구성')))}</hp:subList></hp:caption></hp:rect>"
    )


NUMBER = '<hp:ctrl><hp:autoNum num="1" numType="FOOTNOTE"/></hp:ctrl>'

# --- 각주·미주·글상자·캡션 --------------------------------------------------------------------------


def test_notes_and_text_boxes_are_shown_after_their_paragraph():
    data = simple(
        p(r(t("근거 법령")), r(note("footNote", p(r(NUMBER + t(" 농업법 제3조"))))), r(t(" 참고"))),
        p(r(t("다음 문단")), r(note("endNote", p(r(t("미주 글")))))),
        p(r(text_box(p(r(t("상자 안 글")))))),
    )
    assert located(data) == [
        (None, "근거 법령￼ 참고"),
        ("각주 1", "￼ 농업법 제3조"),
        (None, "다음 문단￼"),
        ("미주 1", "미주 글"),
        (None, "￼"),
        ("글상자 1", "상자 안 글"),
        ("캡션 1", "그림 1. 구성"),
    ]
    view = open_doc(data).view(1, 20).text
    assert "[p1] (각주 1 자리) 근거 법령￼ 참고\n[p2] (각주 1) ￼ 농업법 제3조" in view


def test_note_and_text_box_text_can_be_edited():
    data = simple(
        p(r(t("본문")), r(note("footNote", p(r(NUMBER + t(" 농업법 제3조")))))),
        p(r(text_box(p(r(t("상자 안 글")))))),
    )
    result = edit(
        data,
        Edit("제3조", "제5조"),
        Edit("상자 안 글", "바뀐 상자 글"),
        Edit("구성", "구성도"),
        Edit(op="insert_paragraph", paragraph="p2", new_text="둘째 각주 문단"),
    )
    assert [x for x in located(result) if x[0]] == [
        ("각주 1", "￼ 농업법 제5조"),
        ("각주 1", "둘째 각주 문단"),
        ("글상자 1", "바뀐 상자 글"),
        ("캡션 1", "그림 1. 구성도"),
    ]
    # 각주 번호(자동 번호)는 고칠 수 없는 자리로 남는다.
    with pytest.raises(EditError, match="touches a table, picture, footnote"):
        edit(data, Edit("￼ 농업", "농업"))


def test_table_caption_and_note_inside_a_cell():
    tbl = table([cell(0, 0, p(r(t("칸")), r(note("footNote", p(r(t("칸 각주")))))))])
    tbl = tbl.replace(
        "</hp:tbl>",
        f'<hp:caption side="TOP"><hp:subList>{p(r(t("[표 1] 예산")))}</hp:subList></hp:caption>'
        "</hp:tbl>",
    )
    data = simple(p(r(t("앞"))), p(r(tbl)))
    assert located(data)[1:] == [
        (None, "￼"),
        ("표1 1행 1열", "칸￼"),
        ("각주 1", "칸 각주"),
        ("캡션 1", "[표 1] 예산"),
    ]
    assert located(edit(data, Edit("예산", "예산 현황")))[-1] == ("캡션 1", "[표 1] 예산 현황")


# --- HWP ------------------------------------------------------------------------------------------

HWPX = simple(p(r(t("사업 개요"))), p(r(table([cell(0, 0, p(r(t("담당과"))))]))))


def test_hwp_converts_to_the_same_paragraphs():
    converted = hwp.to_hwpx(to_hwp(HWPX))
    document = HwpxDocument.from_bytes(converted.data)
    assert [(x.location, x.text) for x in document.paragraphs] == [
        (None, "사업 개요"),
        (None, "￼"),
        ("표1 1행 1열", "담당과"),
    ]
    assert converted.lost == ()


def test_hwp_units_compare_like_hwpx():
    units, unit = units_of("hwp", to_hwp(HWPX))
    assert unit == "paragraph"
    assert [(u.label, u.text) for u in units] == [
        ("p1", "사업 개요"),
        ("p2", "￼"),
        ("p3", "담당과"),
    ]


def test_unreadable_hwp_is_refused():
    with pytest.raises(EditError, match="could not be read"):
        hwp.to_hwpx(b"\xd0\xcf\x11\xe0 not really a compound file" * 20)
