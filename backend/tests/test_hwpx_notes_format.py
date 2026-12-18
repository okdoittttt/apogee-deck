"""옛 한글(HWP) 변환 테스트.

설계 ``works/hwpx/06-hwp-notes-format.md``. 모든 결과는 우리 구조 검사와 python-hwpx 검사를 통과해야 한다
(``test_hwpx_edit.saved``).
"""

import pytest
from hwpx_fixture import cell, p, r, simple, t, table, to_hwp

from app.documents.editing import hwp
from app.documents.editing.hwpx import HwpxDocument
from app.documents.editing.text import EditError
from app.documents.editing.versions import units_of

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
