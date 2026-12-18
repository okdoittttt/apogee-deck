"""시험용 HWPX 를 코드로 만든다.

실제 한글 저장본과 같은 뼈대(``mimetype`` 첫 항목·무압축, ``version.xml``, ``content.hpf`` 의 ``spine``,
``header.xml`` 의 스타일·글자 모양 목록, 구역 첫 문단의 ``hp:secPr``)에 테스트마다 본문 XML 조각을 넣는다.
줄 배치 캐시·탭·필드·중첩 표처럼 손에 있는 한글 문서에 없는 모양을 시험하려고 쓴다.
"""

import io
import warnings
import zipfile

HP = "http://www.hancom.co.kr/hwpml/2011/paragraph"
HS = "http://www.hancom.co.kr/hwpml/2011/section"
HH = "http://www.hancom.co.kr/hwpml/2011/head"

_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
_NS = (
    f'xmlns:hp="{HP}" xmlns:hs="{HS}" xmlns:hh="{HH}" '
    'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
    'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph"'
)

STYLES = ("바탕글", "본문", "개요 1")
"""스타일 목록 (``styleIDRef`` 0, 1, 2)."""
CHAR_SHAPES = 4
"""글자 모양 수 (``charPrIDRef`` 0~3. 1 은 굵게라고 본다)."""

SEC_PR = (
    '<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" '
    'tabStopVal="4000" tabStopUnit="HWPUNIT" outlineShapeIDRef="0" memoShapeIDRef="0" '
    'textVerticalWidthHead="0" masterPageCnt="0">'
    '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
    '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
    '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" '
    'border="SHOW_ALL" fill="SHOW_ALL" hideFirstPageNum="0" hideFirstEmptyLine="0" '
    'showLineNumber="0"/>'
    '<hp:pagePr landscape="WIDELY" width="59528" height="84188" gutterType="LEFT_ONLY">'
    '<hp:margin header="3543" footer="3543" gutter="0" left="5669" right="5669" top="3543" '
    'bottom="3543"/></hp:pagePr></hp:secPr>'
)
"""구역 설정. 구역 첫 문단의 첫 run 에 둔다."""


def p(*runs: str, style: int = 0, cache: bool = False) -> str:
    """문단 XML. ``cache`` 면 줄 배치 캐시(두 줄, 둘째 줄은 셋째 글자부터)를 붙인다."""
    lineseg = (
        '<hp:linesegarray><hp:lineseg textpos="0" vertpos="0" vertsize="1000" textheight="1000" '
        'baseline="850" spacing="600" horzpos="0" horzsize="42520" flags="393216"/>'
        '<hp:lineseg textpos="2" vertpos="1600" vertsize="1000" textheight="1000" '
        'baseline="850" spacing="600" horzpos="0" horzsize="42520" flags="393216"/>'
        "</hp:linesegarray>"
        if cache
        else ""
    )
    return (
        f'<hp:p id="0" paraPrIDRef="0" styleIDRef="{style}" pageBreak="0" columnBreak="0" '
        f'merged="0">{"".join(runs)}{lineseg}</hp:p>'
    )


def r(content: str = "", shape: int = 0) -> str:
    """``hp:run`` XML. ``content`` 는 run 안에 그대로 들어간다 (``t()`` 나 표·컨트롤)."""
    return f'<hp:run charPrIDRef="{shape}">{content}</hp:run>'


def t(text: str) -> str:
    """글자 요소. 이미 XML 인 조각(``<hp:tab/>`` 등)을 섞어도 된다."""
    return f"<hp:t>{text}</hp:t>"


def cell(row: int, col: int, *paragraphs: str, rows: int = 1, cols: int = 1) -> str:
    """표 칸 XML (칸 주소는 0부터)."""
    return (
        '<hp:tc borderFillIDRef="1"><hp:subList vertAlign="CENTER">'
        f"{''.join(paragraphs)}</hp:subList>"
        f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
        f'<hp:cellSpan colSpan="{cols}" rowSpan="{rows}"/>'
        '<hp:cellSz width="1000" height="1000"/>'
        '<hp:cellMargin left="510" right="510" top="141" bottom="141"/></hp:tc>'
    )


def table(*rows: list[str], inline: bool = False, page_break: str = "CELL") -> str:
    """표 XML. ``rows`` 는 행마다 칸 XML 목록."""
    body = "".join(f"<hp:tr>{''.join(cells)}</hp:tr>" for cells in rows)
    count = max((len(cells) for cells in rows), default=0)
    return (
        f'<hp:tbl id="1" rowCnt="{len(rows)}" colCnt="{count}" pageBreak="{page_break}">'
        '<hp:sz width="10000" height="2000"/>'
        f'<hp:pos treatAsChar="{1 if inline else 0}"/>'
        '<hp:outMargin left="283" right="283" top="283" bottom="283"/>'
        f'<hp:inMargin left="510" right="510" top="141" bottom="141"/>{body}</hp:tbl>'
    )


def section(*paragraphs: str) -> str:
    """구역 XML. 첫 문단의 첫 run 앞에 구역 설정을 넣는다."""
    body = "".join(paragraphs)
    marker = '<hp:run charPrIDRef="'
    at = body.find(marker)
    if at >= 0:
        close = body.index(">", at) + 1
        body = body[:close] + SEC_PR + body[close:]
    return f"{_DECL}<hs:sec {_NS}>{body}</hs:sec>"


def header(sections: int) -> str:
    styles = "".join(
        f'<hh:style id="{i}" type="PARA" name="{name}" paraPrIDRef="0" charPrIDRef="0"/>'
        for i, name in enumerate(STYLES)
    )
    shapes = "".join(
        f'<hh:charPr id="{i}" height="1000">{"<hh:bold/>" if i == 1 else ""}</hh:charPr>'
        for i in range(CHAR_SHAPES)
    )
    return (
        f'{_DECL}<hh:head {_NS} version="1.5" secCnt="{sections}"><hh:refList>'
        f'<hh:charProperties itemCnt="{CHAR_SHAPES}">{shapes}</hh:charProperties>'
        f'<hh:styles itemCnt="{len(STYLES)}">{styles}</hh:styles>'
        "</hh:refList></hh:head>"
    )


def build(*sections: str, encrypted: bool = False, order: list[int] | None = None) -> bytes:
    """구역 XML 들로 HWPX 파일을 만든다.

    Args:
        *sections: ``section()`` 으로 만든 구역 XML. ``Contents/section0.xml`` 부터 차례로 둔다.
        encrypted: ``manifest.xml`` 에 암호 정보를 넣을지.
        order: ``spine`` 에 둘 구역 순서 (파일 번호). 없으면 파일 번호 순서.
    """
    names = [f"section{i}" for i in range(len(sections))]
    spine = [names[i] for i in (order if order is not None else range(len(sections)))]
    items = "".join(
        f'<opf:item id="{n}" href="Contents/{n}.xml" media-type="application/xml"/>' for n in names
    )
    hpf = (
        f'{_DECL}<opf:package xmlns:opf="http://www.idpf.org/2007/opf/" version="" id="">'
        "<opf:metadata><opf:title>시험</opf:title></opf:metadata><opf:manifest>"
        '<opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
        f"{items}</opf:manifest><opf:spine>"
        '<opf:itemref idref="header" linear="yes"/>'
        + "".join(f'<opf:itemref idref="{n}" linear="yes"/>' for n in spine)
        + "</opf:spine></opf:package>"
    )
    container = (
        f'{_DECL}<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<ocf:rootfiles><ocf:rootfile full-path="Contents/content.hpf" '
        'media-type="application/hwpml-package+xml"/></ocf:rootfiles></ocf:container>'
    )
    manifest = (
        f'{_DECL}<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0">'
        + ("<odf:file-entry><odf:encryption-data/></odf:file-entry>" if encrypted else "")
        + "</odf:manifest>"
    )
    version = (
        f'{_DECL}<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" '
        'tagetApplication="WORDPROCESSOR" major="5" minor="1" micro="1" buildNumber="0" '
        'xmlVersion="1.5"/>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("mimetype", "application/hwp+zip", compress_type=zipfile.ZIP_STORED)
        zf.writestr("version.xml", version, compress_type=zipfile.ZIP_STORED)
        zf.writestr("Contents/header.xml", header(len(sections)), zipfile.ZIP_DEFLATED)
        for name, xml in zip(names, sections, strict=True):
            zf.writestr(f"Contents/{name}.xml", xml, zipfile.ZIP_DEFLATED)
        zf.writestr("Preview/PrvText.txt", "미리보기\r\n", zipfile.ZIP_DEFLATED)
        zf.writestr("Scripts/sourceScripts", "function OnDocument_New() {}", zipfile.ZIP_DEFLATED)
        zf.writestr("Contents/content.hpf", hpf, zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/container.xml", container, zipfile.ZIP_DEFLATED)
        zf.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def simple(*paragraphs: str) -> bytes:
    """구역 하나짜리 HWPX."""
    return build(section(*paragraphs))


def to_hwp(hwpx: bytes) -> bytes:
    """HWPX 를 옛 한글 형식(HWP 5.0)으로 바꾼 파일 내용 (python-hwpx 의 HWP 쓰기, 시험 ``.hwp`` 용)."""
    import hwpx as python_hwpx

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        buffer = io.BytesIO()
        python_hwpx.HwpxDocument.open(hwpx).save(buffer, format="hwp")
    return buffer.getvalue()
