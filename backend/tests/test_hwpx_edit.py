"""HWPX 보기·글자 수정 테스트 (설계 ``works/05.hwpx.md``).

시험 문서는 ``hwpx_fixture`` 로 코드에서 만든다. 모든 수정 결과는 우리 구조 검사(``check``)와 python-hwpx 의
"한글에서 열어도 안전한가" 검사를 통과해야 하고, 고친 구역 말고는 ZIP 항목이 바이트까지 같아야 한다.
"""

import io
import zipfile

import pytest
from hwpx.tools.package_validator import validate_editor_open_safety
from hwpx_fixture import HP, build, cell, p, r, section, simple, t, table
from lxml import etree

from app.documents.editing import hwpx, package
from app.documents.editing.hwpx import HwpxDocument, check_saved, hwpx_problems
from app.documents.editing.text import Edit, EditError

TAB = "<hp:tab/>"
BR = "<hp:lineBreak/>"


def open_doc(data: bytes) -> HwpxDocument:
    return HwpxDocument.from_bytes(data)


def saved(document: HwpxDocument) -> bytes:
    """저장하고, 구조 검사와 python-hwpx 검사를 통과하는지 본다."""
    data = document.to_bytes()
    assert document.check(data) == []
    report = validate_editor_open_safety(data)
    assert report.ok, report.summary
    return data


def edit(data: bytes, *edits: Edit) -> bytes:
    document = open_doc(data)
    document.apply_edits(list(edits))
    return saved(document)


def texts(data: bytes) -> list[str]:
    return [x.text for x in open_doc(data).paragraphs]


def section_root(data: bytes, name: str = "Contents/section0.xml") -> etree._Element:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return etree.fromstring(zf.read(name))


def runs_of(data: bytes, contains: str) -> list[tuple[str, str]]:
    """``contains`` 가 든 문단의 run 들 ``(글자, charPrIDRef)``. 표를 품은 문단은 건너뛴다."""
    for paragraph in section_root(data).iter(f"{{{HP}}}p"):
        if next(paragraph.iter(f"{{{HP}}}tbl"), None) is not None:
            continue
        own = [x for x in paragraph if x.tag == f"{{{HP}}}run"]
        joined = "".join("".join(x.itertext()) for x in own)
        if contains in joined:
            return [("".join(x.itertext()), x.get("charPrIDRef", "")) for x in own]
    raise AssertionError(contains)


# --- 열기 -----------------------------------------------------------------------------------------


def test_rejects_files_that_are_not_hwpx():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
    with pytest.raises(EditError, match="does not look like a Hangul"):
        open_doc(buffer.getvalue())
    with pytest.raises(EditError, match="damaged"):
        open_doc(b"not a zip")


def test_rejects_password_protected_documents():
    with pytest.raises(EditError, match="password"):
        open_doc(build(section(p(r(t("비밀")))), encrypted=True))


def test_sections_follow_the_spine_not_file_numbers():
    data = build(section(p(r(t("둘째 파일")))), section(p(r(t("첫째 파일")))), order=[1, 0])
    assert texts(data) == ["첫째 파일", "둘째 파일"]


# --- 보기 -----------------------------------------------------------------------------------------


def test_view_numbers_paragraphs_and_shows_table_paths():
    data = simple(
        p(r(t("제목")), style=2),
        p(r(t("본문 문장"))),
        p(r()),  # 빈 문단: 번호만 차지
        p(
            r(
                table(
                    [cell(0, 0, p(r(t("성명")))), cell(0, 1, p(r()), cols=2)],
                    [
                        cell(
                            1,
                            0,
                            p(r(table([cell(0, 0, p(r(t("안쪽")))), cell(0, 1, p(r(t("값"))))]))),
                            rows=2,
                        )
                    ],
                )
            )
        ),
    )
    view = open_doc(data).view(1, 50)
    assert view.text.splitlines() == [
        "[p1] (개요 1) 제목",
        "[p2] 본문 문장",
        "[p4] (표1 자리) ￼",
        "[p5] (표1 1행 1열) 성명",
        "[p6] (표1 1행 2~3열) (빈 칸)",
        "[p7] (표1 2~3행 1열) (표1 자리) ￼",
        "[p8] (표1 2~3행 1열 › 표1 1행 1열) 안쪽",
        "[p9] (표1 2~3행 1열 › 표1 1행 2열) 값",
    ]
    assert (view.first, view.last, view.total, view.shown) == (1, 9, 9, 8)


def test_view_puts_section_lines_and_headers_after_the_body():
    header = '<hp:ctrl><hp:header id="1" applyPageType="BOTH"><hp:subList>'
    header += p(r(t("머리글 글"))) + "</hp:subList></hp:header></hp:ctrl>"
    data = build(
        section(p(r(header + t("첫 구역")))),
        section(p(r(t("둘째 구역"))), p(r(table([cell(0, 0, p(r(t("칸"))))])))),
    )
    lines = open_doc(data).view(1, 50).text.splitlines()
    assert lines == [
        "=== 구역 1 ===",
        "[p1] 첫 구역",
        "",
        "=== 구역 2 ===",
        "[p2] 둘째 구역",
        "[p3] (표1 자리) ￼",
        "[p4] (표1 1행 1열) 칸",
        "",
        "=== 구역 1 ===",
        "[p5] (머리글 1) 머리글 글",
    ]


def test_view_pages_and_searches():
    data = simple(*[p(r(t(f"문단 {n}"))) for n in range(1, 6)])
    document = open_doc(data)
    page = document.view(2, 2)
    assert page.text.splitlines() == ["[p2] 문단 2", "[p3] 문단 3"]
    assert (page.first, page.last, page.total) == (2, 3, 5)
    found = document.view(1, 10, query="문단 4")
    assert found.text == "[p4] 문단 4"
    assert found.matches == 1


def test_inline_elements_are_shown_as_characters():
    data = simple(
        p(r(t(f"이름{TAB}홍길동{BR}둘째 줄<hp:nbSpace/>끝<hp:fwSpace/>!<hp:markpenBegin/>표시")))
    )
    assert texts(data) == ["이름\t홍길동⏎둘째 줄\u00a0끝\u3000!표시"]


def test_tracked_deleted_text_is_hidden_and_labelled():
    data = simple(
        p(
            r(
                t(
                    '변경<hp:deleteBegin Id="1" TcId="1"/> 지운<hp:deleteEnd Id="1" TcId="1"/>'
                    '<hp:insertBegin Id="2" TcId="2"/> 넣은<hp:insertEnd Id="2" TcId="2"/>'
                )
            )
        )
    )
    assert open_doc(data).view(1, 5).text == "[p1] (변경 추적 기록 있음) 변경 넣은"


# --- 글자 바꾸기 ------------------------------------------------------------------------------------


def test_replace_across_runs_keeps_each_runs_formatting():
    data = simple(p(r(t("매출은 ")), r(t("120억"), shape=1), r(t(" 원이다."))))
    result = edit(data, Edit("120억 원", "150억 원"))
    assert runs_of(result, "150") == [("매출은 ", "0"), ("150억", "1"), (" 원이다.", "0")]


def test_inserted_text_takes_the_formatting_of_the_text_before_it():
    data = simple(p(r(t("가")), r(t("나다"), shape=1)))
    result = edit(data, Edit("가나", "가XX나"))
    assert runs_of(result, "XX") == [("가XX", "0"), ("나다", "1")]


def test_whole_run_removed_and_empty_runs_cleaned_up():
    data = simple(p(r(t("앞 ")), r(t("굵게"), shape=1), r(t(" 뒤"))))
    result = edit(data, Edit("앞 굵게 뒤", "앞 뒤"))
    assert texts(result) == ["앞 뒤"]
    assert all(text for text, _ in runs_of(result, "앞 뒤"))


def test_tabs_and_line_breaks_survive_and_can_be_added():
    data = simple(p(r(t(f"이름{TAB}홍길동{BR}주소"))))
    result = edit(data, Edit("홍길동", "김철수"), Edit("주소", "주소\t서울⏎끝"))
    assert texts(result) == ["이름\t김철수⏎주소\t서울⏎끝"]
    root = section_root(result)
    assert len(list(root.iter(f"{{{HP}}}tab"))) == 2
    assert len(list(root.iter(f"{{{HP}}}lineBreak"))) == 2


def test_raw_newline_in_old_text_matches_a_line_break():
    data = simple(p(r(t(f"첫 줄{BR}둘째 줄"))))
    result = edit(data, Edit("첫 줄\n둘째", "첫 줄\n두 번째"))
    assert texts(result) == ["첫 줄⏎두 번째 줄"]


def test_new_paragraphs_cannot_be_made_with_newlines():
    data = simple(p(r(t("한 문단"))))
    with pytest.raises(EditError, match="insert_paragraph"):
        edit(data, Edit("한 문단", "첫 문단\n둘째 문단"))


def test_special_spaces_are_kept_as_elements():
    data = simple(p(r(t("가<hp:nbSpace/>나<hp:fwSpace/>다"))))
    result = edit(data, Edit("다", "라"), Edit("가", "가\u00a0새"))
    assert texts(result) == ["가\u00a0새\u00a0나\u3000라"]
    root = section_root(result)
    assert len(list(root.iter(f"{{{HP}}}nbSpace"))) == 2
    assert len(list(root.iter(f"{{{HP}}}fwSpace"))) == 1


def test_markpen_marks_stay_in_place():
    data = simple(p(r(t("앞<hp:markpenBegin/>강조<hp:markpenEnd/>뒤"))))
    result = edit(data, Edit("강조", "중요"))
    t_element = next(section_root(result).iter(f"{{{HP}}}t"))
    assert etree.tostring(t_element, encoding="unicode").count("markpen") == 2
    assert texts(result) == ["앞중요뒤"]


def test_replace_all_and_ambiguous_matches():
    data = simple(p(r(t("사과와 사과"))), p(r(t("사과나무"))))
    with pytest.raises(EditError, match="appears 3 times"):
        edit(data, Edit("사과", "배"))
    document = open_doc(data)
    changes = document.apply_edits([Edit("사과", "배", replace_all=True)])
    assert changes[0].count == 3
    assert changes[0].places == (1, 1, 2)
    assert texts(saved(document)) == ["배와 배", "배나무"]


def test_paragraph_limits_the_search():
    data = simple(p(r(t("같은 글"))), p(r(t("같은 글"))))
    result = edit(data, Edit("같은 글", "다른 글", paragraph="p2"))
    assert texts(result) == ["같은 글", "다른 글"]


def test_control_characters_and_objects_cannot_be_inserted():
    data = simple(p(r(t("글"))))
    with pytest.raises(EditError, match="control characters"):
        edit(data, Edit("글", "글\x07"))
    with pytest.raises(EditError, match="Objects cannot be added"):
        edit(data, Edit("글", "글￼"))


def test_other_ops_are_not_available_yet():
    data = simple(p(r(t("글"))))
    with pytest.raises(EditError, match="not available for Hangul"):
        edit(data, Edit(op="merge", paragraph="p1"))


def test_failed_edit_is_skipped_and_others_are_kept():
    data = simple(p(r(t("하나"))), p(r(t("둘"))))
    document = open_doc(data)
    changes, failures = document.apply_some(
        [Edit("하나", "일"), Edit("없는 글", "x"), Edit("둘", "이")]
    )
    assert [c.index for c in changes] == [1, 3]
    assert len(failures) == 1 and failures[0].index == 2
    assert texts(saved(document)) == ["일", "이"]


# --- 고칠 수 없는 자리 -----------------------------------------------------------------------------


def test_objects_are_walls():
    footnote = '<hp:ctrl><hp:footNote number="1"><hp:subList>' + p(r(t("주석")))
    footnote += "</hp:subList></hp:footNote></hp:ctrl>"
    data = simple(p(r(t("본문")), r(footnote), r(t(" 이어짐"))))
    assert texts(data) == ["본문￼ 이어짐", "주석"]  # 각주 글은 따로 (각주 1) 문단으로
    with pytest.raises(EditError, match="touches a table, picture, footnote"):
        edit(data, Edit("본문￼ 이어", "본문 이어"))
    result = edit(data, Edit("이어짐", "계속"))
    assert texts(result) == ["본문￼ 계속", "주석"]
    assert len(list(section_root(result).iter(f"{{{HP}}}footNote"))) == 1


def test_form_field_text_can_be_filled_but_not_crossed():
    begin = '<hp:ctrl><hp:fieldBegin id="7" type="CLICK_HERE" name="성명"/></hp:ctrl>'
    end = '<hp:ctrl><hp:fieldEnd beginIDRef="7"/></hp:ctrl>'
    data = simple(p(r(t("성명: ")), r(begin), r(t("홍길동")), r(end), r(t(" 님"))))
    result = edit(data, Edit("홍길동", "김철수"))
    assert texts(result) == ["성명: 김철수 님"]
    with pytest.raises(EditError, match="crosses the edge of a form"):
        edit(data, Edit("홍길동 님", "김철수 씨"))


def test_paragraph_holding_a_table_is_not_edited_but_its_cells_are():
    data = simple(p(r(t("표 앞 글")), r(table([cell(0, 0, p(r(t("칸 글"))))]))))
    with pytest.raises(EditError, match="holds a table"):
        edit(data, Edit("표 앞 글", "다른 글"))
    result = edit(data, Edit("칸 글", "새 칸 글"))
    assert texts(result) == ["표 앞 글￼", "새 칸 글"]


def test_tracked_paragraphs_are_not_edited():
    data = simple(p(r(t('가<hp:insertBegin Id="1" TcId="1"/>나<hp:insertEnd Id="1" TcId="1"/>'))))
    with pytest.raises(EditError, match="tracked changes"):
        edit(data, Edit("가나", "다라"))


# --- 빈 문단 채우기 --------------------------------------------------------------------------------


def test_fill_an_empty_table_cell():
    data = simple(p(r(table([cell(0, 0, p(r(t("성명")))), cell(0, 1, p(r(shape=1)))]))))
    result = edit(data, Edit("", "홍길동", paragraph="p3"))
    assert texts(result) == ["￼", "성명", "홍길동"]
    assert runs_of(result, "홍길동") == [("홍길동", "1")]


def test_fill_refuses_a_paragraph_with_text():
    data = simple(p(r(t("이미 있음"))))
    with pytest.raises(EditError, match="is not empty"):
        edit(data, Edit("", "새 글", paragraph="p1"))


# --- 줄 배치 캐시 ---------------------------------------------------------------------------------


def test_only_edited_paragraphs_lose_their_layout_cache():
    data = simple(
        p(r(t("고칠 문단")), cache=True),
        p(r(t("그대로 둘 문단")), cache=True),
        p(r(table([cell(0, 0, p(r(t("칸 글")), cache=True))])), cache=True),
    )
    result = edit(data, Edit("고칠 문단", "고친 문단"), Edit("칸 글", "칸 새 글"))
    root = section_root(result)
    body = [x for x in root if x.tag == f"{{{HP}}}p"]
    has_cache = [x.find(f"{{{HP}}}linesegarray") is not None for x in body]
    assert has_cache == [False, True, True]  # 표를 담은 문단의 캐시는 남는다
    inner = next(root.iter(f"{{{HP}}}subList")).find(f"{{{HP}}}p")
    assert inner.find(f"{{{HP}}}linesegarray") is None


def test_section_settings_in_the_first_run_are_kept():
    data = simple(p(r(t("첫 문단"))), p(r(t("둘째"))))
    result = edit(data, Edit("첫 문단", "바뀐 첫 문단"))
    first = next(x for x in section_root(result) if x.tag == f"{{{HP}}}p")
    run = first.find(f"{{{HP}}}run")
    assert run[0].tag == f"{{{HP}}}secPr"
    assert texts(result)[0] == "바뀐 첫 문단"


# --- 저장 -----------------------------------------------------------------------------------------


def test_only_edited_sections_change_and_mimetype_stays_first():
    data = build(section(p(r(t("하나")))), section(p(r(t("둘")))))
    result = edit(data, Edit("둘", "이"))
    before = {i.filename: d for i, d in package.read_entries(data, "test")}
    after = package.read_entries(result, "test")
    assert after[0][0].filename == "mimetype"
    assert after[0][0].compress_type == zipfile.ZIP_STORED
    changed = [i.filename for i, d in after if before[i.filename] != d]
    assert changed == ["Contents/section1.xml"]
    assert [i.filename for i, _ in after] == list(before)


def test_rigid_table_growth_is_reported():
    data = simple(p(r(table([cell(0, 0, p(r(t("짧은 글"))))], inline=True))))
    document = open_doc(data)
    [change] = document.apply_edits([Edit("짧은 글", "아주 " * 20 + "긴 글")])
    assert "cannot break across pages" in change.note
    plain = simple(p(r(table([cell(0, 0, p(r(t("짧은 글"))))]))))
    [change] = open_doc(plain).apply_edits([Edit("짧은 글", "아주 " * 20 + "긴 글")])
    assert "cannot break" not in change.note


# --- 구조 검사 ------------------------------------------------------------------------------------


def _rezip(data: bytes, changes: dict[str, bytes], first: str | None = None) -> bytes:
    entries = package.read_entries(data, "test")
    if first is not None:
        entries.sort(key=lambda e: e[0].filename != first)
    return package.write_entries(entries, changed=changes)


def test_structure_check_finds_known_problems():
    data = simple(p(r(t("글"))))
    assert hwpx_problems(package.read_entries(data, "test")) == set()
    moved = _rezip(data, {}, first="version.xml")
    assert "mimetype is not the first entry" in check_saved(data, moved)
    broken = section(
        p(r(t("글"))),
        p(r('<hp:ctrl><hp:fieldBegin id="3" type="HYPERLINK"/></hp:ctrl>')),
        p(r(table([cell(0, 0)]))),
        p(r(t("범위 밖"), shape=9)),
    )
    problems = check_saved(data, _rezip(data, {"Contents/section0.xml": broken.encode()}))
    assert problems == [
        "Contents/section0.xml field '3' has unmatched begin and end",
        "Contents/section0.xml has a cell, header or note with no paragraph",
        "Contents/section0.xml has a run with charPrIDRef 9 outside header.xml",
    ]


def test_structure_check_ignores_problems_the_original_had():
    odd = section(p(r(t("글"), shape=9)))
    data = build(odd)
    document = open_doc(data)
    document.apply_edits([Edit("글", "새 글")])
    assert document.check(document.to_bytes()) == []


def test_temporary_marker_left_in_a_section_is_a_problem():
    data = simple(p(r(t("글"))))
    xml = section(p(r(t("글")))).replace("<hp:p ", '<hp:p okdoit-paragraph="1" ', 1)
    problems = check_saved(data, _rezip(data, {"Contents/section0.xml": xml.encode()}))
    assert problems == ["Contents/section0.xml still has a temporary editing attribute (okdoit-…)"]


def test_ops_list():
    assert hwpx.HWPX_OPS == (
        "replace",
        "fill_cell",
        "format",
        "insert_paragraph",
        "delete_paragraph",
        "move_paragraph",
        "insert_row",
        "delete_row",
    )
