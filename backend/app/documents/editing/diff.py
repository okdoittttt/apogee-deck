"""글자 바꾸기에서 "어디를 고칠지" 를 고르는 비교. 문서 형식(Word·PowerPoint)을 모른다.

``old_text`` → ``new_text`` 를 적용할 때 달라진 부분만 고쳐야 앞뒤 글자의 서식이 그대로 남는다. 다만 거의 다
바뀐 문장을 글자 단위로 맞추면 우연히 같은 글자만 남아 서식 조각이 이상하게 흩어지므로, 많이 다르면 통째로
바꾸되 서식이 다른 조각(굵은 말, 링크 글자 등)이 새 글자에 그대로 나오면 그 조각은 남긴다.

호출하는 쪽은 글자마다 **서식 열쇠**(같은 서식이면 같은 값)와 **고칠 수 없는 글자인지**만 넘긴다.
``docx.py`` 는 ``w:rPr`` 로, ``pptx.py`` 는 ``a:rPr`` 로 열쇠를 만든다.
"""

from collections.abc import Hashable, Sequence
from difflib import SequenceMatcher

WHOLE_REPLACE_RATIO = 0.5
"""원래 글자와 새 글자의 비슷한 정도(``SequenceMatcher.ratio``)가 이보다 낮으면 범위를 통째로 바꾼다.

거의 다 바뀐 문장을 글자 단위로 맞추면 우연히 같은 글자만 남아 run 조각이 이상하게 남기 때문이다.
"""

ANCHOR_MIN = 2
"""고쳐 쓰기에서 서식을 지킬 조각의 최소 글자 수 (공백 제외). 짧으면 우연히 같은 글자일 수 있다."""

Op = tuple[str, int, int, int, int]
"""고칠 부분 ``(종류, old 시작, old 끝, new 시작, new 끝)`` (``SequenceMatcher`` opcode 모양)."""


def find_all(text: str, value: str) -> list[int]:
    """``value`` 가 나오는 모든 위치 (겹치는 것 포함)."""
    found = []
    start = text.find(value)
    while start >= 0:
        found.append(start)
        start = text.find(value, start + 1)
    return found


def diff_ops(old: str, new: str, keys: Sequence[Hashable], walls: Sequence[bool]) -> list[Op]:
    """``old`` → ``new`` 로 바꿀 때 고칠 부분 (같은 부분 제외).

    많이 다르면 통째로 바꾼다 (글자 조각마다 서식이 흩어지지 않게). 다만 서식이 다른 조각이 새 글자에 그대로
    한 번 나오면 그 조각은 "같음" 으로 남겨 서식을 지킨다. 고칠 수 없는 글자가 있으면 그 글자를 지키도록
    글자 단위로 비교한다.

    Args:
        old: 바꿀 글자.
        new: 바꿔 넣을 글자.
        keys: ``old`` 글자마다의 서식 열쇠 (``len(old)`` 개).
        walls: ``old`` 글자마다 고칠 수 없는 글자인지 (``len(old)`` 개).

    Returns:
        고칠 부분, 앞에서부터.
    """
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    if matcher.ratio() < WHOLE_REPLACE_RATIO and not any(walls):
        anchors, _ = format_anchors(old, new, keys)
        ops: list[Op] = []
        i = j = 0
        for a, b, c, d in [*anchors, (len(old), len(old), len(new), len(new))]:
            if a > i or c > j:
                ops.append(("replace", i, a, j, c))
            i, j = b, d
        return ops
    return [op for op in matcher.get_opcodes() if op[0] != "equal"]


def format_anchors(
    old: str, new: str, keys: Sequence[Hashable]
) -> tuple[list[tuple[int, int, int, int]], int]:
    """통째로 바꿀 때 서식을 지킬 조각 ``(old 시작, 끝, new 시작, 끝)`` 과, 지키지 못한 조각 수.

    첫 글자와 서식이 다른 조각만 본다 (통째로 바꾸면 새 글자는 첫 글자의 서식을 따르므로). 조각 글자(앞뒤
    공백 제외)가 새 글자에 정확히 한 번 나오고 순서가 앞 조각 뒤면 지킨다.

    Args:
        old: 바꿀 글자.
        new: 바꿔 넣을 글자.
        keys: ``old`` 글자마다의 서식 열쇠.

    Returns:
        ``(지킬 조각들, 지키지 못한 조각 수)``.
    """
    if not keys:
        return [], 0
    pieces: list[tuple[Hashable, int, int]] = []  # (서식, 시작, 끝)
    for position, key in enumerate(keys):
        if pieces and pieces[-1][0] == key:
            pieces[-1] = (key, pieces[-1][1], position + 1)
        else:
            pieces.append((key, position, position + 1))
    base = pieces[0][0]
    anchors: list[tuple[int, int, int, int]] = []
    lost = 0
    after = 0
    for key, start, end in pieces:
        if key == base:
            continue
        text = old[start:end]
        core = text.strip()
        if len(core.replace(" ", "")) < ANCHOR_MIN:
            continue
        begin = start + text.index(core)
        found = new.find(core)
        if found < 0 or new.find(core, found + 1) >= 0 or found < after:
            lost += 1
            continue
        anchors.append((begin, begin + len(core), found, found + len(core)))
        after = found + len(core)
    return anchors, lost


def lost_formatting(old: str, new: str, keys: Sequence[Hashable], walls: Sequence[bool]) -> int:
    """통째로 바꾸는 고쳐 쓰기에서 서식을 지키지 못한 조각 수 (결과에 알리려고). 아니면 0.

    Args:
        old: 바꿀 글자.
        new: 바꿔 넣을 글자.
        keys: ``old`` 글자마다의 서식 열쇠.
        walls: ``old`` 글자마다 고칠 수 없는 글자인지.

    Returns:
        지키지 못한 서식 조각 수.
    """
    matcher = SequenceMatcher(None, old, new, autojunk=False)
    if matcher.ratio() >= WHOLE_REPLACE_RATIO or any(walls):
        return 0
    return format_anchors(old, new, keys)[1]
