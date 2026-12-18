"""문서 수정 도구: 줄 번호 보기, 수정본 만들기, 실패 표시, 화면으로 넘기는 artifact·실행 단계."""

import asyncio
import uuid
from pathlib import Path

import pytest
from editing_fakes import CONVERSATION, install_tools, source_doc
from hwpx_fixture import cell, p, r, simple, t, table
from langchain_core.messages import ToolMessage

from app.api.schemas import ToolStep
from app.core.config import Settings
from app.core.errors import ToolError
from app.documents.editing import service as editing
from app.documents.editing.docx import DocxDocument
from app.documents.editing.hwpx import HwpxDocument
from app.documents.editing.pptx import PptxDocument
from app.documents.editing.text import DocumentProperties, Edit
from app.orchestration.events import StepRecorder, ToolFinished, ToolStarted, tool_documents
from app.orchestration.tooling import handle_tool_error
from app.tools import build_tools, registry
from app.tools import documents as document_tools
from app.tools.registry import ToolLabel

CONFIG = {"configurable": {"thread_id": str(CONVERSATION)}}
NOTES = "주간 회의록\n\n참석자: 김민수, 이서연\n장소: 본사 3층 회의실\n".encode()


def install(monkeypatch, *, kind="txt", data=NOTES, storage_enabled=True):
    source = source_doc(kind=kind, mime_type="text/plain; charset=utf-8")
    session, storage = install_tools(
        monkeypatch, document_tools, source, data, storage_enabled=storage_enabled
    )
    return source, session, storage


def call(name, args):
    return {"name": name, "args": args, "id": "call-1", "type": "tool_call"}


async def failure(tool, args):
    """도구가 ``ToolError`` 로 실패하는지 확인하고, 모델에게 갈 문구를 돌려준다.

    그래프의 ``ToolNode`` 는 ``ToolError`` 를 ``handle_tool_error`` 문구로 바꾸고 ``status="error"`` 로
    표시한다 (화면에 실패로 보인다).
    """
    with pytest.raises(ToolError) as info:
        await tool.ainvoke(args, config=CONFIG)
    return handle_tool_error(info.value)


# --- view_document_for_edit ---------------------------------------------------------------------


async def test_view_shows_numbered_lines(monkeypatch):
    source, _, _ = install(monkeypatch)
    tool = document_tools.make_view_document_for_edit(Settings())
    out = await tool.ainvoke({"document_id": str(source.id)}, config=CONFIG)
    assert f"Document: notes.txt (document_id: {source.id}, TXT, revision 1)" in out
    assert "Lines 1-4 of 4." in out
    assert "[L4] 장소: 본사 3층 회의실" in out
    assert "config" not in tool.tool_call_schema.model_json_schema()["properties"]


async def test_view_pages_long_documents(monkeypatch):
    text = "".join(f"line {i}\n" for i in range(1, 11))
    source, _, _ = install(monkeypatch, data=text.encode())
    tool = document_tools.make_view_document_for_edit(Settings(document_edit_view_max_lines=3))
    out = await tool.ainvoke({"document_id": str(source.id), "start": 4}, config=CONFIG)
    assert "Lines 4-6 of 10. Call again with start=7 to see more." in out
    assert "[L4] line 4" in out and "[L7]" not in out

    past = await tool.ainvoke({"document_id": str(source.id), "start": 50}, config=CONFIG)
    assert "There is no line 50 or later with text; the document has 10 lines." in past


async def test_view_refuses_what_edit_refuses(monkeypatch):
    source, _, _ = install(monkeypatch, kind="pdf")
    tool = document_tools.make_view_document_for_edit(Settings())
    message = await failure(tool, {"document_id": str(source.id)})
    assert "Editing PDF documents is not supported yet" in message


# --- edit_document ------------------------------------------------------------------------------


async def test_edit_creates_revision_and_artifact(monkeypatch):
    source, session, storage = install(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "본사 3층", "new_text": "본사 13층"},
                    {"old_text": "이서연\n", "new_text": "이서연, 홍길동\n"},
                ],
            },
        ),
        config=CONFIG,
    )
    assert isinstance(message, ToolMessage)
    (doc,) = session.added
    assert storage.objects[doc.storage_key] == (
        "주간 회의록\n\n참석자: 김민수, 이서연, 홍길동\n장소: 본사 13층 회의실\n".encode()
    )

    # 지난 도구 결과는 다음 턴에 앞 300자만 남는다: 새 문서 ID 와 이름이 맨 앞에 있어야 한다.
    head = message.content[:300]
    assert f"document_id: {doc.id}" in head and "notes (수정 2).txt" in head
    assert "1. line 4: '본사 3층' -> '본사 13층'" in message.content
    assert message.artifact == {
        "documents": [
            {
                "document_id": str(doc.id),
                "filename": "notes (수정 2).txt",
                "revision": 2,
                "source_document_id": str(source.id),
                "kind": "txt",
                "size_bytes": doc.size_bytes,
            }
        ]
    }


async def test_edit_replace_all_summary(monkeypatch):
    source, _, _ = install(monkeypatch, data=b"2024\n2024\n")
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [{"old_text": "2024", "new_text": "2025", "replace_all": True}],
            },
        ),
        config=CONFIG,
    )
    assert "1. 2 places in 2 lines (1, 2): '2024' -> '2025'" in message.content


async def test_edit_replace_all_lists_paragraphs_and_skipped_addresses(monkeypatch):
    data = b"2024 a\nb\n2024 2024 https://x.example/2024\n"
    source, _, _ = install(monkeypatch, data=data)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [{"old_text": "2024", "new_text": "2025", "replace_all": True}],
            },
        ),
        config=CONFIG,
    )
    assert (
        "1. 4 places in 2 lines (1, 3 (x3)): '2024' -> '2025' (1 of them inside web addresses "
        "(line 3): check that the user wanted those changed)" in message.content
    )


async def test_failed_edit_is_an_error_and_saves_nothing(monkeypatch):
    source, session, storage = install(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    args = {"document_id": str(source.id), "edits": [{"old_text": "[L4] 장소", "new_text": "위치"}]}
    message = await failure(tool, args)
    assert "line number prefixes" in message
    assert message.endswith("No changes were saved.")
    assert session.added == [] and list(storage.objects) == [source.storage_key]


async def test_edit_without_storage(monkeypatch):
    source, _, _ = install(monkeypatch, storage_enabled=False)
    tool = document_tools.make_edit_document(Settings())
    args = {"document_id": str(source.id), "edits": [{"old_text": "a", "new_text": "b"}]}
    assert await failure(tool, args) == document_tools.NO_STORAGE


def test_edit_schema_describes_edits():
    schema = document_tools.make_edit_document(Settings()).tool_call_schema.model_json_schema()
    assert set(schema["properties"]) == {"document_id", "edits", "track_changes", "mark_changes"}
    edit = schema["$defs"]["DocumentEdit"]
    assert set(edit["properties"]) == {
        "op",
        "old_text",
        "new_text",
        "replace_all",
        "paragraph",
        "position",
        "target",
        "style",
        "cells",
        "format",
        "whole_section",
        "author",
        "comment",
        "image",
        "width",
        "caption",
        "endnote",
        "align",
        "first_page",
        "levels",
        "properties",
        "slide",
        "layout",
        "slide_spec",
    }
    assert {
        "merge",
        "comment",
        "format",
        "accept_changes",
        "insert_markdown",
        "insert_column",
        "delete_column",
        "delete_table",
        "resolve_comment",
        "delete_comment",
        "insert_image",
        "edit_image",
        "delete_object",
        "footnote",
        "set_header",
        "set_footer",
        "insert_toc",
        "set_properties",
    } <= set(edit["properties"]["op"]["enum"])
    assert set(schema["$defs"]["FormatArg"]["properties"]) == {
        "bold",
        "italic",
        "underline",
        "strike",
        "color",
        "highlight",
    }
    assert "[L12]" in edit["properties"]["old_text"]["description"]
    assert '"p12"' in edit["properties"]["paragraph"]["description"]


def test_edit_tools_are_registered_in_documents_group():
    names = [t.name for t in build_tools(Settings(), ["view_document_for_edit", "edit_document"])]
    assert names == ["view_document_for_edit", "edit_document"]
    assert registry.tool_group("edit_document") == "documents"
    assert registry.TOOLS["edit_document"].label.done == "문서 수정함"
    # 도구 결정 모델이 "고쳐줘" 요청에도 문서 도구를 켜도록 묻는다 (결정 A)
    assert "change, fix or add to an attached file" in registry.GROUPS["documents"].question


# --- 화면으로 넘기기 (artifact → 실행 단계) -------------------------------------------------------

DOC_ID = str(uuid.uuid4())


def test_tool_documents_keeps_valid_entries_only():
    artifact = {
        "documents": [
            {"document_id": DOC_ID, "filename": "a (수정 2).md", "revision": 2, "kind": "md"},
            {"document_id": "../etc/passwd", "filename": "bad"},
            "not a dict",
        ]
    }
    assert tool_documents(artifact) == [
        {
            "document_id": DOC_ID,
            "filename": "a (수정 2).md",
            "revision": 2,
            "source_document_id": None,
            "kind": "md",
            "size_bytes": None,
        }
    ]
    assert tool_documents(None) == [] and tool_documents({"sources": []}) == []


def test_step_recorder_keeps_documents_and_schema_accepts_them():
    rec = StepRecorder()
    rec.apply(ToolStarted("t1", "edit_document", {}, ToolLabel("문서 수정하는 중", "문서 수정함")))
    documents = tool_documents({"documents": [{"document_id": DOC_ID, "filename": "a.txt"}]})
    rec.apply(ToolFinished("t1", "done", "done", documents=documents))
    (step,) = rec.to_json()
    assert step["documents"][0]["document_id"] == DOC_ID
    assert ToolStep.model_validate(step).documents[0].filename == "a.txt"

    # 문서가 없는 도구 단계에는 키를 넣지 않는다 (예전 메시지와 같은 모양)
    rec.apply(ToolStarted("t2", "get_current_time", {}, ToolLabel("a", "b")))
    rec.apply(ToolFinished("t2", "ok", "done"))
    assert "documents" not in rec.to_json()[1]
    assert ToolStep.model_validate(rec.to_json()[1]).documents == []


# --- DOCX ----------------------------------------------------------------------------------------

DOCX = (Path(__file__).parent / "fixtures" / "sales-report.docx").read_bytes()


def install_docx(monkeypatch, *, parse_status="ready"):
    source = source_doc(kind="docx", filename="영업 보고.docx", mime_type="application/docx")
    session, storage = install_tools(monkeypatch, document_tools, source, DOCX)
    # 두 번째 조회부터는 수정본 파싱 뒤의 상태 조회다 (보기만 할 때는 쓰지 않는다).
    session.later = [parse_status] if parse_status else []

    def schedule(*args):
        future = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future

    monkeypatch.setattr(editing.documents, "schedule_parse", schedule)
    return source, session, storage


async def test_view_docx_by_paragraph(monkeypatch):
    source, _, _ = install_docx(monkeypatch, parse_status=None)
    tool = document_tools.make_view_document_for_edit(Settings(document_edit_view_max_lines=5))
    out = await tool.ainvoke({"document_id": str(source.id)}, config=CONFIG)
    assert f"(document_id: {source.id}, DOCX, revision 1)" in out
    assert "Paragraphs 1-5 of 23. Call again with start=6 to see more." in out
    assert "[p1] (제목 1) 2024년 하반기 영업 보고" in out
    assert "[p5] (표1 1행 1열) 지역" in out and "[p6]" not in out
    assert out.endswith(document_tools.DOCX_VIEW_LEGEND)

    rest = await tool.ainvoke({"document_id": str(source.id), "start": 20}, config=CONFIG)
    assert "[p20] 로고: [그림 g1] (2024년 판)\n    (그림 g1 · 2.0×1.0cm)" in rest
    assert "Paragraphs 20-23 of 23." in rest


async def test_view_docx_shows_document_properties(monkeypatch):
    source, _, storage = install_docx(monkeypatch, parse_status=None)
    doc = DocxDocument.from_bytes(DOCX)
    doc.apply_edits(
        [Edit(op="set_properties", properties=DocumentProperties(title="영업 보고", author="김"))]
    )
    storage.objects[source.storage_key] = doc.to_bytes()
    tool = document_tools.make_view_document_for_edit(Settings())
    out = await tool.ainvoke({"document_id": str(source.id)}, config=CONFIG)
    assert "revision 1)\n(문서 정보: 제목 '영업 보고' · 작성자 '김')\n" in out


async def test_edit_docx_reports_paragraphs(monkeypatch):
    source, session, storage = install_docx(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "120억", "new_text": "135억"},
                    {"old_text": "김민수", "new_text": "최유진", "paragraph": "p10"},
                ],
            },
        ),
        config=CONFIG,
    )
    (doc,) = session.added
    assert f"document_id: {doc.id}" in message.content[:300]
    assert "1. paragraph p2: '120억' -> '135억'" in message.content
    assert "2. paragraph p10: '김민수' -> '최유진'" in message.content
    assert "still being prepared" not in message.content
    assert message.artifact["documents"][0]["kind"] == "docx"
    assert "135억" in DocxDocument.from_bytes(storage.objects[doc.storage_key]).paragraphs[1].text


async def test_edit_docx_mentions_pending_text(monkeypatch):
    source, _, _ = install_docx(monkeypatch, parse_status="processing")
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {"document_id": str(source.id), "edits": [{"old_text": "120억", "new_text": "135억"}]},
        ),
        config=CONFIG,
    )
    assert "still being prepared" in message.content


async def test_edit_docx_failure_explains(monkeypatch):
    source, session, _ = install_docx(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    args = {
        "document_id": str(source.id),
        "edits": [{"old_text": "보고\n매출은", "new_text": "보고 매출은"}],
    }
    message = await failure(tool, args)
    assert "more than one paragraph" in message and message.endswith("No changes were saved.")
    assert session.added == []


async def test_edit_docx_structure_ops_and_partial_failure(monkeypatch):
    source, session, storage = install_docx(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "원으로 전년보다", "new_text": "원으로\n전년보다"},
                    {"op": "insert_row", "paragraph": "p16", "cells": ["광주", "9억", "정하늘"]},
                    {"op": "delete_paragraph", "paragraph": "p19"},
                    {"op": "move_paragraph", "paragraph": "p99", "target": "p1"},
                    {"op": "set_style", "paragraph": "p3", "style": "제목 2"},
                ],
            },
        ),
        config=CONFIG,
    )
    content = message.content
    assert "(split into 2 paragraphs: " in content
    assert "2. inserted a table row after 표1 4행: '광주 | 9억 | 정하늘'" in content
    assert "3. deleted paragraph p19: '자세한 내용은 영업팀 위키를 참고한다.'" in content
    assert "Not applied" in content and "- Edit 4: paragraph p99 does not exist" in content
    assert "5. changed paragraph p3 to 제목 2" in content
    assert "Paragraph numbers changed" in content and "Tell the user which changes" in content
    (doc,) = session.added
    texts = [x.text for x in DocxDocument.from_bytes(storage.objects[doc.storage_key]).paragraphs]
    assert "광주" in texts and "자세한 내용은 영업팀 위키를 참고한다." not in texts


async def test_edit_docx_with_tracked_changes(monkeypatch):
    source, session, storage = install_docx(monkeypatch)
    tool = document_tools.make_edit_document(Settings(document_edit_author="검토 에이전트"))
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "원으로 전년보다", "new_text": "원으로 작년보다"},
                    {"op": "comment", "old_text": "원으로", "new_text": "단위 확인"},
                    {"op": "delete_column", "paragraph": "p1"},
                ],
                "track_changes": True,
            },
        ),
        config=CONFIG,
    )
    content = message.content
    assert "saved as tracked changes by '검토 에이전트'" in content
    assert (
        "commented on" in content
        and 'op "delete_column" cannot be made as a tracked change' in content
    )
    (doc,) = session.added
    saved = DocxDocument.from_bytes(storage.objects[doc.storage_key])
    tracked = [x for x in saved.paragraphs if x.tracked]
    assert tracked and tracked[0].track_authors == ("검토 에이전트",)
    assert any(x.comments for x in saved.paragraphs)


async def test_track_changes_on_text_file_fails(monkeypatch):
    source, session, _ = install(monkeypatch)
    tool = document_tools.make_edit_document(Settings())
    content = await failure(
        tool,
        {
            "document_id": str(source.id),
            "edits": [{"old_text": "2024", "new_text": "2025"}],
            "track_changes": True,
        },
    )
    assert "only work for Word documents" in content and session.added == []


async def test_view_docx_shows_empty_table_cells(monkeypatch):
    source, session, storage = install_docx(monkeypatch)
    edit_tool = document_tools.make_edit_document(Settings())
    await edit_tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [{"op": "insert_row", "paragraph": "p16", "cells": ["광주"]}],
            },
        ),
        config=CONFIG,
    )
    (doc,) = session.added
    revised = DocxDocument.from_bytes(storage.objects[doc.storage_key])
    assert "[p18] (표1 5행 2열) (빈 칸)" in revised.view(1, 100).text


# --- PPTX (보기만) -------------------------------------------------------------------------------

PPTX = (Path(__file__).parent / "fixtures" / "deck-ko.pptx").read_bytes()


def install_pptx(monkeypatch):
    source = source_doc(
        kind="pptx", filename="자전거 현황.pptx", mime_type="application/vnd.ms-powerpoint"
    )
    session, storage = install_tools(monkeypatch, document_tools, source, PPTX)
    return source, session, storage


async def test_view_pptx_by_slide(monkeypatch):
    source, _, _ = install_pptx(monkeypatch)
    tool = document_tools.make_view_document_for_edit(Settings(document_edit_view_max_lines=5))
    out = await tool.ainvoke({"document_id": str(source.id)}, config=CONFIG)
    assert (
        f"(document_id: {source.id}, PPTX, revision 1)\n(문서 정보: 슬라이드 10장 · 16:9 · "
        "레이아웃: Title Slide, Title and Content, Section Header," in out
    )
    assert "Paragraphs 1-5 of 101. Call again with start=6 to see more." in out
    assert '=== 슬라이드 1 [id 256] · 레이아웃 "Title Slide" ===\n[p1] (제목) 우리 동네' in out
    assert out.endswith(document_tools.PPTX_VIEW_LEGEND)


async def test_view_pptx_slide_and_query(monkeypatch):
    source, _, _ = install_pptx(monkeypatch)
    tool = document_tools.make_view_document_for_edit(Settings(document_edit_view_max_lines=3))
    out = await tool.ainvoke({"document_id": str(source.id), "slide": 9}, config=CONFIG)
    assert '=== 슬라이드 9 [id 265] · 레이아웃 "Title and Content" · 숨김 ===' in out
    assert "[p85] (제목) 예비 자료: 집계 기준" in out

    found = await tool.ainvoke({"document_id": str(source.id), "query": "QR 스캔"}, config=CONFIG)
    assert "No paragraph contains 'QR 스캔'" in found  # SmartArt 설명 줄은 찾지 않는다

    missing = await failure(tool, {"document_id": str(source.id), "slide": 12})
    assert "There is no slide 12; the presentation has 10 slides." in missing


async def test_edit_pptx_reports_slide_and_place(monkeypatch):
    source, session, storage = install_pptx(monkeypatch)
    session.later = ["ready"]
    monkeypatch.setattr(editing.documents, "schedule_parse", _done)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "61,900", "new_text": "62,400"},
                    {"op": "set_style", "paragraph": "p9", "style": "수준 2"},
                ],
            },
        ),
        config=CONFIG,
    )
    assert "1. paragraph p47: '61,900' -> '62,400' (슬라이드 4 · 표1 6행 4열)" in message.content
    assert "2. set paragraph p9 (슬라이드 2 · 본문) to bullet level 2" in message.content
    assert message.artifact["documents"][0]["kind"] == "pptx"
    (doc,) = session.added
    text = PptxDocument.from_bytes(storage.objects[doc.storage_key]).view(1, 999).text
    assert "(본문 · 수준 2) 고장 신고는 평균 1.8일 안에 처리" in text


async def test_edit_pptx_slides_reports_changes_and_new_numbers(monkeypatch):
    source, session, storage = install_pptx(monkeypatch)
    session.later = ["ready"]
    monkeypatch.setattr(editing.documents, "schedule_parse", _done)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"op": "delete_slide", "slide": 9},
                    {
                        "op": "add_slide",
                        "layout": "Title and Content",
                        "new_text": "질문\n- 연락처",
                    },
                    {"op": "move_slide", "slide": 10, "target": "8", "position": "before"},
                    {"op": "add_slide", "layout": "없는 레이아웃"},
                ],
            },
        ),
        config=CONFIG,
    )
    assert "1. deleted slide 9 (id 265, '예비 자료: 집계 기준')" in message.content
    assert (
        "2. added a new slide (id 266, layout \"Title and Content\") at the end: '질문' + 1 "
        "paragraph" in message.content
    )
    assert "Slide and paragraph numbers changed in the new version" in message.content
    assert "- Edit 4: there is no layout named '없는 레이아웃'. Use one of: Title Slide" in (
        message.content
    )
    (doc,) = session.added
    slides = PptxDocument.from_bytes(storage.objects[doc.storage_key]).slides
    assert [s.id for s in slides] == [256, 257, 260, 259, 261, 263, 258, 262, 264, 266]


def _done(*args):
    future = asyncio.get_running_loop().create_future()
    future.set_result(None)
    return future


# --- HWPX ----------------------------------------------------------------------------------------

HWPX = simple(
    p(r(t("사업 개요")), style=2),
    p(r(t("담당 부서에 문의한다."))),
    p(r(table([cell(0, 0, p(r(t("담당과")))), cell(0, 1, p(r()))]))),
)


def install_hwpx(monkeypatch):
    source = source_doc(kind="hwpx", filename="지침.hwpx", mime_type="application/haansofthwpx")
    session, storage = install_tools(monkeypatch, document_tools, source, HWPX)
    return source, session, storage


async def test_view_hwpx_by_paragraph(monkeypatch):
    source, _, _ = install_hwpx(monkeypatch)
    tool = document_tools.make_view_document_for_edit(Settings())
    out = await tool.ainvoke({"document_id": str(source.id)}, config=CONFIG)
    assert (
        f"(document_id: {source.id}, HWPX, revision 1)\n(문서 정보: 구역 1개 · 표 1개 · 그림 0개)"
        in out
    )
    assert "Paragraphs 1-5 of 5." in out
    assert "[p1] (개요 1) 사업 개요\n[p2] 담당 부서에 문의한다.\n[p3] (표1 자리) ￼" in out
    assert "[p5] (표1 1행 2열) (빈 칸)" in out
    assert out.endswith(document_tools.HWPX_VIEW_LEGEND)


async def test_edit_hwpx_reports_paragraphs_and_cells(monkeypatch):
    source, session, storage = install_hwpx(monkeypatch)
    session.later = ["ready"]
    monkeypatch.setattr(editing.documents, "schedule_parse", _done)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"old_text": "담당 부서", "new_text": "축산정책과"},
                    {"old_text": "", "new_text": "축산정책과", "paragraph": "p5"},
                    {"op": "merge", "paragraph": "p2"},
                ],
            },
        ),
        config=CONFIG,
    )
    assert "1. paragraph p2: '담당 부서' -> '축산정책과'" in message.content
    assert "2. paragraph p5: '' -> '축산정책과' (filled empty paragraph p5 (표1 1행 2열))" in (
        message.content
    )
    assert "not available for Hangul (HWPX) documents yet" in message.content
    assert message.artifact["documents"][0]["kind"] == "hwpx"
    (doc,) = session.added
    text = HwpxDocument.from_bytes(storage.objects[doc.storage_key]).view(1, 99).text
    assert "[p2] 축산정책과에 문의한다." in text
    assert "[p5] (표1 1행 2열) 축산정책과" in text


async def test_edit_hwpx_fills_by_label_and_inserts(monkeypatch):
    source, session, storage = install_hwpx(monkeypatch)
    session.later = ["ready"]
    monkeypatch.setattr(editing.documents, "schedule_parse", _done)
    tool = document_tools.make_edit_document(Settings())
    message = await tool.ainvoke(
        call(
            "edit_document",
            {
                "document_id": str(source.id),
                "edits": [
                    {"op": "fill_cell", "target": "담당과", "new_text": "축산정책과"},
                    {"op": "insert_paragraph", "paragraph": "p2", "new_text": "전화로도 된다."},
                ],
            },
        ),
        config=CONFIG,
    )
    assert "1. filled the cell next to '담당과', p5 (표1 1행 2열): '축산정책과'" in message.content
    assert "2. inserted a paragraph after p2: '전화로도 된다.'" in message.content
    assert "Paragraph numbers changed in the new version" in message.content
    (doc,) = session.added
    text = HwpxDocument.from_bytes(storage.objects[doc.storage_key]).view(1, 99).text
    assert "[p2] 담당 부서에 문의한다.\n[p3] 전화로도 된다." in text
    assert "[p6] (표1 1행 2열) 축산정책과" in text
