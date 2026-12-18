"""옛 한글 형식(HWP 5.0, ``.hwp``) 파일을 HWPX 로 바꾼다.

HWP 바이너리는 직접 고치지 않는다. python-hwpx 의 변환기(순수 Python, Apache-2.0)로 HWPX 를 만들어 HWPX 편집기로
고치고, 수정본은 ``.hwpx`` 로 저장한다 (설계 ``works/hwpx/06-hwp-notes-format.md``).

변환한 파일이 한글에서 열리는지 python-hwpx 의 검사(``validate_editor_open_safety``)로 확인하고, 통과하지 못하면
고치지 않는다. 변환기가 한글이 거부하는 필드 종류를 만드는 경우를 시험 문서에서 봤다.
오류 메시지는 에이전트(LLM)에게 도구 결과로 그대로 전달되므로 영어로 쓴다.
"""

import logging
import warnings
from dataclasses import dataclass

from hwpx.errors import Hwp5Error
from hwpx.hwp5.package import convert, to_hwpx_bytes
from hwpx.tools.package_validator import validate_editor_open_safety

from app.documents.editing.text import EditError

logger = logging.getLogger(__name__)

_SAVE_AS_HWPX = (
    "Ask the user to open the file in Hangul, save it as HWPX (File > Save As > .hwpx) and "
    "attach that file instead."
)

_REFUSALS = {
    "hwp5-password": "This Hangul (HWP) document is password-protected, so it cannot be edited.",
    "hwp5-distribution": (
        "This Hangul (HWP) document is a distribution (read-only) document, so it cannot be edited."
    ),
    "hwp5-drm": "This Hangul (HWP) document is protected (DRM), so it cannot be edited.",
}
"""본문이 암호화된 문서: 한글에서 저장해도 풀리지 않으므로 HWPX 로 저장하라고 하지 않는다."""

_LOST_LABELS = {
    "master-page": "master pages",
    "shape-data": "some drawing data",
    "equation-caption": "equation captions",
    "memo-body": "memo contents",
    "track-changes": "tracked changes",
    "doc-history": "saved version history",
}
"""변환에서 빠진 것(``unconverted``) → 결과에 알릴 이름. 목록에 없는 것은 이름 그대로 쓴다."""


@dataclass(frozen=True)
class Converted:
    """HWP 를 바꾼 HWPX.

    Attributes:
        data: HWPX 파일 내용.
        lost: 변환에서 빠진 것 (영어 이름, 예: ``"master pages"``). 없으면 빈 튜플.
    """

    data: bytes
    lost: tuple[str, ...] = ()


def to_hwpx(data: bytes) -> Converted:
    """HWP 5.0 파일 내용을 HWPX 로 바꾼다.

    CPU 를 쓰는 동기 함수다. 이벤트 루프에서는 ``asyncio.to_thread`` 로 부른다.

    Args:
        data: ``.hwp`` 파일 내용.

    Returns:
        바꾼 HWPX 와 변환에서 빠진 것.

    Raises:
        EditError: 암호·배포용·DRM 문서, 손상된 파일, 너무 큰 파일, 지원하지 않는 판일 때, 또는 바꾼 파일이
            한글에서 열리지 않을 모양일 때.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            converted = convert(data)
    except Hwp5Error as exc:
        code = getattr(exc, "code", "")
        if code in _REFUSALS:
            raise EditError(_REFUSALS[code]) from exc
        if code == "hwp5-limit-exceeded":
            raise EditError(
                f"This Hangul (HWP) document is too large or complex to convert. {_SAVE_AS_HWPX}"
            ) from exc
        raise EditError(
            f"This Hangul (HWP) document could not be read (it may be damaged or saved by an "
            f"unsupported version). {_SAVE_AS_HWPX}"
        ) from exc
    report = converted.report
    if sum(report.damaged.values()):
        raise EditError(
            "This Hangul (HWP) document looks partly damaged, so converting it could lose "
            f"content. {_SAVE_AS_HWPX}"
        )
    hwpx = to_hwpx_bytes(converted.files)
    safety = validate_editor_open_safety(hwpx)
    if not safety.ok:
        logger.warning("HWP 변환 결과가 한글 열기 검사에 걸렸다: %s", safety.summary)
        raise EditError(
            "This Hangul (HWP) document could not be converted into a file that Hangul opens "
            f"safely. {_SAVE_AS_HWPX}"
        )
    lost = tuple(
        _LOST_LABELS.get(kind, kind.replace("-", " "))
        for kind, count in sorted(report.unconverted.items())
        if count
    )
    return Converted(hwpx, lost)
