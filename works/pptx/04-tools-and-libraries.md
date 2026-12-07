# PPTX 도구·라이브러리 조사

PowerPoint 파일(PPTX)을 프로그램으로 만들고 고치는 도구를 조사했다.
"LLM 에게 어떤 도구를 주는가"(MCP 서버)와 "그 밑에서 무엇으로 파일을 만지는가"(라이브러리)를 나눠서 본다.
마지막 절에 우리 앱에 주는 시사점을 정리했다.

> 표기: 코드에서 직접 확인한 것은 파일 경로와 커밋을 적었다. 직접 확인하지 못하고 미루어 짐작한 것은 **(추정)** 이라고 적었다.

---

## 1. 조사 대상과 방법

### 1.1 대상

| 분류 | 대상 | 확인 방법 |
|---|---|---|
| MCP 서버 | GongRzhe/Office-PowerPoint-MCP-Server | 코드 정독 (커밋 `3631ba2`, 2025-12-31), GitHub 이슈 |
| MCP 서버 | swak/pptx-mcp | PyPI 설명 페이지 (0.8.3) |
| MCP 서버 | ykuwai/ppt-mcp | 검색 결과만 (PyPI 페이지가 열리지 않음) |
| 참고 (MCP 아님) | Anthropic 공개 skill `skills/pptx` | 코드 일부 확인 (커밋 `c82f95b`). 자세한 분석은 같은 폴더의 `02-anthropic-pptx-skill.md` |
| 라이브러리 (Python) | python-pptx | 코드 확인 (커밋 `278b47b`, 1.0.2), GitHub 이슈 |
| 라이브러리 (JS) | PptxGenJS | 코드 확인 (커밋 `3c9ec1b`, 4.0.1) |
| 라이브러리 (JS) | pptx-automizer | 코드·문서 확인 (커밋 `7b8bc72`, 0.9.4) |
| Markdown→슬라이드 | Marp CLI, Slidev, Pandoc | 공식 문서 |
| 미리보기 | LibreOffice headless, Gotenberg, 브라우저용 JS 렌더러 | 문서, npm 레지스트리, Dockerfile |

### 1.2 방법

- 저장소는 `git clone --depth 1` 로 받아 **읽기만** 했다. 설치·실행은 하지 않았다.
- npm 주간 다운로드 수는 2026-12-07 기준 npm API 값이다. 인기의 지표일 뿐 품질 지표는 아니다.

---

## 2. MCP 서버 도구 설계 비교

### 2.1 GongRzhe/Office-PowerPoint-MCP-Server (가장 유명한 것)

python-pptx 위에 FastMCP 로 도구를 얹은 서버다. GitHub 별 약 1.7천 개.
README 는 "32개" 와 "34개" 를 섞어 쓰지만, 코드의 `@app.tool` 을 세면 **37개**다.

#### 도구 목록 (코드 기준)

| 모듈 (파일) | 도구 | 하는 일 |
|---|---|---|
| presentation_tools.py (7) | `create_presentation`, `create_presentation_from_template(template_path)`, `open_presentation(file_path)`, `save_presentation(file_path)`, `get_presentation_info`, `get_template_file_info`, `set_core_properties` | 파일 열기/만들기/저장 |
| content_tools.py (8) | `add_slide(layout_index, title, background_*)`, `get_slide_info`, `extract_slide_text`, `extract_presentation_text`, `populate_placeholder(slide_index, placeholder_idx, text)`, `add_bullet_points`, `manage_text(operation=add/format/validate/format_runs, …)`, `manage_image` | 슬라이드 추가, 글자·그림 |
| structural_tools.py (4) | `add_table(rows, cols, left, top, width, height, data…)`, `format_table_cell`, `add_shape`, `add_chart(chart_type, left, top, width, height, categories, series…)` | 표·도형·차트 |
| template_tools.py (7) | `list_slide_templates`, `apply_slide_template`, `create_slide_from_template`, `create_presentation_from_templates`, `get_template_info`, `auto_generate_presentation(topic, slide_count…)`, `optimize_slide_text` | 자체 JSON 디자인 템플릿 |
| professional_tools.py (3) | `apply_professional_design`, `apply_picture_effects`, `manage_fonts` | 색 구성, 그림 효과, 글꼴 |
| 기타 (각 1) | `update_chart_data`, `add_connector`, `manage_hyperlinks`, `manage_slide_masters`(list/get_layouts/get_info 만), `manage_slide_transitions` | |
| ppt_mcp_server.py (3) | `list_presentations`, `switch_presentation`, `get_server_info` | 여러 파일 전환 |

#### 설계 특징

| 항목 | 방식 | 근거 |
|---|---|---|
| 상태 | 열린 파일을 **서버 메모리의 dict** 에 두고 `presentation_id` 로 고른다. 저장은 `save_presentation` 을 따로 불러야 한다 | `ppt_mcp_server.py:30-32` |
| 슬라이드·도형 지정 | **0부터 세는 번호** (`slide_index`, `shape_index`, `placeholder_idx`). 안정된 ID 는 쓰지 않는다 | `tools/content_tools.py` 전반 |
| 위치 | 새 도형은 인치 단위 좌표(`left/top/width/height`)를 LLM 이 직접 준다 | `tools/structural_tools.py:19-26` |
| 여러 기능 묶기 | `operation` 문자열 하나로 여러 동작을 고른다 (`manage_text`, `manage_hyperlinks` 등) — 우리 `edit_document` 의 `op` 와 같은 발상 | `tools/content_tools.py:300` |
| 레이아웃·placeholder | `add_slide(layout_index)` 는 템플릿 레이아웃을 번호로 고른다. placeholder 채우기는 `placeholder.text = text` | `utils/content_utils.py:91-101` |
| "템플릿" | 두 가지가 섞여 있다. ① 사용자 .pptx/.potx (`PPT_TEMPLATE_PATH`) ② 자체 JSON 디자인 23종 (`slide_layout_templates.json`). ②는 PowerPoint 레이아웃이 아니라 **좌표를 박은 텍스트 상자·도형 묶음**이다 | `slide_layout_templates.json` |
| 글자 넘침 | 글자 수 × 글자 폭 추정으로 글꼴 크기를 고른다. 폭 표는 `iltj`(좁음), `mwMW`(넓음) 같은 **라틴 문자 기준**뿐이다. 한글처럼 폭이 넓은 글자는 실제보다 좁게 잡힐 것이다 **(추정)** | `utils/template_utils.py:30-68` |

#### 기존 파일 편집에 약한 점

- **슬라이드 삭제·순서 변경·복제 도구가 없다.** 발표자 노트(notes) 도구도 없다 (`grep notes` 결과 없음).
- 글자 바꾸기가 `placeholder.text = …`, `text_frame.text = …` 방식이다. python-pptx 에서 이 방식은 **문단을 서식 없는 run 하나로 합친다**. 굵게·색 같은 원래 서식이 사라진다.
- 결과를 눈으로 확인하는 도구(이미지 렌더링)가 없다.

#### 알려진 문제 (GitHub 이슈)

| 이슈 | 내용 |
|---|---|
| #19 | 만든 파일을 다음 호출에서 못 찾음. 원인은 상태가 서버 프로세스 메모리에만 있어서 (작성자 답변: "presentation state is not persisted between separate MCP server invocations") |
| #27, #4, #23 | 저장 위치를 모르겠다 / 저장이 안 된다 |
| #39, #41 | 생성 중 서버가 불안정하거나 죽음 |
| #35 | 독일어 움라우트 인코딩 문제 — 비영어 텍스트 처리가 약하다는 신호 |
| #36 | 슬라이드 비율 변경 요청 |
| #24 | FastMCP 버전 호환 문제 |

이슈 대부분이 2025-12-31 이후 답이 없다. 사실상 관리가 멈춘 상태로 보인다 **(추정)**.

### 2.2 다른 PPTX MCP 서버

| 서버 | 기반 | 도구 설계의 특징 | 우리에게 볼 점 |
|---|---|---|---|
| **swak/pptx-mcp** (PyPI 0.8.3) | python-pptx 로 보임 (패키지 태그, `engine/editor.py`) | 41개. 기획(`plan_presentation` → `create_from_plan`), 슬라이드 단위 편집(`update_slide`, `delete_slide`, `move_slide`, `duplicate_slide`, `reorder_slides`, `add_speaker_notes`), 요소 단위 편집(`list_slide_elements`, `modify_element`, `batch_modify_elements`, `find_and_replace`), 검토(`review_presentation`, `validate_slide_layout` — 글자 넘침 규칙 포함), **체크포인트**(`create_checkpoint`, `restore_checkpoint`) | 슬라이드 번호로 지정한다. "목록 보기 → 요소 지정 → 묶음 수정 → 검토" 흐름과 체크포인트가 우리 "보기 → edit_document → 버전" 흐름과 닮았다 |
| **ykuwai/ppt-mcp** | Windows COM 으로 **실행 중인 PowerPoint** 를 조종 | 130개 넘는 도구 | PowerPoint 가 있는 Windows 에서만 동작. 서버에서 돌리는 우리 앱에는 맞지 않는다 |
| (참고) **Anthropic `skills/pptx`** | MCP 가 아니라 "스크립트 + 지침" | 새로 만들기는 PptxGenJS 스크립트, 편집은 **압축 풀기 → `ppt/slides/slideN.xml` 직접 수정 → 다시 압축**. 구조 작업용 스크립트(`add_slide.py` 복제, `clean.py` 고아 파트 정리), `validate.py`(스키마·관계 검사), LibreOffice→PDF→이미지로 눈 검사 | 우리 DOCX 방식(lxml 로 XML 직접 수정)과 같은 방향. 자세한 내용은 `02-anthropic-pptx-skill.md` |

### 2.3 도구 설계 비교 요약

| 관점 | GongRzhe | swak/pptx-mcp | Anthropic skill | 우리 DOCX 도구 |
|---|---|---|---|---|
| 지정 방식 | 0부터 번호 | 슬라이드 번호 | XML 파일명(`slide2.xml`) | `[p12]` 문단 번호 |
| 상태 | 서버 메모리 | 파일 + plan_id | 디스크의 풀린 폴더 | DB 의 버전 |
| 기존 서식 보존 | 약함 (`.text =`) | 알 수 없음 | 강함 (XML 직접) | 강함 (run 최소 수정) |
| 슬라이드 삭제/이동/복제 | 없음 | 있음 | 있음 (스크립트) | (해당 없음) |
| 결과 검증 | 없음 | 규칙 기반 검토 | 스키마 검사 + 이미지 렌더링 | 미리보기·diff 패널 |
| 되돌리기 | 없음 | 체크포인트 | 원본 파일 보관 | 버전 |

**정리:** 유명한 MCP 서버(GongRzhe)는 "새 파일을 좌표로 그리기"에 맞춰져 있고 "기존 파일을 서식 그대로 고치기"에는 약하다. 우리 목표(사용자가 올린 파일을 고치고 버전 관리)에 더 가까운 것은 swak 의 슬라이드·요소 단위 도구 구성과 Anthropic skill 의 XML 직접 수정 방식이다.

---

## 3. 라이브러리별 할 수 있는 것 / 없는 것

### 3.1 python-pptx (Python)

- 최신 1.0.2 (2024-08-07). 그 뒤로 2년 넘게 릴리스·커밋이 없다. 별 3.6천, 열린 이슈 549개 (2026-12 기준).
- **유지보수 상태: 사실상 정지.** 큰 기능 요청이 수년째 열려 있다.

| 기능 | 가능? | 설명 / 근거 |
|---|---|---|
| 새 슬라이드 추가 (레이아웃 지정) | O | `slides.add_slide(layout)` (`src/pptx/slide.py:268`) |
| placeholder 채우기 | O | `slide.placeholders[idx]` |
| 텍스트 run 단위 수정 | O | `run.text` 로 바꾸면 서식 유지. `text_frame.text = …` 는 서식이 사라짐 |
| 표 만들기·셀 수정 | O | 셀 병합도 가능 |
| 네이티브 차트 만들기 | O | 막대/선/원/분산/영역/도넛/버블/레이더 등. 차트 안에 넣을 엑셀 데이터 파일도 만든다 (XlsxWriter 필요) |
| 차트 데이터 교체 | O | `chart.replace_data()` |
| 그림 추가 | △ | PNG/JPEG 등. SVG/EMF 는 `add_picture` 가 못 읽는다 (Anthropic skill 지침에도 언급) |
| 발표자 노트 | O | `slide.notes_slide.notes_text_frame` |
| 레이아웃·마스터 읽기 | O | 이름으로 찾기 `get_by_name`, 안 쓰는 레이아웃 지우기 `remove` (`slide.py:373, 390`) |
| 레이아웃·마스터 새로 만들기 | X | API 없음 |
| **슬라이드 삭제** | X | 이슈 [#67](https://github.com/scanny/python-pptx/issues/67), [#956](https://github.com/scanny/python-pptx/issues/956) 열림. 흔한 우회: `prs.slides._sldIdLst` 에서 `sldId` 를 지우고 `drop_rel` |
| **슬라이드 복제** | X | 이슈 [#132](https://github.com/scanny/python-pptx/issues/132) 열림. 우회: 도형 XML 을 deepcopy 하고 그림·차트 관계를 손으로 다시 연결 — 차트·SmartArt 가 있으면 깨지기 쉽다 |
| **슬라이드 순서 변경** | X (공식 API 없음) | 우회: `_sldIdLst` 안의 `sldId` 요소 순서를 바꾼다 |
| SmartArt | X | 이슈 [#83](https://github.com/scanny/python-pptx/issues/83). 읽기·쓰기 모두 없음. 파일에 있으면 건드리지 않고 남긴다 |
| 애니메이션·전환 | X | XML 직접 수정 필요 |
| 글자 넘침 자동 맞춤 설정 | O | `text_frame.auto_size`, `word_wrap` — 파일에 "PowerPoint 가 열 때 줄여라" 표시만 한다. 실제 줄이는 계산은 PowerPoint 가 한다 |
| 글자 크기 계산 (`fit_text`) | △ | 글꼴 파일(TrueType)을 읽어 맞는 크기를 계산한다 (`src/pptx/text/text.py:78-102`). 글꼴 파일이 서버에 있어야 하고, 단순한 경우만 맞다 |
| 모르는 XML 보존 | O | 슬라이드 XML 을 lxml 트리로 통째로 들고 있으므로 모르는 요소도 그대로 남는다 |
| 원본과 바이트 동일 저장 | △ | 이미지·테마·SmartArt 같은 "모르는 파트"는 받은 바이트 그대로 쓴다. 그러나 **슬라이드·레이아웃·마스터·노트·차트·presentation.xml** 은 고치지 않았어도 저장 때 lxml 로 다시 직렬화한다 (`src/pptx/opc/package.py:403-405`, `opc/oxml.py:56-61`, 등록 목록 `src/pptx/__init__.py:36-64`). 내용은 같지만 바이트는 달라질 수 있다 |

### 3.2 PptxGenJS (JavaScript)

- 4.0.1 (2025-06). 별 6.4천, npm 주간 약 780만. **새 파일 만들기 전용**이고 기존 파일을 열 수 없다.

| 기능 | 가능? | 설명 |
|---|---|---|
| 텍스트, 도형, 그림, 미디어 | O | 브라우저·Node 모두 동작 |
| 네이티브 차트 | O | area, bar, bar3D, bubble, doughnut, line, pie, radar, scatter + 콤보 (`src/core-enums.ts:109-120`) |
| 표 + 자동 쪽 나눔 | O | `autoPage`. HTML `<table>` → 슬라이드 변환(`tableToSlides`) |
| 마스터 | △ | `defineSlideMaster()` 는 이름과 달리 **레이아웃**을 하나 만든다. 마스터 자체와 테마 색은 바꿀 수 없다 (Anthropic skill 지침에 정리됨) |
| 글자 넘침 | △ | `fit: 'shrink'/'resize'` 는 PowerPoint 가 열 때 처리하라는 표시일 뿐 |
| 기존 파일 열기·편집 | X | |
| 출력 품질 | △ | 일부 옵션 조합(누적 막대의 `outEnd` 라벨, 보조 축 설정 누락, `#` 붙은 색)에서 **PowerPoint 가 손상으로 판단하는 파일**을 만든다. LibreOffice 와 python-pptx 는 열어 주므로 놓치기 쉽다 (Anthropic skill `SKILL.md` "gotchas") |

### 3.3 pptx-automizer (Node)

- 0.9.4, 2026-12 에도 활발히 커밋. npm 주간 약 26만.
- 핵심 발상: **잘 디자인된 .pptx 템플릿 슬라이드를 골라서 복사해 붙이고, 그 안의 도형을 이름으로 찾아 고친다.**

| 항목 | 내용 |
|---|---|
| 동작 방식 | `loadRoot(뿌리 파일)` + `load(템플릿 파일들)` → `addSlide('템플릿', 번호, 콜백)` → 콜백에서 `slide.modifyElement('도형이름', [modify.setText(...)])`. 모든 호출은 **대기열**에 쌓였다가 `write()` 때 한 번에 실행된다 |
| 내부 | JSZip 으로 ZIP 을 열고 xmldom 으로 XML 을 직접 고친다. 슬라이드를 옮길 때 그림·차트·노트 같은 관련 파트와 관계를 함께 복사한다 (`src/classes/related-content-copier.ts`, `slide-notes-copier.ts`) |
| 도형 지정 | 도형 **이름** 또는 PowerPoint 가 붙이는 `creationId` (슬라이드 `p14:creationId`, 도형 `a16:creationId`). 번호보다 안정적 (`docs/selectors.md`) |
| 텍스트 | `{{태그}}` 치환(서식은 템플릿 것을 물려받음), 여러 문단·목록, HTML → 텍스트 |
| 차트·표 | 템플릿에 있는 차트의 데이터를 바꾼다. 새 요소가 필요하면 PptxGenJS 로 만들어 끼운다 |
| 한계 | 애니메이션은 범위 밖 (도형을 넣고 빼면 애니메이션 ID 가 어긋나 파일 손상 가능). 레이아웃 추가·수정 불가. **"기존 파일의 한 요소만 고치고 나머지는 그대로"를 직접 지원하지 않는다** — 모든 슬라이드를 대기열로 다시 통과시켜야 한다 (`docs/limitations.md`) |

### 3.4 한눈에 보기

| | python-pptx | PptxGenJS | pptx-automizer | lxml 직접 (우리 DOCX 방식) |
|---|---|---|---|---|
| 언어 | Python | JS | Node | Python |
| 새로 만들기 | O | O (가장 쉬움) | 템플릿 조합 | 어렵다 (모든 파트를 손으로) |
| 기존 파일 고치기 | O | X | △ (다시 조립) | O |
| 손 안 댄 부분 바이트 유지 | △ | 해당 없음 | △ (추정) | **O** |
| 슬라이드 삭제/이동/복제 | 우회 필요 | 해당 없음 | 추가·제외 방식 | 직접 구현 |
| 네이티브 차트 생성 | O | O | 템플릿/PptxGenJS | 매우 어렵다 |
| SmartArt | 보존만 | X | 복사만 | 보존만 |
| 유지보수 | 정지 | 보통 | 활발 | (lxml 자체는 활발) |

---

## 4. Markdown → 슬라이드 도구

| 도구 | PPTX 결과 | 글자 편집 가능? | 템플릿 | 필요한 것 |
|---|---|---|---|---|
| **Marp CLI** | 기본은 **슬라이드를 그림으로 렌더링해서 배경에 깐** PPTX ("usually consists of pre-rendered background images"). 노트는 들어감 | 기본 X. `--pptx-editable` 은 **실험 기능**: 재현도가 낮고, 노트 미지원, 복잡한 테마는 오류 가능 | Marp CSS 테마 (PowerPoint 마스터 아님) | 크롬/엣지/파이어폭스. editable 은 LibreOffice Impress 도 필요 |
| **Slidev** | `--format pptx` 는 **그림** ("text will not be selectable") | `--format pptx-editable` 은 도형으로 다시 만든다. SVG·Mermaid·수식은 그림으로 남고, 안 되는 슬라이드는 통째로 그림 | Vue 테마 | Playwright(Chromium) |
| **Pandoc** | **진짜 PowerPoint 레이아웃과 placeholder 를 쓴다** | O | `--reference-doc` 로 사용자 .pptx/.potx 지정 | pandoc 실행 파일 |

### Pandoc pptx 가 레이아웃을 고르는 규칙

reference doc 에 아래 7개 **이름**의 레이아웃이 있어야 한다 (이름별 첫 번째 것을 씀. 없으면 경고하고 기본 reference 것을 씀).

| 레이아웃 이름 | 언제 쓰나 |
|---|---|
| Title Slide | 첫 슬라이드 (메타데이터 title/author/date) |
| Section Header | 슬라이드 수준보다 위 제목 ("구역" 표지) |
| Two Content | `::: columns` 안에 `::: column` 이 두 개 이상 |
| Comparison | 두 단 중 한쪽이 "글 + 그림/표" |
| Content with Caption | 두 단이 아닌데 "글 다음 그림/표" |
| Blank | 내용이 비었거나 노트만 있음 |
| Title and Content | 그 밖의 모든 슬라이드 |

- 슬라이드 나누기: `--slide-level` 제목 또는 `---` 가로줄.
- 노트: `::: notes` 블록 → 발표자 노트.
- Pandoc 은 pptx **읽기**도 한다 (슬라이드마다 `## ` 제목 + 내용).
- 한계: 레이아웃 이름이 영어 기본 이름이어야 한다. **한국어판 PowerPoint 로 만든 템플릿은 레이아웃 이름이 "제목 슬라이드", "제목 및 내용" 처럼 한국어일 수 있어 매칭이 안 될 수 있다 (추정).** 디자인은 placeholder 배치까지만 따르고, 카드·아이콘 같은 꾸밈은 없다.

출처: [Pandoc 매뉴얼 – PowerPoint layout choice](https://pandoc.org/MANUAL.html#powerpoint-layout-choice), [Marp CLI README](https://github.com/marp-team/marp-cli), [Slidev Exporting](https://sli.dev/guide/exporting)

**정리:** Marp·Slidev 는 "웹 슬라이드를 PPTX 로 내보내기"라서 결과를 PowerPoint 에서 고치기 어렵다. 우리처럼 "Markdown 이나 사용자 템플릿에서 **편집 가능한** 새 파일 만들기"에 맞는 건 Pandoc 방식(이름 있는 레이아웃 + placeholder 채우기)이다. 다만 Pandoc 을 직접 쓰기보다 **같은 규칙을 python-pptx 나 lxml 로 우리가 구현**하는 편이 의존성(외부 실행 파일)과 한국어 레이아웃 이름 문제를 피하기 쉽다.

---

## 5. 미리보기·렌더링 방법 (한글 글꼴 포함)

### 5.1 서버에서 이미지로 렌더링: LibreOffice headless

`soffice --headless --convert-to pdf deck.pptx` → `pdftoppm` 으로 PNG. 가장 흔한 방법이다 (Anthropic skill 도 이 방법).

| 문제 | 내용 |
|---|---|
| 글꼴이 없으면 한글이 네모(□)로 나옴 | 리눅스 이미지에 CJK 글꼴이 없으면 생긴다. 가벼운 LibreOffice 이미지는 `fonts-noto-cjk`(약 200MB)를 일부러 뺀다 |
| 글꼴 대체로 줄바꿈이 달라짐 | 한국 문서는 보통 "맑은 고딕"을 쓰는데 리눅스엔 없다. Noto Sans CJK KR 등으로 바뀌면 글자 폭이 달라져 **PowerPoint 와 다른 곳에서 줄이 바뀐다.** 넘침 판정이 틀릴 수 있다 |
| 동아시아 문자 간격 | LibreOffice 의 아시아 문자 간격 처리 때문에 한 줄에 들어가야 할 글이 두 줄로 나뉜다는 보고가 있다 ([ask.libreoffice.org](https://ask.libreoffice.org/t/libreoffice-pdf-conversion-breaks-text-layout-due-to-asian-typography-spacing-how-to-disable-it-via-command-line/129142)) |
| 버전별 회귀 | LibreOffice 7 에서 한/일 텍스트 문제가 생기고 6.4 로 되돌리면 사라졌다는 버그 보고가 있다 (검색 요약으로 확인, 버그 번호는 tdf#148039 또는 tdf#158033 — 페이지가 봇 차단으로 열리지 않아 어느 쪽인지 미확인) |
| 이 Mac 에서의 경험 | 이전 DOCX 작업에서 **이 Mac 의 headless LibreOffice 는 한글을 아예 빠뜨렸다** (Apple SD 고딕 Neo, 나눔 글꼴을 지정해도). macOS Quick Look(`qlmanage`)은 한글을 제대로 그렸다 |
| PowerPoint 와의 차이 | LibreOffice 가 열어 주는 파일도 PowerPoint 는 손상으로 볼 수 있다. 렌더링 성공 ≠ 유효한 파일 |

**대안: 별도 컨테이너로 분리.**

- **Gotenberg** (LibreOffice 를 HTTP API 로 감싼 도커 이미지)는 이미지 안에 `fonts-noto-cjk`, Carlito(Calibri 대체), Caladea(Cambria 대체), Liberation 글꼴을 미리 넣는다 ([gotenberg/build/Dockerfile](https://github.com/gotenberg/gotenberg/blob/main/build/Dockerfile) 90-106행). 한글이 네모로 나오는 문제는 피할 수 있지만, 맑은 고딕과 폭이 다른 문제는 남는다.
- 직접 만든다면: Debian 계열 이미지에 `libreoffice-impress`, `fonts-noto-cjk`, `fonts-nanum`, `fonts-crosextra-carlito`, `fonts-crosextra-caladea` 설치 + 변환을 백엔드와 다른 컨테이너에서 실행 (변환 중 멈춤·메모리 사용 격리). `fc-match "Malgun Gothic"` 으로 어떤 글꼴로 바뀌는지 확인 가능.
- 맑은 고딕 파일은 라이선스상 리눅스 이미지에 넣어 배포하기 어렵다 **(추정)**. 그래서 서버 렌더링은 "대략 맞는 미리보기"로 보는 게 현실적이다.

### 5.2 브라우저에서 바로 그리기: JS 렌더러

지금 프런트엔드는 DOCX 미리보기에 `docx-preview` 를 쓴다. PPTX 에도 비슷한 라이브러리들이 있다.

| 패키지 | 최신 (날짜) | 주간 다운로드 | 라이선스 / 소스 | 그리는 방식 | 메모 |
|---|---|---|---|---|---|
| **pptx-preview** | 1.0.7 (2025-10) | 약 31만 | npm 패키지는 무료(ISC 표기), **소스는 비공개** (유료 제공) | DOM, 차트는 echarts | 가장 많이 쓰임. `init(el, {width, height}).preview(arrayBuffer)` 로 간단. 소스가 없어 문제 생기면 고칠 수 없다 |
| **pptxviewjs** | 1.2.0 (2026-12) | 약 15만 | MIT | Canvas, 차트는 Chart.js(선택) | 표 병합 셀 지원. 글꼴은 "페이지에 있는 글꼴"로 그림 → 한글은 브라우저 글꼴 대체에 맡김 |
| **pptx-glimpse** | 5.3.1 (2026-09) | 약 1.5만 | MIT | **SVG/PNG**, Node(22+)와 브라우저 둘 다 | LibreOffice 없이 서버에서 PNG 썸네일을 만들 수 있다. 편집 세션 API 도 있음. 글꼴 처리 세부는 미확인 |
| pptx-browser | 4.1.5 (2026-02) | 약 0.8만 | MIT | Canvas, SVG/PDF 내보내기 | 신생, 사용자 적음 |
| @meshesha/pptxjs | 2.0.0 (2026-11) | — | MIT | DOM | 오래된 PPTXjs 의 새 버전 |
| pptxtojson | 3.0.2 (2026-11) | 약 20만 | MIT | PPTX → JSON 만 | 렌더러를 직접 만들 때 파서로 사용 |

공통 한계 **(추정)**: 브라우저 렌더러는 PowerPoint 의 줄바꿈·자동 줄이기·SmartArt·일부 차트를 정확히 따라 하지 못한다. LibreOffice 보다 충실도가 낮은 경우가 많다. 대신 사용자 PC 의 글꼴(맑은 고딕이 있는 Windows 등)로 그리므로 **한글은 오히려 실제에 가깝게 보일 수 있다.**

### 5.3 방법 비교

| 방법 | 장점 | 단점 | 쓰임새 |
|---|---|---|---|
| 브라우저 JS 렌더러 | 서버 부담 없음, 즉시, docx-preview 와 같은 구조 | 충실도 낮음, 라이브러리마다 빈틈 | 패널의 빠른 미리보기 |
| LibreOffice 별도 컨테이너 | 충실도 비교적 높음, PNG 로 남길 수 있음 (버전 썸네일, diff, LLM 시각 검사) | 컨테이너 무거움(수백 MB), 변환 수 초, 글꼴 대체 | 버전 썸네일, 변경 전후 이미지 비교 |
| pptx-glimpse (Node) | LibreOffice 없이 PNG | 충실도·한글 처리 미검증 | LibreOffice 대안 후보 |
| macOS Quick Look | 이 Mac 에서 한글 잘 나옴 | 개발 Mac 에서만, 서버 불가 | 개발 중 눈 검사 |

---

## 6. 우리에게 주는 시사점

### 6.1 편집: python-pptx 보다 lxml 직접 수정

| 판단 기준 | lxml 직접 | python-pptx |
|---|---|---|
| 손 안 댄 파트 바이트 유지 (DOCX 원칙) | **지킬 수 있다** | 슬라이드·레이아웃·마스터·노트·차트 XML 은 저장 때마다 다시 직렬화 |
| 기존 DOCX 코드와 일관성 | ZIP 열기, 파트 교체, 버전 저장 흐름 재사용 | 다른 모델(객체 API)을 하나 더 익혀야 함 |
| run 단위 최소 수정 | `a:p/a:r/a:t` 를 직접 고치면 됨 (DOCX `w:p/w:r/w:t` 와 같은 모양) | 가능하나 결국 `_element` 로 내려가는 일이 많다 |
| 슬라이드 삭제/이동/복제 | `presentation.xml` 의 `sldIdLst` + 관계 파일 + `[Content_Types].xml` 을 직접 다룸 (Anthropic skill `add_slide.py`/`clean.py` 가 참고 자료) | 공식 API 없음 → 어차피 XML 우회 |
| 유지보수 위험 | lxml 은 활발 | 2024-08 이후 정지 |
| 차트 새로 만들기 | **매우 어렵다** (chart XML + 내장 엑셀 파일) | 쉽다 |

**권장:**

1. **기존 파일 편집은 lxml 직접 수정**으로 한다. 이전 초안 계획(`a:p/a:r/a:t`, `sldIdLst` 순서, placeholder, 표, 노트, autofit 경고)이 맞는 방향이고, Anthropic skill 도 같은 방식이다.
2. **python-pptx 는 "선택적 보조"로만** 둔다. 후보 쓰임새: ① 새 파일 만들기(바이트 유지가 의미 없음) ② 새 네이티브 차트 만들기. 이 경우에도 결과는 "새 파일"로 다루고, 기존 파일 편집 경로에는 섞지 않는다. 의존성을 늘리고 싶지 않다면 1단계에서는 아예 빼도 된다 — 차트는 "기존 차트의 숫자 바꾸기"부터 lxml 로 시작하는 편이 쉽다 (차트 XML 의 캐시 값 + 내장 엑셀 둘 다 고쳐야 함에 주의).
3. **도형·슬라이드 지정은 번호 + 안정 ID 를 함께** 보여준다. GongRzhe 의 0부터 번호 방식은 삭제·이동 후 번호가 밀려 LLM 이 헷갈린다. `p:sldId/@id`(슬라이드), `p:cNvPr/@id`(도형) 를 함께 보여주면 우리 `[p12]` 방식과 비슷하게 쓸 수 있다 (예: `[s3 #4] 제목: …`). pptx-automizer 가 이름·`creationId` 로 지정하는 것도 같은 이유다.
4. **글자 바꾸기에서 `.text =` 방식(서식 날리기)을 피한다.** GongRzhe 의 가장 큰 약점이다. DOCX 처럼 run 을 최소로 고친다.
5. **좌표를 LLM 이 정하게 하지 않는다.** 새 요소는 레이아웃의 placeholder 를 채우는 방식을 기본으로 한다. 좌표 지정 도구는 넘침·겹침 문제를 LLM 에게 떠넘긴다.
6. **글자 넘침은 "경고"로만.** GongRzhe 의 글자 폭 추정은 라틴 문자 기준이라 한글에 안 맞는다. 정확한 측정은 글꼴 파일이 필요하고 그마저 PowerPoint 와 다르다. 이전 초안대로 "글자 수가 원래보다 크게 늘었다 + autofit 설정 여부"를 결과에 알려주는 정도가 현실적이다.
7. **도구 목록은 작게.** GongRzhe 의 37개, swak 의 41개는 LLM 에게 부담이다. 우리 DOCX 처럼 `view_…` + `edit_…(op 목록)` 두 개 축을 유지하고, swak 의 op 종류(슬라이드 추가/삭제/이동/복제, 노트, 찾아 바꾸기, 요소 수정)를 `op` 로 흡수하는 편이 낫다.

### 6.2 새로 만들기

- Pandoc 의 규칙(레이아웃 **이름**으로 고르고 placeholder 를 채움)을 본떠, **사용자 템플릿 또는 기본 템플릿의 레이아웃에 Markdown 을 채우는** 방식을 권한다. DOCX 의 "Markdown 또는 사용자 템플릿에서 생성"과 대응된다.
- 레이아웃은 이름이 아니라 **placeholder 종류(`type="title"`, `body`, `ctrTitle`, `subTitle` …)와 개수로 고르는** 것이 한국어판 템플릿에도 안전하다 **(추정)**.
- Marp·Slidev 는 결과가 그림 위주라 편집 가능한 산출물에 맞지 않는다. PptxGenJS 는 품질이 좋지만 Node 런타임과 "손상 파일" 함정이 있어, Python 백엔드인 우리에게는 우선순위가 낮다.

### 6.3 미리보기

1. **1단계: 브라우저 렌더러**로 패널 미리보기를 만든다. 지금 `docx-preview` 와 같은 구조다.
   - 후보: `pptxviewjs`(MIT, 소스 공개) 를 먼저 시험. `pptx-preview` 는 가장 많이 쓰이지만 소스 비공개라 개인 학습 프로젝트에선 고치거나 들여다볼 수 없는 점을 감안한다.
   - 한글 샘플 파일(맑은 고딕, 표, 차트 포함)로 두세 개를 비교해서 고른다.
2. **2단계(선택): 버전 썸네일·변경 전후 비교 이미지**가 필요해지면 LibreOffice 를 **별도 컨테이너**(Gotenberg 또는 직접 만든 이미지 + `fonts-noto-cjk`, `fonts-nanum`)로 둔다. 백엔드 컨테이너에 LibreOffice 를 넣지 않는다.
   - 이 이미지는 "대략 맞는" 것으로 다루고, 넘침 판정의 근거로 쓰지 않는다 (맑은 고딕 → 대체 글꼴 폭 차이).
   - LibreOffice 대신 `pptx-glimpse`(Node, PNG) 도 후보로 시험해 볼 만하다.
3. 개발 중 눈 검사는 이 Mac 의 Quick Look 을 쓴다 (headless LibreOffice 는 이 Mac 에서 한글을 빠뜨림).
4. **렌더링 성공은 유효성 검사가 아니다.** PowerPoint 만 거부하는 파일이 있으므로, 편집 뒤 구조 검사(관계 대상 존재, Content_Types 등록, `sldIdLst` 와 파일 일치, ID 중복)를 우리 코드에서 한다. Anthropic skill 의 `validate.py` 가 검사 항목 참고 자료다.

---

## 7. 출처

### 저장소 (읽은 커밋)

- GongRzhe/Office-PowerPoint-MCP-Server `3631ba2` — `ppt_mcp_server.py`, `tools/*.py`, `utils/content_utils.py`, `utils/template_utils.py`, `slide_layout_templates.json` — https://github.com/GongRzhe/Office-PowerPoint-MCP-Server
  - 이슈 #19, #23, #24, #27, #35, #36, #39, #41 — https://github.com/GongRzhe/Office-PowerPoint-MCP-Server/issues
- scanny/python-pptx `278b47b` (1.0.2) — `HISTORY.rst`, `src/pptx/__init__.py`, `src/pptx/opc/package.py`, `src/pptx/opc/oxml.py`, `src/pptx/slide.py`, `src/pptx/text/text.py` — https://github.com/scanny/python-pptx
  - 이슈 #67, #83, #132, #956 — https://github.com/scanny/python-pptx/issues
- gitbrent/PptxGenJS `3c9ec1b` (4.0.1) — `src/core-enums.ts`, `src/core-interfaces.ts`, `README.md` — https://github.com/gitbrent/PptxGenJS
- singerla/pptx-automizer `7b8bc72` (0.9.4) — `README.md`, `docs/limitations.md`, `docs/selectors.md`, `docs/text.md`, `src/classes/` — https://github.com/singerla/pptx-automizer
- anthropics/skills `c82f95b` — `skills/pptx/SKILL.md`, `skills/pptx/scripts/` — https://github.com/anthropics/skills

### 문서·페이지

- swak/pptx-mcp — https://pypi.org/project/pptx-mcp/0.8.3/ , https://github.com/swak/pptx-mcp
- ykuwai/ppt-mcp — https://pypi.org/project/ppt-mcp/0.1.6/ (페이지 열람 실패, 검색 요약만 사용)
- Marp CLI — https://github.com/marp-team/marp-cli
- Slidev Exporting — https://sli.dev/guide/exporting
- Pandoc 매뉴얼 (PowerPoint layout choice, Speaker notes, reference-doc) — https://pandoc.org/MANUAL.html
- Gotenberg Dockerfile — https://github.com/gotenberg/gotenberg/blob/main/build/Dockerfile
- LibreOffice 아시아 문자 간격 줄바꿈 질문 — https://ask.libreoffice.org/t/libreoffice-pdf-conversion-breaks-text-layout-due-to-asian-typography-spacing-how-to-disable-it-via-command-line/129142
- LibreOffice 버그 (미확인 후보) — https://bugs.documentfoundation.org/show_bug.cgi?id=148039 , https://bugs.documentfoundation.org/show_bug.cgi?id=158033
- LibreOffice Docker 글꼴 설치 글 — https://oneuptime.com/blog/post/2026-02-08-how-to-run-libreoffice-in-docker-for-document-conversion/view
- npm 레지스트리·다운로드 API (2026-12-07 조회) — pptx-preview, pptxviewjs, pptx-glimpse, pptx-browser, @meshesha/pptxjs, pptxtojson, pptxgenjs, pptx-automizer
  - pptx-preview 데모 — https://501351981.github.io/pptx-preview/examples/dist/
  - pptxviewjs — https://github.com/gptsci/pptxviewjs
  - pptx-glimpse — https://github.com/hirokisakabe/pptx-glimpse
- 이 프로젝트의 이전 기록: 이 Mac 의 headless LibreOffice 가 DOCX 한글을 빠뜨리고 Quick Look 은 정상 (2026-11-24 DOCX 작업 메모)
