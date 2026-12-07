# 오픈소스 AI 발표자료 생성기 분석

> 오픈소스 AI 발표자료 생성기 다섯 개(+논문 두 편)가 **"자연어 요청 → 좋은 PPTX"** 를 어떻게 만드는지, 그리고 **이미 만든 덱을 어떻게 고치는지** 코드를 직접 읽고 정리했다.
> 목적은 우리 앱(FastAPI + LangGraph, 코드 실행 샌드박스 없음)에 PPTX 생성·수정을 넣을 설계 재료를 모으는 것이다.
> 코드는 읽기만 했고 실행하지 않았다. 코드로 확인하지 못하고 짐작한 부분은 **(추정)** 이라고 적었다.
> Anthropic `pptx` 스킬은 `02-anthropic-pptx-skill.md` 에서 따로 다뤘으므로, 여기서는 비교할 때만 언급한다.

---

## 0. 한눈에 보는 결론

- 다섯 개 모두 **LLM 에게 PPTX 를 직접 쓰게 하지 않는다.** LLM 은 항상 **중간 표현**(JSON, XML, HTML, Python 코드)을 내고, 프로그램이 그것을 PPTX 로 바꾼다.
- 중간 표현은 크게 세 가지다.
  1. **"빈칸 채우기" JSON** — 미리 만든 레이아웃의 칸(제목, 본문, 이미지…)에 들어갈 내용만 LLM 이 쓴다. (Presenton Standard, PPTAgent, SlideDeck AI)
  2. **작은 전용 마크업** — `<BULLETS>`, `<TIMELINE>` 같은 태그 몇십 개로 슬라이드 구조를 고르게 한다. (presentation-ai)
  3. **자유 HTML/코드** — LLM 이 HTML/CSS 나 python-pptx 코드를 직접 쓴다. 자유도가 높은 대신 넘침·겹침 검사가 꼭 필요하다. (Presenton Smart, DeepPresenter, AutoPresent)
- **품질을 실제로 올리는 장치**는 거의 같다: 글자 수 상한(칸마다), 레이아웃 카탈로그와 선택 규칙, 넘침(overflow) 자동 검사, **렌더링한 이미지를 다시 모델에게 보여 주는 시각 검토**, 실패 시 오류 메시지를 넣어 재시도.
- **기존 덱 편집**은 대부분 "자기 앱이 만든 덱"(자체 JSON/XML 모델)에서만 된다. 사용자가 올린 임의의 PPTX 를 원본 그대로 고치는 기능은 다섯 개 중 **아무도 제대로 갖고 있지 않다.** 올린 PPTX 는 "템플릿 재료"로만 쓴다(Presenton, PPTAgent).
- 우리에게 맞는 방향(요약): **템플릿 기반 "빈칸 채우기" JSON 을 기본**으로 하고, 렌더링 → 이미지 검토 루프를 붙이며, 기존 PPTX 편집은 이미 있는 DOCX 편집 방식(OOXML 직접 편집, 안 건드린 부분 그대로 유지)을 확장한다. 자세한 내용은 7장.

---

## 1. 조사 대상과 방법

### 1.1 저장소, 커밋, 라이선스

모두 `git clone --depth 1` 로 받아 읽었다. 날짜는 마지막 커밋 날짜.

| 대상 | 저장소 | 커밋 | 날짜 | 라이선스 | 비고 |
|---|---|---|---|---|---|
| Presenton | github.com/presenton/presenton | `53ffcb777719` | 2026-12-03 | Apache 2.0 | PPTX 변환기(`@presenton/export-core`)는 별도 저장소에서 바이너리로 내려받음 |
| presentation-ai | github.com/allweonedev/presentation-ai | `43fe74abd567` | 2026-06-05 | MIT | Next.js 단일 앱 |
| PPTAgent (현재 main) | github.com/icip-cas/PPTAgent | `9dacac53ac9e` | 2026-11-08 | MIT | 지금은 코딩 에이전트용 "스킬"만 남아 있음 |
| PPTAgent (논문 코드 포함 태그) | 같은 저장소, 태그 `v1.1.38` | `2419d30b134a` | 2026-06-28 | MIT | `pptagent/`(논문 1) + `deeppresenter/`(논문 2) |
| AutoPresent | github.com/para-lost/AutoPresent | `98e0c012e894` | 2025-05-26 | MIT | 연구용 코드 |
| SlideDeck AI | github.com/barun-saha/slide-deck-ai | `153ba9ad1941` | 2026-11-28 | MIT | Streamlit 앱 + 파이썬 패키지 |

여섯 번째 대상은 추가하지 않았다. 가장 중요한 후보인 Anthropic `pptx` 스킬(`c82f95bc9d46`, Apache 2.0)은 이미 `02` 문서에서 다뤘다.

### 1.2 논문

| 논문 | arXiv | 관련 코드 |
|---|---|---|
| PPTAgent: Generating and Evaluating Presentations Beyond Text-to-Slides (EMNLP 2025) | 2501.03936 | PPTAgent `pptagent/` |
| DeepPresenter: Environment-Grounded Reflection for Agentic Presentation Generation (ACL 2026) | 2602.22839 | PPTAgent `deeppresenter/` |
| AutoPresent: Designing Structured Visuals from Scratch (SlidesBench 포함) | 2501.00912 | AutoPresent |

### 1.3 라이선스 주의점

- 다섯 개 모두 MIT 또는 Apache 2.0 이라 **코드를 가져다 쓸 수 있다**(저작권 고지 유지).
- 예외 1: PPTAgent 의 `deeppresenter/html2pptx/html2pptx.js` 첫 줄에 "Originally based on Anthropic Skills, modified and enhanced by PPTAgent team" 라고 적혀 있다. 원본인 Anthropic 스킬 v1 의 `html2pptx.js` 는 **독점 라이선스**였다(02 문서 1.2절). 따라서 이 파일은 MIT 로 안심하고 쓰기 어렵다 **(추정: 법적 판단 아님)**.
- 예외 2: Presenton 의 PPTX 변환 엔진 `@presenton/export-core` 는 이 저장소에 소스가 없다. `scripts/sync-presentation-export.cjs` 가 `github.com/presenton/presenton-export/releases` 에서 내려받는다. 그 저장소 README 는 "This Contains the Releases of the Presenton Export" 한 줄뿐이고 라이선스 표시도 없다. **변환 방식은 코드로 확인할 수 없었다.**

---

## 2. 대상별 분석

각 대상마다 같은 순서로 본다: 파이프라인 → LLM 이 내는 중간 표현 → 프롬프트 → 레이아웃/테마 선택 → 이미지·아이콘·차트 → PPTX 내보내기 → 편집 → 품질 장치 → 모델 → 약점.

---

### 2.1 Presenton

가장 "제품"에 가까운 앱. FastAPI(파이썬) 백엔드 + Next.js 프런트엔드 + Electron 데스크톱. 생성 방식이 두 가지다(`docs/presentation-generation-modes.md`).

- **Standard**: 미리 만든 고정 레이아웃에 내용을 채운다. 개요(outline) 검토 단계가 있다.
- **Smart**: LLM 이 슬라이드 HTML(Tailwind)을 직접 쓴다. 템플릿을 안 쓴다.

#### 파이프라인 (Standard)

| 단계 | 하는 일 | 파일 |
|---|---|---|
| 1. 개요 | 주제·첨부·웹검색 결과로 슬라이드별 Markdown 개요 생성. 사용자가 개요를 고칠 수 있다 | `servers/fastapi/utils/llm_calls/generate_presentation_outlines.py` |
| 2. 레이아웃 고르기 | 개요 전체 + 레이아웃 목록을 주고 "슬라이드마다 레이아웃 번호" 배열을 받는다 | `generate_presentation_structure.py` |
| 3. 슬라이드 내용 | 고른 레이아웃의 **JSON 스키마**에 맞춰 내용 JSON 생성(슬라이드마다 한 번) | `generate_slide_content.py` |
| 4. 이미지·아이콘 | 이미지 프롬프트 → 스톡 검색 또는 이미지 생성, 아이콘 질의 → 임베딩 검색 | `services/image_generation_service.py`, `services/icon_finder_service.py` |
| 5. 렌더링·내보내기 | 웹 화면에서 렌더링한 슬라이드를 export-core 가 PPTX/PDF 로 변환 | `services/export_task_service.py` (+ 외부 바이너리) |

인텐트(의도) 파악은 따로 없다. 대신 UI 에서 **슬라이드 수, 언어, 톤, 분량(concise/standard/text-heavy), 제목 슬라이드·목차 포함 여부**를 받아 프롬프트에 넣는다. 질문을 되묻는 단계는 없다.

#### 중간 표현

- 개요: 슬라이드마다 `## 제목` + Markdown 본문.
- 레이아웃 선택: 숫자 배열. 프롬프트 예시 그대로 `[0, 1, 2, 3, 4]`.
- 슬라이드 내용: 레이아웃에서 만든 JSON 스키마를 따르는 JSON. 스키마는 "사람이 고칠 수 있는(decorative=false) 요소"만으로 만든다(`templates/v2/schema.py`).
- 레이아웃 자체(템플릿 V2)도 JSON 이다. 실제 예(`templates/general/template.json`, `title_description_image` 레이아웃의 텍스트 요소, 일부 생략):

```json
{"type": "text", "position": {"x": 0, "y": 0}, "size": {"width": 530, "height": 118.79},
 "font": {"size": 60, "family": "Poppins", "color": "#111827", "bold": true},
 "runs": [{"text": "Product Overview"}],
 "decorative": false, "name": "primary_heading", "max_length": 25, "min_length": 8}
```

  → 칸마다 **글자 수 하한·상한(`min_length`, `max_length`)** 이 붙어 있다. 넘침을 막는 핵심 장치다. 좌표계는 1280×720 고정.

#### 프롬프트 (핵심만 인용)

개요(`generate_presentation_outlines.py`):
> "Slide outlines are a user-visible content plan, not a production brief. … Do not write phrases such as 'create a bar chart', 'add an image', … For any chart request, include a compact Markdown table with labels and numeric values."
> "Give each slide one clear purpose and split overloaded topics across multiple slides."

→ "차트 만들어줘" 같은 **제작 지시가 슬라이드 글로 새어 나오지 않게** 막고, 차트 요청은 **Markdown 표 데이터**로 바꿔 둔다. 다음 단계가 표를 보고 차트 레이아웃을 고른다.

레이아웃 선택(`generate_presentation_structure.py`):
> "If content contains table, then select either table layout or graph layout. … Don't select layout with image unless content contains image or the user explicitly requests imagery."
> "Must select a layout that supports n-1 charts for n columns."
> "Adjacent slide layouts should be different unless instructed/necessary otherwise."

슬라이드 내용(`generate_slide_content.py`):
> "Never exceed max character limits; do not clip mid-sentence to fit—rephrase instead."
> "Treat chart, layout, styling, positioning, and other visual instructions as production controls. … never emit those instructions … as a title, body, label, table cell, or speaker note."

#### 템플릿·테마

- 내장 템플릿 9종(`templates/*/template.json`): general, modern, executive 등. 각각 레이아웃 10여 개 + 테마(색 16개, 폰트).
- **사용자 PPTX 로 템플릿 만들기(Template V2)** 가 가장 눈에 띈다(`docs/template-v2.md`, `templates/v2/certified_generation.py`). 순서:
  1. 올린 PPTX 를 요소 JSON 으로 바꾸고, **슬라이드마다 렌더링한 미리보기 이미지**를 함께 받는다.
  2. 슬라이드마다 비전 모델을 여러 번 부른다: 차트·표 찾기 → 고칠 수 있는 칸 vs 장식 구분 → 반복되는 영역(카드 그리드 등) 찾기 → **칸별 안전한 글자 수 계산**.
  3. 결과를 검증해 "인증된(certified)" 레이아웃으로 저장. 실패하면 원본 모양을 그대로 쓰는 대체 레이아웃으로 물러난다.
  4. 비슷한 컴포넌트끼리 묶고, 색·폰트를 의미 역할(primary, background…)로 정리.
- 문서 원문: "A source PPTX plus raw JSON is not enough for template creation. Rendered slide previews are required because appearance and semantic grouping depend on the actual pixels."

#### 이미지·아이콘·차트

- 이미지: Pexels, Pixabay(스톡) 또는 OpenAI/Gemini/ComfyUI 등 생성 모델 중 설정으로 고른다(`image_generation_service.py`). LLM 은 영어 이미지 프롬프트만 쓴다("Icon Query And Image Prompt Language: English").
- 아이콘: 아이콘 이름을 fastembed(`AllMiniLML6V2`) 로 임베딩해 두고, LLM 이 쓴 질의어와 가장 가까운 아이콘을 찾는다(`icon_finder_service.py`).
- 차트: 레이아웃의 chart 요소에 데이터를 채운다. Smart 모드는 Chart.js 를 쓴다("Use real Chart.js charts … never substitute generated chart images").

#### PPTX 내보내기

- 슬라이드 모델(JSON)을 프런트엔드가 화면에 그리고, Node 프로세스(`runner.mjs` → `@presenton/export-core`)가 URL 을 열어 PPTX/PDF 로 바꾼다(`export_task_service.py` 의 `export_from_url`).
- README 는 "Fully editable PPTX export" 라고 한다. 변환 엔진 소스가 없어 **텍스트가 네이티브 텍스트 상자인지 직접 확인하지 못했다.** 요소 JSON 에 좌표·폰트·run 이 다 있으므로 요소별 네이티브 도형으로 바꿀 것으로 본다 **(추정)**.

#### 편집

- 자체 덱 편집은 매우 풍부하다. 채팅 에이전트가 도구 30여 개로 덱을 고친다(`services/chat/tools.py`): `getSlideAtIndex`, `searchSlide`, `updateElement`, `addComponent`, `getAvailableBlocks`, `addNewSlideLayout`, `generateAssets` …
- 채팅 시스템 프롬프트(`services/chat/prompts.py`)의 규칙이 참고할 만하다:
  > "Inspect the current deck state with the smallest useful discovery tool before editing. Choose the narrowest mutating tool that can satisfy the request."
  > "User slide numbers are 1-based. Tool slide indexes are 0-based."
  > "Do not add primitive title, header … elements when a suitable reusable block/component exists. Fetch the block, adapt its returned component JSON, and preserve its typography …"
  > "Treat add/insert/include requests as additive: preserve existing substantive charts, tables, images, text …"
- 슬라이드 하나 고치기(`utils/llm_calls/edit_slide.py`): 현재 슬라이드 JSON + 사용자 요청 → 같은 스키마의 새 JSON. "Do not change Image prompts and Icon queries if not asked for in prompt."
- **사용자가 올린 PPTX 를 원본 그대로 고치는 기능은 없다.** 올린 PPTX 는 템플릿 재료(또는 PPTX→HTML 변환 후 참고)로만 쓴다.

#### 품질 장치

- 칸별 `max_length`/`min_length`, 반복 그룹의 최대 개수(인증된 한계 안에서만 늘리고 줄임).
- 구조화 출력(JSON Schema) + 검증 실패 시 재시도("Invalid structured responses are retried and validated before use").
- Smart 모드의 **넘침 방지 프롬프트**(`generate_smart_presentation.py` `SMART_OVERFLOW_PREVENTION_PROMPT`):
  > "Plan vertical space before writing HTML. Budget the title, subtitle, content, footer, padding, gaps, and line heights …"
  > "Use this font-size step-down ladder when space is tight: 48, 43, 36, 32, 28, 24, 20, 18, 16, 14. Never reduce body text below 14px."
  > "Never use … `line-clamp-*`, `truncate`, `text-ellipsis`, or intentional clipping on text containers."
- Smart 모드 HTML 을 정적 검사(`utils/smart_slide_layout.py`): 음수 margin/translate, 절대 위치, 임의 px 값 등을 정규식·HTML 파서로 찾는다.
- 렌더링 이미지를 모델에게 다시 보여 주는 검토 루프는 생성 경로에서 찾지 못했다(템플릿 만들 때만 비전 사용).

#### 모델

OpenAI, Anthropic, Google, Bedrock, OpenRouter, Ollama 등 다수. 템플릿 만들기에는 비전 모델 필수, 출력 16,000 토큰 권장(`docs/template-v2.md`).

#### 알려진 약점 (이슈)

- #1001 "Error detecting fonts when uploading pptx for template creation" — 사용자 PPTX 의 폰트 처리.
- #992 Windows 앱에서 PDF/PPTX 내보내기 실패.
- #986 새 슬라이드 추가 시 발표자 노트가 안 채워짐.
- #1022 "Expose single-slide editing through the MCP server" — 외부에서 한 장만 고치는 API 가 아직 없다.
- #1007 내보내기용 Chromium 이미지의 보안 취약점 — **PPTX 를 만들려고 헤드리스 브라우저를 운영해야 하는 부담**을 보여 준다.

---

### 2.2 presentation-ai (ALLWEONE)

Gamma 같은 웹 앱을 목표로 한 Next.js 앱. 슬라이드를 Plate.js(리치 텍스트 에디터) 노드로 다룬다.

#### 파이프라인

| 단계 | 하는 일 | 파일 |
|---|---|---|
| 1. 개요 | 제목 + 주제별 Markdown 불릿. 필요하면 웹검색. 맨 끝에 `<THEME>` 블록(색·폰트) 생성 | `src/app/api/presentation/outline/route.ts` |
| 2. 덱 생성 | 개요 전체를 받아 **XML 한 덩어리**로 모든 슬라이드를 스트리밍 생성 | `src/app/api/presentation/generate/route.ts`, `src/lib/presentation/generation-prompt.ts` |
| 3. 파싱 | 스트리밍되는 XML 을 Plate 노드로 바꿔 화면에 바로 그림 | `src/components/notebook/presentation/utils/parser.ts` |
| 4. 이미지 | `<IMG query="...">` 를 Unsplash/Pixabay/Google/Giphy 검색 또는 이미지 생성으로 채움 | `src/lib/presentation/image-generation.ts` |
| 5. 내보내기 | 브라우저 DOM 을 훑어서 pptxgenjs 로 PPTX 생성 | `src/components/presentation/export/domToPptxConverter.ts` |

개요 단계에서 **텍스트 분량(minimal~extensive), 톤, 청중(audience), 시나리오** 를 받는다. 되묻는 단계는 없다.

#### 중간 표현: 전용 XML

레이아웃 카탈로그(`src/lib/presentation/layout-catalog.ts`)에서 실제 예:

```xml
<PRESENTATION><SECTION layout="left|right|vertical">...</SECTION></PRESENTATION>

<STEPS variant="arrow">
  <DIV icon="search"><H3>Discover</H3><P>Find the real constraint.</P></DIV>
  <DIV icon="settings"><H3>Build</H3><P>Ship the smallest useful system.</P></DIV>
</STEPS>

<CHART charttype="bar">
| label | value |
| --- | --- |
| Q1 | 24 |
</CHART>
```

- 슬라이드 = `<SECTION>`, `layout` 속성은 **루트 이미지 위치**(왼쪽/오른쪽/위아래).
- 본문 컴포넌트가 30종 가까이 된다: `BULLETS`, `ICONS`, `BOXES`, `ARROWS`, `STEPS`, `TIMELINE`, `CYCLE`, `PYRAMID`, `STAIRCASE`, `COLUMNS`, `STATS`, `TABLE`, `CHART`, `INFOGRAPHIC`, `QUOTE`, `CALLOUT` …
- 대부분 같은 항목 모양(`<DIV icon><H3/><P/></DIV>`)을 공유하고 **감싸는 태그만 바꾸면 시각 표현이 바뀐다.** LLM 이 외우기 쉽고, 같은 내용으로 "모양만 바꿔줘"가 쉽다.
- 차트 데이터는 태그 안의 **Markdown 표**. 헤더 이름이 필드 이름이 된다.

#### 프롬프트 (핵심만 인용)

- 컴포넌트 선택 규칙(`generation-prompt.ts` `buildFormatGuidance`):
  > "Pick list-style components for grouped points. Pick sequence components for processes … Pick comparison components for trade-offs … Pick data components for evidence."
  > "Avoid using the same component more than once or twice in a row."
- 기하 맞춤(`COMPONENT_INSTRUCTIONS`):
  > "vertical root images need horizontal/wide components, and left/right root images need vertical or compact components."
  > "SNAKE, CIRCULAR-GRID, CONNECTED-CIRCLES, and SLOPE items need very short labels."
- 이미지 질의어 규칙: 스톡 검색이면 "2-5 words … concrete nouns … Do NOT write sentences, camera directions, lighting", 생성이면 반대로 장면·스타일·조명을 자세히. **이미지 출처에 따라 프롬프트를 바꾼다.**
- 테마 생성(`outline/route.ts`): "Prefer known brand colors when the prompt clearly names a brand … If the brand palette is not known with confidence, create a topic-appropriate palette instead of inventing brand colors." "Ensure text and heading colors have strong contrast."

#### 테마·템플릿

- 내장 테마 다수(`src/lib/presentation/themes.ts`) + 개요 단계에서 LLM 이 만드는 맞춤 테마.
- 사용자 PPTX 에서 **테마만** 뽑는다(`pptx-theme-extractor.ts`): JSZip 으로 theme XML 의 색·폰트를 읽고, Office 폰트를 웹 폰트로 바꿔 매핑(Calibri→Inter, Cambria→Merriweather …). 레이아웃은 가져오지 않는다.

#### PPTX 내보내기

- 화면에 그린 DOM 을 스캔 → 요소 위치·스타일 계산 → **pptxgenjs** 로 `addText`/`addShape`/`addImage`/표 생성(`domToPptxConverter.ts`).
- 텍스트·도형·표는 네이티브. 하지만 **차트와 인포그래픽(AntV)은 이미지로 들어간다**: ECharts 는 SVG 로, 나머지는 `html-to-image` 의 `toPng` 로 캡처(`contentWalker.ts` `processChartElement`, `createDecorImage`). → PowerPoint 에서 차트 데이터를 고칠 수 없다.
- 슬라이드 크기는 10×5.625 인치 고정, CSS px→pt 는 고정 비율(0.5625).

#### 편집

- LangChain `createAgent` 기반 편집 에이전트(`src/ai/agents/presentation/createAgent.ts`, 기본 모델 `gpt-4o-mini`, `tool_choice: "required"`).
- 도구(`src/ai/tools/presentation/tools.ts`): `edit_slide_properties`, `replace_image`, `change_theme`, `create_custom_theme`, `regenerate_slide`, `create_slide`, `delete_slide`.
- **도구 함수 자체는 아무 일도 안 하고 "성공" 문자열만 돌려준다.** 실제 반영은 프런트엔드가 도구 인자(새 XML)를 받아서 한다. 즉 LLM 이 "슬라이드 XML 전체를 다시 쓰는" 방식이다.
- `regenerate_slide` 설명: "Preserve structure when the request is text-only. Keep the same SECTION layout, component type, item count when reasonable, root image placement, and existing image URLs unless the user asks to change them."
- 사용자 PPTX 편집은 없다.

#### 품질 장치

- XML 파서가 엄격하므로 프롬프트가 "Your output goes directly into a strict XML parser" 라고 경고한다.
- 넘침은 **CSS 레이아웃(웹 화면)이 알아서 줄바꿈·배치**하는 데 맡긴다. 렌더링 검사·비전 검토는 없다.
- 컴포넌트별 글자 수 제한 대신 "very short labels", "5 or fewer visible items" 같은 말로 제한.

#### 약점

- 내보낸 PPTX 의 모양이 웹 화면과 달라질 수 있다(웹 폰트 매핑, 고정 환산 비율) **(추정)**.
- 차트·인포그래픽이 그림이라 PowerPoint 에서 수정 불가.
- 이슈 트래커가 거의 비어 있어(열린 이슈 1개) 실사용 피드백 정보가 적다.

---

### 2.3 PPTAgent (논문 1) → DeepPresenter (논문 2) → PPTAgent Skill (현재)

같은 연구실(중국과학원 소프트웨어연구소)의 세 세대다. **현재 main 브랜치에는 코드가 거의 없고**(35개 파일, 코딩 에이전트용 스킬), 논문 코드는 태그 `v1.1.38` 에 있다.

#### 2.3.1 PPTAgent (EMNLP 2025) — "참고 덱을 편집해서 새 덱 만들기"

핵심 아이디어: 사람이 발표자료를 만들 때 **좋은 예시 덱을 복사해서 내용만 바꾸듯이**, 참고 PPTX 의 슬라이드를 골라 편집한다.

| 단계 | 하는 일 | 파일 (`v1.1.38`) |
|---|---|---|
| I-1 슬라이드 분류 | 참고 덱을 "구조 슬라이드(표지·목차·섹션·끝)"와 "내용 슬라이드"로 나눔 | `pptagent/induct.py` |
| I-2 레이아웃 군집 | 내용 슬라이드를 이미지로 렌더링하되 **글자는 자리표시로, 그림은 단색으로** 바꿔 레이아웃만 비교 → ViT 임베딩 계층 군집(임계값 0.65) | `induct.py` (논문 3.1절) |
| I-3 스키마 추출 | 군집 대표 슬라이드의 HTML 을 보고 요소 이름·종류·내용 추출 | `roles/schema_extractor.yaml` |
| II-1 개요 | 문서 구조를 보고 슬라이드별 목적·주제·참조 섹션·이미지 선택 | `roles/planner.yaml` |
| II-2 레이아웃 선택 | 슬라이드 내용·이미지와 레이아웃 후보(요소 수, 권장 글자 수)를 비교 | `roles/layout_selector.yaml` |
| II-3 내용 작성 | 스키마의 요소마다 내용 배열 작성 | `roles/editor.yaml` |
| II-4 편집 코드 | 원본 슬라이드 HTML + "바꿀 명령" → **편집 API 호출 코드** | `roles/coder.yaml`, `apis.py` |
| II-5 실행 | python-pptx 로 원본 슬라이드를 복제해 API 실행, 실패 시 오류를 넣어 재시도 | `pptgen.py` |

참고 덱을 분석한 결과(템플릿)는 JSON 으로 저장된다. 실제 예(`pptagent/templates/default/slide_induction.json`):

```json
"opening": {"slides": [1], "template_id": 1, "elements": [
  {"name": "main title", "type": "text", "data": ["Tourism & Culture:"]},
  {"name": "section subtitle", "type": "text", "data": ["APPRECIATING THE TANGIBLE & ..."]},
  {"name": "presenter", "type": "text", "data": ["By Ayona Bhaduri "]}]}
```

레이아웃 이름도 모델이 붙인다: `"Title Text Header with Multi-level Bulleted Explanatory Points:text"`, `"One Large Left-Aligned Image with a Right-Aligned Text Block:image"` 등.

**LLM 이 보는 슬라이드 = 단순화한 HTML.** 편집 코드 프롬프트(`roles/coder.yaml`)의 실제 예:

```html
<div id="1" style="font-size: 13pt; color: #404040">
  <ul>
    <li id="0" bullet-type="▪">Two-year project to advance implementation...</li>
    <li id="1" style="font-weight: bold" bullet-type="▪">Funded by the European Union...</li>
  </ul>
</div>
<img id="2" alt="logo: project of xx">
```

명령과 LLM 출력:

```
("project_description", "text", "quantity_change: 1", ["Two-year project ..."], ["New project description1", "New project description2"])

clone_paragraph(1, 0)  # New cloned paragraph_id is 2 as the current max paragraph_id is 1
replace_paragraph(1, 0, "New project description1")
replace_paragraph(1, 2, "New project description2")
```

- 편집 API(`apis.py`): `replace_paragraph`, `clone_paragraph`, `del_paragraph`, `replace_image`, `del_image` (+ 표: `add_table`, `merge_cells`). 논문에는 `del_span`, `replace_span` 으로 적혀 있지만 코드 이름은 paragraph 다.
- **"몇 개를 늘리고 줄일지"(quantity_change)를 프로그램이 미리 계산해서** LLM 에게 준다(`pptgen.py` `_generate_commands`). LLM 은 그 숫자대로 복제/삭제만 하면 된다.
- 핵심: **원본 슬라이드의 서식(run 속성, 글머리표, 위치)을 그대로 두고 글자만 바꾼다.** 결과는 완전히 편집 가능한 네이티브 PPTX.

**글자 수 맞추기**(`presentation/layout.py`, `pptgen.py`):
- 요소마다 `suggested_characters` = 원본 예시 글자 수의 최댓값.
- 언어가 바뀌면 배율을 곱한다(`get_length_factor`): 같은 문자 계열 1.2, **영어→한중일 0.7**, 한중일→영어 2.0.
- 넘으면 `prompts/lengthy_rewrite.txt` 로 다시 줄여 쓰게 한다: "Prioritize clarity and readability over information density … The number of strings in the output JSON array must match the input."

**검증과 재시도**(`pptgen.py`):
- `layout.validate`: 스키마에 있는 요소가 다 있는지, 이미지 경로가 원문 문서에 있는 것인지 확인. 실패하면 오류 메시지와 traceback 을 넣어 `editor` 를 다시 부름(최대 `retry_times=3`).
- 편집 코드 실행이 실패하면 오류를 넣어 `coder` 를 다시 부름. 논문 표 4: 이 "코드 렌더링" 단계를 빼면 성공률이 95.0% → 74.6% 로 떨어진다.

**논문 결과**(표 3, 1~5점):

| 설정 | 성공률 | Content | Design | Coherence | 평균 |
|---|---|---|---|---|---|
| PPTAgent (GPT-4o) | 97.8% | 3.25 | 3.24 | 4.39 | 3.62 |
| PPTAgent (Qwen2.5-72B + Qwen2-VL-72B) | 95.0% | 3.28 | 3.27 | 4.48 | 3.67 |
| KCTV (Qwen2.5) | 88.0% | 2.55 | 2.95 | 3.28 | 2.95 |
| DocPres (Qwen2.5) | — | 2.96 | 2.37 | 3.28 | 2.87 |

논문이 밝힌 한계: 결과 품질이 **참고 덱 품질에 좌우된다**, 시각 정보를 충분히 안 써서 **요소 겹침** 같은 디자인 결함이 남는다.

#### 2.3.2 DeepPresenter (ACL 2026) — "자유 HTML + 렌더링 보고 고치기"

PPTAgent 의 한계(템플릿 의존, 시각 결함)를 풀려고 방향을 바꿨다. **템플릿 없이 LLM 이 슬라이드 HTML 을 직접 쓰고, 렌더링한 이미지를 보고 스스로 고친다.**

| 단계 | 에이전트 | 하는 일 | 파일 (`v1.1.38`) |
|---|---|---|---|
| 0 (선택) | Planner | 개요 작성 | `deeppresenter/agents/planner.py` |
| 1 | Research | 웹·문서 검색, 이미지 수집·생성, **Markdown 원고**(`---` 로 페이지 구분) 작성 | `roles/Research.yaml` |
| 2 | Design | 원고를 읽고 `global.css`(색·폰트 "마스터") 작성 → 슬라이드마다 HTML 작성 → `inspect_slide` 로 검사 → 통과하면 다음 장 | `roles/Design.yaml` |
| 2' (대안) | PPTAgent | 템플릿 모드: 원고를 PPTAgent 방식으로 템플릿에 채움 | `agents/pptagent.py` |
| 3 | — | HTML → PPTX 변환(Playwright + pptxgenjs) | `html2pptx/html2pptx.js`, `utils/webview.py` |

- 모든 에이전트가 샌드박스(Docker)와 MCP 도구 20여 개를 쓴다. **코드 실행 샌드박스가 전제**다.
- Design 프롬프트 핵심(`roles/Design.yaml`, 영어판):
  > "Generate only one slide at a time, and immediately call `inspect_slide` for quality checks; if any issues are reported, complete all fixes and re-run checks until the page meets the usable standard before proceeding to the next slide"
  > "<body> uses fixed sizes (16:9=1280x720 …) … avoid large blank areas and ensure body text is clear and readable (font size at least 18px)"
  > "Text must be wrapped inside `<p>`, `<li>`, `<span>` …; no bare text. Lists must use `<ul>/<ol>`; no custom bullets"
  > "use cross-platform safe fonts only (no web font resources …)"
  → HTML 을 **PPTX 로 변환 가능한 부분집합**으로 제한하는 규칙이다.
- `inspect_slide`(`tools/reflect.py`): 먼저 HTML→PPTX 변환을 해 보고(변환기가 넘침·지원 안 되는 CSS 를 **예외로 던짐**), 통과하면 Playwright 로 렌더링한 JPEG 를 **이미지 그대로 모델에게 돌려준다.** 모델이 비전을 못 쓰면 "This slide is valid." 만 돌려준다.
- `html2pptx.js` 의 검사 예: "HTML content overflows body by …", "Inline element <span> has margin-left which is not supported in PowerPoint." → **"PowerPoint 로 못 옮기는 HTML" 을 생성 단계에서 즉시 거부**한다.
- Research 프롬프트의 내용 원칙(`roles/Research.yaml`): "Each slide should revolve around one core insight", 피라미드 원칙, 첫 등장 용어만 굵게, "severely forbid generating meaningless illustrations or generic business placeholder images".
- 모델: 설정에서 `research_agent`, `design_agent`, `long_context_model`, `vision_model`, `t2i_model` 을 따로 지정. 논문은 **9B 미세조정 모델**이 큰 모델과 경쟁력 있다고 보고(초록 기준, 세부 수치는 확인 못 함).

#### 2.3.3 PPTAgent Skill (현재 main) — 코딩 에이전트용

`skills/pptagent/SKILL.md`. Claude Code·Codex 같은 에이전트가 HTML 슬라이드를 쓰고, CLI 가 렌더링·변환·검증을 맡는다.
- `review-slides` → 렌더링 이미지 확인 → `record-slide-review --verdict pass --summary "Readable; no clipping, overlap, or broken images."` 처럼 **검토 결과를 파일로 기록**.
- `build` → `review-deck`(내보낸 PPTX 의 접촉 시트 확인) → `finalize`. **"Rendering alone does not establish a pass."** 소스가 바뀌면 이전 검토는 무효.
- 비전이 없는 모델은 외부 비전 모델(`mode: text`)에게 검토를 맡긴다.
- `answer.pptx` 는 `complete=true` 일 때만 넘긴다.

#### 편집 (세 세대 공통)

- PPTAgent: 사용자 PPTX 는 **참고 템플릿**으로 쓴다. 그 덱의 내용을 고치는 기능은 아니다. 하지만 "원본 슬라이드 복제 + 문단 단위 교체" 기법은 **기존 덱 편집에 그대로 쓸 수 있다.**
- DeepPresenter/Skill: 원천이 HTML 이므로 "3번 슬라이드를 다이어그램으로 바꿔줘" 같은 수정은 HTML 을 고치고 다시 빌드한다. PPTX 를 직접 고치지 않는다.

---

### 2.4 AutoPresent + SlidesBench

연구용. **슬라이드 한 장**을 "자연어 지시 → python-pptx 코드"로 만드는 문제를 다룬다.

#### 파이프라인과 중간 표현

- 입력: 지시문. 세 종류(논문): ① 이미지 경로까지 포함한 상세 지시(평균 115.6단어) ② 이미지 대신 설명만 있는 상세 지시 ③ **주제만 있는 짧은 지시(평균 26.6단어)**.
- 출력: **python-pptx 를 쓰는 파이썬 프로그램.** 실행하면 PPTX 가 나온다.
- 저수준 python-pptx 코드는 평균 170줄이지만, 도우미 라이브러리 **SlidesLib** 를 주면 평균 13줄로 줄어든다(논문).
- SlidesLib 함수(`SlidesLib/__init__.py`): `add_title`, `add_text`, `add_bullet_points`, `add_image`, `set_background_color`, `search_image`, `generate_image`(DALL·E), `search_result`(구글 검색 스크린샷), `get_answer`(LLM 질의).

실제 예(`generate/prompt/example_hl_wlib.txt`):

```python
slide = presentation.slides.add_slide(presentation.slide_layouts[5])
background_img = generate_image("An colorful, artistic background", "colorful.png")
add_image(slide, "colorful.png", coords=(0.0, 0.0, 16, 9))
add_text(slide, 'Interior Design', coords=(0.0, 2.4, 13.3, 1.3), font_size=80, bold=True,
         color=(0, 0, 0), background_color=(255, 255, 255), auto_size=True)
presentation.save("path.pptx")
```

→ 좌표를 **인치 단위 숫자로 LLM 이 직접** 정한다. 레이아웃 카탈로그가 없다.

#### 모델

- AutoPresent-8B: Llama-3-8B 를 SlidesBench 학습셋(지시–코드 쌍 7천 개)으로 미세조정(`autopresent/train.py`, unsloth 4bit).
- 비교: GPT-4o, 원본 Llama-8B.

#### 반복 개선(Refinement)

`refinement/refine.py`: 이전 코드 + 렌더링한 슬라이드 이미지 + 지시를 주고 "Based on the observed drawbacks in the provided slide image, modify the existing code" 라고 요청(기본 `gpt-4o-mini`). 프롬프트 지침(`refinement_creative_generation.prompt`):
> "Maintain proper spacing and arrangements of elements in the slide … do not make elements overlap or overflow to the slide page."
> "The slides should not look empty or incomplete."

논문 결과(전체 점수): 짧은 지시 기준 58.5 → 1회 59.8 → 2회 61.3 → 3회 61.4. **첫 1~2회에서 대부분 오르고 그 뒤로는 거의 안 오른다.**

#### 주요 수치 (논문, SlidesLib 사용, 점수/실행 성공률)

| 지시 종류 | GPT-4o | AutoPresent-8B | Llama-8B |
|---|---|---|---|
| 상세 + 이미지 | 58.0 / 86.7% | 55.0 / 84.1% | 33.5 / 54.4% |
| 상세만 | 56.3 / 87.7% | 55.2 / 89.2% | 37.4 / 60.5% |
| 짧은 지시 | 58.5 / 97.4% | 47.8 / 86.6% | 43.7 / 76.9% |

- SlidesLib 없이 Llama 는 상세+이미지 지시에서 실행 성공률 **2.1%**. → **좋은 도우미 API 가 작은 모델에게 결정적**이다.
- 사람이 만든 슬라이드와는 여전히 격차가 있다.

#### 편집·약점

- 편집 기능 없음. 슬라이드 한 장 단위, 애니메이션 없음, 대화형 아님(논문 한계 절).
- 레이아웃·테마 개념이 없어 덱 전체 일관성을 보장하지 못한다.

---

### 2.5 SlideDeck AI

Streamlit 웹앱 + `slidedeckai` 파이썬 패키지. 가장 단순하고 읽기 쉬운 구조라 **최소 구현의 기준점**으로 좋다.

#### 파이프라인

| 단계 | 하는 일 | 파일 |
|---|---|---|
| 1. 내용 JSON | 주제(+첨부 PDF 텍스트)를 주고 덱 전체를 JSON 한 번에 생성 | `src/slidedeckai/prompts/initial_template_v4_two_cols_img.txt` |
| 2. JSON 정리 | 코드펜스 제거, `json_repair` 로 깨진 JSON 고치기 | `helpers/text_helper.py` |
| 3. PPTX 생성 | python-pptx 로 선택한 템플릿 PPTX 의 **슬라이드 레이아웃(placeholder)** 에 채움 | `helpers/pptx_helper.py` |
| 4. 이미지·아이콘 | `img_keywords` 로 Pexels 검색, `[[아이콘이름]]` 을 임베딩으로 가장 가까운 PNG 아이콘에 매칭 | `helpers/image_search.py`, `helpers/icons_embeddings.py` |

#### 중간 표현 (프롬프트에 있는 스키마 그대로, 일부)

```json
{"title": "Presentation Title",
 "slides": [
  {"heading": "...", "bullet_points": ["First bullet point", ["Sub-bullet point 1"]],
   "key_message": "", "img_keywords": "a few keywords"},
  {"heading": "...", "bullet_points": [">> The first step of the process (begins with special marker >>)"]},
  {"heading": "...", "bullet_points": ["[[icon name]] Some text"]},
  {"heading": "...", "table": {"headers": ["Column 1"], "rows": [["Row 1, Col 1"]]}}]}
```

- 레이아웃을 **LLM 이 고르지 않는다.** 내용의 모양을 보고 코드가 정한다:
  - `>>` 로 시작 → 단계(chevron/pentagon 도형) 슬라이드
  - `[[아이콘]]` → 아이콘 그리드 슬라이드
  - `bullet_points` 가 `{heading, bullet_points}` 두 개 → 2단 비교 슬라이드
  - `table` → 표 슬라이드
  - 나머지 → 불릿 슬라이드, 그리고 **1/3 확률로 이미지**(그중 80%는 그림 placeholder, 20%는 배경) — `IMAGE_DISPLAY_PROBABILITY = 1 / 3.0` (`pptx_helper.py`). 무작위다.
- `key_message` 가 있으면 아래쪽 둥근 사각형에 넣는다.

#### 프롬프트 (핵심만 인용)

> "IMPORTANT: Before generating slides, determine the narrative arc of the presentation."
> "Write bullet points as active, insight-led statements rather than passive descriptions. Prefer 'Costs dropped 40% when teams adopted X' over 'X reduces costs.'"
> "If it's a paper, you can consider having slides describing 'Problem,' 'Solution,' 'Experiments,' and 'Results' … If it's a product brochure, you can have 'Features,' …"
> "Prefer specific, concrete, visually descriptive keywords … 'surgeon operating room' is better than 'healthcare'"
> "Any slide with a table must not have any other content such as bullet points."

→ **문서 종류에 따라 덱 구조를 바꾸라**는 지시가 "의도 파악"의 전부다.

#### 템플릿

내장 PPTX 4개(`pptx_templates/`: Blank, Ion Boardroom, Minimalist Sales Pitch, Urban Monochrome). 레이아웃 번호(0=제목, 1=제목+내용, 4=비교, 5=제목만, 8=그림+캡션)를 **하드코딩**해서 쓴다. 다른 템플릿을 넣으면 번호가 안 맞을 수 있다 **(추정)**.

#### PPTX·편집

- python-pptx 네이티브 → 텍스트·표·도형 모두 편집 가능. 차트는 없다(표만).
- 수정(`core.py` `revise`): 지금까지의 사용자 지시 목록 + 이전 JSON 전체를 `refinement_template_v4_two_cols_img.txt` 로 주고 **덱 전체 JSON 을 새로 받는다**. 그 뒤 PPTX 를 처음부터 다시 만든다. 대화가 16개 메시지를 넘으면 "Chat history is full."
- 사용자 PPTX 편집은 없다.

#### 품질 장치·약점

- 넘침 검사 없음. 템플릿 placeholder 의 자동 맞춤(PowerPoint 쪽 기능)에 기댄다 **(추정)**.
- 이슈: #169 "Slide deck cannot be revised", #203 "Slide template is not updated when revising a presentation", #202 "Improve the prompts" — 수정 경로가 자주 깨졌다.
- 모델: LiteLLM 으로 여러 제공자 지원(`LITELLM_MIGRATION_SUMMARY.md`).

---

## 3. 파이프라인 비교 표

### 3.1 단계별 비교

| | Presenton (Standard) | Presenton (Smart) | presentation-ai | PPTAgent | DeepPresenter | AutoPresent | SlideDeck AI |
|---|---|---|---|---|---|---|---|
| 의도 파악·되묻기 | 없음. UI 옵션(수·언어·톤·분량) | 같음 | 없음. 옵션(분량·톤·청중·시나리오) | 없음 | Research 에이전트가 조사로 보완. 되묻기 금지("You are not allowed to interact with the user") | 없음 | 없음. 문서 종류별 구조 지시 |
| 개요 | Markdown, 사용자 수정 가능 | 같음 | Markdown + 테마 XML, 사용자 수정 가능 | 문서 섹션 인덱스 JSON | Markdown 원고 | 없음 | 없음(한 번에) |
| 레이아웃 선택 | LLM 이 번호 선택(규칙 프롬프트) | LLM 이 HTML 로 직접 디자인 | LLM 이 컴포넌트 태그 선택 | LLM 이 군집 레이아웃 선택 | LLM 이 HTML 로 직접 디자인 | LLM 이 좌표 직접 지정 | **코드 규칙 + 무작위** |
| 슬라이드 내용 | 레이아웃 스키마 JSON | HTML(Tailwind) | XML | 요소별 배열 JSON → 편집 API 코드 | HTML/CSS | python-pptx 코드 | 덱 JSON |
| 글자 수 제한 | 칸별 min/max(템플릿에 저장) | 프롬프트(단어 수, 폰트 사다리) | 말로만 | 칸별 `suggested_characters` + 언어 배율 + 재작성 | 18px 이상, 넘침 시 변환기 거부 | 없음 | 없음 |
| 렌더링 | 웹 화면(React) | 웹 화면 | 웹 화면(Plate) | 없음(python-pptx 직접) | Playwright | LibreOffice 등 **(추정)** | 없음 |
| PPTX 변환 | export-core(외부, 비공개 소스) | 같음 | pptxgenjs(DOM 스캔) | **python-pptx 로 원본 슬라이드 복제·편집** | pptxgenjs(html2pptx.js) | python-pptx | python-pptx(템플릿 placeholder) |
| 결과 텍스트 | 편집 가능 **(추정)** | 편집 가능 **(추정)** | 편집 가능 | 편집 가능 | 편집 가능 | 편집 가능 | 편집 가능 |
| 차트 | 네이티브 **(추정)** | Chart.js → ? | **이미지**(SVG/PNG) | 원본에 있으면 유지 | 별도 처리 못 찾음. html2pptx 는 차트 자리(placeholder)만 지원 **(추정)** | matplotlib 이미지(SlidesLib `plotting.py`) | 없음(표만) |
| 이미지 출처 | 스톡/생성 선택 | 같음 | 스톡/웹/GIF/생성 | 원문 문서의 그림 | 검색·생성·다운로드 | 검색·DALL·E·검색 스크린샷 | Pexels |
| 아이콘 | 임베딩 검색 | 같음 | 키워드 1단어 | — | — | — | 임베딩 검색 |
| 시각 검토 루프 | 없음 | 없음(정적 HTML 검사만) | 없음 | 없음(실행 오류만) | **있음**(장마다) | **있음**(선택적, 1~3회) | 없음 |
| 자체 덱 편집 | 채팅 에이전트 + 요소 단위 도구 30여 개 | 같음(일부) | 에이전트, 슬라이드 XML 통째로 재작성 | — | HTML 수정 후 재빌드 | — | 덱 JSON 통째로 재작성 |
| 사용자 PPTX 편집 | 없음(템플릿으로 변환만) | — | 없음(테마만 추출) | 없음(템플릿으로 사용) | 없음 | 없음 | 없음 |
| 코드 실행 샌드박스 필요 | 아니오(헤드리스 브라우저는 필요) | 같음 | 아니오(브라우저에서 변환) | 아니오(정해진 API 만 실행) | **예** | **예**(임의 코드) | 아니오 |

### 3.2 중간 표현별 장단점

| 중간 표현 | 쓰는 곳 | 장점 | 단점 |
|---|---|---|---|
| 레이아웃 스키마 JSON(빈칸 채우기) | Presenton Standard, PPTAgent, SlideDeck AI | 넘침·겹침을 **구조적으로** 막는다. 작은 모델도 잘 한다. 결과가 템플릿처럼 일관. 검증 쉬움 | 레이아웃 수만큼만 표현 가능. 좋은 템플릿을 미리 만들어야 함 |
| 전용 마크업(컴포넌트 태그) | presentation-ai | 표현 폭이 넓고("모양만 바꾸기" 쉬움) LLM 이 익히기 쉬움 | 컴포넌트마다 렌더러와 PPTX 변환기를 다 만들어야 함. 변환 결과가 웹과 다를 수 있음 |
| 자유 HTML/CSS | Presenton Smart, DeepPresenter | 디자인 자유도 최고. 최신 큰 모델이 잘 씀 | 넘침·겹침이 흔함 → 렌더링·검사 루프 필수. 헤드리스 브라우저 + HTML→PPTX 변환기(복잡, 일부 CSS 불가) |
| python-pptx 코드 | AutoPresent | PPTX 기능을 그대로 다 씀 | **코드 실행 샌드박스 필수.** 좌표를 숫자로 찍어야 해서 배치 품질이 낮음 |
| 원본 슬라이드 편집 API 코드 | PPTAgent | 원본 서식 100% 유지, 결과가 자연스러움 | 참고 덱 품질에 종속. 슬라이드 HTML 단순화·ID 체계가 필요 |

---

## 4. 품질을 높이는 기법 모음

출처를 함께 적었다. 우리 앱에 바로 옮길 수 있는 것부터.

### 4.1 내용(글) 쪽

| 기법 | 내용 | 출처 |
|---|---|---|
| 한 장 = 한 메시지 | "Give each slide one clear purpose and split overloaded topics across multiple slides." | Presenton 개요 프롬프트, DeepPresenter Research |
| 통찰형 문장 | "Costs dropped 40% when teams adopted X" 처럼 수치·결론으로 쓴다 | SlideDeck AI |
| 메타 문장 금지 | "this presentation explores", "this slide presents" 금지 | Presenton `DIRECT_CONTENT_VOICE_RULES` |
| 제작 지시 누수 차단 | "차트로 보여줘" 를 글로 쓰지 말고 Markdown 표 데이터로 바꾼다 | Presenton 개요·내용 프롬프트 |
| 문서 종류별 구조 | 논문 → 문제/해법/실험/결과, 브로슈어 → 기능/변경/조건 | SlideDeck AI |
| 기능 슬라이드 분리 | 표지·목차·섹션·끝 슬라이드는 개요에서 빼고 프로그램이 자동 삽입 | PPTAgent `_add_functional_layouts` |
| 출처 없는 내용 금지 | 원문에 없는 약어·정보 만들지 말 것, 고유명사는 원어 유지 | PPTAgent `editor.yaml` |

### 4.2 배치·넘침 쪽

| 기법 | 내용 | 출처 |
|---|---|---|
| 칸별 글자 수 상한 | 레이아웃에 `max_length`/`suggested_characters` 저장, 프롬프트와 검증 둘 다에 사용 | Presenton 템플릿, PPTAgent |
| 언어별 글자 수 배율 | 영어 예시 → 한국어 출력이면 0.7배 | PPTAgent `get_length_factor` |
| 넘치면 "줄여 쓰기" 전용 호출 | 배열 개수는 유지하고 각 항목만 짧게 | PPTAgent `lengthy_rewrite.txt` |
| 개수 변화는 코드가 계산 | 항목 수 차이(`quantity_change`)를 프로그램이 구해 LLM 에게 줌 | PPTAgent |
| 반복 그룹 한계 | 카드·단계 개수를 템플릿이 허용한 범위 안에서만 늘림 | Presenton Template V2 |
| 폰트 크기 사다리 | 48→43→36→…→14, 본문 14px 미만 금지 | Presenton Smart |
| 잘라내기 금지 | `truncate`, `line-clamp`, `overflow-hidden` 로 숨기지 말고 내용 줄이기 | Presenton Smart |
| 변환기가 거부 | HTML 이 body 밖으로 넘치거나 PowerPoint 가 못 받는 CSS 면 예외 | DeepPresenter `html2pptx.js` |
| 이미지 비율 반영 | 캡션에 이미지 비율을 적어 두고 레이아웃 설계에 사용 | DeepPresenter Design |
| 컴포넌트–이미지 기하 맞춤 | 세로 이미지 옆에는 세로형 컴포넌트 | presentation-ai |

### 4.3 레이아웃·디자인 쪽

| 기법 | 내용 | 출처 |
|---|---|---|
| 내용 모양 → 레이아웃 규칙 | 표(텍스트)→표 레이아웃, 표(숫자)→차트, n열 → n-1개 차트 | Presenton 구조 프롬프트 |
| 이웃 슬라이드 다르게 | "Adjacent slide layouts should be different" | Presenton, presentation-ai |
| 이미지 남용 금지 | 내용·요청에 이미지가 없으면 이미지 레이아웃 금지 | Presenton |
| 템플릿 레이아웃 자동 추출 | 글자·그림을 지운 렌더링으로 레이아웃만 비교해 군집 | PPTAgent |
| 템플릿을 비전으로 "인증" | 칸/장식 구분, 반복 영역, 안전 글자 수를 모델이 렌더 이미지 보고 판단 | Presenton Template V2 |
| 덱 마스터 먼저 | 색·폰트를 `global.css` 로 먼저 정하고 모든 장에 적용 | DeepPresenter |
| 브랜드 색은 확실할 때만 | 모르는 브랜드 색을 지어내지 말 것, 대비 확보 | presentation-ai 테마 프롬프트 |
| 이미지 질의어는 출처별로 | 스톡 검색=구체 명사 2~5단어, 생성=장면 묘사 | presentation-ai, SlideDeck AI |

### 4.4 검증·재시도 쪽

| 기법 | 내용 | 출처 |
|---|---|---|
| 구조화 출력 + 스키마 검증 + 재시도 | 실패 시 오류 메시지와 traceback 을 넣어 같은 역할을 다시 부름 | PPTAgent, Presenton |
| JSON 수리 | `json_repair` 로 깨진 JSON 복구 | SlideDeck AI |
| 렌더링 이미지 피드백 | 장마다 렌더링 → 모델이 보고 고침 → 통과해야 다음 장 | DeepPresenter, PPTAgent Skill |
| 검토 결과 기록 | 장별 pass/fail 과 요약을 파일로 남기고, 소스가 바뀌면 무효 | PPTAgent Skill |
| 개선 반복 횟수 제한 | 1~2회면 대부분 효과. 그 뒤는 거의 안 오름 | AutoPresent 논문 |
| 정적 HTML 검사 | 음수 margin, 절대 위치 남용 등을 파서로 탐지 | Presenton `smart_slide_layout.py` |

---

## 5. 평가 방법

### 5.1 PPTEval (PPTAgent 논문)

사람 대신 **MLLM 을 심사위원(judge)** 으로 쓰는 덱 평가. 세 축, 각 1~5점.

| 축 | 단위 | 방법 | 5점 기준(요약) |
|---|---|---|---|
| Content | 슬라이드별 → 평균 | 슬라이드 이미지를 VLM 이 먼저 **글로 묘사** → 그 묘사를 LLM 이 채점 | 초점이 분명하고 글과 그림이 서로를 잘 보완 |
| Design | 슬라이드별 → 평균 | 같은 2단계(겹침·대비, 색 구성, 시각 요소 유무를 묘사 → 채점) | 조화로운 색, 도형·이미지 같은 보조 시각 요소가 매력을 높임 |
| Coherence | 덱 전체 | 덱 요약을 보고 채점 | 이야기 흐름이 좋고 발표자·기관·날짜·결론 같은 배경 정보가 있음 |

- 프롬프트: `pptagent/prompts/ppteval/ppteval_content.txt`, `ppteval_style.txt`, `ppteval_coherence.txt`, 묘사용 `ppteval_describe_*.txt`.
- 채점 기준이 단계형이다. 예(Design): "2점: 흑백 단색, 읽을 수는 있음 / 3점: 기본 색은 있으나 아이콘·도형 같은 보조 요소 없음 / 4점: 조화로운 색 + 일부 시각 요소, 사소한 결함".
- 심사 모델: GPT-4o. 사람 평가와 상관(논문): 평균 Pearson 0.71. **Design 0.90 으로 높고, Coherence 0.55 로 낮다.**
- 주의: 점수 기준 자체가 "이미지·도형이 있으면 점수 ↑" 쪽으로 기울어 있다. 텍스트 중심 업무 보고서에는 불리할 수 있다 **(추정)**.

### 5.2 SlidesBench (AutoPresent 논문)

슬라이드 한 장 단위. 310개 덱(10개 분야), 학습 7천 / 테스트 585 예제.

| 종류 | 지표 | 방법 |
|---|---|---|
| 참조 기반(정답 슬라이드와 비교) | 요소 매칭 | 생성 슬라이드와 정답 슬라이드의 요소를 짝지음 |
| | 내용 | 텍스트는 임베딩 코사인 유사도, 이미지는 CLIP 점수 |
| | 색 | CIEDE2000 색차 |
| | 위치 | 요소 위치 유사도 |
| 참조 없음 | text / image / layout / color | GPT-4o 가 슬라이드 이미지(+텍스트 목록)를 보고 0~5점 |
| 실행 | 실행 성공률 | 생성 코드가 오류 없이 PPTX 를 만든 비율 |

참조 없음 기준 문구(`evaluate/reference_free_eval.py` `METRIC_DICT`):
> layout: "Elements should be aligned, do not overlap, and have sufficient margins to each other. All elements should not exceed the page."
> color: "Use high-contrast color especially between the text and the background. Avoid using high-glaring colors."
> text: "The title should be simple and clear to indicate the main point. For main content, avoid too many texts and keep words concise."

- 사람 평가와 ICC 73.8~85.3%(논문).
- 평가 프롬프트에 "Give scores across the full spectrum (1-5) instead of only good ones (3-5)" 를 넣어 **점수 쏠림을 줄인다.**

### 5.3 우리가 쓸 만한 평가

- **자동 결정적 검사**(모델 없이): 넘침(텍스트 상자 크기 vs 글자 수·폰트로 추정), 슬라이드 밖 요소, 요소 겹침, 최소 폰트, 남은 자리표시 글("lorem", "xxx", "TODO"), 이미지 깨짐. → 매번 실행.
- **VLM 채점**: PPTEval 의 Design 기준 + SlidesBench 의 layout/color 기준을 합친 체크리스트형 프롬프트. 점수보다 **"고칠 점 목록"** 을 받아 수정 루프에 쓰는 것이 실용적이다.
- **회귀 평가셋**: 우리 앱의 대표 요청 10~20개(데이터 요약, 회의 보고, 논문 발표, 제품 소개…)를 고정해 두고 프롬프트·모델을 바꿀 때마다 PPTEval 식 점수와 결정적 검사 통과율을 비교. 표본이 작으므로 CLAUDE.md 규칙대로 "작은 표본만 보고 동작 변경" 하지 않도록 주의.

---

## 6. 대상별 한 줄 정리

| 대상 | 가장 배울 점 | 그대로 따라 하면 안 되는 점 |
|---|---|---|
| Presenton | 템플릿 JSON(좌표·폰트·글자 수 한계) + 레이아웃별 스키마 생성 + 요소 단위 편집 도구 | 내보내기 엔진이 외부 바이너리, 헤드리스 브라우저 운영 부담 |
| presentation-ai | 컴포넌트 태그 카탈로그(같은 항목 모양, 감싸는 태그만 교체), 이미지 출처별 질의어 규칙 | 차트가 이미지로 나감, 검증 루프 없음 |
| PPTAgent | **원본 슬라이드 복제 + 문단 단위 편집 API**, 개수 변화 코드 계산, 언어별 글자 수 배율 | 결과가 참고 덱 품질에 종속, 시각 결함 미검사 |
| DeepPresenter / Skill | 장마다 렌더링 → 이미지 검토 → 통과해야 다음 장, "PPTX 로 못 옮기는 HTML" 즉시 거부 | 샌드박스·브라우저·Node 필요, html2pptx.js 라이선스 불확실 |
| AutoPresent | 도우미 API 가 작은 모델 성능을 크게 올림, 개선 1~2회면 충분, 평가 지표 | 임의 코드 실행, 좌표 직접 지정 |
| SlideDeck AI | 내용 모양으로 레이아웃 고르는 단순 규칙, 덱 JSON 스키마, 내용 프롬프트 문구 | 이미지 무작위 배치, 넘침 검사 없음, 수정 시 덱 전체 재생성 |

---

## 7. 우리에게 주는 시사점

우리 조건: FastAPI + LangGraph, 코드 실행 샌드박스 없음, DOCX 는 이미 lxml 로 OOXML 을 직접 고치고 안 건드린 부분을 그대로 둠, 버전·미리보기·diff 패널이 있음.

### 7.1 생성: "템플릿 빈칸 채우기 JSON" 을 기본으로

- **이유**: 샌드박스가 없으므로 임의 코드(AutoPresent)나 자유 HTML + 브라우저 변환(DeepPresenter, Presenton Smart)은 비용이 크다. 빈칸 채우기는 넘침을 구조적으로 막고, 로컬 Ollama 같은 작은 모델에서도 잘 된다(AutoPresent 의 SlidesLib 결과가 근거: 좋은 API 가 작은 모델을 살린다).
- **모양**:
  1. 우리가 만든(또는 사용자가 올린) 템플릿 PPTX 의 레이아웃마다 **칸 목록 JSON** 을 미리 만들어 둔다: 칸 이름, 종류(text/bullets/image/table/chart), 위치·크기, 폰트 크기, **최대 글자 수**, 반복 가능 개수. (Presenton `template.json`, PPTAgent `slide_induction.json` 형식 참고)
  2. 생성은 Presenton·PPTAgent 와 같은 3단계: **개요 → 레이아웃 선택 → 슬라이드별 내용 JSON**. 각 단계는 구조화 출력(Pydantic)으로 받고, 검증 실패 시 오류를 넣어 재시도.
  3. 레이아웃 선택은 SlideDeck AI 처럼 **코드 규칙을 먼저** 적용하고(표가 있으면 표/차트, 단계면 프로세스, 비교면 2단), 애매할 때만 LLM 에게 묻는다. 무작위는 쓰지 않는다.
  4. PPTX 쓰기는 **python-pptx + lxml 로 템플릿 슬라이드를 복제해서 칸의 run 텍스트만 교체**(PPTAgent 방식). 서식이 그대로 남고 결과가 완전히 편집 가능하다. DOCX 편집 코드와 결이 같다.
- **의도 파악(요구 1)**: 다섯 개 모두 되묻기가 없다. 우리는 LangGraph 노드 하나로 "용도(발표/보고/데이터 요약/교육), 청중, 분량, 슬라이드 수, 언어" 를 추론하고, **정말 모를 때만** 한 번 묻는 것이 좋다. 첨부 문서 종류(논문, 표 데이터, 회의록)에 따라 구조를 바꾸라는 SlideDeck AI 식 지시를 개요 프롬프트에 넣는다.
- **데이터 요약 요청**: Presenton 처럼 개요 단계에서 숫자를 **Markdown 표로 정리**해 두고, 레이아웃 단계에서 표/차트 레이아웃으로 보낸다. 차트는 python-pptx 의 **네이티브 차트**로(presentation-ai 처럼 이미지로 넣지 않기). XLSX/CSV 첨부는 이미 파싱되므로 숫자를 LLM 에게 "옮겨 쓰게" 하지 말고 코드가 집계하는 편이 정확하다 **(추정, 설계 제안)**.

### 7.2 품질: 결정적 검사 + (가능하면) 렌더링 검토

- **1단계(모델 없이)**: 칸별 글자 수 검사 → 넘으면 PPTAgent 식 "줄여 쓰기" 호출. 한국어는 글자 폭이 넓으므로 영문 템플릿 기준 글자 수에 0.7 정도 배율(PPTAgent 값)을 시작점으로 두고 실험으로 조정. 남은 자리표시 글 검사.
- **2단계(렌더링)**: LibreOffice 로 PPTX → PDF → 이미지 변환은 샌드박스 없이 서버 프로세스로 가능하다(코드 실행이 아니라 고정 명령). 이것으로 미리보기 패널 썸네일도 만들 수 있다. 단, **LibreOffice 는 한국어 폰트 처리 문제가 있다**(우리 메모: headless LibreOffice 가 한국어를 빠뜨림) → 서버에 한글 폰트 설치·폰트 매핑을 먼저 확인해야 한다.
- **3단계(선택, 비전 모델)**: 렌더링 이미지를 VLM 에게 보여 주고 SlidesBench layout/color + PPTEval Design 기준으로 **고칠 점 목록**을 받아 1~2회만 수정(AutoPresent 결과: 그 이상은 효과 적음). 로컬 모델이 비전을 못 하면 건너뛴다(DeepPresenter 의 "This slide is valid." 처럼).

### 7.3 편집: DOCX 편집 도구를 PPTX 로 확장

- 다섯 개 모두 **사용자가 올린 PPTX 를 원본 그대로 고치지 못한다.** 우리 앱의 차별점이 될 수 있다.
- `view_document_for_edit` 에서 PPTX 를 PPTAgent 식 **단순 HTML/텍스트 뷰**로 보여 준다: 슬라이드 번호, 도형 id, 문단 id, 글머리 수준, 글자 크기, 그림 alt. (예: `<div id="1"><li id="0">…</li></div>`)
- `edit_document` 의 `op` 를 PPTAgent 편집 API 에 맞춘다: `replace_paragraph(slide, shape, para, text)`, `clone_paragraph`, `del_paragraph`, `replace_image`, `del_image` + 슬라이드 단위 `duplicate_slide`, `delete_slide`, `move_slide`. 표·차트 데이터 수정은 그다음.
- 텍스트 교체는 **첫 run 의 서식을 유지하고 run.text 만 바꾸는** 방식(Anthropic 스킬도 같은 경고: `text_frame.text = ...` 는 서식을 날림).
- Presenton 채팅 프롬프트의 규칙을 도구 설명에 옮긴다: "고치기 전에 해당 슬라이드를 먼저 본다", "가장 좁은 도구를 쓴다", "사용자 번호는 1부터, 도구 번호는 0부터", "추가 요청은 기존 내용을 지우지 않는다".
- 우리 앱이 만든 덱은 생성 때 쓴 **내용 JSON 을 버전과 함께 저장**해 두면, "3번 슬라이드를 표로 바꿔줘" 같은 구조 변경을 "그 슬라이드 JSON 만 다시 생성 → 그 슬라이드만 다시 씀" 으로 처리할 수 있다(Presenton `edit_slide.py`, presentation-ai `regenerate_slide`). 덱 전체 재생성(SlideDeck AI)은 피한다.

### 7.4 하지 않는 것이 좋은 것

- 자유 HTML → PPTX 변환기를 직접 만들거나 가져오기: 브라우저·Node 운영, 지원 안 되는 CSS 처리, 라이선스 문제(html2pptx.js). 나중에 "디자인 자유 모드" 가 꼭 필요할 때 다시 검토.
- LLM 이 좌표를 숫자로 정하게 하기(AutoPresent): 배치 품질이 낮고 검증이 어렵다.
- 차트·도식을 이미지로 넣기(presentation-ai): "편집 가능한 덱" 요구(요구 3)에 어긋난다.
- 이미지 무작위 배치(SlideDeck AI).

### 7.5 단계 제안 (짧게)

1. 내장 템플릿 1개 + 레이아웃 6~8개(제목, 섹션, 불릿, 2단 비교, 표, 차트, 이미지+글, 핵심 수치)를 손으로 칸 JSON 으로 정의.
2. 개요 → 레이아웃 → 내용 JSON → python-pptx 쓰기 + 글자 수 검사·줄여 쓰기. `create_document` 에 PPTX 추가.
3. PPTX 읽기 뷰 + 문단·슬라이드 단위 `edit_document` op.
4. LibreOffice 렌더링(한글 폰트 확인 후) → 미리보기 패널.
5. (선택) 비전 검토 1~2회, 사용자 템플릿 PPTX 에서 칸 JSON 자동 추출(PPTAgent/Presenton 방식).

---

## 8. 출처

### 코드 (모두 위 1.1절 커밋 기준)

- Presenton: https://github.com/presenton/presenton
  - `docs/presentation-generation-modes.md`, `docs/template-v2.md`
  - `servers/fastapi/utils/llm_calls/generate_presentation_outlines.py`, `generate_presentation_structure.py`, `generate_slide_content.py`, `generate_smart_presentation.py`, `edit_slide.py`
  - `servers/fastapi/templates/v2/certified_generation.py`, `schema.py`, `templates/general/template.json`
  - `servers/fastapi/services/chat/prompts.py`, `services/chat/tools.py`, `services/image_generation_service.py`, `services/icon_finder_service.py`, `services/export_task_service.py`, `utils/smart_slide_layout.py`
  - `scripts/sync-presentation-export.cjs`, https://github.com/presenton/presenton-export
  - 이슈: https://github.com/presenton/presenton/issues (#1001, #992, #986, #1022, #1007)
- presentation-ai: https://github.com/allweonedev/presentation-ai
  - `src/app/api/presentation/outline/route.ts`, `generate/route.ts`
  - `src/lib/presentation/generation-prompt.ts`, `layout-catalog.ts`, `pptx-theme-extractor.ts`, `image-generation.ts`
  - `src/ai/agents/presentation/createAgent.ts`, `src/ai/tools/presentation/tools.ts`
  - `src/components/presentation/export/domToPptxConverter.ts`, `contentWalker.ts`
- PPTAgent: https://github.com/icip-cas/PPTAgent
  - main: `README.md`, `AGENTS.md`, `skills/pptagent/SKILL.md`
  - 태그 v1.1.38: https://github.com/icip-cas/PPTAgent/tree/v1.1.38
    - `pptagent/roles/planner.yaml`, `layout_selector.yaml`, `editor.yaml`, `coder.yaml`, `schema_extractor.yaml`, `content_organizer.yaml`
    - `pptagent/pptgen.py`, `apis.py`, `presentation/layout.py`, `prompts/lengthy_rewrite.txt`, `templates/default/slide_induction.json`
    - `pptagent/prompts/ppteval/*.txt`
    - `deeppresenter/roles/Design.yaml`, `Research.yaml`, `deeppresenter/main.py`, `tools/reflect.py`, `html2pptx/html2pptx.js`
- AutoPresent: https://github.com/para-lost/AutoPresent
  - `SlidesLib/__init__.py`, `generate/prompt/example_hl_wlib.txt`, `refinement/refine.py`, `refinement/prompts/refinement_creative_generation.prompt`, `evaluate/reference_free_eval.py`, `autopresent/README.md`
- SlideDeck AI: https://github.com/barun-saha/slide-deck-ai
  - `src/slidedeckai/prompts/initial_template_v4_two_cols_img.txt`, `refinement_template_v4_two_cols_img.txt`
  - `src/slidedeckai/helpers/pptx_helper.py`, `text_helper.py`, `image_search.py`, `core.py`, `global_config.py`
  - 이슈: https://github.com/barun-saha/slide-deck-ai/issues (#169, #173, #202, #203, #229)
- Anthropic skills (비교용): https://github.com/anthropics/skills `skills/pptx/SKILL.md` (`c82f95bc9d46`) — 자세한 분석은 `02-anthropic-pptx-skill.md`

### 논문

- Zheng et al., PPTAgent: Generating and Evaluating Presentations Beyond Text-to-Slides, arXiv:2501.03936 — https://arxiv.org/abs/2501.03936 (본문: https://arxiv.org/html/2501.03936v3)
- Zheng et al., DeepPresenter: Environment-Grounded Reflection for Agentic Presentation Generation, arXiv:2602.22839 — https://arxiv.org/abs/2602.22839 (초록만 확인)
- Ge et al., AutoPresent: Designing Structured Visuals from Scratch, arXiv:2501.00912 — https://arxiv.org/abs/2501.00912 (본문: https://arxiv.org/html/2501.00912v2)
