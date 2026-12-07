# 오픈소스 채팅 플랫폼은 PPTX 를 어떻게 만들고 고치나

> 목적: 우리 앱(FastAPI + LangGraph, Next.js)에 PPTX 생성·편집을 넣기 전에, 이미 있는 오픈소스 채팅 플랫폼들이 어떻게 하고 있는지 본다.
> 조사일: 2026-12-07. 직접 확인하지 못하고 짐작한 부분은 "(추정)" 으로 표시했다.

## 한 줄 결론

- **네 곳 중 세 곳(Open WebUI, LibreChat, LobeChat)은 "LLM 이 샌드박스에서 python-pptx 코드를 직접 짜서 실행"** 하는 방식이다. PPTX 전용 기능은 거의 없고, 범용 코드 실행 위에 얹혀 있다.
- **AnythingLLM 만 PPTX 전용 도구를 만들었다.** LLM 은 JSON 개요(섹션·핵심 내용)만 내고, 레이아웃·디자인·글자 크기는 전부 코드가 정한다. 우리 앱처럼 "코드 실행 없음 + 작은 로컬 모델" 조건에 가장 가깝다.
- **기존 PPTX 를 "편집"하는 전용 기능은 네 곳 모두 없다.** 편집은 코드 샌드박스에서 LLM 이 python-pptx 로 알아서 하는 것뿐이다. 우리가 DOCX 에 만든 `view_document_for_edit` / `edit_document` 같은 구조는 어디에도 없다.
- 공통적으로 공을 많이 들인 곳은 **미리보기**다 (LibreOffice 로 PDF 변환, 브라우저 렌더러, 썸네일 이미지 등).

---

## 1. 조사 대상과 방법

| 대상 | 저장소 | 조사한 커밋 (shallow clone) |
|---|---|---|
| Open WebUI | github.com/open-webui/open-webui | `926f826eaef6179c092a936eede6c7363e425975` (CHANGELOG 기준 0.13.5) |
| Open Terminal (Open WebUI 의 샌드박스) | github.com/open-webui/open-terminal | `43378e929eb447702d6dfeb7434ab0f5691fd8cd` |
| LibreChat | github.com/danny-avila/LibreChat | `7b580c48848bfefd26d5777eb8cd1ca87f8ac9d9` |
| AnythingLLM | github.com/Mintplex-Labs/anything-llm | `e41240c4264681df90fc56b62f7900021b5c2a2e` |
| LobeChat (LobeHub) | github.com/lobehub/lobe-chat | `1cfe42d61b58d96504b827927f337cedc1bf86ab` |

방법
- `git clone --depth 1` 후 `pptx`, `python-pptx`, `pptxgenjs`, `powerpoint` 로 코드 검색, 관련 파일을 읽었다. (코드는 실행하지 않았다.)
- GitHub 이슈·PR(`gh`), 공식 문서, Open WebUI 커뮤니티 페이지를 웹으로 확인했다.
- 아래 파일 경로는 모두 위 커밋 기준이다.

---

## 2. 대상별 분석

### 2.1 Open WebUI

**요약: 전용 PPTX 기능 없음. "코드 인터프리터에서 LLM 이 python-pptx 코드를 짠다" + "미리보기를 아주 잘 만든다".**

#### 누가 파일을 만드나
두 가지 실행 환경이 있고, 둘 다 LLM 이 쓴 Python 코드가 파일을 만든다.

| 환경 | 설명 | 근거 |
|---|---|---|
| Pyodide (브라우저 안 Python) | 사용자 브라우저에서 코드를 실행. 설치 불가. `/mnt/uploads/` 에 파일을 쓰면 사용자가 받을 수 있다. | `backend/open_webui/config.py` 의 `CODE_INTERPRETER_PYODIDE_PROMPT` |
| Open Terminal | 별도 서버(도커)에서 실제 셸·Python 실행. python-pptx, LibreOffice 가 이미지에 들어 있다. | open-terminal `Dockerfile` 26, 62행, `pyproject.toml` |

- python-pptx 는 원래 Pyodide 에 없었다. 그래서 **모델이 `zipfile` 로 OOXML 을 손으로 짜서 깨진 PPTX(약 5KB, PowerPoint 가 못 엶)를 만들고 "완성했다"고 답하는 문제**가 있었다. 샌드박스는 오류 없이 성공을 돌려줬기 때문에 아무도 몰랐다.
  → 이슈 [#30361](https://github.com/open-webui/open-webui/issues/30361), PR [#30382](https://github.com/open-webui/open-webui/pull/30382) 로 python-pptx·python-docx 휠을 번들했다 (`scripts/prepare-pyodide.js` 33, 42행).
- 코드에 `import pptx` 가 있으면 자동으로 패키지를 설치한다 (`src/lib/components/chat/Messages/CodeBlock.svelte` 255행):
  ```js
  /\bimport\s+pptx\b|\bfrom\s+pptx\b/.test(code) ? 'python-pptx' : null,
  ```
- 프롬프트에 PPTX 를 어떻게 만들라는 안내는 없다. 기본 코드 인터프리터 프롬프트는 "Python 을 마음껏 써라, 파일 링크가 나오면 그대로 보여줘라" 수준이다 (`config.py` 446행~).

#### LLM 이 내는 것
- Python 코드 (python-pptx 사용). 개요·JSON 같은 중간 형식 없음.

#### 기존 PPTX 편집
- 전용 기능 없음. 업로드한 파일이 `/mnt/uploads/`(Pyodide) 또는 터미널 작업 폴더에 있으므로 LLM 이 python-pptx 로 열어서 고칠 수는 있다 (추정: 범용 기능이라 품질 보장 없음).

#### 사용자에게 돌려주는 방법 / 미리보기
미리보기에 가장 많은 공을 들였다.

| 경로 | 방식 | 근거 |
|---|---|---|
| Open Terminal 파일 | 서버가 LibreOffice 로 PPTX → PDF 변환, 브라우저가 PDF 를 슬라이드처럼 보여줌. 변환이 안 되면 원본을 돌려줌. | open-terminal `docs/configuration.md` "Office Previews", `open_terminal/main.py` 169행~, Open WebUI `src/lib/components/chat/FileNav.svelte` 1493행~ |
| 그 밖 (도구 출력 파일, 첨부) | 브라우저에서 JSZip 으로 슬라이드 XML 을 읽어 Canvas 에 직접 그림 (텍스트·이미지·표·차트 일부) | `src/lib/utils/pptxToHtml.ts` (1263줄), `ToolOutputFile.svelte` 173행~ |

- CHANGELOG 에 미리보기 개선이 계속 나온다: 표·차트·그라데이션·테마 색 렌더링, 섹션이 있는 덱 오류 수정 ([#34270](https://github.com/open-webui/open-webui/issues/34270)), 파이 차트 ([#32884](https://github.com/open-webui/open-webui/issues/32884)), 숨긴 슬라이드 처리 요청 ([#34271](https://github.com/open-webui/open-webui/issues/34271)), Pyodide 파일 탭에서 생성 파일 미리보기 요청 ([#34566](https://github.com/open-webui/open-webui/issues/34566)).

#### 품질 장치
- 템플릿·테마·레이아웃 검사: 없음.
- 렌더링 확인: 사람이 미리보기로 보는 것뿐. 모델이 결과를 이미지로 보고 고치는 루프는 없다 (Open Terminal 의 데스크톱/브라우저 도구로 모델이 직접 열어볼 수는 있음, 범용 기능).

#### 커뮤니티 도구
- openwebui.com 의 **"Generate presentations from template"** (`timbo989`): 회사 템플릿 PPTX 안의 `{Title}` 같은 자리표시자를 채운다. LLM 은 **자리표시자 이름과 정확히 같은 키를 가진 JSON** 을 내도록 시스템 프롬프트로 지시한다. 템플릿·출력 경로는 Valves(설정)로 지정. 작성자도 "모델이 도구를 잘 안 부른다"고 적었다. ([페이지](https://www.openwebui.com/t/timbo989/generate_presentations_from_template), 코드 전체는 확인 못 함. python-pptx 사용은 (추정))
- 그 외에 눈에 띄는 PPTX 도구는 찾지 못했다.

---

### 2.2 LibreChat

**요약: 전용 PPTX 기능 없음. "Code Interpreter(별도 샌드박스 서비스) + Skills(SKILL.md)" 위에서 LLM 이 코드로 만든다. 결과 파일 미리보기는 잘 만들어 놓았다.**

#### 누가 파일을 만드나
- **Code Interpreter**: LibreChat 본체와 별도로 띄우는 샌드박스 서비스. 문서에 따르면 오픈소스(Apache 2.0)로 자체 호스팅 가능, Python·Node 등 여러 언어 지원. `.env.example` 813행~ (`LIBRECHAT_CODE_API_KEY`, `LIBRECHAT_CODE_BASEURL`), [문서](https://www.librechat.ai/docs/features/code_interpreter).
- **Skills**: Anthropic Agent Skills 규격을 따르는 `SKILL.md` + `scripts/`, `references/` 묶음. 실행 중이면 샌드박스의 `/mnt/data/skills/<이름>/` 에 파일이 깔린다.
  - 코드 주석에 대표 예로 `pptx` 스킬이 나온다: "Real skill names are short slugs (e.g. `pptx`, `brand-guidelines`)" (`packages/api/src/agents/skills.ts` 145행), 테스트에도 `file-pptx-skill` (`packages/api/src/agents/__tests__/initialize.test.ts` 5207행).
  - frontmatter 허용 키는 "Anthropic's Agent Skills spec" 에서 가져왔다 (`packages/data-schemas/src/methods/skill.ts` 261행).
  - 즉 Anthropic 의 공개 pptx 스킬 같은 것을 올려서 쓰는 구조로 보인다 (추정: 기본 탑재 스킬은 확인 못 함).

#### LLM 이 내는 것
- 샌드박스에서 실행할 코드 (스킬 안내에 따라 python-pptx 또는 pptxgenjs). 덱 개요 같은 중간 형식은 앱이 강제하지 않는다.
- 미리보기 코드 주석에 "pptxgenjs decks" 가 여러 번 나와서, 실제로 pptxgenjs 로 만든 덱이 많이 나오는 것으로 보인다 (`packages/api/src/files/documents/html.ts` 1558행, `libreoffice.ts` 주석) (추정).

#### 기존 PPTX 편집
- 전용 기능 없음. 첨부 파일을 "Upload to Code Environment" 하면 샌드박스로 들어가고, LLM 코드가 수정한다 (`packages/api/src/files/code/priming.ts`).

#### 사용자에게 돌려주는 방법 / 미리보기
- 코드가 만든 파일은 메시지에 첨부 행으로 뜨고, Artifacts 패널에서 미리보거나 다운로드한다.
- PPTX 는 `presentation` 으로 분류된다 (`packages/api/src/files/code/classify.ts` 121~194행).
- 미리보기 단계 (`html.ts` 의 `pptxToHtml`, 1536행~):
  1. LibreOffice 로 PDF 변환 → pdf.js 로 그림 (지금은 "temporarily unavailable" 로 꺼져 있음, `libreoffice.ts` 주석)
  2. CDN 의 `pptx-preview` 라이브러리로 렌더
  3. 실패하면 슬라이드별 제목·글머리만 뽑은 목록 HTML (서식 없음)
- 주석에 실제 문제가 적혀 있다: **"pptx-preview chokes on pptxgenjs decks and the slide-list fallback loses all formatting; LibreOffice handles them well."** (`libreoffice.ts`)
- 보안 신경 많이 씀: zip bomb 제한(슬라이드 500장, 항목 50MB), HTML sanitize, "HTML 아니면 null" 규칙(텍스트로 대체하면 XSS), EMF/WMF → SVG 변환 제한 (`librechat.example.yaml` 의 `pptxMetafile`).

#### 품질 장치
- 앱 차원의 템플릿·레이아웃 검사 없음. 품질은 스킬 내용에 달려 있다.

#### 알려진 문제
- GitHub 이슈 검색이 막혀 있어(`gh search` 가 저장소 검색 거부) 이슈는 확인하지 못했다. 위 코드 주석의 미리보기 문제가 사실상의 알려진 한계다.

---

### 2.3 AnythingLLM

**요약: 네 곳 중 유일하게 PPTX 전용 도구가 있다. LLM 은 개요 JSON 만 내고, 코드가 레이아웃·테마·글자 크기를 정해 pptxgenjs 로 그린다. 편집 기능은 없다.**

위치: `server/utils/agents/aibitat/plugins/create-files/pptx/` (create-presentation.js 405줄, deck-builder.js 468줄, slides.js 515줄, render.js 1490줄, themes.js, thumbnail.js, previews.js, images.js), 라이브러리 `pptxgenjs` 4.0.1 (`server/package.json` 89행).

#### 생성 흐름

```
사용자 요청
  └─ 메인 에이전트가 create-pptx-presentation 도구 호출
       입력: { filename, title, subtitle?, theme?, accentColor?, images?, research?,
               sections: [ { title, keyPoints[], instructions?, image? } ] (최대 5개) }
  └─ 사용자 승인 (requestToolApproval)
  └─ 섹션마다 "작은 하위 에이전트" 실행 (deck-builder.js)
       - 이 에이전트는 add-slides 도구만 부를 수 있다 (일반 텍스트 답 금지)
       - 슬라이드마다 내용 종류 하나만: points / items / figures / chart / table / quote
       - layout 은 "희망" 만 적을 수 있고, 맞지 않으면 코드가 바꾼다
       - 대화 원문은 안 보이고, 필요하면 조회 도구로 찾아본다
  └─ 코드가 정리 (slides.js)
       - 섹션 구분 슬라이드 삽입, 레이아웃 배정(같은 레이아웃 연속 금지, 다양성 점수)
       - 출처에 없는 숫자·인용은 버림 (아래 "품질 장치")
  └─ render.js 가 pptxgenjs 로 그림 → 파일 저장 → 다운로드 카드
```

- 도구 설명 일부 (create-presentation.js):
  > "Create a professional PowerPoint presentation (PPTX). Provide a title and section outlines with key points. The user does not need to specify colors, layouts or slide count."
- 하위 에이전트 시스템 프롬프트 핵심 (deck-builder.js):
  > "Each slide has a title under 7 words and ONE kind of content: points: 3-5 statements, each under 12 words ... Never invent statistics, quotes or names. Never write placeholders like "TBD"."
- 설계 의도가 주석에 분명하다: **"Code still makes every decision that keeps the deck sound (dividers, fit, variety, sourcing), so small local models never have to plan the deck."** 검색 결과도 "4k 컨텍스트의 작은 로컬 모델"을 위해 2500자로 자른다 (`RESEARCH_CHAR_LIMIT`).

#### 테마와 레이아웃
- 테마: Tailwind 색 스케일 8종(slate, indigo, blue, emerald …). **모델은 테마 이름만 고를 수 있고 스타일을 직접 쓰지 않는다** → 어떤 테마든 모든 레이아웃이 깨지지 않는다. 테마를 안 정하면 제목으로부터 정해져서, 같은 덱을 다시 만들면 같은 색이 나온다 (`themes.js` 주석).
- 레이아웃: bullets, split, cards, steps, comparison, stats, chart, table, quote, image 등. 1920×1080 가상 프레임 위 고정 그리드.

#### 품질 장치 (참고할 만함)
| 장치 | 내용 | 근거 |
|---|---|---|
| 글자 넘침 방지 | PowerPoint 자동맞춤은 "편집해야 적용"되므로 믿지 않는다. 글자 폭을 평균값으로 추정해 줄 수를 계산하고, 상자에 들어갈 때까지 글자 크기를 2px 씩 줄인다 (`fitText`). | `render.js` 1~15행, 120행~ |
| 숫자 날조 방지 | 개요·검색 결과·대화에 있는 숫자만 허용. 출처에 없는 수치가 든 그림/차트/문장은 버림. | `slides.js` `evidence`, `isBacked`, `inventsQuantity` (170행~) |
| 형식 보정 | 작은 모델이 배열을 문자열로 보내도 파싱, 레이아웃이 내용과 안 맞으면 교체, 항목 1개짜리 슬라이드는 합침 | `create-presentation.js`, `slides.js` |
| XML 금지 문자 제거 | LaTeX `\frac` 의 form feed 같은 문자가 들어가면 PowerPoint 가 못 열어서 제거 | `create-presentation.js` 의 `stripInvalidXmlChars` |
| 누락 보고 | 5개 초과 섹션, 실패한 섹션을 도구 결과에 적고 "사용자에게 알려라" 지시 | `deckSummary` |
| 테스트 | 모든 레이아웃을 넘치는 내용으로 렌더해 보는 테스트 | `server/__tests__/.../pptx/render.test.js` 등 6개 |

#### 미리보기
- 덱을 만드는 동안 슬라이드가 하나씩 **JPEG 썸네일로 채팅에 스트리밍**된다 (`pptxSlidePreview` 소켓 이벤트).
- 썸네일은 파일과 **같은 그리기 코드**를 "녹화"해 SVG 로 만들고 `sharp` 로 래스터화한다. 그래서 "보이는 것 = 받는 파일" (`thumbnail.js`, `previews.js`). LibreOffice 불필요.
- 미리보기는 저장하지 않는다. 새로고침하면 다운로드 카드만 남는다.

#### 기존 PPTX 편집
- **없다.** 파일 시스템 도구도 "PDF, DOCX, XLSX, PPTX 같은 바이너리는 문서 생성 도구를 써라"라고만 한다 (`plugins/filesystem/write-text-file.js` 16행). 수정하려면 다시 생성해야 한다.

#### 알려진 문제 (이슈)
- [#6897](https://github.com/Mintplex-Labs/anything-llm/issues/6897): 섹션 하위 에이전트가 실패해도 조용히 placeholder 슬라이드로 대체되고 UI 는 "완료"라고 표시.
- [#7201](https://github.com/Mintplex-Labs/anything-llm/issues/7201): 숫자 검증 정규식에 부호가 없어 음수(-5%)가 든 차트가 통째로 빠짐. 날조 방지 장치의 부작용.
- [#5756](https://github.com/Mintplex-Labs/anything-llm/issues/5756): LaTeX 역슬래시로 DOCX 가 깨짐 (위 XML 문자 제거의 배경).
- [#5755](https://github.com/Mintplex-Labs/anything-llm/issues/5755): Gemini 에서 도구 이름의 `_`/`-` 불일치로 생성 도구가 조용히 실패.
- [#7416](https://github.com/Mintplex-Labs/anything-llm/issues/7416): pptxgenjs 등을 부팅 때 로드해 메모리 낭비.

---

### 2.4 LobeChat / LobeHub

**요약: 전용 PPTX 도구 없음. 클라우드 샌드박스에서 LLM 이 python-pptx 코드로 만든다. 스킬 마켓에 PPTX 스킬이 있다. 미리보기는 브라우저 렌더러.**

- **Cloud Sandbox 도구**: 시스템 프롬프트에 형식별 라이브러리를 못박아 둔다 (`packages/builtin-tool-cloud-sandbox/src/systemRole.ts` 205행~):
  > "You MUST use the following libraries for each supported file format: ... **PPTX**: Use `python-pptx` (requires pip install)"
  - 샌드박스는 "AWS Bedrock AgentCore" 위에서 돈다고 적혀 있다 (같은 파일 1행). 즉 LobeHub 클라우드 의존이며, 자체 호스팅에서 그대로 쓰기는 어렵다 (추정).
  - 결과는 `exportFile` 로 다운로드 URL 을 만들어 답에 링크한다. 샌드박스 경로를 링크로 쓰지 말라는 규칙이 길게 있다.
- **Skill Store**: 스킬 검색 예시로 "pptx" 를 든다 (`packages/builtin-tool-skill-store/src/systemRole.ts` 80행). lobehub.com 마켓에 커뮤니티 pptx 스킬들이 올라와 있다 (예: `lobehub.com/skills/opencoworkai-open-cowork-pptx`).
- **미리보기**: `@aiden0z/pptx-renderer` 로 브라우저에서 렌더 (`package.json` 200행, `src/features/FileViewer/Renderer/Document/PptxPane.tsx`). 썸네일, 확대, 텍스트 검색 지원.
- **버전 관리**: "Works" 라는 개념으로 에이전트가 만든 pptx/xlsx/docx 파일을 카드로 보여주고 여러 번 수정하면 버전이 쌓인다 (`.agents/skills/agent-work/SKILL.md`). 우리 앱의 "문서 버전" 과 비슷한 발상.
- **편집**: 전용 기능 없음. 샌드박스에서 코드로.
- 파일 업로드 파싱은 `packages/file-loaders/src/loaders/pptx/` (텍스트 추출) — 우리와 같은 수준.

---

### 2.5 (참고) Presenton

채팅 플랫폼은 아니지만 오픈소스(Apache-2.0) "AI 발표자료 생성기" 로 PPTX 를 본격적으로 다룬다. README 기준으로만 확인했다 ([github.com/presenton/presenton](https://github.com/presenton/presenton)).
- 프롬프트·문서·기존 PPTX 디자인에서 시작. LLM 이 레이아웃을 고르고 **템플릿의 구조화된 필드에 내용을 채운다**. 템플릿은 HTML + Tailwind 로 정의하고, 기존 PPTX 에서 템플릿을 만드는 기능도 있다. PPTX/PDF 내보내기.
- 내부 파이프라인(라이브러리, 필드 스키마)은 확인하지 못했다. AnythingLLM 과 같은 "LLM 은 내용, 코드는 디자인" 계열이다 (추정).

---

## 3. 비교 표

| 항목 | Open WebUI | LibreChat | AnythingLLM | LobeChat |
|---|---|---|---|---|
| PPTX 전용 기능 | 없음 | 없음 | **있음** (`create-pptx-presentation`) | 없음 |
| 파일을 만드는 주체 | LLM 코드 (Pyodide / Open Terminal) | LLM 코드 (Code Interpreter) + Skills | **고정 도구 코드** | LLM 코드 (Cloud Sandbox) + Skills |
| 라이브러리 | python-pptx | python-pptx 또는 pptxgenjs (스킬에 따라) | pptxgenjs | python-pptx |
| LLM 이 내는 것 | Python 코드 | 코드 | **JSON 개요 → 섹션별 슬라이드 JSON** | 코드 |
| 템플릿/테마 | 없음 (커뮤니티 도구는 자리표시자 템플릿) | 스킬에 따라 | 내장 테마 8종, 고정 레이아웃 | 없음 |
| 기존 PPTX 편집 | 코드로 가능 (범용) | 코드로 가능 (범용) | **불가** (재생성) | 코드로 가능 (범용) |
| 미리보기 | LibreOffice→PDF (터미널), 브라우저 Canvas 렌더러 | LibreOffice(꺼짐)→pptx-preview→텍스트 목록 | 생성 중 JPEG 썸네일 스트리밍 (같은 그리기 코드) | 브라우저 pptx-renderer |
| 버전 | 없음 | 없음 | 없음 | Works 버전 |
| 품질 장치 | 없음 | 없음 (스킬 의존) | 글자 맞춤, 숫자 출처 검증, 레이아웃 배정, XML 문자 제거 | 없음 (프롬프트 규칙뿐) |
| 대표적 실패 | python-pptx 없을 때 깨진 zip 을 "성공"으로 보고 (#30361) | 서드파티 미리보기가 pptxgenjs 덱을 못 그림 | 하위 에이전트 조용한 실패 (#6897), 음수 차트 누락 (#7201) | (확인 못 함) |
| 코드 실행 필요 | 예 | 예 | **아니오** | 예 |

---

## 4. 우리에게 주는 시사점

우리 조건: 코드 실행 없음(당분간), 로컬 Ollama 같은 작은 모델도 씀, DOCX 는 이미 "XML 직접 수정 + 번호 매긴 보기 + op 목록 편집 + 버전/diff" 구조가 있다.

### 4.1 따라 할 것

1. **생성은 AnythingLLM 방식: "LLM 은 내용, 코드는 디자인".**
   - 코드 실행이 없는 우리에게 맞는 유일한 방식이다. 세 플랫폼의 "LLM 이 python-pptx 코드를 짠다" 는 샌드박스가 있어야 한다.
   - LLM 입력은 작은 JSON: 덱 제목 + 슬라이드(또는 섹션) 목록, 슬라이드마다 "내용 종류 하나"(글머리 / 항목 카드 / 숫자 / 표 / 인용 …). 레이아웃은 희망사항만 받고 코드가 최종 결정.
   - 우리는 Python 이므로 pptxgenjs 대신 python-pptx 또는 (DOCX 처럼) 템플릿 PPTX 의 XML 을 직접 다루는 방식이 된다.
2. **템플릿을 기반으로.** 우리 `create_document` 는 DOCX 를 사용자 템플릿에서 만들 수 있다. PPTX 도 "기본 템플릿 PPTX 하나 + 사용자 템플릿"으로 시작하면 테마·글꼴·마스터를 코드로 그릴 필요가 줄어든다. Open WebUI 커뮤니티 도구(자리표시자 채우기)와 Presenton 도 같은 방향이다.
3. **글자 넘침은 코드가 계산해서 막는다.** PowerPoint 자동맞춤(`normAutofit`)은 파일을 열어 편집하기 전에는 적용되지 않는다는 AnythingLLM 의 지적은 그대로 우리에게도 해당한다. 상자 크기와 글자 수로 글꼴 크기를 정하는 간단한 추정이면 충분하다. 단 **한글은 글자 폭이 영문과 다르므로** 폭 계수를 따로 둬야 한다 (추정).
4. **숫자·인용 날조 방지는 "도구 결과로 알려주기"부터.** AnythingLLM 은 출처에 없는 숫자를 자동으로 버리는데, 음수 누락(#7201) 같은 부작용이 났다. 우리 원칙("규칙 추가보다 정보 추가")에 맞게, 처음에는 버리지 말고 도구 결과에 "출처에서 못 찾은 숫자: …" 를 알려주는 쪽이 안전하다.
5. **실패를 숨기지 않는다.** Open WebUI #30361(깨진 파일을 성공으로 보고), AnythingLLM #6897(조용한 placeholder 대체) 이 공통 교훈이다. 만든 뒤에는 **다시 열어서 검증**(zip/XML 파싱, 슬라이드 수 확인)하고, 빠진 것은 도구 결과에 적어 모델이 사용자에게 말하게 한다 (AnythingLLM `deckSummary` 처럼).
6. **XML 금지 문자 제거.** 모델 출력의 제어 문자(LaTeX `\f` 등) 때문에 파일이 안 열리는 문제는 우리 DOCX 쪽에도 해당한다. 공통 유틸로 두면 된다.
7. **미리보기는 "이미지로 렌더"가 정답에 가깝다.** 서드파티 HTML 렌더러는 python-pptx/pptxgenjs 로 만든 파일을 자주 못 그린다(LibreChat 주석). 선택지:
   - LibreOffice 로 PDF/PNG 변환 (Open WebUI·LibreChat 방식, 충실도 높음, 디스크 250~350MB, 첫 변환 2~3초). 메모에 따르면 headless LibreOffice 가 한글을 빠뜨리는 문제가 있었으므로 **한글 글꼴 설치가 필수** 조건이다.
   - AnythingLLM 처럼 "우리가 그린 것"을 같은 좌표로 SVG 로 다시 그리기. 우리가 만든 덱에만 통하고, 사용자가 올린 PPTX 에는 안 된다.
8. **편집 기능은 우리가 처음 만드는 것이다.** 네 곳 모두 "기존 PPTX 를 구조적으로 편집하는 도구"가 없다. DOCX 의 `[p12]` 번호 보기 + op 목록 방식을 PPTX 로 옮기면 된다: 예를 들어 `[s3]` 슬라이드, `[s3.sh2]` 도형, `[s3.sh2.p1]` 문단 식 주소, op 는 텍스트 교체·슬라이드 추가/삭제/복제/이동·노트 수정 정도부터 (설계안, 검증 안 됨).
9. **버전 관리.** LobeChat 의 Works 처럼, 우리는 이미 문서 버전·diff·되돌리기가 있다. PPTX 도 같은 틀에 넣으면 된다. diff 는 슬라이드별 텍스트 diff 부터.

### 4.2 피할 것

- **LLM 에게 OOXML 이나 python-pptx 코드를 직접 쓰게 하지 않는다.** 샌드박스도 없고, 있어도 Open WebUI 사례처럼 깨진 파일이 "성공"으로 보인다.
- **한 번의 거대한 도구 호출로 덱 전체를 만들게 하지 않는다.** AnythingLLM 은 덱을 섹션 단위로 나눠 작은 모델이 감당하게 했다. 우리도 슬라이드 수가 많으면 "개요 → 섹션별 작성" 으로 나누는 것을 고려 (LangGraph 노드/서브그래프로 자연스럽게 표현 가능).
- **모델에게 색·좌표·글꼴 크기를 맡기지 않는다.** 테마 이름 같은 선택지만 준다.
- **조용한 대체(fallback) 금지.** 실패한 섹션을 placeholder 로 메우면 사용자는 모른다.
- **검증 규칙이 정상 데이터를 버리지 않게.** 숫자 검증을 넣는다면 부호·쉼표·단위·한글 단위(억, 만, %) 를 테스트로 확인한다.
- **신뢰할 수 없는 PPTX 를 열 때의 방어**(zip bomb, 거대한 슬라이드 수)를 빼먹지 않는다. LibreChat·Open WebUI 모두 따로 막고 있다. 우리 DOCX 쪽 방어가 있다면 그대로 재사용.

### 4.3 한 줄 제안

> 생성은 "템플릿 PPTX + LLM 이 내는 슬라이드 JSON + 코드가 하는 레이아웃·글자 맞춤", 편집은 DOCX 와 같은 "번호 매긴 보기 + op 목록", 미리보기는 "LibreOffice(한글 글꼴 포함)로 이미지 변환". 세 가지 모두 결과 파일을 다시 열어 검증하고 문제를 도구 결과로 알린다.

---

## 5. 출처

코드 (커밋은 1장 표 참고)
- Open WebUI: `backend/open_webui/config.py` (446행~ 코드 인터프리터 프롬프트), `scripts/prepare-pyodide.js`, `src/lib/components/chat/Messages/CodeBlock.svelte` (255행), `src/lib/utils/pptxToHtml.ts`, `src/lib/components/chat/Messages/ToolOutputFile.svelte`, `src/lib/components/chat/FileNav.svelte` (1493행~), `CHANGELOG.md`
- Open Terminal: `Dockerfile`, `pyproject.toml`, `docs/configuration.md` (Office Previews), `open_terminal/main.py` (169행~)
- LibreChat: `.env.example` (Code Interpreter), `packages/api/src/agents/skills.ts`, `packages/data-schemas/src/methods/skill.ts`, `packages/api/src/files/code/classify.ts`, `packages/api/src/files/code/extract.ts`, `packages/api/src/files/code/priming.ts`, `packages/api/src/files/documents/html.ts`, `packages/api/src/files/documents/libreoffice.ts`, `librechat.example.yaml` (`pptxMetafile`)
- AnythingLLM: `server/utils/agents/aibitat/plugins/create-files/pptx/` (create-presentation.js, deck-builder.js, slides.js, render.js, themes.js, thumbnail.js, previews.js), `server/utils/agents/aibitat/plugins/filesystem/write-text-file.js`, `server/package.json`
- LobeChat: `packages/builtin-tool-cloud-sandbox/src/systemRole.ts`, `packages/builtin-tool-skill-store/src/systemRole.ts`, `src/features/FileViewer/Renderer/Document/PptxPane.tsx`, `.agents/skills/agent-work/SKILL.md`, `package.json`

이슈·PR
- Open WebUI: [#30361](https://github.com/open-webui/open-webui/issues/30361), [#30382](https://github.com/open-webui/open-webui/pull/30382), [#34566](https://github.com/open-webui/open-webui/issues/34566), [#34270](https://github.com/open-webui/open-webui/issues/34270), [#34271](https://github.com/open-webui/open-webui/issues/34271), [#32884](https://github.com/open-webui/open-webui/issues/32884)
- AnythingLLM: [#6897](https://github.com/Mintplex-Labs/anything-llm/issues/6897), [#7201](https://github.com/Mintplex-Labs/anything-llm/issues/7201), [#5756](https://github.com/Mintplex-Labs/anything-llm/issues/5756), [#5755](https://github.com/Mintplex-Labs/anything-llm/issues/5755), [#7416](https://github.com/Mintplex-Labs/anything-llm/issues/7416)

웹 문서
- LibreChat Code Interpreter: https://www.librechat.ai/docs/features/code_interpreter
- LibreChat Skills: https://www.librechat.ai/docs/features/skills
- Open WebUI 커뮤니티 도구 "Generate presentations from template": https://www.openwebui.com/t/timbo989/generate_presentations_from_template
- LobeHub 스킬 마켓 예: https://lobehub.com/skills/opencoworkai-open-cowork-pptx
- Presenton: https://github.com/presenton/presenton
