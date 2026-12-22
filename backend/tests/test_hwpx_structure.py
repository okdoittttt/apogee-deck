"""HWPX 구조 수정 테스트: 이름표 옆 칸 채우기, 문단 넣기·지우기·옮기기, 표 행 넣기·지우기.

설계 ``works/hwpx/05-structure.md``. 모든 결과는 우리 구조 검사와 python-hwpx 검사를 통과해야 한다
(``test_hwpx_edit.saved``).
"""

import pytest
from hwpx_fixture import HP, cell, p, r, simple, t, table
from test_hwpx_edit import edit, open_doc, saved, section_root, texts

from app.documents.editing.text import Edit, EditError


def located(data: bytes) -> list[tuple[str | None, str]]:
    """문단마다 ``(위치, 글자)``."""
    return [(x.location, x.text) for x in open_doc(data).paragraphs]


def body(data: bytes) -> list[str]:
    """표 칸이 아닌 본문 문단의 글자."""
    return [x.text for x in open_doc(data).paragraphs if x.location is None]


def cells_of(data: bytes) -> list[tuple[int, int, int, int, str]]:
    """첫 표의 칸마다 ``(행, 열, 합친 행 수, 합친 열 수, 글자)``, XML 순서대로."""
    found = []
    tbl = next(section_root(data).iter(f"{{{HP}}}tbl"))
    for tc in tbl.iter(f"{{{HP}}}tc"):
        address = tc.find(f"{{{HP}}}cellAddr")
        span = tc.find(f"{{{HP}}}cellSpan")
        text = "".join(tc.find(f"{{{HP}}}subList").itertext())
        found.append(
            (
                int(address.get("rowAddr")),
                int(address.get("colAddr")),
                int(span.get("rowSpan")),
                int(span.get("colSpan")),
                text,
            )
        )
    return found


def first_table(data: bytes):
    return next(section_root(data).iter(f"{{{HP}}}tbl"))


# --- 이름표 옆 칸 채우기 --------------------------------------------------------------------------

FORM = simple(
    p(r(t("신청서"))),
    p(
        r(
            table(
                [cell(0, 0, p(r(t("성  명 :")))), cell(0, 1, p(r()))],
                [cell(1, 0, p(r(t("연락처")))), cell(1, 1, p(r(t("010-0000-0000"))))],
                [cell(2, 0, p(r(t("주소"))), cols=2)],
                [cell(3, 0, p(r()), cols=2)],
            )
        )
    ),
)


def test_fill_cell_writes_right_of_the_label_ignoring_spaces_and_colon():
    result = edit(FORM, Edit(op="fill_cell", target="성명", new_text="홍길동"))
    assert ("표1 1행 2열", "홍길동") in located(result)


def test_fill_cell_replaces_an_old_value():
    document = open_doc(FORM)
    (change,) = document.apply_edits(
        [Edit(op="fill_cell", target="연락처", new_text="010-1234-5678")]
    )
    assert change.kind == "fill_cell"
    assert "replaced its old value '010-0000-0000'" in change.note
    assert ("표1 2행 2열", "010-1234-5678") in located(saved(document))


def test_fill_cell_uses_the_cell_below_when_nothing_is_right():
    result = edit(FORM, Edit(op="fill_cell", target="주소", new_text="세종시"))
    assert ("표1 4행 1~2열", "세종시") in located(result)


def test_fill_cell_refuses_unknown_and_ambiguous_labels():
    with pytest.raises(EditError, match="no table cell"):
        edit(FORM, Edit(op="fill_cell", target="생년월일", new_text="x"))
    twice = simple(
        p(r(table([cell(0, 0, p(r(t("성명")))), cell(0, 1, p(r()))]))),
        p(r(table([cell(0, 0, p(r(t("성명")))), cell(0, 1, p(r()))]))),
    )
    with pytest.raises(EditError, match=r"2 cells have the label '성명': p2 \(표1 1행 1열\)"):
        edit(twice, Edit(op="fill_cell", target="성명", new_text="홍길동"))
    # 표의 아무 문단으로 좁힌다 (둘째 표를 품은 문단 p4).
    result = edit(twice, Edit(op="fill_cell", target="성명", new_text="홍길동", paragraph="p4"))
    assert [x for x in located(result) if x[1] == "홍길동"] == [("표2 1행 2열", "홍길동")]


def test_fill_cell_needs_a_target_and_a_value():
    with pytest.raises(EditError, match="target is required"):
        edit(FORM, Edit(op="fill_cell", new_text="x"))
    with pytest.raises(EditError, match="cannot be empty"):
        edit(FORM, Edit(op="fill_cell", target="성명"))


# --- 문단 넣기 ------------------------------------------------------------------------------------


def styled(text: str, para: int, style: int, shape: int) -> str:
    """문단 모양 번호(``paraPrIDRef``)를 바꾼 문단."""
    return p(r(t(text), shape=shape), style=style).replace(
        'paraPrIDRef="0"', f'paraPrIDRef="{para}"'
    )


def test_insert_paragraph_copies_the_neighbours_look():
    data = simple(p(r(t("제목"))), styled("  ○ 첫 항목", 5, 2, 3), p(r(t("끝"))))
    result = edit(data, Edit(op="insert_paragraph", paragraph="p2", new_text="  ○ 둘\n  ○ 셋"))
    assert body(result) == ["제목", "  ○ 첫 항목", "  ○ 둘", "  ○ 셋", "끝"]
    paragraphs = list(section_root(result).iter(f"{{{HP}}}p"))
    for new in paragraphs[2:4]:
        assert new.get("paraPrIDRef") == "5" and new.get("styleIDRef") == "2"
        assert new.find(f"{{{HP}}}run").get("charPrIDRef") == "3"
        assert new.find(f"{{{HP}}}linesegarray") is None


def test_insert_before_and_labels_keep_their_start_numbers():
    data = simple(p(r(t("하나"))), p(r(t("둘"))), p(r(t("셋"))))
    result = edit(
        data,
        Edit(op="insert_paragraph", paragraph="p2", position="before", new_text="새"),
        Edit("셋", "삼", paragraph="p3"),  # 넣은 뒤에도 p3 는 처음의 셋째 문단
        Edit(op="delete_paragraph", paragraph="p2"),
    )
    assert body(result) == ["하나", "새", "삼"]


def test_insert_follows_a_written_neighbour_when_the_reference_is_empty():
    data = simple(p(r(t("제목"))), styled("  - 항목", 7, 0, 2), p(r(shape=0)))
    edit_result = edit(data, Edit(op="insert_paragraph", paragraph="p3", new_text="  - 새 항목"))
    new = list(section_root(edit_result).iter(f"{{{HP}}}p"))[3]
    assert new.get("paraPrIDRef") == "7"
    assert new.find(f"{{{HP}}}run").get("charPrIDRef") == "2"


def test_insert_refusals():
    data = simple(p(r(t("첫"))), p(r(t("둘"))))
    with pytest.raises(EditError, match="page settings"):
        edit(data, Edit(op="insert_paragraph", paragraph="p1", position="before", new_text="x"))
    with pytest.raises(EditError, match="cannot be empty"):
        edit(data, Edit(op="insert_paragraph", paragraph="p2", new_text="가\n\n "))
    with pytest.raises(EditError, match="control characters"):
        edit(data, Edit(op="insert_paragraph", paragraph="p2", new_text="가\x07"))
    with pytest.raises(EditError, match='position must be "after" or "before"'):
        edit(data, Edit(op="insert_paragraph", paragraph="p2", position="below", new_text="x"))


def test_insert_into_a_table_cell():
    data = simple(p(r(table([cell(0, 0, p(r(t("가"))))]))))
    result = edit(data, Edit(op="insert_paragraph", paragraph="p2", new_text="나"))
    assert located(result)[1:] == [("표1 1행 1열", "가"), ("표1 1행 1열", "나")]


# --- 문단 지우기 ----------------------------------------------------------------------------------


def test_delete_paragraph_and_later_references():
    data = simple(p(r(t("하나"))), p(r(t("둘"))), p(r(t("셋"))))
    document = open_doc(data)
    changes, failures = document.apply_some(
        [
            Edit(op="delete_paragraph", paragraph="p2"),
            Edit("둘", "이", paragraph="p2"),
            Edit("셋", "삼", paragraph="p3"),
        ]
    )
    assert [c.index for c in changes] == [1, 3]
    assert "removed by an earlier edit" in str(failures[0])
    assert texts(saved(document)) == ["하나", "삼"]


def test_deleting_the_last_paragraph_of_a_cell_only_clears_it():
    data = simple(p(r(table([cell(0, 0, p(r(t("값"))))]))))
    document = open_doc(data)
    (change,) = document.apply_edits([Edit(op="delete_paragraph", paragraph="p2")])
    assert "empty paragraph stays" in change.note
    assert located(saved(document))[1] == ("표1 1행 1열", "")


def test_delete_refusals():
    data = simple(p(r(t("첫"))), p(r(table([cell(0, 0, p(r(t("칸"))))]))))
    with pytest.raises(EditError, match="page settings"):
        edit(data, Edit(op="delete_paragraph", paragraph="p1"))
    with pytest.raises(EditError, match="holds 표1"):
        edit(data, Edit(op="delete_paragraph", paragraph="p2"))
    with_object = simple(p(r(t("첫"))), p(r(t("앞") + "<hp:pic/>" + t("뒤"))))
    with pytest.raises(EditError, match="picture, footnote or other object"):
        edit(with_object, Edit(op="delete_paragraph", paragraph="p2"))


def test_delete_refuses_a_field_that_continues_elsewhere():
    begin = '<hp:ctrl><hp:fieldBegin id="7" type="CLICK_HERE"/></hp:ctrl>'
    end = '<hp:ctrl><hp:fieldEnd beginIDRef="7"/></hp:ctrl>'
    data = simple(p(r(t("첫"))), p(r(begin + t("가"))), p(r(t("나") + end)))
    with pytest.raises(EditError, match="continues into another paragraph"):
        edit(data, Edit(op="delete_paragraph", paragraph="p2"))


# --- 문단 옮기기 ----------------------------------------------------------------------------------


def test_move_paragraph_before_and_after():
    data = simple(p(r(t("하나"))), p(r(t("둘"))), p(r(t("셋"))), p(r(t("넷"))))
    result = edit(data, Edit(op="move_paragraph", paragraph="p4", target="p2", position="before"))
    assert body(result) == ["하나", "넷", "둘", "셋"]
    result = edit(data, Edit(op="move_paragraph", paragraph="p2", target="p4"))
    assert body(result) == ["하나", "셋", "넷", "둘"]


def test_move_a_paragraph_with_its_table():
    data = simple(p(r(t("하나"))), p(r(table([cell(0, 0, p(r(t("칸"))))]))), p(r(t("셋"))))
    document = open_doc(data)
    (change,) = document.apply_edits([Edit(op="move_paragraph", paragraph="p2", target="p4")])
    assert "with 표1" in change.note
    assert [x for _, x in located(saved(document))] == ["하나", "셋", "￼", "칸"]


def test_move_refusals():
    data = simple(p(r(t("하나"))), p(r(table([cell(0, 0, p(r(t("칸"))))]))), p(r(t("셋"))))
    with pytest.raises(EditError, match="inside the table held by p2"):
        edit(data, Edit(op="move_paragraph", paragraph="p2", target="p3"))
    with pytest.raises(EditError, match="only paragraph of its table cell"):
        edit(data, Edit(op="move_paragraph", paragraph="p3", target="p4"))
    with pytest.raises(EditError, match="nothing can be moved before it"):
        edit(data, Edit(op="move_paragraph", paragraph="p4", target="p1", position="before"))
    with pytest.raises(EditError, match="page settings"):
        edit(data, Edit(op="move_paragraph", paragraph="p1", target="p4"))
    with pytest.raises(EditError, match="different paragraph"):
        edit(data, Edit(op="move_paragraph", paragraph="p4", target="p4"))


# --- 표 행 넣기 -----------------------------------------------------------------------------------

GRID = simple(
    p(
        r(
            table(
                [cell(0, 0, p(r(t("이름"), shape=1))), cell(0, 1, p(r(t("전화"), shape=1)))],
                [cell(1, 0, p(r(t("김")))), cell(1, 1, p(r(t("1111"))))],
                [cell(2, 0, p(r(t("이")))), cell(2, 1, p(r(t("2222"))))],
            )
        )
    )
)


def test_insert_row_after_and_before():
    result = edit(GRID, Edit(op="insert_row", paragraph="p4", cells=["박", "3333"]))
    assert cells_of(result) == [
        (0, 0, 1, 1, "이름"),
        (0, 1, 1, 1, "전화"),
        (1, 0, 1, 1, "김"),
        (1, 1, 1, 1, "1111"),
        (2, 0, 1, 1, "박"),
        (2, 1, 1, 1, "3333"),
        (3, 0, 1, 1, "이"),
        (3, 1, 1, 1, "2222"),
    ]
    tbl = first_table(result)
    assert tbl.get("rowCnt") == "4"
    assert tbl.find(f"{{{HP}}}sz").get("height") == "3000"
    result = edit(GRID, Edit(op="insert_row", paragraph="p4", position="before", cells=["박", ""]))
    assert [c[4] for c in cells_of(result)][2:4] == ["박", ""]


def test_new_row_after_the_header_takes_the_data_row_look():
    header = simple(
        p(
            r(
                table(
                    [
                        cell(0, 0, p(r(t("이름"), shape=1))).replace(
                            "<hp:tc ", '<hp:tc header="1" '
                        ),
                        cell(0, 1, p(r(t("전화"), shape=1))).replace(
                            "<hp:tc ", '<hp:tc header="1" '
                        ),
                    ],
                    [cell(1, 0, p(r(t("김"), shape=2))), cell(1, 1, p(r(t("1111"), shape=2)))],
                )
            )
        )
    )
    result = edit(header, Edit(op="insert_row", paragraph="p2", cells=["박", "3333"]))
    tbl = first_table(result)
    new_row = tbl.findall(f"{{{HP}}}tr")[1]
    for tc in new_row.findall(f"{{{HP}}}tc"):
        assert tc.get("header") is None
        assert tc.find(f".//{{{HP}}}run").get("charPrIDRef") == "2"


def test_insert_row_inside_a_vertically_merged_cell_extends_it():
    data = simple(
        p(
            r(
                table(
                    [cell(0, 0, p(r(t("구분"))), rows=2), cell(0, 1, p(r(t("가"))))],
                    [cell(1, 1, p(r(t("나"))))],
                    [cell(2, 0, p(r(t("합계")))), cell(2, 1, p(r(t("다"))))],
                )
            )
        )
    )
    document = open_doc(data)
    (change,) = document.apply_edits([Edit(op="insert_row", paragraph="p3", cells=["새"])])
    assert "made one row taller" in change.note
    result = saved(document)
    assert cells_of(result) == [
        (0, 0, 3, 1, "구분"),
        (0, 1, 1, 1, "가"),
        (1, 1, 1, 1, "새"),
        (2, 1, 1, 1, "나"),
        (3, 0, 1, 1, "합계"),
        (3, 1, 1, 1, "다"),
    ]
    merged = next(first_table(result).iter(f"{{{HP}}}tc"))
    assert merged.find(f"{{{HP}}}cellSz").get("height") == "2000"


def test_insert_row_at_the_end_of_a_merged_cell():
    data = simple(
        p(
            r(
                table(
                    [cell(0, 0, p(r(t("조성비"))), rows=2), cell(0, 1, p(r(t("가"))))],
                    [cell(1, 1, p(r(t("나"))))],
                    [cell(2, 0, p(r(t("합계")))), cell(2, 1, p(r(t("다"))))],
                )
            )
        )
    )
    # 값이 모자라면 왼쪽 열로 밀려 들어가지 않게 거절하고, 새 행이 합친 칸 밖이라고 알린다.
    with pytest.raises(EditError, match="merged cell '조성비' ends just above"):
        edit(data, Edit(op="insert_row", paragraph="p4", cells=["새"]))
    document = open_doc(data)
    (change,) = document.apply_edits([Edit(op="insert_row", paragraph="p4", cells=["", "새"])])
    assert "was not extended" in change.note
    assert cells_of(saved(document))[:5] == [
        (0, 0, 2, 1, "조성비"),
        (0, 1, 1, 1, "가"),
        (1, 1, 1, 1, "나"),
        (2, 0, 1, 1, ""),
        (2, 1, 1, 1, "새"),
    ]


def test_insert_row_refusals():
    with pytest.raises(EditError, match="cells must list"):
        edit(GRID, Edit(op="insert_row", paragraph="p4", cells=[" "]))
    with pytest.raises(
        EditError, match="the new row has 2 cells: column 1 '이름' | column 2 '전화'"
    ):
        edit(GRID, Edit(op="insert_row", paragraph="p4", cells=["a", "b", "c"]))
    with pytest.raises(EditError, match="cells has 1 values, but the new row has 2 cells"):
        edit(GRID, Edit(op="insert_row", paragraph="p4", cells=["a"]))
    with pytest.raises(EditError, match="not in a table cell"):
        edit(GRID, Edit(op="insert_row", paragraph="p1", cells=["a"]))
    broken = simple(p(r(table([cell(0, 0, p(r(t("가"))))], [cell(5, 0, p(r(t("나"))))]))))
    with pytest.raises(EditError, match="do not match its rows"):
        edit(broken, Edit(op="insert_row", paragraph="p2", cells=["a"]))


def test_insert_row_warns_for_tables_that_cannot_break():
    data = simple(p(r(table([cell(0, 0, p(r(t("가"))))], inline=True))))
    (change,) = open_doc(data).apply_edits([Edit(op="insert_row", paragraph="p2", cells=["나"])])
    assert "cannot break across pages" in change.note


# --- 표 행 지우기 ---------------------------------------------------------------------------------


def test_delete_row_shifts_the_rows_below():
    document = open_doc(GRID)
    (change,) = document.apply_edits([Edit(op="delete_row", paragraph="p5")])
    assert change.note == "deleted table row 표1 2행: '김 | 1111'"
    result = saved(document)
    assert cells_of(result) == [
        (0, 0, 1, 1, "이름"),
        (0, 1, 1, 1, "전화"),
        (1, 0, 1, 1, "이"),
        (1, 1, 1, 1, "2222"),
    ]
    assert first_table(result).get("rowCnt") == "2"


def test_delete_row_shrinks_and_moves_merged_cells():
    data = simple(
        p(
            r(
                table(
                    [cell(0, 0, p(r(t("구분"))), rows=2), cell(0, 1, p(r(t("가"))))],
                    [cell(1, 1, p(r(t("나"))))],
                    [cell(2, 0, p(r(t("합계")))), cell(2, 1, p(r(t("다"))))],
                )
            )
        )
    )
    # 위에서 합친 칸이 걸친 행을 지우면 합친 칸이 줄어든다.
    assert cells_of(edit(data, Edit(op="delete_row", paragraph="p4"))) == [
        (0, 0, 1, 1, "구분"),
        (0, 1, 1, 1, "가"),
        (1, 0, 1, 1, "합계"),
        (1, 1, 1, 1, "다"),
    ]
    # 합친 칸이 시작하는 행을 지우면 그 칸은 다음 행으로 옮겨 남는다.
    assert cells_of(edit(data, Edit(op="delete_row", paragraph="p3"))) == [
        (0, 0, 1, 1, "구분"),
        (0, 1, 1, 1, "나"),
        (1, 0, 1, 1, "합계"),
        (1, 1, 1, 1, "다"),
    ]
    with pytest.raises(EditError, match="merged across rows 1~2"):
        edit(data, Edit(op="delete_row", paragraph="p2"))


def test_delete_the_only_row_is_refused():
    data = simple(p(r(table([cell(0, 0, p(r(t("가"))))]))))
    with pytest.raises(EditError, match="only row of its table"):
        edit(data, Edit(op="delete_row", paragraph="p2"))


def test_failed_structure_edit_is_rolled_back_and_marks_removed():
    data = simple(p(r(t("하나"))), p(r(t("둘"))))
    document = open_doc(data)
    changes, failures = document.apply_some(
        [
            Edit(op="insert_paragraph", paragraph="p2", new_text="셋"),
            Edit(op="delete_paragraph", paragraph="p1"),
            Edit("둘", "이", paragraph="p2"),
        ]
    )
    assert [c.index for c in changes] == [1, 3]
    assert len(failures) == 1
    result = saved(document)  # 임시 번호 속성이 남으면 구조 검사가 잡는다
    assert texts(result) == ["하나", "이", "셋"]
