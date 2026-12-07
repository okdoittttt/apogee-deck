# Anthropic pptx 스킬 분석

> Anthropic 이 공개한 "pptx" Agent Skill 이 LLM 에게 PowerPoint 를 **만들고, 고치고, 검사하는 방법**을 어떻게 가르치는지 정리한다.
> 목적은 우리 앱(FastAPI + LangGraph, 코드 실행 샌드박스 없음)에 PPTX 생성·수정을 넣을 때 무엇을 가져올지 판단하는 것이다.
> 코드를 읽기만 했고 실행하지 않았다. 코드에서 직접 확인하지 못하고 짐작한 부분은 "(추정)"이라고 적었다.

---

## 1. 조사 대상과 방법

### 1.1 저장소와 커밋

- 저장소: https://github.com/anthropics/skills (경로 `skills/pptx`)
- `git clone --depth 1` 로 받은 뒤, 과거 버전은 해당 커밋만 따로 받아서 비교했다.

이 스킬은 1년 사이에 **세 번 크게 바뀌었다.** 버전마다 접근 방식이 꽤 다르므로 셋 다 본다.

| 이름(이 문서에서) | 커밋 | 날짜 | 핵심 방식 | 라이선스 |
|---|---|---|---|---|
| **v1** | `ef740771ac901e03fbca3ce4e1c453a96010f30a` | 2025-12-01 | 새로 만들기 = **HTML → html2pptx.js**, 템플릿 = **inventory.json → replace.json** | 독점(Proprietary) |
| **v2** | `a5bcdd7e58cdff48566bf876f0a72a2008dcefbc` | 2026-02-04 | 새로 만들기 = **pptxgenjs 직접 작성**, 템플릿·수정 = **XML 직접 편집** | 독점 |
| **v3 (현재)** | `c82f95bc9d46711013adb11f692bcd915f559ce0` (저장소 HEAD, 마지막 pptx 변경은 `e4bb5d960d`) | 2026-12-04 | v2 방식 + "구조화된 덱"(테마·레이아웃·placeholder), 검증기 대폭 강화 | **Apache 2.0** |

### 1.2 라이선스 — 무엇을 가져다 쓸 수 있나

- v1, v2 의 `LICENSE.txt`: "© 2025 Anthropic, PBC. All rights reserved … 복제·파생물 생성·배포 금지". **코드나 문서를 베껴 쓰면 안 된다.** 아이디어 참고만 가능하다.
- 커밋 `2c5958ecac` (2026-11-06, "Move Office skills to the Apache 2.0 license") 이후 현재 버전은 **Apache 2.0**. README 에도 "docx, pdf, pptx, xlsx 스킬도 Apache 2.0 오픈소스"라고 적혀 있다.
  → **현재 버전의 코드(검증기, add_slide, clean 등)는 저작권 고지와 라이선스 사본을 남기면 가져다 쓸 수 있다.**
- 주의: 많이 알려진 `html2pptx.js`, `inventory.py`, `replace.py`, `rearrange.py` 는 **v1 에만 있고 v1 은 독점 라이선스**다. 이들의 설계 아이디어는 참고하되 코드는 우리가 새로 써야 한다.

### 1.3 읽은 파일

| 버전 | 파일 |
|---|---|
| v3 | `SKILL.md`(271줄), `scripts/slide_text.py`, `thumbnail.py`, `add_slide.py`, `clean.py`, `apply_theme.js`, `scripts/office/validate.py`, `soffice.py`, `validators/{base,pptx}.py`, `helpers/{pptx_chart,pptx_slide,pptx_theme}.py`, XSD 스키마 폴더 |
| v2 | `SKILL.md`, `editing.md`, `pptxgenjs.md` |
| v1 | `SKILL.md`(483줄), `html2pptx.md`(624줄), `ooxml.md`(426줄), `scripts/html2pptx.js`(978줄), `inventory.py`(1020줄), `replace.py`, `rearrange.py`, `thumbnail.py`, `ooxml/scripts/*` |

---

## 2. 전체 구조

스킬은 "프롬프트 문서 + 보조 스크립트" 묶음이다. LLM 은 문서를 읽고, **샌드박스에서 직접 셸 명령과 코드를 실행**하면서 일한다. 즉 스킬 전체가 **코드 실행 환경을 전제**로 한다.

```
skills/pptx/            (v3 기준)
├── SKILL.md            ← LLM 이 읽는 지침 전부 (작업 선택표, 함정 목록, 디자인, QA)
├── LICENSE.txt         ← Apache 2.0
└── scripts/
    ├── slide_text.py   ← 슬라이드별 텍스트·표·차트 데이터·노트를 마크다운으로
    ├── thumbnail.py    ← 슬라이드 썸네일 격자 이미지 (LibreOffice → PDF → JPG)
    ├── add_slide.py    ← 슬라이드 복제 / 레이아웃에서 새 슬라이드 + 부가 등록 작업
    ├── clean.py        ← 안 쓰는 슬라이드·미디어·rels 정리
    ├── apply_theme.js  ← pptxgenjs 결과물에 테마 색을 써 넣음 + 알려진 결함 수리
    └── office/         ← docx·xlsx 스킬과 **완전히 같은** 공용 OOXML 도구
        ├── validate.py, soffice.py
        ├── validators/ (base, pptx, docx, redlining)
        ├── helpers/    (pptx_chart, pptx_slide, pptx_theme …)
        └── schemas/    (ISO/ECMA/MS XSD 파일)
```

### 작업 선택표 (v3 SKILL.md 첫 표)

| 작업 | 방법 |
|---|---|
| **새 덱 만들기** | `pptxgenjs`(Node.js) 스크립트를 작성해 실행. 기본은 "구조화된 덱" |
| **기존 덱 수정 / 템플릿으로 만들기** | ZIP 풀기 → `ppt/slides/slideN.xml` 직접 편집 → 다시 ZIP |
| **읽기** | `slide_text.py`(텍스트), `thumbnail.py`(그림) |

### 버전별 변화 한눈에

| 항목 | v1 | v2 | v3 |
|---|---|---|---|
| 새로 만들기 | HTML 슬라이드 작성 → `html2pptx.js` 가 브라우저로 렌더해 좌표를 재서 pptxgenjs 호출 | pptxgenjs 코드 직접 작성 | pptxgenjs + 테마/레이아웃/placeholder/섹션 |
| 템플릿 | `rearrange.py`(인덱스 목록) → `inventory.py`(JSON) → LLM 이 replacement JSON → `replace.py` | unpack → XML 직접 편집 (Edit 도구) | 같음 + `add_slide.py`·`clean.py` 강화 |
| 텍스트 추출 | markitdown | markitdown | 자체 `slide_text.py` |
| 오버플로 검사 | 브라우저 측정(HTML) + PIL 폰트 측정(inventory) | 사람 눈(렌더 이미지) | 사람 눈 + 폰트 선택 규칙 |
| 파일 검증 | XSD + 관계 검사 | 같음 | + PowerPoint 가 거부하는 차트·슬라이드 결함 목록, `--original` 기준선 |

**읽을 점:** Anthropic 은 v1 의 "중간 표현(HTML, JSON)을 거치는 방식"을 버리고 "LLM 이 라이브러리 코드/XML 을 직접 쓰고, 대신 검증기를 아주 똑똑하게 만드는" 방향으로 갔다. 모델이 강해지면서 추상화 계층보다 **정확한 함정 목록 + 고칠 방법을 말해 주는 검증기**가 더 효과적이라고 판단한 것으로 보인다 (추정).

---

## 3. 워크플로별 분석

### 3.1 (a) 처음부터 만들기

**언제:** 템플릿이나 참고 덱이 없을 때.

#### v3 (현재) — pptxgenjs + 구조화된 덱

1. 테마 객체를 먼저 정한다: `{ name, headFontFace, bodyFontFace, colors: { dk1, lt1, dk2, lt2, accent1…6, hlink, folHlink } }`
2. 색은 전부 `pres.SchemeColor`(테마 색 이름)로 쓴다. 나중에 테마만 바꾸면 덱 전체가 바뀌게 하려는 것.
3. 섹션: `pres.addSection({ title })`, 슬라이드마다 `sectionTitle`.
4. 슬라이드 "틀"마다 레이아웃 하나 (`defineSlideMaster()`): 제목, 구분, 제목만, 차트+설명, 표. 텍스트 영역은 이름 붙은 placeholder.
5. 내용은 placeholder 이름으로 채운다: `addText("…", { placeholder: "title" })` (위치·크기·색 없이).
6. 카드·아이콘·숫자 강조·이미지는 슬라이드마다 위에 올려 꾸민다.
7. `writeFile()` 후 `applyTheme()` 로 테마 색을 써 넣는다 (pptxgenjs 는 테마 색을 못 써서 Office 기본 파랑/주황이 남기 때문).
8. `validate.py` → 렌더 → 눈으로 QA.

SKILL.md 의 상당 부분은 **pptxgenjs 함정 목록**이다. 예:

| 함정 | 결과 |
|---|---|
| 색에 `#` 를 붙이거나 8자리(알파) | **파일 손상** |
| 옵션 객체를 두 번 재사용 | pptxgenjs 가 객체를 직접 바꿔서 두 번째가 깨짐 |
| 그림자 offset 음수 | 파일 손상 |
| 누적 막대 차트에 `dataLabelPosition: "outEnd"` | 파일 손상 |
| 보조축 콤보 차트에 `valAxes`/`catAxes` 둘 다 안 줌 | PowerPoint 가 차트를 버리고 "손상" 표시 |
| 글머리표에 `•` 문자를 직접 씀 | 글머리표가 두 개로 보임 |
| `<p:presentation>` 자식 순서 바꿈 | 덱이 안 열림 |
| `pres.company` 에 `&` | XML 깨짐 (이스케이프 안 됨) |

차트는 **반드시 네이티브 차트**(`addChart`)로 만들고 이미지로 대체하지 말라고 한다. PowerPoint 에 없는 종류(Sankey, 네트워크)만 이미지.

#### v1 — HTML → html2pptx

LLM 이 슬라이드마다 HTML 파일을 쓴다. `html2pptx.js` 가 Playwright(크로미움)로 HTML 을 열고, 각 요소의 **실제 렌더 좌표**를 재서 pptxgenjs 호출로 바꾼다. 차트·표 자리는 `class="placeholder"` div 로 비워 두고, 함수가 돌려준 좌표에 `addChart` 를 한다.

장점은 레이아웃 계산을 브라우저(flexbox)에 맡긴다는 점이다. 단점은 HTML 중 일부만 지원돼서 지켜야 할 규칙이 많다는 것이다 (예: "텍스트는 반드시 `<p>`/`<h1-6>`/`<ul>` 안에, `<div>` 에 바로 쓰면 **조용히 사라짐**", "CSS 그라데이션 금지 → sharp 로 PNG 를 먼저 만들 것"). v2 에서 이 방식은 삭제됐다 (커밋 `a5bcdd7e58` "Delete legacy html2pptx.tgz dependency").

### 3.2 (b) 템플릿으로 만들기

**언제:** 사용자가 회사 템플릿·기존 덱의 디자인을 따르라고 할 때.

#### v3 (현재)

```bash
python3 -c "import sys,zipfile; zipfile.ZipFile(sys.argv[1]).extractall('unpacked')" deck.pptx
python scripts/add_slide.py unpacked/ slide2.xml --after slide2.xml   # 슬라이드 복제
# 순서 변경·삭제 = ppt/presentation.xml 의 <p:sldIdLst> 편집
python scripts/clean.py unpacked/                                     # 삭제 후 고아 파일 정리
# ppt/slides/slideN.xml 내용 편집
(cd unpacked && rm -f ../out.pptx && zip -XrDy ../out.pptx .)
python scripts/office/validate.py out.pptx --original deck.pptx
```

순서 규칙이 핵심이다.

1. `thumbnail.py template.pptx template-thumbs` 로 **썸네일 격자**를 만들고 `slide_text.py` 로 텍스트를 본다. 둘을 보고 "내용 섹션 → 템플릿 슬라이드"를 짝짓는다. **같은 레이아웃만 반복하지 말 것.**
2. **구조 작업(추가·삭제·순서)을 먼저 전부 끝내고** 나서 내용을 편집한다. 이유: `add_slide.py` 는 파일을 그대로 복사하므로 편집 후 복제하면 편집된 내용이 복제되고, `clean.py` 는 `sldIdLst` 에 없는 슬라이드를 지우기 때문.
3. 템플릿 칸 수 ≠ 내 항목 수: 템플릿에 팀원 4명, 내 자료에 3명이면 **4번째 그룹 전체(사진+텍스트상자)를 삭제**한다. 글자만 지우면 빈 사진틀이 남는다.
4. 목록 항목마다 `<a:p>` 하나. 형제 문단의 `<a:pPr>` 를 복사해 간격 유지. 제목·라벨(`Status:`)에는 `b="1"`.
5. 글머리표는 레이아웃에서 상속. `•` 문자 금지.
6. 애니메이션 걸린 도형을 지우면 `<p:timing>` 도 지운다 (안 그러면 "복구" 대화상자).

v2 에서는 "슬라이드마다 XML 파일이 따로라서 **서브에이전트로 병렬 편집**하라", "sed·파이썬 말고 **Edit 도구**(정확한 문자열 치환)로 고쳐라"고 했다.

#### v1 — 인덱스 → JSON 인벤토리 → 교체 JSON

1. markitdown 으로 텍스트, `thumbnail.py` 로 격자.
2. `template-inventory.md` 작성 (슬라이드 0..N-1 마다 용도 한 줄).
3. `outline.md` + 매핑 `template_mapping = [0, 34, 34, 50, 54]`. "내용이 2개면 3단 레이아웃 쓰지 말 것", "인용 레이아웃은 진짜 인용에만" 같은 **내용 수 ↔ 레이아웃 칸 수 맞추기** 규칙.
4. `rearrange.py template.pptx working.pptx 0,34,34,50,52` — 복제·삭제·순서를 한 번에.
5. `inventory.py working.pptx text-inventory.json` — 모든 텍스트 도형을 JSON 으로.
6. LLM 이 `replacement-text.json` 작성.
7. `replace.py` 가 적용. **목록에 없는 도형은 자동으로 비운다.** 교체 후 텍스트 넘침이 **원본보다 심해지면 에러**로 거부.

### 3.3 (c) 기존 덱 수정

v3 에서는 (b) 와 같은 unpack → XML 편집 → zip 경로다. 별도 지침은 위 3.2 의 규칙들이다. 추가로:

- `python-pptx` 를 쓸 경우 못 하는 것 3가지: 슬라이드 복제, `text_frame.text = …` 시 서식 유지(문단이 서식 없는 run 하나로 뭉개짐 → `run.text` 를 바꿀 것), SVG/EMF 이미지 읽기.
- XML 을 스크립트로 바꿀 땐 `defusedxml.minidom` 사용. `xml.etree.ElementTree` 로 왕복하면 **네임스페이스 접두어가 바뀌어 덱이 깨진다.**
- 앞뒤 공백 있는 텍스트는 `<a:t xml:space="preserve">`.
- 레거시 `.ppt` 는 LibreOffice 로 `.pptx` 변환 후 작업.

v1 의 `ooxml.md` 는 슬라이드 XML 구조(도형, 문단, run, 목록, 이미지, 표, 레이아웃), 슬라이드 추가·복제·순서·삭제 시 고칠 파일 목록을 레퍼런스로 줬다.

---

## 4. 중간 표현 예시

LLM 이 직접 "쓰는" 것이 무엇인지가 설계의 핵심이다.

### 4.1 v1: HTML 슬라이드 (새로 만들기)

```html
<body style="width: 720pt; height: 405pt; margin: 0; display: flex;">
  <div class="content" style="margin: 30pt; padding: 40pt; background: #fff;">
    <h1>Recipe Title</h1>
    <ul><li><b>Item:</b> Description</li></ul>
    <div id="chart" class="placeholder" style="width: 350pt; height: 200pt;"></div>
    <div class="box"><p>5</p></div>   <!-- 텍스트는 반드시 <p> 안에 -->
  </div>
</body>
```

```javascript
const { slide, placeholders } = await html2pptx('slide2.html', pptx);
slide.addChart(pptx.charts.BAR, [{ name: "Sales", labels: ["Q1","Q2"], values: [4500, 5500] }],
               { ...placeholders[0], showTitle: true, title: 'Quarterly Sales' });
```

### 4.2 v1: 텍스트 인벤토리 JSON (`inventory.py` 출력)

```json
{
  "slide-0": {
    "shape-0": {
      "placeholder_type": "TITLE",
      "left": 1.5, "top": 2.0, "width": 7.5, "height": 1.2,
      "default_font_size": 44.0,
      "overflow": { "frame": { "overflow_bottom": 0.3 } },
      "paragraphs": [
        { "text": "Paragraph text", "bold": true, "font_size": 14.0, "color": "FF0000" }
      ]
    }
  }
}
```

- 도형은 화면 위→아래, 왼→오른 순서로 `shape-0, shape-1…` 이름이 붙는다.
- 기본값이 아닌 속성만 넣는다. 슬라이드 번호 placeholder 는 뺀다.
- 넘침(`overflow`), 겹침(`overlap`), 경고(`manual_bullet_symbol`)도 같이 들어간다.

### 4.3 v1: 교체 JSON (LLM 이 쓰는 것)

```json
{
  "slide-0": {
    "shape-0": {
      "paragraphs": [
        { "text": "New presentation title", "alignment": "CENTER", "bold": true },
        { "text": "First bullet point", "bullet": true, "level": 0 },
        { "text": "Theme colored text", "theme_color": "DARK_1" }
      ]
    }
    // shape-1, shape-2 는 적지 않았으므로 자동으로 비워짐
  }
}
```

`replace.py` 가 돌려주는 에러 예:

```
ERROR: Invalid shapes in replacement JSON:
  - Shape 'shape-99' not found on 'slide-0'. Available shapes: shape-0, shape-1, shape-4
ERROR: Replacement text made overflow worse in these shapes:
  - slide-0/shape-2: overflow worsened by 1.25" (was 0.00", now 1.25")
```

→ **우리 `edit_document` 와 아주 닮은 구조다.** "id 로 대상 지정 + 문단 목록 + 서식 속성", 존재하지 않는 id 는 사용 가능한 id 목록과 함께 거부.

### 4.4 v1: 슬라이드 재배열 = 인덱스 목록

```
python scripts/rearrange.py template.pptx working.pptx 0,34,34,50,52
```

같은 번호를 두 번 쓰면 복제, 안 쓴 번호는 삭제. LLM 입장에서 가장 간단한 표현.

### 4.5 v2·v3: 원본 OOXML 직접 편집

```xml
<a:p>
  <a:pPr algn="l"><a:lnSpc><a:spcPts val="3919"/></a:lnSpc></a:pPr>
  <a:r><a:rPr lang="en-US" sz="2799" b="1"/><a:t>Step 1</a:t></a:r>
</a:p>
<a:p>
  <a:pPr algn="l"><a:lnSpc><a:spcPts val="3919"/></a:lnSpc></a:pPr>
  <a:r><a:rPr lang="en-US" sz="2799"/><a:t>Do the first thing.</a:t></a:r>
</a:p>
```

(v2 `editing.md` 의 "올바른 예". 항목을 한 문단에 이어 붙인 "틀린 예"와 대조해서 보여준다.)

### 4.6 v3: 테마 객체 + pptxgenjs 코드

```javascript
const THEME = { name: "Northwind", headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: "1E2761", lt1: "FFFFFF", dk2: "…", lt2: "…", accent1: "…", /* … */ } };
const C = pres.SchemeColor;
pres.addSection({ title: "Results" });
const s = pres.addSlide({ masterName: "TITLE_ONLY", sectionTitle: "Results" });
s.addText("Revenue grew 18%", { placeholder: "title" });
await pres.writeFile({ fileName: "deck.pptx" });
await applyTheme("deck.pptx", THEME);
```

### 4.7 v3: 읽기용 마크다운 (`slide_text.py` 출력)

```
<!-- Slide number: 3 -->
# Quarterly results
Revenue grew 18%
| Category | Sales |
| --- | --- |
| Q1 | 4500 |
![Bar chart of quarterly sales](Picture 4)

### Notes:
Mention the new region.
```

제목 placeholder 는 `#`, 표는 마크다운 표, 차트는 데이터 표, 그림은 대체 텍스트, 노트는 `### Notes:`. 도형은 위→아래 순.

---

## 5. 디자인·품질 지침

### 5.1 내용·흐름 (v3 "Deck content and flow")

- **슬라이드 하나에 메시지 하나.**
- 흔한 구조는 피라미드: 핵심 메시지 → 요약(섹션 미리보기) → 섹션들 → 결론과 다음 단계.
- 덱 크기에 구조를 맞춘다 (짧으면 도입·결론 생략, 길면 구분 슬라이드).
- 덱의 목적(결정, 합의, 축하, 논의 시작)을 향해 쌓는다.
- 사용 방식: 발표용은 말이 보충하므로 글자 적게, 미리 읽는 자료는 글이 이야기를 다 담아야 함. 임원 대상 라이브는 아주 시각적으로, 전문가·오프라인용은 글이 많아도 됨.
- 분량: 슬라이드당 1.5~2분.

### 5.2 색

- **주제에 맞는 과감한 팔레트.** "이 색을 전혀 다른 발표에 넣어도 어울린다면 충분히 구체적이지 않은 것."
- **한 색이 60~70% 를 차지**, 보조 1~2색, 강조 1색. 균등 배분 금지.
- 제목·결론은 어두운 배경, 본문은 밝은 배경("샌드위치"), 또는 전부 어둡게.
- 기본 파랑 금지. 배경 지정 없으면 흰색, 크림/베이지 기본값 금지.
- 예시 팔레트 10개 표 (Midnight Executive `1E2761`/`CADCFC`/`FFFFFF` 등).

### 5.3 글꼴·크기

| 요소 | 크기 |
|---|---|
| 슬라이드 제목 | 36–44pt 굵게 |
| 섹션 헤더 | 20–24pt 굵게 |
| 본문 | 14–16pt |
| 캡션 | 10–12pt 흐리게 |

- **넘침을 해결하려고 본문 14pt, 캡션 10pt 아래로 줄이지 말 것.** 그 아래면 글을 줄이거나, 상자를 키우거나, 슬라이드를 나눈다. (기존 덱 수정 시에는 원래 크기를 따른다.)
- **"QA 안전 글꼴"** 개념이 흥미롭다. 검사는 LibreOffice 로 렌더하는데, 없는 글꼴은 다른 글꼴로 대체되고 폭이 달라서 넘침 판단이 틀릴 수 있다. 그래서:
  - 안전: Arial, Calibri, Cambria, Times New Roman, Courier New, Bookman Old Style, Century Schoolbook (메트릭 호환 대체 글꼴이 있음)
  - 신뢰 불가: Georgia, Trebuchet MS, Impact, Garamond, Consolas 등 → 쓰려면 상자를 10% 여유 있게
  - **Aptos(새 Office 기본) 쓰지 말 것** — 대체 글꼴도 없고 구버전 Office 에도 없음.
  - (우리에게 시사: 한글 글꼴은 이 목록에 없다. 한글은 맑은 고딕/나눔 계열 렌더 환경을 따로 맞춰야 함 — 추정)

### 5.4 레이아웃·간격

- 슬라이드마다 **시각 요소 하나 이상**(이미지, 차트, 아이콘, 도형). 글만 있는 슬라이드 금지.
- 레이아웃 아이디어: 2단(글+그림), 아이콘+텍스트 행, 2x2/2x3 격자, 반쪽 꽉 찬 이미지, 큰 숫자 강조(60–72pt), 비교 열, 타임라인.
- 여백 최소 0.5", 블록 사이 0.3–0.5" (하나로 정해서 일관되게).
- 본문은 왼쪽 정렬, 가운데 정렬은 제목만. 제목 끝에 마침표 금지.
- 같은 종류 슬라이드에서 제목 위치·크기 통일, 차트 라벨 모양 통일.
- **"AI 가 만든 티"를 피하라:** 제목 밑 강조선 금지, 가장자리 색 띠·사이드 줄무늬·한쪽 테두리 금지. (v1 은 오히려 "한쪽만 두꺼운 테두리", "헤더 밑 3–5pt 밑줄"을 **추천**했다 — v3 에서 정반대로 바뀜. 실사용 피드백을 반영한 것으로 보인다(추정).)
- v1 의 차트 지침: 차트/표는 2단(40/60) 또는 전체 화면, **글 아래에 차트를 쌓지 말 것**. 시계열은 기간에 맞게 묶기(30일 미만 일별, 1년 미만 월별…), 점 하나짜리 차트는 집계 실수 신호.

### 5.5 이미지·아이콘

- 아이콘: react-icons → SVG → sharp 로 256px 이상 PNG → `addImage` (base64).
- 이미지는 실제 픽셀 크기로 비율 계산 (v1).
- 그라데이션은 지원 안 됨 → 그라데이션 이미지를 배경으로.

---

## 6. 검증 방법

v3 는 QA 를 **세 가지, 모두 필수**로 둔다. 첫 렌더에는 보통 몇 가지 실제 문제가 있으니 찾아 고치고, 바뀐 슬라이드만 다시 렌더하고 멈추라고 한다.

### 6.1 내용 QA

`slide_text.py` 출력으로 빠진 내용, 오타, 순서 확인. 템플릿을 썼으면 남은 자리표시 글자 검색:

```bash
python scripts/slide_text.py output.pptx | grep -iE "\bx{3,}\b|lorem|ipsum|\bTODO|\[insert|this.*(page|slide).*layout"
```

### 6.2 파일 QA — `validate.py`

`scripts/office/validate.py` (docx·xlsx 와 공용). 하는 일:

| 검사 | 내용 |
|---|---|
| XML 파싱 / 네임스페이스 | 모든 파트가 올바른 XML 인지 |
| 고유 ID | `sldId`, `sldMasterId`, `sldLayoutId` 등 중복 |
| 파일 참조·관계 ID | rels 의 대상 파일 존재, `r:id` 가 rels 에 있는지 |
| Content Types | `[Content_Types].xml` 등록 누락 |
| **XSD 스키마** | ISO/IEC 29500 + MS 확장 XSD 로 검증 |
| 노트 슬라이드 | 한 노트를 두 슬라이드가 공유하지 않는지 |
| 레이아웃 참조 | 슬라이드당 레이아웃 정확히 하나 |
| 마스터-테마 공유 | PowerPoint 가 거부하는 공유 형태 |
| tags 파트 소유자 | 복사한 도형이 남긴 `<p:custDataLst>` |
| **차트** | 누적 차트 라벨 위치, 선언 안 된 축 ID, `crossesAt="autoZero"`, 시리즈 순서, 선 스타일 |
| **슬라이드 치명 결함** | 6자리 hex 아닌 색, 빈 `<p:txBody>`, `NaN` 좌표, 남은 애니메이션 대상 등 (lxml 에러 메시지를 "거부 목록"으로 걸러냄) |

설계상 특징:

- **모든 실패 메시지에 "Fix: …" 가 붙는다.** LLM 이 메시지만 보고 고칠 수 있게. 예: `"… Fix: delete the slide's whole <p:timing> element"`.
- **`--original` 기준선:** 템플릿 자체에 이미 있던 XSD 오류는 빼고 "내가 새로 만든 오류"만 보여 준다. (구조 검사는 기준선 무시.)
- "통과 ≠ 완벽" 이라고 명시. PowerPoint 만 잡는 결함이 있다.
- pptxgenjs 결과물에 대해선 "생성 코드를 고치고 다시 빌드하라, 압축된 XML 을 손으로 고치지 말라".

### 6.3 시각 QA — 렌더 이미지

```bash
python scripts/office/soffice.py --headless --convert-to pdf output.pptx
rm -f slide-*.jpg
pdftoppm -jpeg -r 150 output.pdf slide
```

- LibreOffice 로 PDF → Poppler 로 150dpi JPG → **모델이 이미지를 직접 본다.**
- `thumbnail.py`(작은 격자)는 **템플릿 분석용**이고, QA 는 반드시 전체 해상도 개별 이미지로.
- "생성 코드를 오래 본 뒤에는 기대한 것을 보게 된다. **새 눈으로 보라 (서브에이전트가 좋다).**" v2 는 더 강하게 "Assume there are issues — find them", "최소 한 번은 고치고 다시 확인하기 전엔 성공 선언 금지".

확인 목록 (v3):

1. **텍스트 넘침·잘림 — 가장 먼저.** 가장 흔하고 항상 사용자 눈에 띈다.
2. 겹침 (글자를 지나가는 선, 도형 위 글자)
3. 출처·푸터가 위 내용과 충돌
4. 너무 가까움(< 0.3"), 불균등한 간격
5. 슬라이드 가장자리 여백 < 0.5"
6. 열 정렬 어긋남
7. 낮은 대비 (밝은 배경에 밝은 글자, 어두운 배경에 어두운 아이콘)
8. 글 교체 후 장식이 어긋남 (한 줄 제목용 밑줄인데 제목이 두 줄로)
9. 너무 좁은 상자 → 과도한 줄바꿈
10. 같은 종류 슬라이드 간 제목 높이·차트 라벨 불일치 (슬라이드끼리 비교)
11. 단어·숫자가 두 줄로 쪼개짐 ("26" / "M")
12. 남은 자리표시 내용

### 6.4 v1 의 자동 넘침 검사 (참고할 만함)

- **html2pptx.js:** 브라우저에서 `body.scrollWidth/scrollHeight` 와 지정 크기를 비교해 "HTML content overflows body by 12.0pt vertically" 를 던진다. 하단 0.5" 안쪽까지 내려온 12pt 초과 텍스트 상자도 에러. HTML 크기 ↔ 덱 레이아웃 불일치, CSS 그라데이션, 텍스트 요소에 배경/테두리, 인라인 요소 margin 도 에러. **모든 에러를 모아 한 번에** 던진다.
- **inventory.py:** PIL 로 실제 글꼴 파일을 찾아 줄바꿈을 흉내 내고 높이를 합산해서 `overflow_bottom`(인치) 추정. 0.05" 이하는 무시. 슬라이드 밖으로 나간 도형, 도형끼리 겹친 면적, `•` 수동 글머리표 경고.
- **replace.py:** 교체 전후 넘침을 비교해서 **악화되면 저장 거부.** (원래 넘치던 템플릿은 문제 삼지 않음 — v3 `--original` 과 같은 "기준선" 발상.)

---

## 7. 의존성

| 도구 | 용도 | 버전 |
|---|---|---|
| **pptxgenjs** (npm) | 새 덱 생성 | v1–v3 |
| playwright (+크로미움) | HTML 렌더·좌표 측정 | v1 만 |
| sharp, react-icons, react, react-dom | 아이콘·그라데이션 PNG | 전 버전 |
| jszip (pptxgenjs 동봉) | `apply_theme.js` 에서 ZIP 수정 | v3 |
| **python-pptx** | inventory/replace/rearrange(v1), slide_text(v3) | v1, v3 |
| markitdown | 텍스트 추출 | v1, v2 (v3 에서 자체 스크립트로 교체) |
| lxml, defusedxml | XML 파싱, XSD 검증 | 전 버전 |
| Pillow | 썸네일 격자, 글꼴 폭 측정 | 전 버전 |
| **LibreOffice** (`soffice`) | PPTX → PDF 렌더, `.ppt` 변환 | 전 버전. v2 부터 샌드박스용 래퍼(`soffice.py`: AF_UNIX 소켓 막힌 환경에서 LD_PRELOAD shim, 사용자 프로필 경로 지정) |
| Poppler (`pdftoppm`) | PDF → JPG | 전 버전 |

### docx·xlsx 와 공유하는 부분

`scripts/office/` 폴더는 pptx·docx·xlsx 세 스킬에서 **바이트 단위로 같다** (`diff -rq` 결과 차이 없음). 공유 내용: XSD 스키마, `validate.py`, 검증기(base/pptx/docx/redlining), `soffice.py`, OPC 도우미. docx 스킬도 "zipfile 로 풀기 → XML 편집(보기 좋게 정렬하지 말 것) → `zip -XrDy`" 같은 흐름을 쓴다. docx 쪽에서 "외부 파일은 신뢰할 수 없으니 심볼릭 링크를 복원하는 `unzip` 대신 zipfile 사용"이라고 이유를 적어 두었다.

---

## 8. (짧게) 상용 제품 공개 정보

> 아래는 각 회사 공식 도움말·블로그 등 **공개 자료에서 확인한 것만** 적었다. 내부 구현은 공개되지 않았다.

| 제품 | 공개 자료에서 확인한 내용 |
|---|---|
| **Microsoft Copilot in PowerPoint** | 프롬프트나 **파일(최대 3개, 초기엔 Word 만)**로 새 덱 생성. 회사 표준 템플릿에서 시작하면 그 테마·디자인을 유지. 조직 자산 라이브러리/Brand Kit 에 템플릿을 올려 쓰게 하고, 템플릿은 레이아웃 40개 이하 등 단순하게 유지하라고 안내. |
| **Google Gemini in Slides** | 사이드 패널에서 주제·목표를 설명하면 **편집 가능한 덱 전체** 생성 (일부 지역은 데스크톱·영어 한정). 이후 슬라이드 단위로 다듬기·추가. 단일 슬라이드 생성은 한 번에 하나, "Match a presentation style" 로 Drive 의 다른 덱 스타일 맞추기. |
| **ChatGPT** | 공식 학습 페이지: 원자료를 **짧은 슬라이드 계획으로 바꾼 뒤 덱을 만들고 결과를 검토**. 참고 덱·저장 템플릿을 따를 수 있고, 텍스트·차트를 가능한 편집 가능하게 유지하라고 권장. Google Slides 와 PowerPoint 지원. (내부 라이브러리는 공식 페이지에 명시 없음.) |
| **Gamma** | 주제·개요·문서·URL 입력 → 덱 생성 → 자체 편집기에서 수정 → PPTX/PDF/Google Slides 로 내보내기. 내보낸 PPTX 는 일부 레이아웃 손질이 필요할 수 있다고 스스로 안내. (자료가 대부분 Gamma 자체 가이드.) |

공통점: **① 개요(계획)를 먼저 만들고 ② 템플릿/브랜드를 존중하며 ③ 결과는 편집 가능한 네이티브 요소**로 낸다. Anthropic 스킬의 "구조화된 덱"·"네이티브 차트" 방침과 같은 방향이다.

---

## 9. 우리에게 주는 시사점

우리 앱의 조건: **코드 실행 샌드박스 없음.** 에이전트는 정해진 도구만 부를 수 있다. 이미 DOCX 를 "ZIP 열기 → lxml 로 XML 직접 수정 → 손대지 않은 파트는 바이트 그대로" 방식으로 고치고 있고, `view_document_for_edit` / `edit_document` / `create_document` 와 버전·diff·되돌리기가 있다.

### 9.1 스킬의 각 부분이 코드 실행에 얼마나 기대는가

| 스킬의 부분 | 코드 실행 필요? | 고정 도구로 바꾸는 방법 |
|---|---|---|
| `slide_text.py` (읽기) | 스크립트지만 입력이 파일 하나 | **그대로 도구화.** 업로드 파싱과 `view_document_for_edit` 의 PPTX 버전으로. Apache 2.0 이라 참고·차용 가능 |
| `thumbnail.py` / 렌더 | LibreOffice + Poppler 실행 | **백엔드 서비스로.** 사이드 패널 미리보기 + (멀티모달 모델이면) 에이전트에게 이미지 제공 |
| `add_slide.py`, `clean.py` | 파일 조작만 | **그대로 도구 내부 로직으로.** `edit_document` 의 `op` 로 노출 (`duplicate_slide`, `delete_slide`, `move_slide`) |
| `validate.py` | 스크립트 | **매 편집 후 서버가 자동 실행.** 실패 시 버전 저장 거부 + "Fix" 메시지를 에이전트에 반환 |
| `apply_theme.js` | Node | 파이썬으로 다시 구현 (theme1.xml 의 `<a:clrScheme>` 교체는 단순) |
| pptxgenjs 로 새 덱 작성 | **LLM 이 JS 코드를 쓰고 실행** — 우리에겐 불가 | **선언형 JSON 스펙 → 서버 렌더러**로 대체 (아래 9.3) |
| XML 직접 편집 (Edit 도구) | LLM 이 원시 XML 을 씀 | 원시 XML 노출 대신 **도형·문단 id 기반 op** 로 (DOCX 와 같은 방식) |
| 시각 QA (모델이 이미지 보기) | 렌더 + 이미지 입력 | 렌더 서비스 + 별도 "검사" 단계(그래프 노드)로. 로컬 Ollama 모델이 이미지를 못 보면 **자동 기하 검사**로 대체 |

### 9.2 수정·템플릿: v1 의 "인벤토리 + 교체 JSON" 이 우리 구조와 가장 잘 맞는다

v1 의 `inventory.json → replacement.json` 은 우리 `view_document_for_edit → edit_document` 와 사실상 같은 모양이다. 코드 실행이 없는 우리에게는 v2·v3 의 "XML 직접 편집"보다 이쪽이 맞다.

제안 (설계 초안 — 확정 아님):

- **보기:** `[s3] 제목: "Quarterly results"` / `[s3.sh2 BODY 1.5,2.0 7.5x3.2 기본 18pt] [p0] … [p1] …` 처럼 슬라이드·도형·문단 id 와 위치·크기·placeholder 종류·기본 글자 크기를 함께 준다. 슬라이드 번호 placeholder 는 숨긴다. (v1 inventory 와 v3 slide_text 를 섞은 형태)
- **수정 op 후보:** `replace_text`(도형의 문단 목록 교체, 서식 속성 포함), `clear_shape`, `delete_shape`(그룹 통째로 — "템플릿 칸 ≠ 항목 수" 규칙), `duplicate_slide`, `delete_slide`, `move_slide`(또는 v1 `rearrange` 같은 인덱스 목록 한 방), `set_notes`, `replace_image`, 표 셀/차트 데이터 수정.
- **도구가 대신 지켜 줄 규칙** (LLM 에게 말로 맡기지 않기):
  - 새 문단은 형제 문단의 `<a:pPr>`·`<a:rPr>` 를 복사 (서식 유지)
  - 텍스트 앞뒤 공백 → `xml:space="preserve"`
  - `•`·`-` 로 시작하는 문단 → 글머리표 속성으로 변환하거나 경고
  - 도형 삭제 시 그 도형을 가리키는 `<p:timing>` 애니메이션 정리
  - 슬라이드 삭제 후 고아 파트 정리 (`clean.py` 로직)
  - 복제 시 노트 공유 끊기, tags 파트 분리, 차트 파트는 공유됨을 알리기 (`add_slide.py` 로직)
  - 구조 변경과 내용 변경이 한 요청에 섞이면 **서버가 구조 먼저 적용**
- **에러 메시지는 v1 처럼:** 없는 id 면 "사용 가능한 id 목록" 반환, 모든 에러를 한 번에.

### 9.3 새로 만들기: 코드 대신 "덱 스펙 JSON" + 서버 렌더러

pptxgenjs 코드를 LLM 이 쓰게 할 수 없으므로, LLM 은 **슬라이드 스펙(JSON)** 만 쓰고 서버가 python-pptx 또는 직접 XML 로 만든다 (추정 설계). 예:

```json
{
  "theme": { "palette": "Midnight Executive", "head_font": "Cambria", "body_font": "Calibri" },
  "slides": [
    { "layout": "title", "title": "2026 실적 리뷰", "subtitle": "경영회의" },
    { "layout": "chart_with_text", "title": "매출 18% 성장",
      "bullets": ["신규 지역 매출 기여", "단가 인상 효과"],
      "chart": { "type": "bar", "categories": ["Q1","Q2","Q3","Q4"],
                 "series": [{ "name": "매출", "values": [4500,5500,6200,7100] }] },
      "notes": "신규 지역 이야기 먼저" }
  ]
}
```

- **레이아웃은 고정 목록**(제목, 구분, 2단, 차트+설명, 숫자 강조, 비교, 타임라인, 표 …)으로 서버가 좌표를 계산. v3 의 "레이아웃 = 틀, 위는 슬라이드별 구성" 과 v1 의 "2단(40/60), 차트 아래 쌓기 금지"를 렌더러에 박아 넣는다.
- v3 의 **구조화된 덱** 원칙을 렌더러가 지킨다: 테마 색(scheme color), 실제 placeholder, 섹션, 노트는 노트 칸에, 차트는 네이티브. → 사용자가 PowerPoint 에서 열어 고치기 쉬움.
- 디자인 규칙 중 기계적으로 지킬 수 있는 것은 **렌더러가 강제**: 최소 여백 0.5", 블록 간격 고정, 본문 왼쪽 정렬, 제목 마침표 제거, 제목 위치 통일, 차트 라벨 스타일 통일, 장식 띠·제목 밑줄 안 만들기, 최소 글자 크기(14/10pt).
- 판단이 필요한 규칙(주제에 맞는 팔레트, 슬라이드당 메시지 하나, 피라미드 구조, 내용 수에 맞는 레이아웃)은 **프롬프트(`app/agents/<에이전트>/prompts/*.md`)** 로 준다.
- 상용 제품처럼 **"개요 먼저 → 사용자 확인 → 덱 생성"** 2단계 그래프가 자연스럽다.
- 템플릿으로 만들기: 사용자 템플릿의 레이아웃을 분석해 "레이아웃 목록 + placeholder" 를 에이전트에게 보여 주고, 스펙의 `layout` 을 그 이름으로 고르게 한다 (Copilot 의 "회사 템플릿에서 시작" 과 같은 발상).

### 9.4 검증: 서버가 매번 자동으로

1. **파일 검증** — 매 버전 저장 전에 자동. 현재 스킬의 `validators/pptx.py`·`helpers/pptx_*.py` 가 Apache 2.0 이므로 필요한 검사(관계·content type·ID 중복·차트 결함·치명 슬라이드 결함)를 고지와 함께 가져오거나 같은 검사를 구현. 원본 업로드 파일을 **기준선**으로 써서 "원래 있던 오류"는 무시 (`--original`, `replace.py` 발상).
2. **넘침 추정** — v1 inventory 처럼 글꼴 메트릭으로 줄바꿈을 흉내 내서 상자 높이 초과를 계산, **원본보다 나빠지면 경고/거부**. 한글은 글자 폭이 일정해 오히려 추정이 쉬울 수 있다 (추정). 슬라이드 밖으로 나간 도형, 도형 겹침, 수동 글머리표도 함께.
3. **남은 자리표시 글자** 검사 (`lorem`, `xxxx`, `[insert`, `TODO`, 템플릿 안내문). 한국어 템플릿용 패턴("내용을 입력하세요", "제목을 입력하십시오" 등)을 추가해야 함.
4. **렌더 미리보기** — LibreOffice 렌더를 사이드 패널 미리보기로. 에이전트가 이미지를 볼 수 있는 모델일 때만 "새 눈으로 보는" 검사 노드(v3 의 서브에이전트 아이디어)를 둔다. 한글 글꼴은 렌더 서버에 설치해 두고, 스킬의 "QA 안전 글꼴" 처럼 **우리 렌더 환경에서 폭이 맞는 한글 글꼴 목록**을 정해 생성 기본값으로 쓴다.

### 9.5 우선순위 제안 (작게 시작)

| 순서 | 내용 | 근거 |
|---|---|---|
| 1 | PPTX **읽기**: 업로드 파싱을 `slide_text` 형식으로 (제목/본문/표/차트 데이터/대체텍스트/노트) | 가장 쉽고 모든 기능의 기반 |
| 2 | **텍스트 수정**: 도형 id 기반 `replace_text`/`clear_shape` + 자동 검증 + 넘침 악화 경고 | DOCX 편집 구조 재사용, v1 교체 JSON 과 같은 모양 |
| 3 | **슬라이드 구조**: 복제/삭제/이동 (+ 고아 정리) | `add_slide.py`/`clean.py` 로직 참고 가능 |
| 4 | **렌더 미리보기**: LibreOffice 서비스 | 사용자 확인·시각 QA 양쪽에 필요 |
| 5 | **새로 만들기**: 덱 스펙 JSON + 고정 레이아웃 렌더러 | 가장 큰 작업. 디자인 규칙을 코드로 강제 |
| 6 | 템플릿 기반 생성, 차트 데이터 수정, 이미지 교체 | 1–5 위에 쌓기 |

### 9.6 주의할 점

- **라이선스:** v1·v2 자료(html2pptx, inventory, replace, rearrange, editing.md, pptxgenjs.md)는 독점 라이선스 → 아이디어만 참고하고 코드·문장은 새로 쓴다. v3 는 Apache 2.0 → 가져오면 `LICENSE`·저작권 고지 유지, 변경 사실 표시.
- 스킬은 영어·서양 글꼴 기준이다. 한글 줄바꿈(어절 단위), 한글 글꼴 대체, 동아시아 글꼴 속성(`<a:ea typeface>`)은 우리가 따로 챙겨야 한다 (추정).
- "구조 먼저, 내용 나중", "칸 수와 항목 수 맞추기" 같은 규칙은 LLM 이 자주 틀리는 부분이라 스킬이 여러 번 강조한다. 우리는 **도구가 강제**하는 쪽이 안전하다 (CLAUDE.md 의 "작은 표본만 보고 규칙 추가하지 말기"와도 맞음 — 규칙을 늘리기보다 도구가 정보를 더 주거나 자동 처리).

---

## 10. 출처

### Anthropic skills 저장소 (커밋 고정 링크)

- 현재 SKILL.md: https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/pptx/SKILL.md
- 현재 스크립트: https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/pptx/scripts
  - `slide_text.py`, `thumbnail.py`, `add_slide.py`, `clean.py`, `apply_theme.js`
  - `office/validate.py`, `office/soffice.py`, `office/validators/pptx.py`, `office/validators/base.py`, `office/helpers/pptx_chart.py`, `office/helpers/pptx_slide.py`, `office/helpers/pptx_theme.py`
- 현재 LICENSE (Apache 2.0): https://github.com/anthropics/skills/blob/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/pptx/LICENSE.txt
- 라이선스 변경 커밋: https://github.com/anthropics/skills/commit/2c5958ecac7cee2b583967a2c4981d0f4a75c579
- v2 (2026-02): https://github.com/anthropics/skills/tree/a5bcdd7e58cdff48566bf876f0a72a2008dcefbc/skills/pptx (`SKILL.md`, `editing.md`, `pptxgenjs.md`)
- v1 (2025-12): https://github.com/anthropics/skills/tree/ef740771ac901e03fbca3ce4e1c453a96010f30a/skills/pptx (`SKILL.md`, `html2pptx.md`, `ooxml.md`, `scripts/html2pptx.js`, `scripts/inventory.py`, `scripts/replace.py`, `scripts/rearrange.py`, `scripts/thumbnail.py`)
- pptx 경로 커밋 이력: https://github.com/anthropics/skills/commits/main/skills/pptx
- 공용 office 스크립트 비교: `skills/docx/scripts/office`, `skills/xlsx/scripts/office` (같은 커밋 `c82f95bc`)

### 상용 제품 (공개 문서)

- Microsoft — Create a new presentation with Copilot in PowerPoint: https://support.microsoft.com/office/create-a-new-presentation-with-copilot-in-powerpoint-3222ee03-f5a4-4d27-8642-9c387ab4854d
- Microsoft — Keep your presentation on-brand with Copilot: https://support.microsoft.com/en-US/PowerPoint/copilot/keep-your-presentation-on-brand-with-copilot
- Microsoft — Use your organization's branding with Copilot in PowerPoint: https://support.microsoft.com/office/use-your-organization-s-branding-with-copilot-in-powerpoint-c8bc6df5-37ed-4398-8b90-f78a8fdcf9bb
- Microsoft Learn — Build new slides with Microsoft 365 Copilot in PowerPoint: https://learn.microsoft.com/en-us/training/modules/create-draft-content-with-microsoft-copilot-microsoft-365/3-build-new-slides-agendas-to-do-lists-microsoft-copilot-powerpoint
- Google — Generate and edit slides with Gemini in Google Slides: https://support.google.com/docs/answer/16961475
- Google — Collaborate with Gemini in Google Slides: https://support.google.com/docs/answer/14355071
- OpenAI — Generate slide decks: https://learn.chatgpt.com/use-cases/generate-slide-decks
- Gamma — What is Gamma and how does it use AI to build presentations: https://gamma.app/explore/content/guides/what-is-gamma-and-how-does-it-use-ai-to-build-presentations
