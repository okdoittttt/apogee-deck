# HWP/HWPX 편집 에이전트·도구 조사

LLM 에게 한글 문서(HWP/HWPX)를 고치거나 만들게 하는 오픈소스 에이전트·도구를 조사했다.
"파일을 무엇으로 만지는가"와 "모델에게 어떤 도구(인터페이스)를 주는가"를 나눠서 본다.
라이브러리 자체 비교와 HWPX 형식 구조는 다른 조사 문서가 다루므로 여기서는 에이전트 쪽에 집중한다.
마지막 절에 우리 앱에 주는 시사점을 정리했다.

> 표기: 코드에서 직접 확인한 것은 저장소·파일 경로·커밋을 적었다. 직접 확인하지 못하고 미루어 짐작한 것은 **(추정)** 이라고 적었다.
> 조사일: 2026-12-17. 스타 수는 조사일 기준 GitHub 값이다.

---

## 1. 조사 대상과 방법

### 1.1 대상

GitHub 에서 `hwpx`, `hwp mcp`, `hwpx mcp`, `hwp agent`, `hwpx skill`, `hwp editor` 로 찾고, 스타와 최근 커밋으로 대표적인 것을 골랐다.
2025~2026 년에 나온 것이 대부분이다. 편집 엔진이 같은 것은 묶었다.

| 분류 | 대상 | ★ | 최근 커밋 | 라이선스 | 확인 방법 |
|---|---|---|---|---|---|
| MCP + 라이브러리 (Node) | chrisryugj/kordoc | 3,349 | 2026-12-17 | MIT | 코드 (커밋 `2f2e8c3`) |
| 엔진 + 내장 MCP (Rust/WASM) | edwardkim/rhwp | 4,240 | 2026-12-16 | MIT | README·MCP 가이드 (GitHub API, 저장소가 11GB 라 받지 않음) |
| MCP (rhwp 포장, Node) | treesoop/hwp-mcp | 121 | 2026-11-19 | MIT | 코드·README (`781fc3f`), 이슈 |
| Claude/Codex 스킬 (Node, rhwp+XML) | DoHyun468/claw-hwp | 236 | 2026-12-17 | MIT | 코드 (`b3c3f9e`) |
| MCP + 라이브러리 (Python) | airmang/python-hwpx-automation | 72 | 2026-12-16 | Apache-2.0 | 코드·문서 (`69b943b`), 이슈 |
| Claude 스킬 (Python, XML 직접) | Canine89/hwpxskill | 351 | 2026-06-27 | **없음** | 코드 (`cb5f25b`) |
| Claude 스킬 (Python, XML+python-hwpx) | jkf87/hwpx-skill | 348 | 2026-12-09 | MIT | 코드 (`cb0caea`) |
| MCP (Node, XML 직접) | Dayoooun/hwpx-mcp | 38 | 2026-12-09 | MIT | 코드·README (`33711d3`), 이슈 |
| MCP (Rust, XML 직접 + 독립 검증기) | ilikeadofai/hwpx-agent-engine | 0 | 2026-10-19 | 없음 | README·문서 (`84045f6`) |
| MCP (Python, 한글 COM) | jkf87/hwp-mcp | 274 | 2026-12-06 | 표시 없음 | 코드 (`8d5fbe5`) |
| 새 문서 생성 특화 | UpstageAI/korean-report-hwpx, yoorrard/hangeul-gosu, martius-hub/hwpx-skill, msjang/pypandoc-hwpx | 26 / 165 / 0 / 189 | 2025-12 ~ 2026-12 | MIT | README·코드 일부 |
| 기타 | WhoSia/ChatGPT-Web-HWPX-MCP, leeryong/rhwp-Agent-Skills, devxoul/hwpilot, gridi-ai/hancom-mcp | 0~11 | 2026 | 제각각 | README, 제3자 비교 |
| **제3자 실측 비교** | vivaelmomento/hwp-agent-tool-bench | 0 | 2026-12-15 | MIT | README·판정 스크립트 (`a9ad29a`) |

### 1.2 방법

- 저장소는 `git clone --depth 1` 로 받아 **읽기만** 했다. 설치·실행은 하지 않았다.
- 한글 프로그램(한컴오피스)에서 열어 본 결과는 직접 만들 수 없어서, 제3자 비교 저장소(hwp-agent-tool-bench)의 판정 기록을 근거로 썼다. 이 비교는 한 회사의 문서 6종(HWPX 1종)에 한정된다고 작성자가 밝혔다.

---

## 2. 큰 그림: 파일을 만지는 네 가지 방법

조사한 도구는 거의 다 아래 네 갈래 중 하나다. 하나의 도구가 여러 갈래를 섞는 일도 많다.

| 갈래 | 어떻게 | 대표 | 한글 프로그램 필요 |
|---|---|---|---|
| A. 한글 자동화(COM) | 윈도우의 `HWPFrame.HwpObject` 를 원격 조종. 사람이 한글에서 누르는 동작을 그대로 시킴 | jkf87/hwp-mcp, pyhwpx | **필요 (Windows + 한글)** |
| B. HWPX XML 직접 수정 | ZIP 을 풀어 `Contents/section0.xml` 의 `<hp:t>` 글자 등을 고치고 다시 묶음 | Canine89/hwpxskill, Dayoooun/hwpx-mcp, claw-hwp(HWPX), hwpx-agent-engine, kordoc(HWPX) | 불필요 |
| C. 문서 엔진·라이브러리 | 문서 모델로 읽고 API 로 고침 | python-hwpx(Python), rhwp(Rust/WASM) | 불필요 |
| D. 변환 후 처리 | HWP → HWPX 로 바꿔 고치고 HWPX 로 냄. 또는 Markdown/DOCX → HWPX 로 새로 만듦 | kordoc `convert_to_hwpx`, python-hwpx HWP 읽기, pypandoc-hwpx | 불필요 (변환 품질은 도구마다 다름) |

HWP(바이너리, HWP 5.0) 를 **제자리에서** 고치는 곳은 세 곳뿐이다: rhwp, kordoc(`hwp5-patch.ts`), claw-hwp(`cell-patch.js`). 나머지는 HWPX 만 고치거나 HWP 를 HWPX 로 바꿔서 낸다.

---

## 3. 대상별 분석

### 3.1 kordoc (chrisryugj) — Markdown 왕복 패치

한국 공문서 파서로 시작해 쓰기까지 넓힌 도구. Node 라이브러리 + CLI + MCP 서버(도구 약 25개). 가장 스타가 많다.

**파일을 만지는 법**
- HWPX: JSZip 으로 ZIP 을 열고 section XML 을 직접 스캔해서 바뀐 문단·칸의 글자만 제자리 치환한다. section XML 외의 ZIP 항목은 원본 바이트 그대로 둔다 (`src/roundtrip/patcher.ts` 머리 주석, `zip-patch.ts`).
- HWP 5.x: CFB(OLE) 를 풀고 섹션 레코드에서 `PARA_TEXT` 만 바꾼다. `PARA_HEADER` 글자 수, `CHAR_SHAPE` 위치를 맞추고 `LINE_SEG`(줄 배치 정보)를 지워 한글이 줄을 다시 나누게 한다. "섹션 레코드를 다시 직렬화했을 때 원본과 바이트가 같아야 패치 허용" 같은 안전 게이트가 있다 (`src/roundtrip/hwp5-patch.ts`).
- 윈도우에서만, DRM 걸린 HWPX 를 읽을 때 한글 COM 으로 대신 읽는 경로가 있다 (`src/hwpx/com-fallback.ts`, `KORDOC_NO_HANCOM=1` 로 끔).

**LLM 인터페이스** (`src/mcp/tools-*.ts`)
- 핵심은 **`parse_document` → 모델이 Markdown 을 고침 → `patch_document(file_path, edited_markdown)`**. 모델은 좌표나 XML 을 몰라도 된다. 원본 Markdown 과 편집본을 맞대어(diff) 바뀐 문단·표 칸만 원본에 반영한다.
- 지원: 문단·제목 글자 수정, 표 칸 글자 수정, 표 행 추가·삭제, 문단 추가·삭제(같은 항목 부호(□·ㅇ·-)를 단 원본 문단을 복제해 서식을 물려받음). 미지원은 건너뛰고 `skipped[]` 에 사유를 붙여 돌려준다 (블록 순서 변경, 표 열·병합 변경, 캡션·각주·머리말 등).
- 제자리 반영이 안 되면 문서를 새로 쓴 "대체본"(`<출력>.rewrite.hwpx`)을 함께 만든다. 제3자 비교에서는 이 대체본이 쪽수가 1→2, 2→6 으로 무너져 "쓸 수 없음"으로 판정됐다.
- 그 밖에 `fill_form`(라벨-값 매칭으로 빈칸 채우기, 누름틀 이름 매칭 우선), `place_seal`(도장), `add_memo`, `redact_document`, `render_document`(조판 렌더로 눈 확인), `lint_document`(공문서 표기 검수).

**새 문서**: `generate_document` 가 Markdown 을 kordoc 공문서 서식(프리셋: 개조식·업무보고·서울방침·기안문 등)의 HWPX 로 조립한다. 도구 설명이 매우 길고(수천 자) 문서 종류별 작성 규칙까지 넣어 두었다. 견본을 주며 "이 서식대로" 라고 하면 `generate_document` 가 아니라 `patch_document` 로 견본을 고쳐 쓰라고 도구 설명에서 안내한다.

**검증·알려진 문제**
- 패치 뒤 무결성 검사(`src/roundtrip/integrity.ts`), 결과에 적용·건너뜀을 한국어 이유와 함께 보고.
- 제3자 비교(4.25.86): 서식·줄바꿈 재계산은 좋지만 **공백이 깨진다** — 줄머리 공백과 빈 줄이 빠지고, 탭이 든 칸에서 값이 탭 뒤로 들어간다. HWP 에서는 행 추가가 안 된다. Markdown 은 연속 공백을 하나로 줄이므로 "읽은 글을 찾기 문자열로 쓰지 말라"고 비교 작성자가 경고했다.
- 읽기 품질은 비교 대상 중 가장 좋다고 평가됐다.

**환경**: Node 20+, macOS/Linux/Windows. MIT. 매우 활발(하루에도 여러 번 배포).

### 3.2 rhwp (edwardkim) 와 그 포장 — treesoop/hwp-mcp, claw-hwp

**rhwp** 는 Rust 로 HWP 5.0·HWPX 를 파싱·렌더링·편집하는 엔진이다. WASM(`@rhwp/core`), CLI, 브라우저 편집기(rhwp-studio), VS Code 확장이 있다. 리눅스 x86_64·macOS·Windows 실행 파일을 릴리스마다 SHA256SUMS 와 함께 배포한다.

- **MCP 를 엔진에 내장**했다: `rhwp mcp-serve` (stdio). 도구 정의는 CLI 명령 계약과 같은 출처(`mcp_tool_definitions()`)에서 나오고, 상태 없는 도구는 rhwp 자신을 하위 프로세스로 실행하는 얇은 껍데기다 (`mydocs/manual/mcp_integration_guide.md`). 0.9.1 기준 도구 184개.
- 편집 도구: `hwp_set_cell`(표 좌표로 값 쓰기), `hwp_replace_text`, `hwp_fill_fields`(누름틀), `insert-row`·`merge-cells`·`set-table-props` 등. **입력 형식을 보존**하므로 HWP 를 HWP 그대로 고친다.
- 검증 도구: `hwp_ir_diff`(변환·편집 무손실 검증), `hwp_verify`(쪽수·표 수·포함 문자열 단언), `hwp_run_plan`(여러 수정을 한 번에, 단언이 통과할 때만 저장).
- 오류 의미론을 세 층으로 나눈 점이 좋다: JSON-RPC 오류 / 도구 실행 실패(`isError:true`) / 성공했지만 결과가 부정적(`identical:false`, `notFound`). "부분 실패는 오류가 아니라 데이터"라고 문서화했다.
- 렌더: SVG/PNG/PDF 내보내기. 한컴 조판의 근사치다 (쪽수가 한글과 다를 수 있음, 아래 비교 참고).

**treesoop/hwp-mcp** (Node, MCP): rhwp 위의 어댑터.
- 자체 "로컬 도구" 36개(`read_hwp`, `replace_hwp_text`, `fill_hwp_template`(`{{이름}}`), `set_hwp_paragraph_text`(N번째 문단), `set_hwp_cell_text`(행·열), `append_hwp_table_row`, `apply_hwp_text_style` 등) + rhwp 도구를 그대로 중계.
- 도구가 너무 많으면 모델이 엉뚱한 것을 고르고 컨텍스트를 먹으므로 **기본은 51개만 노출하는 "큐레이션 프로필"**, `HWP_MCP_PROFILE=full` 이면 220개 (README "프로필" 절).
- 로컬 쓰기 도구는 HWPX 의 `<hp:t>` 를 직접 찾아 바꾸는 ZIP 수준 처리다. rhwp 의 `exportHwpx` 왕복 문제를 우회하려고 만들었다고 README 가 밝힌다. 한계: 검색어가 두 `<hp:t>` 에 걸치면 못 찾는다.
- 새 문서: rhwp `createBlankDocument` + `insertText` → `exportHwpx`. 표는 글줄로 평탄화된다.
- 열린 이슈가 심각하다: 표 구조 편집 뒤 `rowCnt`·`cellAddr`·병합 정보 불일치(#8), `insert_hwp_image` 결과를 한글에서 열면 한글 종료(#7), 서식 도구가 문서 전체 서식을 바꿈(#6), 표가 든 문단을 편집하면 XML 이 깨지고 0번 문단을 바꾸면 구역 속성이 사라짐(#5).

**claw-hwp** (Claude Code·Codex 플러그인 스킬, Node): rhwp WASM 과 fflate 를 스킬 안에 넣어(vendored) 설치 없이 돈다.
- HWPX 편집: `hwpx-edit.js` 에 **JSON 연산 배열**을 stdin 으로 넣는다. `{"path","output","operations":[{"type":"replace_text",...},{"type":"set_cell_text","table":0,"row":2,"col":1,"text":"..."}]}`. 연산 하나라도 실패하면 아무것도 저장하지 않는다(원자적). 연산 어휘는 `references/hwpx-edit-ops.md` 에 표로 정리돼 있다: 텍스트(`replace_text`, `fill_template`, `set_paragraph_text`, `set_field_value`), 문단, 표(`set_cell_text`, `insert_table_row`, `merge_cells`, `unmerge_cells`, `insert_table`), 셀 서식, 글자·문단 서식, 목록, 머리말, 각주, 그림, 수식, 다단, 쪽 설정, 차트 20종, 도형.
- 표 번호는 **중첩 표까지 포함한 문서 순서**로 센다(2026-06-19 에 바꿈). 한국 서식은 바깥 표 안에 입력 칸 표를 넣는 일이 많아서다. `inspect: "cells"` 로 표마다 `{row, col, colSpan, rowSpan, text}` 를 먼저 보여준다.
- `replace_text` 는 run 경계와 `<hp:fwSpace/>`·`<hp:tab/>` 같은 인라인 컨트롤에 걸친 글도 찾는다. 바꾼 글은 처음 겹친 run 의 글자 모양을 따른다.
- 서식 바꾸기는 `header.xml` 의 쓰이지 않는 `charPr` 자리를 재활용한다. "새 charPr 를 덧붙이면 한컴독스가 다음 열 때 구분 속성을 지운다"는 실측 근거를 적어 두었다.
- HWP 편집: `cell-patch.js` 가 CFB 섹터를 제자리에서 고친다. rhwp `exportHwp()` 결과는 스트림 순서·FAT 배치가 달라 **한컴독스(웹)가 거부**하기 때문이라고 머리 주석에 적었다 (`scripts/cell-patch.js`).
- 개인정보 서식 채우기는 값이 모델 컨텍스트에 들어오지 않게 도구가 파일을 직접 읽어 채우는 흐름(`secure-fill.mjs`)을 따로 둔다. 같은 빈칸이 여러 곳이면 **채우지 않고 거부**한다(남의 블록을 덮어쓰는 사고 방지).
- 매 호출마다 파일을 다시 읽고 WASM 을 다시 올리므로 "모든 수정을 한 번의 호출에 몰아 넣어라"고 SKILL.md 가 강하게 지시한다.

### 3.3 python-hwpx-automation (airmang) — Python, 가장 큰 MCP

엔진 `python-hwpx`(순수 Python + lxml, Apache-2.0) 위의 자동화·MCP 층. Claude Code·Codex 플러그인, claude.ai·ChatGPT 플러그인, 브라우저(Pyodide)용까지 낸다.

**파일을 만지는 법**: python-hwpx 의 문서 모델로 읽고 고친다. `doc.save(path, mode="patch", fallback="error")` 로 저장하면 손대지 않은 ZIP 항목은 원본 그대로이고, 무엇이 바뀌었는지 `MutationReport` 를 돌려준다 (python-hwpx README). HWP 는 자체 읽기로 열어 HWPX 로 낸다.

**LLM 인터페이스** (`docs/tool-contract.md`, 기본 128개 / 고급 136개)
- 도구를 무리(군)로 나누고 각 도구에 수명(`public`/`compatibility`/`deprecated`)·변경 여부·스키마 해시를 매긴 **계약 문서를 코드에서 생성**한다.
- 일반 도구: `get_document_map`, `find_text`, `search_and_replace`, `replace_in_paragraph`, `replace_by_anchor`, `insert_paragraph`, `add_heading`, 표 도구, `undo_last_edit`, `byte_preserving_patch` 등.
- 양식 채우기 3단계: `analyze_form_fill` → `apply_form_fill` → `verify_form_fill`. 저장 뒤 "허용된 변경 범위(채운 칸과 저장 일시)만 바뀌었는지" 검증한다. 이름표(`"성명"`) 옆 빈칸을 찾아 채우므로 표 좌표를 셀 필요가 없다.
- **에이전트 문서 인터페이스 v2** (`docs/agent-command-v2.md`): `get_document_node`/`query_document_nodes` 로 노드 경로를 얻고 `apply_document_commands` 로 여러 편집을 원자적으로 적용. 글을 run 순서가 아니라 **문단 안 글자 범위**로 가리킨다: `{"op":"set","path":"<문단>/text[3:5]","properties":{"text":"다라"}}`. 탭·줄바꿈은 1글자, 컨트롤·개체는 0글자로 센다.
- 편집은 `expected_revision` 을 받아 문서가 그 사이 바뀌었으면 거부한다. 앵커 찾기는 `expectedCount` 가 정확히 1 이어야 하고, 0개나 여러 개면 "추측해 쓰지 않는다" (`docs/existing-edit-navigation.md`).
- 고수준 `start_workflow` 등 서버가 상태·결정·검증을 강제하는 워크플로 도구도 있다.

**새 문서**: `from_markdown(md, style="report")` 또는 JSON 스펙 `create_document_from_plan(plan)` (`document_plan.v1`, 일정·예산을 계산해 간트·예산표를 그림).

**검증**: 저장 게이트(open-safety·semantic diff). 실제 한글 렌더는 인증된 비공개 큐에 HWPX 를 보내 PDF 를 받는 `render_submit` 방식이다(윈도우 한글을 돌리는 별도 장비 **(추정)**). 이슈에 윈도우 COM 렌더가 다른 한글 창을 닫거나(#335) 숨은 `Hwp.exe` 가 남는(#334) 문제가 기록돼 있다 — COM 을 서버에서 돌릴 때의 전형적인 문제다.

**제3자 비교**: 엔진(python-hwpx 7.3.1)은 HWPX 양식 채우기에서 103쪽 문서 22개 연산을 모두 맞혔고, ZIP 13개 항목 중 `section0.xml` 만 바뀌었다. 한글이 고친 문단의 줄바꿈을 다시 계산하므로 "한글에서 직접 친 것과 가장 가깝다"는 판정. 다만 HWP 입력은 결과가 HWPX 가 된다.

**환경**: Python 3.10+, OS 무관. Apache-2.0. 매우 활발.

### 3.4 Canine89/hwpxskill — XML 직접 + 슬롯 + 가드

Claude 스킬(SKILL.md 760줄 + Python 스크립트). **HWPX 전용**이고 HWP 결과물 요청은 거부하라고 스킬에 적었다.

- **슬롯 인터페이스**: `hwpx_slots.py` 가 편집 가능한 문단·표 칸을 `p:12`, `cell:0:2:1` 같은 키로 JSON 에 뽑는다. 모델은 키에 값만 채워 `edit_hwpx.py --slot-json` 에 넘긴다. 표·그림을 품은 "컨테이너 문단"은 슬롯에서 뺀다(고치면 글이 겹쳐 보이기 때문).
- 보조 모드: `--replace "옛=새"`, `--cell "0,2,1=값"`, `--paragraph-json`.
- run 이 여럿인 문단에 글을 넣을 때 "첫 run 을 무조건 쓰지 않고" `header.xml` 의 `charPr` 를 보고 굵게·색이 없는 본문 run 을 고른다. `<hp:t>` 안의 `<hp:fwSpace>`·`<hp:lineBreak>` 같은 자식 컨트롤은 절대 지우지 않는다.
- **패키징 규칙**: 일반 ZIP 재압축 금지. 원본 ZIP 의 로컬 헤더와 압축 데이터를 그대로 복사하고 바뀐 항목만 교체한다.
- **가드 3종**: `page_guard.py`(원본 문단·칸별 글자 예산과 구조 지문 대비 쪽수 밀림 검사), `content_guard.py`(원문 잔재·자리표시자·필수 키워드), `validate.py`. "레퍼런스가 있으면 결과 쪽수가 같아야 한다"를 필수 기준으로 둔다.
- 새 문서: `templates/` 의 빈 HWPX(공문·회의록·제안서·보고서 header/section XML)에 XML 을 조립 (`build_hwpx.py`).
- 제3자 비교: 19/22. 중첩 표가 든 표에서 **다른 칸에 값을 썼는데 경고가 없었다**. 글자 예산 검사가 빈 칸에 너무 엄격해 기본 실행이 파일을 쓰지 않았다.
- **라이선스 파일이 없다**(이슈 #4 열림). 코드를 가져다 쓸 수 없다.

### 3.5 jkf87/hwpx-skill — 생성 중심 스킬

Claude 스킬. python-hwpx·lxml·jsonschema 를 쓴다 (`requirements-one-shot.txt`). kordoc·hangeul-gosu 의 일부를 가져왔다(`licenses/`).

- **새 문서**: 모델은 "요구 이해와 원고 구성"만 하고 XML·셀 좌표를 쓰지 않는다. JSON 명세(공문 키 `기관명`·`수신`·`제목`…, 또는 Markdown, 또는 v2 의미 블록)를 파일로 저장해 `one_shot.py` 로 한 번에 빌드한다. JSON Schema 로 검사하고 본문·표 칸·그림 해시를 결과와 대조한다. 검사를 통과한 후보만 최종 위치로 옮긴다(원자적 교체).
- **기존 양식**: `fill_hwpx.py analyze → fill → check --strict`.
- HWP 변환: 윈도우에서는 한글 COM(`convert_hwp_hancom.ps1`, `SaveAs(..., "HWPX")`)을 최우선으로 하라고 적었다. 내장 변환기는 복잡한 표에서 한글이 못 여는 HWPX 를 만들 수 있다고 스스로 경고한다.
- 페이지 확인: 윈도우는 한글로 PDF, macOS·Linux 는 rhwp 로 쪽별 SVG 와 쪽 지표(`page_underfull`, `last_page_nearly_empty` 등)를 낸다. "rhwp 는 근사, 최종 확인은 한컴"이라고 명시.
- 편집 지침에 **"linesegarray 를 전수 제거하라"**고 적었는데, 제3자 비교는 "문서 전체를 지우면 손대지 않은 40쪽이 달라졌다"고 반박한다(5절 참고).
- 제3자 비교: 20/22 (추가 3종 중 최고). 칸 안 부분 바꾸기가 없고, 탭이 든 연락처 칸에서 "FAX:" 글자가 사라졌다.

### 3.6 Dayoooun/hwpx-mcp — 상태 있는 세션형 MCP

TypeScript MCP, JSZip 으로 HWPX XML 직접 처리 (mjyoo2/hwp-extension 포크). 도구 125개.

- `open_document` → 여러 편집 → `save_document`, `undo`/`redo` 가 있는 **세션형** 인터페이스. 문서를 메모리 모델로 들고 있다 **(추정: 코드 구조상)**.
- 도구가 아주 잘게 나뉜다: `update_paragraph_text_preserve_styles`, `replace_text_in_cell`, `find_cell_by_label`, `fill_by_path`, `batch_fill_table`, `insert_nested_table`, `render_mermaid_in_cell`, `get_raw_section_xml`/`set_raw_section_xml`(XML 통째 접근) 등.
- 원본 대비 고친 것: 임시 파일 → ZIP 검증 → 원자적 이동, 고친 문단의 lineseg 초기화(글자 겹침 해결), 정규식 대신 깊이 기반 XML 파싱(중첩 표 오인식 해결).
- 제3자 비교(0.3.7): 15/22. 중첩 표를 읽지도 쓰지도 못했고, 칸 안 치환이 글을 중복시켰으며, **대상이 아닌 중첩 표 2개(64칸)가 통째로 사라졌다**. 에이전트는 "16건 성공"이라고 보고했다.
- 이슈: 수식 삽입이 저장에 반영되지 않음(#5), 임의 파일 쓰기 취약점 신고(#3, 닫힘).

### 3.7 ilikeadofai/hwpx-agent-engine — "고치기만, 대신 확실하게"

Rust 독립 엔진. 스타는 없지만 설계가 가장 엄격해서 깊게 봤다.

- **새 문서·문단·개체를 만들지 않는다.** 기존 HWPX 를 깨뜨리지 않고 지정한 곳만 고치는 데 집중한다.
- 명령 57개를 하나의 레지스트리로 CLI(`hae`)·JSON-lines·MCP(`hae-mcp`)가 공유한다. 이름은 `text.replace`(자소 범위, `controls:"preserve"`), `cell.setText`, `table.insertRow`, `paragraph.format`, `form.fill`(라벨 오른쪽·아래 빈칸), `field.setText`, `image.replace` 등.
- **원본 바이트 보존**: 안 고친 ZIP 항목은 재압축 없이 원시 압축 데이터와 로컬 헤더를 그대로. 무편집 내보내기·전체 Undo 후 내보내기가 원본과 SHA-256 이 같다.
- **독립 저장 검증기(`hae-verify`)**: 편집 코드와 무관하게 "원본 + 선언적 요청"만으로 기대 변경을 다시 계산하고, 허용되지 않은 XML·자원 변경이 있으면 저장을 거절한다. 별도 Python 오라클로도 교차 검증한다.
- `command.batch` 원자 실행, `dryRun`, `expectedVersion`(버전 충돌 방지), Undo/Redo 100단계.
- 미리보기는 외부 rhwp 를 bubblewrap 샌드박스로 돌린다(리눅스). 한글 확인은 리눅스 한컴오피스 2020 베타에서만 했다고 밝혔다.
- `docs/research/competitive-matrix.csv` 에 다른 도구 비교가 있다. 여기서 gridi-ai/hancom-mcp 는 본문 문단이 64→32 로 줄고 그림이 사라지는 손상이 기록됐다.
- 라이선스 없음, 커밋은 10월에 멈춤.

### 3.8 jkf87/hwp-mcp — 한글 COM 자동화

이 분야에서 가장 먼저 나온 축(2025-03)이고 스타가 많다. Python MCP.

- `win32com.client.Dispatch("HWPFrame.HwpObject")` 로 **실행 중인 한글 프로그램을 조종**한다 (`src/tools/hwp_controller.py`).
- 도구 모양이 "커서 기반"이다: `hwp_create`, `hwp_open`, `hwp_insert_text`, `hwp_set_font`, `hwp_insert_table(rows, cols)`, `hwp_fill_table_with_data`, `hwp_navigate(direction)`, `hwp_find_text`, `hwp_replace_text`, `hwp_undo`, `hwp_batch_operations`. 모델이 "지금 커서가 어디 있는지"를 머릿속에 들고 있어야 한다.
- 장점: 한글이 직접 저장하므로 파일이 깨질 일이 없고, 쪽 나눔·줄바꿈이 한글 기준이다.
- 제약: **Windows + 한글 설치 필수.** 다른 OS 에서는 `hwp_read_file`(읽기)만 된다. 라이선스 파일 표시 없음.
- 같은 COM 계열의 pyhwpx(martiniifun, MIT)는 제3자 비교에서 **6개 문서를 첫 실행에 모두 ○** 로 끝낸 유일한 도구로 "기준선" 역할을 했다. 대신 함정이 많다: 한 프로세스에서 한글을 두 번 띄우면 연결 오류, `find_replace_all` 의 기본값이 쉼표를 구분자로 봄, 숨긴 한글도 뜨는 순간 화면 포커스를 가져감, 사용자가 같은 순간 한글을 켜면 PID 를 못 가려 `Hwp.exe` 가 남음 등 (bench README 4절 바, 7절).

### 3.9 새 문서 생성 특화 (묶음)

| 대상 | 방식 | 모델이 내는 것 |
|---|---|---|
| UpstageAI/korean-report-hwpx (Python MCP, 도구 10개) | `get_writing_guide`(작성 규칙·구조 스키마) → 모델이 구조 JSON 작성 → `check_structure`(점검·분량) → `build_document`(52개 중앙행정기관 서식 규칙값으로 HWPX 그림) | 구조 JSON |
| yoorrard/hangeul-gosu (스킬, Python) | 자체 엔진(`engine/hwpx.py` 등)으로 XML 조립. 도식·그래프를 그림이 아닌 **한글 표·도형**으로 그려 받는 사람이 고칠 수 있게 함. rhwp+playwright 로 쪽 높이를 재서 꼬리 줄 제거. HWP 양식은 python-hwpx 로 HWPX 로 바꿔 채움 | 블록 명세 |
| martius-hub/hwpx-skill (스킬, Python) | 서식 15종 템플릿 + `make_hwpx_blocks.py spec.json` + `qa_hwpx.py` 검증 | 블록 JSON |
| msjang/pypandoc-hwpx (변환기) | Pandoc AST → HWPX. `--reference-doc=custom.hwpx` 의 스타일·용지를 복제. 장평·자간 같은 세밀한 서식은 빠짐 | Markdown/DOCX/HTML |

공통점: 모델에게 XML 을 쓰게 하지 않는다. **모델은 내용(Markdown·JSON 블록)만, 코드가 조립·검사**한다. 그리고 빈 HWPX 템플릿(한글이 만든 진짜 파일)에서 `header.xml` 스타일을 가져다 쓴다.

### 3.10 기타 (짧게)

- **WhoSia/ChatGPT-Web-HWPX-MCP**: 인증된 원격 MCP(PostgreSQL). 편집을 바로 하지 않고 "준비(stage)"만 한 뒤 **사람이 별도 브라우저 화면에서 승인**해야 적용한다. 리비전 이력·커밋 영수증을 남긴다.
- **leeryong/rhwp-Agent-Skills**: 에이전트가 rhwp-studio(브라우저 편집기)를 **GUI 수준에서 조작**하게 하는 스킬. 접근이 독특하지만 공개 범위가 작다.
- **devxoul/hwpilot**: 제3자 비교에서 HWP 출력이 "파일이 손상되었습니다", 7MB 넘는 HWP 저장 불가, 자체 검사는 통과했는데 한글에서는 손상 — "자체 검증 통과 ≠ 한글에서 열림"의 사례.
- **gridi-ai/hancom-mcp**: hwpx-agent-engine 비교표에서 본문 문단·그림 소실 기록.

---

## 4. 제3자 실측 비교 (hwp-agent-tool-bench)

이 조사의 핵심 근거라 따로 정리한다. 회사 실제 양식 6종(HWP 5, HWPX 1)에 같은 편집 과제(연산 60개)를 주고 **한글 2024 에서 열어** 판정했다. 에이전트의 "성공" 보고는 판정에 쓰지 않았다.

| 도구 | HWP 5종 | HWPX(103쪽, 22연산) | 요점 |
|---|---|---|---|
| pyhwpx (한글 COM) | 전부 ○ | ○ 22/22 | 기준선. 윈도우+한글 필요 |
| rhwp 0.9.2 CLI | 전부 ○ (차이 조금) | △→○ (`--keep-style` 없으면 굵게가 보통으로) | HWP 칸 채우기 채택 |
| hwp-mcp 0.4.0 (rhwp 포장) | ○ 4, △ 1 (HWP→HWPX→HWP 경유) | ○ | rhwp 를 직접 쓰는 것보다 나은 점 없음 |
| kordoc 4.25.86 `patch` | ○ 2, △ 3 | △ (공백·탭 문제) | 읽기는 최고, 쓰기는 공백 깨짐 |
| python-hwpx 7.3.1 | △ (결과가 HWPX) | ○ 22/22 | HWPX 칸 채우기 채택 |
| hwpx-skill (jkf87) | – | △ 20/22 | |
| hwpxskill (Canine89) | – | △ 19/22, 다른 칸에 씀 | |
| hwpx-mcp (Dayoooun) | – | △ 15/22, 중첩 표 64칸 소실 | |
| hwpilot | × 3 | △ 14/22 | |

결론 요지(작성자): "단일 도구로 이기는 것은 없다. 읽기는 kordoc, HWP 칸 채우기는 rhwp, HWPX 칸 채우기는 python-hwpx, 마지막 PDF·쪽 확인은 한글."

비교에서 나온 공통 함정 (README 4절):
1. **"글자처럼 취급" 표**는 쪽을 넘지 못해서, 칸만 채우면 표가 다음 쪽으로 밀리고 아래가 잘린다. 표 속성을 바꿔야 한다 (python-hwpx `fix_page_overflow()`, rhwp `set-table-props`).
2. **줄 배치 정보(linesegarray / LINE_SEG)**: rhwp 는 자기가 계산한 줄바꿈을 파일에 저장해서 한글과 줄 끊김이 다를 수 있다. kordoc·python-hwpx 는 **고친 문단의 줄 배치 정보만** 지워 한글이 다시 계산하게 한다. 문서 전체를 지우면 손대지 않은 쪽까지 바뀐다.
3. 빈 칸의 글자 모양(굵게·색)을 지키려면 명시적으로 유지해야 한다 (rhwp 기본값은 "검정 보통 글씨").
4. 행을 아래로 넣으면 세로 병합이 늘지 않는다 (rhwp·python-hwpx·pyhwpx 모두).
5. 중첩 표 번호를 어떻게 세는지가 도구마다 다르다 (중첩 포함 여부). 잘못 세면 **경고 없이 다른 칸에 쓴다**.
6. 모르는 인자를 조용히 무시하는 도구가 있다 (rhwp MCP 치환에 "몇 번째 것만" 인자가 없는데 넣어도 무시하고 전부 바꿈).

---

## 5. 서식 보존을 위해 다들 하는 일 (공통 기법)

| 기법 | 왜 | 하는 곳 |
|---|---|---|
| 안 고친 ZIP 항목은 원본 바이트 그대로 복사 (재압축 금지) | 한글의 무결성·변조 경고, 쓸데없는 차이 방지 | Canine89, hwpx-agent-engine, kordoc, python-hwpx `mode="patch"` |
| `mimetype` 을 첫 항목·무압축으로 | HWPX 규격 | 대부분 |
| 고친 문단의 `<hp:linesegarray>` 만 삭제 | 지우지 않으면 글자가 겹쳐 보이거나 손상 경고. 전체를 지우면 안 고친 쪽도 바뀜 | kordoc, python-hwpx, Dayoooun, Canine89 (jkf87 은 전수 제거) |
| run 이 여럿이면 "주 run" 을 골라 글을 넣고, 인라인 컨트롤(`fwSpace`·`tab`·`lineBreak`)은 남김 | 강조 서식이 본문에 묻거나 손상 | Canine89, claw-hwp, hwpx-agent-engine(`controls:"preserve"`) |
| 표·그림을 품은 "컨테이너 문단"은 글 수정 대상에서 제외 | 고치면 표 안 글과 겹침 | Canine89, kordoc |
| 새 문단·행은 이웃(같은 부호) 문단·행을 **복제**해서 만듦 | 들여쓰기·글꼴·테두리를 물려받음 | kordoc, claw-hwp, Dayoooun |
| 새 서식은 `header.xml` 에 charPr/paraPr 를 덧붙이거나 안 쓰는 자리 재활용 | 한컴독스가 덧붙인 것의 속성을 지우는 문제 (claw-hwp 실측) | claw-hwp, rhwp |
| 일치가 0개·여러 개면 쓰지 않고 거부 | 엉뚱한 칸 덮어쓰기 방지 | python-hwpx-automation(`expectedCount=1`), claw-hwp |
| 원자적 일괄 적용 (하나라도 실패하면 저장 안 함) 또는 건너뛴 것을 이유와 함께 보고 | 반쯤 고친 파일 방지 | claw-hwp, hwpx-agent-engine, rhwp `run_plan` / kordoc `skipped[]` |
| 저장 뒤 "허용된 변경만 생겼는지" 다시 검사 | 도구 자체 보고는 믿을 수 없음 (bench 사례) | hwpx-agent-engine `hae-verify`, python-hwpx-automation `verify_form_fill`, rhwp `ir_diff` |
| 쪽수 비교 (원본 대비) | 글이 길어져 쪽이 밀리는 것 감지 | Canine89 `page_guard`, jkf87 `--expected-pages`, rhwp `hwp_verify` |

---

## 6. 비교 표

### 6.1 파일 처리와 환경

| 대상 | 파일 처리 | HWP 직접 편집 | 리눅스에서 | 한글 필요 | 언어 | 라이선스 |
|---|---|---|---|---|---|---|
| kordoc | XML 직접(HWPX) + 레코드 패치(HWP) | ○ (글자만, 구조 변경은 HWPX 대체본) | ○ | × | Node | MIT |
| rhwp | 자체 엔진 | ○ | ○ (리눅스 바이너리 배포) | × | Rust | MIT |
| treesoop/hwp-mcp | rhwp + XML 직접 | rhwp 도구로만 ○ | ○ | × | Node | MIT |
| claw-hwp | XML 직접(HWPX) + CFB 섹터 패치(HWP) + rhwp(읽기) | ○ | ○ | × | Node | MIT |
| python-hwpx(-automation) | 라이브러리 | × (HWPX 로 변환해 냄, HWP 쓰기는 실험) | ○ | × | Python | Apache-2.0 |
| Canine89/hwpxskill | XML 직접 (lxml) | × (거부) | ○ | × | Python | 없음 |
| jkf87/hwpx-skill | XML 직접 + python-hwpx | × (COM 또는 내장 변환) | ○ (변환·렌더 제외) | 변환 때 권장 | Python | MIT |
| Dayoooun/hwpx-mcp | XML 직접 (JSZip) | × | ○ | PDF 내보내기만 | Node | MIT |
| hwpx-agent-engine | XML 직접 (자체) | × (읽기만) | ○ | × | Rust | 없음 |
| jkf87/hwp-mcp | 한글 COM | ○ (한글이 함) | × | **○** | Python | 표시 없음 |

### 6.2 모델에게 주는 인터페이스

| 대상 | 위치 지정 방법 | 편집 단위 | 새 문서 | 일괄·원자성 |
|---|---|---|---|---|
| kordoc | 없음 (Markdown diff 로 자동 대응) | 문서 전체를 Markdown 으로 고쳐 제출 | Markdown → 프리셋 서식 | 한 번에, 못 한 것은 `skipped[]` |
| rhwp / hwp-mcp | 표 번호·행·열, 문단 번호, 찾을 글, 누름틀 이름 | 도구 하나에 연산 하나 (`run_plan` 은 묶음) | 빈 문서 + 글 삽입 | `run_plan` 만 원자적 |
| claw-hwp | 표 번호(중첩 포함)·행·열, 최상위 문단 번호, 찾을 글, 자리표시자 | JSON 연산 배열 | `create.js` 연산 배열 | 원자적 |
| python-hwpx-automation | 노드 경로 + 문단 안 글자 범위 `text[s:e]`, 이름표, 앵커(정확히 1개) | 명령 배열 (`apply_document_commands`) | Markdown 또는 JSON 계획 | 원자적, 리비전 확인 |
| Canine89 | 슬롯 키 `p:12`, `cell:0:2:1` | 키→값 JSON | 템플릿 + XML 조립 | 스크립트 한 번 |
| jkf87/hwpx-skill | 양식 분석 결과 | 값 JSON | JSON 명세 → 원샷 빌드 | 검사 통과 후보만 저장 |
| Dayoooun | 문단 번호, 표 번호, 이름표, 경로 | 도구 하나에 연산 하나 (세션) | `create_document` | 세션 저장 시점 |
| hwpx-agent-engine | 노드 ID / 자소 범위 | 명령 배치 | 지원 안 함 | 원자적 + 독립 검증 |
| jkf87/hwp-mcp | **커서 위치** (navigate, find) | 키보드·메뉴 동작 하나씩 | 한글로 새 문서 | 없음 |

도구 수: kordoc 약 25, korean-report-hwpx 10, treesoop 51(기본)/220, Dayoooun 125, python-hwpx-automation 128, rhwp 184. 많은 쪽은 하나같이 "기본 노출을 줄이는 프로필"을 두게 됐다.

---

## 7. 우리 앱에 주는 시사점

우리 조건: Python 백엔드, 리눅스 Docker, 개발자 맥에 한글 없음. 이미 `view_document_for_edit`(번호 붙인 문단 보기) + `edit_document`(`old_text` 바꾸기와 문단·표 연산을 한 번에, 원본은 두고 새 버전 저장, 못 한 것은 건너뛰고 이유 보고) 구조가 DOCX·PPTX 에 있다 (`backend/app/tools/documents.py`).

### 7.1 접근 방식별 장단점

| 방식 | 장점 | 단점 | 리눅스 Docker |
|---|---|---|---|
| A. 한글 COM | 결과가 한글 그 자체. 쪽·줄바꿈이 정확. 제3자 비교 1위 | Windows + 한글 라이선스 필요. 프로세스 관리·포커스·잔류 `Hwp.exe` 문제. 커서 기반이라 모델 인터페이스가 나쁨 | **불가** (별도 윈도우 장비를 큐로 붙이는 방법뿐, python-hwpx-automation `render_submit` 처럼) |
| B. XML 직접 (lxml) | 의존성 최소, 우리 DOCX/PPTX 방식(`ooxml.py` 류)과 같은 결. 바이트 보존을 완전히 통제 | 함정(lineseg, run 분할, 중첩 표, charPr 재사용, 글자처럼 취급 표)을 직접 다 막아야 함. 제3자 비교에서 XML 직접 스킬들이 중첩 표에서 조용히 틀림 | ○ |
| C. 라이브러리 (python-hwpx) | 순수 Python + lxml, 네트워크 코드 없음. `mode="patch"` 로 안 고친 항목 보존, `MutationReport`. 제3자 비교 HWPX 채우기 1위. 중첩 표 주소 `tables[i].cell(r,c).tables[k]` | 7.0 에서 API 이름이 크게 바뀜(옛 예제 안 맞음), 빠르게 변함. 버전 고정 필요 | ○ |
| C'. rhwp (하위 프로세스) | HWP 바이너리를 HWP 그대로 고칠 수 있는 거의 유일한 선택. 리눅스 바이너리·SHA256 배포. SVG/PNG 렌더로 미리보기 | 고친 문단의 줄바꿈을 rhwp 가 계산해 저장(한글과 다를 수 있음). 쪽수 계산이 한글과 다를 수 있음. `--keep-style` 같은 옵션을 놓치면 서식 변함. 렌더용 웹폰트 내려받기 기능(끌 수 있음) | ○ |
| D. 변환 (HWP→HWPX, MD→HWPX) | HWP 입력을 받으면서 편집 코드는 HWPX 하나로 유지 | 결과 형식이 바뀜(HWP → HWPX). 사용자가 HWP 제출이 필요하면 한글에서 다시 저장해야 함 | ○ |

**추천 조합 (추정, 설계 때 검증 필요)**: HWPX 편집·생성은 B 또는 C 를 Python 안에서. HWP 입력은 처음에는 "HWPX 로 바꿔 고치고 HWPX 로 낸다"(D)로 시작하고, HWP 제자리 편집이 꼭 필요해지면 rhwp CLI 를 하위 프로세스로 붙이는 것을 검토. COM 은 우리 환경에서 뺀다.

B 와 C 중 고르는 기준:
- python-hwpx 를 쓰면 제3자 실측으로 검증된 부분(칸 채우기, 중첩 표, 줄 배치 재계산, 패치 저장)을 그대로 얻는다. 대신 엔진이 우리 손 밖에서 빠르게 바뀐다.
- XML 직접은 DOCX/PPTX 에서 우리가 이미 걸어온 길이고, "어떤 바이트가 바뀌는지"를 완전히 통제한다. 대신 5절의 기법을 전부 직접 구현해야 한다.
- 섞는 방법도 있다: 읽기·위치 계산·검증은 python-hwpx 로, 실제 수정은 우리 XML 패치로 **(추정)**.

### 7.2 모델에게 줄 인터페이스 — 쓸 만한 것

1. **기존 두 도구 구조를 그대로 확장**하는 것이 가장 자연스럽다. HWPX 도 "번호 붙인 문단 보기 → `old_text` 정확 복사 → 한 번 호출에 모든 수정 → 새 버전"으로 간다. 조사한 도구 중 이 모양(보기 + 연산 배열 + 원자/건너뜀 보고)이 claw-hwp, python-hwpx-automation, hwpx-agent-engine 의 공통 형태다.
2. **보기 결과에 표 칸 주소를 붙인다.** 중첩 표가 한국 서식의 핵심이므로 "몇 번째 표"를 셀 때 중첩 포함 여부를 하나로 정하고, 보기 화면과 편집 연산이 **같은 번호 체계**를 써야 한다 (claw-hwp 가 2026-06 에 이 때문에 규칙을 바꿈, Canine89·hwpx-skill 은 여기서 다른 칸에 씀). 예: `[t3 r2 c1] ...`, 중첩은 `[t3 r2 c1 / t1 r0 c0]` 같은 경로 **(추정)**.
3. **찾기-바꾸기는 문단 안에서 run 과 인라인 컨트롤을 건너 찾게** 한다 (claw-hwp `replace_text`, python-hwpx-automation `text[s:e]`). treesoop/hwp-mcp 처럼 `<hp:t>` 하나 안에서만 찾으면 모델이 적은 글을 못 찾는 일이 잦다.
4. **모호하면 쓰지 않는다.** 일치가 여러 개인데 범위를 안 정했으면 거부하고 후보를 보여준다 (python-hwpx-automation `expectedCount=1`, claw-hwp 의 중복 자리표시자 거부). DOCX 에서 우리가 쓰는 `replace_all` + "결과에서 바뀐 문단 확인" 방식과 같은 결이다.
5. **양식 채우기 전용 연산**: "이름표 옆 칸 채우기"(`find_cell_by_label`, `form.fill`, kordoc `fill_form`)는 한국 서식에서 자주 쓰인다. 표 좌표를 세는 것보다 모델 실수가 적다 **(추정)**. 칸 글을 통째로 바꿀 때는 빈 칸의 글자 모양 유지를 기본값으로 한다 (rhwp `--keep-style` 교훈).
6. **새 문단·새 행은 이웃을 복제**하는 연산으로 준다 (kordoc 의 "같은 항목 부호 문단 복제", claw-hwp `insert_table_row`). 행 추가 뒤 세로 병합 보정이 필요하다는 점을 기억.
7. **kordoc 식 "Markdown 통째 고쳐 내기"는 따라 하지 않는 편이 낫다.** 모델 부담은 적지만 공백·탭이 깨지고, 대응이 안 되면 문서를 새로 쓰는 대체본이 틀을 무너뜨렸다. 우리 DOCX 도 `old_text` 정확 일치 방식이다.
8. **도구 수를 늘리지 말 것.** 125~220개를 노출한 도구들이 모두 기본 프로필을 줄이는 쪽으로 돌아섰다. 우리처럼 `edit_document` 하나에 `op` 종류를 늘리는 방식이 맞다.
9. **도구 결과에 "건너뜀 + 이유"와 "바뀐 곳 목록"을 넣는다.** rhwp 의 "부분 실패는 오류가 아니라 데이터" 구분, kordoc 의 `skipped[]`, 우리 기존 결과 형식과 같다.

### 7.3 새 문서 생성

- 조사한 생성 도구는 모두 **모델은 내용(Markdown 또는 JSON 블록)만, 코드가 HWPX 조립**이다. XML 을 모델에게 쓰게 하는 곳은 없다. 우리 DOCX·PPTX 생성 도구와 같은 방향이다.
- 시작점은 **한글이 만든 진짜 빈 HWPX 템플릿**(header.xml 의 글꼴·charPr·paraPr·borderFill 이 다 들어 있는 것)이다. 문단·표는 템플릿 안 견본 요소를 복제해 만든다 (Canine89 `templates/`, claw-hwp `insert_table` 의 "기존 표 복제, 없으면 한컴독스로 만든 표를 박아 둔 기본값"). 우리 개발 맥에 한글이 없으므로 템플릿 파일을 어디서 얻을지(공개 라이선스 견본, 또는 한컴독스(웹)로 한 번 만들어 두기 **(추정)**)를 설계 때 정해야 한다.
- 표가 크면 "글자처럼 취급"을 끄고 머리행 반복을 켜야 쪽을 넘는다 (jkf87 `typeset` 패스).

### 7.4 검증 — 한글 없이 어디까지

- **구조 검증은 반드시 우리 코드로**: ZIP 항목 목록·순서, `mimetype`, XML 파싱, ID 참조(charPrIDRef 등), 표 `rowCnt`/`colCnt`/`cellAddr` 일관성, "안 고친 항목 바이트 동일", "고친 곳만 바뀌었는지" 차이 검사. 에이전트·도구의 자체 보고는 믿을 수 없다는 게 제3자 비교의 가장 큰 교훈이다 (hwpilot 은 자체 검사 통과 후 한글에서 손상, Dayoooun 은 "16건 성공" 보고 후 중첩 표 소실).
- **눈 확인은 rhwp 렌더(SVG/PNG)로 근사**할 수 있다. 리눅스 바이너리가 있어 Docker 에 넣을 수 있다. 다만 쪽수·줄바꿈이 한글과 다를 수 있으므로 "참고용 미리보기"로만 쓴다 (jkf87·kordoc·hwpx-agent-engine 모두 같은 단서를 단다).
- **최종 확인은 한글**: 한글에서 열어 경고 창이 없는지, 고친 칸이 맞는지. 개발 중에는 한글이 있는 다른 PC 나 한컴독스(웹)에서 사람이 확인하는 절차가 필요하다 **(추정)**. 테스트 문서 몇 개를 정해 두고 바뀔 때마다 확인하는 회귀 목록을 만들 것을 권한다.

### 7.5 피해야 할 것 (이슈·실측에서)

- 표 구조 편집 뒤 `rowCnt`·`cellAddr`·병합 정보를 안 맞추는 것 (treesoop #8).
- 표·머리말이 든 문단(컨테이너 문단)의 글을 통째로 바꾸는 것, 0번 문단의 구역 속성(`secPr`) 날리기 (treesoop #5).
- 서식 바꾸기가 공유 charPr/paraPr 를 직접 고쳐 문서 전체 서식이 바뀌는 것 (treesoop #6). 바꿀 때는 복제한 새 ID 를 쓰고 그 run 만 다시 가리킨다.
- 그림 삽입 시 manifest·BinData·`<hp:pic>` 중 하나라도 빠지는 것 (treesoop #7: 한글 종료).
- `linesegarray` 를 문서 전체에서 지우는 것 (bench 4절 나).
- 라이선스 없는 저장소 코드 가져오기 (Canine89, hwpx-agent-engine, jkf87/hwp-mcp). 설계 아이디어만 참고한다.

---

## 8. 출처

### 저장소 (읽은 커밋, 2026-12-17 기준)

- chrisryugj/kordoc `2f2e8c3` — https://github.com/chrisryugj/kordoc (`src/mcp/tools-*.ts`, `src/roundtrip/patcher.ts`, `src/roundtrip/hwp5-patch.ts`, `src/hwpx/com-fallback.ts`)
- edwardkim/rhwp (README, `mydocs/manual/mcp_integration_guide.md`, GitHub API 로 읽음) — https://github.com/edwardkim/rhwp
- treesoop/hwp-mcp `781fc3f` — https://github.com/treesoop/hwp-mcp (README, 이슈 #5~#8)
- DoHyun468/claw-hwp `b3c3f9e` — https://github.com/DoHyun468/claw-hwp (`plugins/claw-hwp/skills/hwp/SKILL.md`, `references/hwpx-edit-ops.md`, `scripts/cell-patch.js`)
- airmang/python-hwpx-automation `69b943b` — https://github.com/airmang/python-hwpx-automation (`docs/tool-contract.md`, `docs/agent-command-v2.md`, `docs/existing-edit-navigation.md`, 이슈 #334·#335)
- airmang/python-hwpx `e621931` — https://github.com/airmang/python-hwpx (README 의 `mode="patch"`)
- Canine89/hwpxskill `cb5f25b` — https://github.com/Canine89/hwpxskill (`SKILL.md`, 이슈 #4)
- jkf87/hwpx-skill `cb0caea` — https://github.com/jkf87/hwpx-skill (`SKILL.md`, `requirements-one-shot.txt`)
- Dayoooun/hwpx-mcp `33711d3` — https://github.com/Dayoooun/hwpx-mcp (README, `package.json`, 이슈 #3·#5·#22)
- ilikeadofai/hwpx-agent-engine `84045f6` — https://github.com/ilikeadofai/hwpx-agent-engine (README, `docs/research/competitive-matrix.csv`)
- jkf87/hwp-mcp `8d5fbe5` — https://github.com/jkf87/hwp-mcp (`hwp_mcp_stdio_server.py`, `src/tools/hwp_controller.py`)
- UpstageAI/korean-report-hwpx `a0efb37` — https://github.com/UpstageAI/korean-report-hwpx (README)
- yoorrard/hangeul-gosu `658db25` — https://github.com/yoorrard/hangeul-gosu (README, `SKILL.md`, `requirements.txt`)
- martius-hub/hwpx-skill `4cda975` — https://github.com/martius-hub/hwpx-skill (README)
- WhoSia/ChatGPT-Web-HWPX-MCP `d6defc1` — https://github.com/WhoSia/ChatGPT-Web-HWPX-MCP (README)
- leeryong/rhwp-Agent-Skills_by_BLUESKY `22b71ac` — https://github.com/leeryong/rhwp-Agent-Skills_by_BLUESKY (README)
- vivaelmomento/hwp-agent-tool-bench `a9ad29a` — https://github.com/vivaelmomento/hwp-agent-tool-bench (README 1~7절)

### 메타데이터만 확인

- msjang/pypandoc-hwpx — https://github.com/msjang/pypandoc-hwpx (README)
- martiniifun/pyhwpx — https://github.com/martiniifun/pyhwpx
- devxoul/hwpilot — https://github.com/devxoul/hwpilot (판정은 bench 기록)
- gridi-ai/hancom-mcp — https://github.com/gridi-ai/hancom-mcp (판정은 hwpx-agent-engine 비교표)
