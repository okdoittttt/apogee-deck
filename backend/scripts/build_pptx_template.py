"""PPTX 생성의 기본 템플릿(``deck-default.pptx``)을 만든다.

설계: ``works/pptx/15-create.md`` §3, ``works/pptx/16-advanced.md`` §3 (6단계 다듬기). 만든 파일은 저장소에 넣고, 앱은 이 파일을 사용자 템플릿과 똑같이 읽는다
(``app/documents/editing/pptx_create.py`` 의 템플릿 분석). 이 스크립트는 처음 뼈대용이다. 디자인을
PowerPoint·Keynote 로 다듬었다면 파일만 바꾸고 이 스크립트는 다시 돌리지 않는다.

실행::

    uv run python scripts/build_pptx_template.py

같은 입력이면 같은 바이트를 만든다 (ZIP 날짜 고정).
"""

import zipfile
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app/documents/editing/assets/deck-default.pptx"

NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)
DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "application/vnd.openxmlformats-officedocument."

INCH = 914400
SLIDE_W, SLIDE_H = 12192000, 6858000

FONT_LATIN = "Arial"
FONT_KOREAN = "맑은 고딕"

COLORS = {
    "dk1": "1F2937",  # 본문 글자 (짙은 회색)
    "lt1": "FFFFFF",
    "dk2": "1E3A5F",  # 짙은 남색 (제목, 표지 바탕)
    "lt2": "EEF2F6",
    "accent1": "0F766E",  # 청록 (강조, 표 머리 행)
    "accent2": "EA580C",  # 주황
    "accent3": "2563EB",
    "accent4": "7C3AED",
    "accent5": "64748B",
    "accent6": "CA8A04",
    "hlink": "2563EB",
    "folHlink": "7C3AED",
}


def emu(inches: float) -> int:
    """인치를 EMU 로."""
    return round(inches * INCH)


def xfrm(x: float, y: float, w: float, h: float) -> str:
    """위치·크기 (인치)."""
    return (
        f'<a:xfrm><a:off x="{emu(x)}" y="{emu(y)}"/><a:ext cx="{emu(w)}" cy="{emu(h)}"/></a:xfrm>'
    )


def rels(items: list[tuple[str, str]]) -> str:
    """관계 파일. ``items`` 는 ``(종류, 대상)``, rId 는 1부터."""
    body = "".join(
        f'<Relationship Id="rId{i}" Type="{kind if "://" in kind else REL + kind}" '
        f'Target="{target}"/>'
        for i, (kind, target) in enumerate(items, 1)
    )
    return f'{DECL}<Relationships xmlns="{PKG_REL}">{body}</Relationships>'


TREE_HEAD = (
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
    '<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/>'
    '<a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
)


def run_props(size: int | None = None, color: str | None = None, bold: bool = False) -> str:
    """``a:defRPr`` (글꼴 크기는 pt)."""
    attrs = (f' sz="{size * 100}"' if size else "") + (' b="1"' if bold else "")
    fill = f'<a:solidFill><a:schemeClr val="{color}"/></a:solidFill>' if color else ""
    return f"<a:defRPr{attrs}>{fill}</a:defRPr>"


def placeholder(
    shape_id: int,
    name: str,
    ph: str,
    *,
    geometry: str = "",
    body_pr: str = "<a:bodyPr/>",
    lst_style: str = "",
    prompt: str = "",
) -> str:
    """자리표시자 도형. ``geometry`` 가 비면 마스터의 위치를 물려받는다."""
    sp_pr = f"<p:spPr>{geometry}</p:spPr>" if geometry else "<p:spPr/>"
    text = (
        f'<a:p><a:r><a:rPr lang="ko-KR" altLang="en-US"/><a:t>{prompt}</a:t></a:r></a:p>'
        if prompt
        else '<a:p><a:endParaRPr lang="ko-KR" altLang="en-US"/></a:p>'
    )
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvSpPr><a:spLocks '
        f'noGrp="1"/></p:cNvSpPr><p:nvPr>{ph}</p:nvPr></p:nvSpPr>{sp_pr}<p:txBody>{body_pr}'
        f"<a:lstStyle>{lst_style}</a:lstStyle>{text}</p:txBody></p:sp>"
    )


def bar(shape_id: int, x: float, y: float, w: float, h: float, color: str) -> str:
    """꾸밈 막대 (글자 없는 사각형)."""
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="강조 막대"/><p:cNvSpPr/><p:nvPr '
        f'userDrawn="1"/></p:nvSpPr><p:spPr>{xfrm(x, y, w, h)}<a:prstGeom prst="rect">'
        f'<a:avLst/></a:prstGeom><a:solidFill><a:schemeClr val="{color}"/></a:solidFill>'
        "<a:ln><a:noFill/></a:ln></p:spPr></p:sp>"
    )


def deco(
    shape_id: int,
    x: float,
    y: float,
    w: float,
    h: float,
    color: str,
    geometry: str = "rect",
    name: str = "꾸밈",
) -> str:
    """레이아웃의 꾸밈 도형 (글자 없음, 테마 색)."""
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvSpPr/><p:nvPr '
        f'userDrawn="1"/></p:nvSpPr><p:spPr>{xfrm(x, y, w, h)}<a:prstGeom prst="{geometry}">'
        f'<a:avLst/></a:prstGeom><a:solidFill><a:schemeClr val="{color}"/></a:solidFill>'
        "<a:ln><a:noFill/></a:ln></p:spPr></p:sp>"
    )


def slide_number(shape_id: int) -> str:
    """슬라이드 번호 자리표시자 (위치·서식은 마스터에서 물려받는다)."""
    return placeholder(
        shape_id, "슬라이드 번호 개체 틀", '<p:ph type="sldNum" sz="quarter" idx="4"/>'
    ).replace(
        '<a:p><a:endParaRPr lang="ko-KR" altLang="en-US"/></a:p>',
        '<a:p><a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr '
        'lang="ko-KR" altLang="en-US"/><a:t>‹#›</a:t></a:fld><a:endParaRPr lang="ko-KR" '
        'altLang="en-US"/></a:p>',
    )


def level(n: int, size: int, *, bullet: str | None, color: str = "tx1") -> str:
    """본문 글머리 수준 하나 (``a:lvlNpPr``)."""
    mar = 0.3 + 0.35 * (n - 1)
    if bullet is None:
        bu = "<a:buNone/>"
        indent = ""
    else:
        bu = (
            '<a:buClr><a:schemeClr val="accent1"/></a:buClr>'
            f'<a:buFont typeface="Arial"/><a:buChar char="{bullet}"/>'
        )
        indent = f' marL="{emu(mar)}" indent="{-emu(0.3)}"'
    return (
        f'<a:lvl{n}pPr{indent} algn="l" defTabSz="{emu(0.5)}"><a:lnSpc><a:spcPct val="100000"/>'
        f'</a:lnSpc><a:spcBef><a:spcPts val="{600 if n == 1 else 300}"/></a:spcBef>{bu}'
        f'<a:defRPr sz="{size * 100}" kern="1200"><a:solidFill><a:schemeClr val="{color}"/>'
        '</a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/>'
        f'<a:cs typeface="+mn-cs"/></a:defRPr></a:lvl{n}pPr>'
    )


# --- 테마 ------------------------------------------------------------------------------------------


def theme(name: str) -> str:
    """테마 (색·글꼴·서식). 서식 목록은 PowerPoint 가 요구하는 최소 3개씩."""
    colors = "".join(
        f'<a:{key}><a:srgbClr val="{value}"/></a:{key}>' for key, value in COLORS.items()
    )
    font = (
        f'<a:latin typeface="{FONT_LATIN}"/><a:ea typeface="{FONT_KOREAN}"/><a:cs typeface=""/>'
        f'<a:font script="Hang" typeface="{FONT_KOREAN}"/>'
    )
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    line = (
        '<a:ln w="{w}" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:schemeClr val="phClr"/>'
        '</a:solidFill><a:prstDash val="solid"/><a:miter lim="800000"/></a:ln>'
    )
    return (
        f'{DECL}<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        f'name="{name}"><a:themeElements><a:clrScheme name="{name}">{colors}</a:clrScheme>'
        f'<a:fontScheme name="{name}"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}'
        f'</a:minorFont></a:fontScheme><a:fmtScheme name="{name}"><a:fillStyleLst>{fill * 3}'
        f"</a:fillStyleLst><a:lnStyleLst>"
        + "".join(line.format(w=w) for w in (6350, 12700, 19050))
        + "</a:lnStyleLst><a:effectStyleLst>"
        + "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3
        + f"</a:effectStyleLst><a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme>"
        "</a:themeElements><a:objectDefaults/><a:extraClrSchemeLst/></a:theme>"
    )


# --- 슬라이드 마스터 -------------------------------------------------------------------------------

CLR_MAP = (
    '<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" '
    'accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
    'folHlink="folHlink"/>'
)

TITLE_BOX = xfrm(0.6, 0.35, 12.13, 1.1)
BODY_BOX = xfrm(0.6, 1.8, 12.13, 4.95)


def master(layout_count: int) -> str:
    """슬라이드 마스터: 제목·본문·번호 자리표시자, 제목 밑 강조 막대, 글자 서식."""
    tree = (
        placeholder(
            2,
            "제목 개체 틀 1",
            '<p:ph type="title"/>',
            geometry=TITLE_BOX + '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>',
            body_pr='<a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" '
            'bIns="45720" rtlCol="0" anchor="b"><a:normAutofit/></a:bodyPr>',
            prompt="마스터 제목 스타일 편집",
        )
        + placeholder(
            3,
            "텍스트 개체 틀 2",
            '<p:ph type="body" idx="1"/>',
            geometry=BODY_BOX + '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>',
            body_pr='<a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" '
            'bIns="45720" rtlCol="0"><a:normAutofit/></a:bodyPr>',
            prompt="마스터 텍스트 스타일을 편집합니다",
        )
        + placeholder(
            4,
            "슬라이드 번호 개체 틀 3",
            '<p:ph type="sldNum" sz="quarter" idx="4"/>',
            geometry=xfrm(11.73, 6.95, 1.0, 0.4)
            + '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>',
            body_pr='<a:bodyPr vert="horz" lIns="91440" tIns="45720" rIns="91440" '
            'bIns="45720" rtlCol="0" anchor="ctr"/>',
            lst_style='<a:lvl1pPr algn="r">' + run_props(11, "accent5") + "</a:lvl1pPr>",
        ).replace(
            '<a:p><a:endParaRPr lang="ko-KR" altLang="en-US"/></a:p>',
            '<a:p><a:fld id="{B6F15528-21DE-4FAA-801E-634DDDAF4B2B}" type="slidenum"><a:rPr '
            'lang="ko-KR" altLang="en-US"/><a:t>‹#›</a:t></a:fld><a:endParaRPr lang="ko-KR" '
            'altLang="en-US"/></a:p>',
        )
        + bar(5, 0.7, 1.5, 0.9, 0.06, "accent1")
    )
    title_style = (
        f'<a:titleStyle><a:lvl1pPr algn="l" defTabSz="{emu(0.5)}" rtl="0" eaLnBrk="1" '
        'latinLnBrk="0" hangingPunct="1"><a:lnSpc><a:spcPct val="100000"/></a:lnSpc>'
        '<a:spcBef><a:spcPct val="0"/></a:spcBef><a:buNone/><a:defRPr sz="3200" b="1" '
        'kern="1200"><a:solidFill><a:schemeClr val="tx2"/></a:solidFill><a:latin '
        'typeface="+mj-lt"/><a:ea typeface="+mj-ea"/><a:cs typeface="+mj-cs"/></a:defRPr>'
        "</a:lvl1pPr></a:titleStyle>"
    )
    body_style = (
        "<a:bodyStyle>"
        + level(1, 20, bullet="•")
        + level(2, 18, bullet="–")
        + level(3, 16, bullet="•")
        + level(4, 14, bullet="–")
        + level(5, 14, bullet="•")
        + "</a:bodyStyle>"
    )
    other_style = (
        '<a:otherStyle><a:defPPr><a:defRPr lang="ko-KR"/></a:defPPr><a:lvl1pPr marL="0" '
        f'algn="l" defTabSz="{emu(0.5)}"><a:defRPr sz="1800" kern="1200"><a:solidFill>'
        '<a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea '
        'typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr></a:otherStyle>'
    )
    ids = "".join(
        f'<p:sldLayoutId id="{2147483649 + i}" r:id="rId{i + 1}"/>' for i in range(layout_count)
    )
    return (
        f'{DECL}<p:sldMaster {NS}><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr '
        f'val="bg1"/></p:bgRef></p:bg><p:spTree>{TREE_HEAD}{tree}</p:spTree></p:cSld>'
        f"{CLR_MAP}<p:sldLayoutIdLst>{ids}</p:sldLayoutIdLst><p:txStyles>{title_style}"
        f"{body_style}{other_style}</p:txStyles></p:sldMaster>"
    )


# --- 레이아웃 -------------------------------------------------------------------------------------


def layout(name: str, kind: str, shapes: str, *, background: str = "", own: bool = False) -> str:
    """슬라이드 레이아웃. ``own`` 이면 마스터의 꾸밈(강조 막대·번호)을 쓰지 않는다."""
    bg = (
        f'<p:bg><p:bgPr><a:solidFill><a:schemeClr val="{background}"/></a:solidFill>'
        "<a:effectLst/></p:bgPr></p:bg>"
        if background
        else ""
    )
    show = ' showMasterSp="0"' if own else ""
    return (
        f'{DECL}<p:sldLayout {NS} type="{kind}" preserve="1"{show}><p:cSld name="{name}">{bg}'
        f"<p:spTree>{TREE_HEAD}{shapes}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/>"
        "</p:clrMapOvr></p:sldLayout>"
    )


def centered(size: int, color: str, *, bold: bool = False, align: str = "l") -> str:
    """제목·부제 자리표시자의 글자 서식 (글머리 없음)."""
    return (
        f'<a:lvl1pPr marL="0" indent="0" algn="{align}"><a:buNone/>'
        + run_props(size, color, bold)
        + "</a:lvl1pPr>"
    )


def layouts() -> list[tuple[str, str]]:
    """``(파일 이름, XML)`` 6개: 표지, 구역 머리글, 제목 및 내용, 비교, 제목만, 끝맺음."""
    cover = layout(
        "표지",
        "title",
        placeholder(
            2,
            "제목 1",
            '<p:ph type="ctrTitle"/>',
            geometry=xfrm(0.9, 2.2, 8.6, 1.7),
            body_pr='<a:bodyPr anchor="b"><a:normAutofit/></a:bodyPr>',
            lst_style=centered(40, "bg1", bold=True),
            prompt="제목을 입력하십시오",
        )
        + placeholder(
            3,
            "부제목 2",
            '<p:ph type="subTitle" idx="1"/>',
            geometry=xfrm(0.9, 4.2, 8.6, 1.1),
            body_pr="<a:bodyPr><a:normAutofit/></a:bodyPr>",
            lst_style=centered(20, "bg2"),
            prompt="부제목을 입력하십시오",
        )
        + bar(4, 1.0, 4.05, 1.2, 0.06, "accent1")
        + deco(5, 10.3, 0.0, 3.6, 7.5, "accent1", "parallelogram", "사선 띠")
        + deco(6, 9.75, 0.0, 0.45, 7.5, "accent2", "parallelogram", "사선 줄"),
        background="tx2",
        own=True,
    )
    section = layout(
        "구역 머리글",
        "secHead",
        placeholder(
            2,
            "제목 1",
            '<p:ph type="title"/>',
            geometry=xfrm(0.9, 2.3, 11.5, 1.6),
            body_pr='<a:bodyPr anchor="b"><a:normAutofit/></a:bodyPr>',
            lst_style=centered(36, "bg1", bold=True),
            prompt="구역 제목",
        )
        + placeholder(
            3,
            "텍스트 개체 틀 2",
            '<p:ph type="body" idx="1"/>',
            geometry=xfrm(0.9, 4.1, 11.5, 1.0),
            body_pr="<a:bodyPr><a:normAutofit/></a:bodyPr>",
            lst_style=centered(18, "bg1"),
            prompt="구역 설명",
        ),
        background="accent1",
        own=True,
    )
    content = layout(
        "제목 및 내용",
        "obj",
        placeholder(2, "제목 1", '<p:ph type="title"/>', prompt="제목")
        + placeholder(3, "내용 개체 틀 2", '<p:ph idx="1"/>', prompt="내용")
        + slide_number(4),
    )
    half = 5.9
    right = 0.6 + half + 0.33
    compare = layout(
        "비교",
        "twoTxTwoObj",
        placeholder(2, "제목 1", '<p:ph type="title"/>', prompt="제목")
        + placeholder(
            3,
            "텍스트 개체 틀 2",
            '<p:ph type="body" idx="1"/>',
            geometry=xfrm(0.6, 1.8, half, 0.6),
            body_pr='<a:bodyPr anchor="b"><a:normAutofit/></a:bodyPr>',
            lst_style=centered(20, "accent1", bold=True),
            prompt="왼쪽 소제목",
        )
        + placeholder(
            4,
            "내용 개체 틀 3",
            '<p:ph sz="half" idx="2"/>',
            geometry=xfrm(0.6, 2.5, half, 4.25),
            body_pr="<a:bodyPr><a:normAutofit/></a:bodyPr>",
            lst_style=(
                '<a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr>'
                '<a:lvl2pPr><a:defRPr sz="1600"/></a:lvl2pPr>'
            ),
            prompt="왼쪽 내용",
        )
        + placeholder(
            5,
            "텍스트 개체 틀 4",
            '<p:ph type="body" sz="quarter" idx="3"/>',
            geometry=xfrm(right, 1.8, half, 0.6),
            body_pr='<a:bodyPr anchor="b"><a:normAutofit/></a:bodyPr>',
            lst_style=centered(20, "accent1", bold=True),
            prompt="오른쪽 소제목",
        )
        + placeholder(
            6,
            "내용 개체 틀 5",
            '<p:ph sz="quarter" idx="4"/>',
            geometry=xfrm(right, 2.5, half, 4.25),
            body_pr="<a:bodyPr><a:normAutofit/></a:bodyPr>",
            lst_style=(
                '<a:lvl1pPr><a:defRPr sz="1800"/></a:lvl1pPr>'
                '<a:lvl2pPr><a:defRPr sz="1600"/></a:lvl2pPr>'
            ),
            prompt="오른쪽 내용",
        )
        + slide_number(7),
    )
    title_only = layout(
        "제목만",
        "titleOnly",
        placeholder(2, "제목 1", '<p:ph type="title"/>', prompt="제목") + slide_number(3),
    )
    closing = layout(
        "끝맺음",
        "title",
        placeholder(
            2,
            "제목 1",
            '<p:ph type="ctrTitle"/>',
            geometry=xfrm(0.9, 2.4, 11.5, 1.5),
            body_pr='<a:bodyPr anchor="b"><a:normAutofit/></a:bodyPr>',
            lst_style=centered(40, "bg1", bold=True, align="ctr"),
            prompt="감사합니다",
        )
        + placeholder(
            3,
            "부제목 2",
            '<p:ph type="subTitle" idx="1"/>',
            geometry=xfrm(0.9, 4.1, 11.5, 1.0),
            body_pr="<a:bodyPr><a:normAutofit/></a:bodyPr>",
            lst_style=centered(20, "bg2", align="ctr"),
            prompt="연락처·질문",
        )
        + deco(4, 0.0, 6.85, 13.333, 0.06, "accent2", name="아래 줄")
        + deco(5, 0.0, 6.91, 13.333, 0.59, "accent1", name="아래 띠"),
        background="tx2",
        own=True,
    )
    return [
        (f"slideLayout{i}.xml", xml)
        for i, xml in enumerate([cover, section, content, compare, title_only, closing], 1)
    ]


# --- 노트 마스터 ----------------------------------------------------------------------------------


def notes_master() -> str:
    """노트 마스터: 슬라이드 그림 + 노트 글자."""
    tree = (
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="슬라이드 이미지 개체 틀 1"/><p:cNvSpPr><a:spLocks '
        'noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr><p:nvPr><p:ph type="sldImg" '
        f'idx="2"/></p:nvPr></p:nvSpPr><p:spPr>{xfrm(0.375, 0.75, 6.75, 3.797)}<a:prstGeom '
        'prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln w="12700"><a:solidFill>'
        '<a:prstClr val="black"/></a:solidFill></a:ln></p:spPr></p:sp>'
        + placeholder(
            3,
            "슬라이드 노트 개체 틀 2",
            '<p:ph type="body" sz="quarter" idx="3"/>',
            geometry=xfrm(0.75, 4.8, 6.0, 4.5) + '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>',
            prompt="마스터 텍스트 스타일을 편집합니다",
        )
    )
    style = (
        '<p:notesStyle><a:lvl1pPr marL="0" algn="l" defTabSz="914400"><a:defRPr sz="1200" '
        'kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin '
        'typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr>'
        "</a:lvl1pPr></p:notesStyle>"
    )
    return (
        f'{DECL}<p:notesMaster {NS}><p:cSld><p:bg><p:bgRef idx="1001"><a:schemeClr '
        f'val="bg1"/></p:bgRef></p:bg><p:spTree>{TREE_HEAD}{tree}</p:spTree></p:cSld>'
        f"{CLR_MAP}{style}</p:notesMaster>"
    )


# --- 패키지 ---------------------------------------------------------------------------------------


def presentation() -> str:
    """``presentation.xml`` (슬라이드 없음)."""
    levels = "".join(
        f'<a:lvl{n}pPr marL="{(n - 1) * 457200}" algn="l" defTabSz="{emu(0.5)}" rtl="0" '
        'eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200">'
        '<a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/>'
        f'<a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl{n}pPr>'
        for n in range(1, 10)
    )
    return (
        f'{DECL}<p:presentation {NS} saveSubsetFonts="1"><p:sldMasterIdLst><p:sldMasterId '
        'id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:notesMasterIdLst><p:notesMasterId '
        f'r:id="rId2"/></p:notesMasterIdLst><p:sldIdLst/><p:sldSz cx="{SLIDE_W}" '
        f'cy="{SLIDE_H}"/><p:notesSz cx="6858000" cy="9144000"/><p:defaultTextStyle><a:defPPr>'
        f'<a:defRPr lang="ko-KR"/></a:defPPr>{levels}</p:defaultTextStyle></p:presentation>'
    )


def package() -> list[tuple[str, str]]:
    """ZIP 항목 ``(이름, 내용)`` 을 쓸 순서대로."""
    items = layouts()
    overrides = [
        ("/ppt/presentation.xml", "presentationml.presentation.main+xml"),
        ("/ppt/slideMasters/slideMaster1.xml", "presentationml.slideMaster+xml"),
        *((f"/ppt/slideLayouts/{name}", "presentationml.slideLayout+xml") for name, _ in items),
        ("/ppt/notesMasters/notesMaster1.xml", "presentationml.notesMaster+xml"),
        ("/ppt/theme/theme1.xml", "theme+xml"),
        ("/ppt/theme/theme2.xml", "theme+xml"),
        ("/ppt/presProps.xml", "presentationml.presProps+xml"),
        ("/ppt/viewProps.xml", "presentationml.viewProps+xml"),
        ("/ppt/tableStyles.xml", "presentationml.tableStyles+xml"),
        ("/docProps/app.xml", "extended-properties+xml"),
    ]
    types = (
        f'{DECL}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
        'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(
            f'<Override PartName="{name}" ContentType="{CT}{value}"/>' for name, value in overrides
        )
        + '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-'
        'package.core-properties+xml"/></Types>'
    )
    core = (
        f'{DECL}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
        'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/'
        'XMLSchema-instance"><dc:title>okdoit 기본 템플릿</dc:title><dc:creator>okdoit'
        "</dc:creator></cp:coreProperties>"
    )
    app = (
        f'{DECL}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
        'extended-properties"><Application>okdoit</Application></Properties>'
    )
    pres_props = f"{DECL}<p:presentationPr {NS}/>"
    view_props = (
        f'{DECL}<p:viewPr {NS}><p:normalViewPr><p:restoredLeft sz="15620"/><p:restoredTop '
        'sz="94660"/></p:normalViewPr><p:gridSpacing cx="76200" cy="76200"/></p:viewPr>'
    )
    table_styles = (
        f'{DECL}<a:tblStyleLst xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'def="{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}"/>'
    )
    entries = [
        ("[Content_Types].xml", types),
        (
            "_rels/.rels",
            rels(
                [
                    ("officeDocument", "ppt/presentation.xml"),
                    (
                        (
                            "http://schemas.openxmlformats.org/package/2006/relationships/metadata/"
                            "core-properties"
                        ),
                        "docProps/core.xml",
                    ),
                    ("extended-properties", "docProps/app.xml"),
                ]
            ),
        ),
        ("docProps/core.xml", core),
        ("docProps/app.xml", app),
        ("ppt/presentation.xml", presentation()),
        (
            "ppt/_rels/presentation.xml.rels",
            rels(
                [
                    ("slideMaster", "slideMasters/slideMaster1.xml"),
                    ("notesMaster", "notesMasters/notesMaster1.xml"),
                    ("theme", "theme/theme1.xml"),
                    ("presProps", "presProps.xml"),
                    ("viewProps", "viewProps.xml"),
                    ("tableStyles", "tableStyles.xml"),
                ]
            ),
        ),
        ("ppt/slideMasters/slideMaster1.xml", master(len(items))),
        (
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            rels(
                [("slideLayout", f"../slideLayouts/{name}") for name, _ in items]
                + [("theme", "../theme/theme1.xml")]
            ),
        ),
    ]
    for name, xml in items:
        entries.append((f"ppt/slideLayouts/{name}", xml))
        entries.append(
            (
                f"ppt/slideLayouts/_rels/{name}.rels",
                rels([("slideMaster", "../slideMasters/slideMaster1.xml")]),
            )
        )
    entries += [
        ("ppt/notesMasters/notesMaster1.xml", notes_master()),
        (
            "ppt/notesMasters/_rels/notesMaster1.xml.rels",
            rels([("theme", "../theme/theme2.xml")]),
        ),
        ("ppt/theme/theme1.xml", theme("okdoit 기본")),
        ("ppt/theme/theme2.xml", theme("okdoit 노트")),
        ("ppt/presProps.xml", pres_props),
        ("ppt/viewProps.xml", view_props),
        ("ppt/tableStyles.xml", table_styles),
    ]
    return entries


def main() -> None:
    """템플릿 파일을 쓴다."""
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in package():
            info = zipfile.ZipInfo(name, date_time=(2026, 12, 8, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content.encode("utf-8"))
    print(f"wrote {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
