# HWPX 형식과 우리 구조에 맞추기

한글 문서(HWPX)를 프로그램으로 고칠 때 알아야 할 파일 구조와 함정을 조사했다.
그리고 지금 DOCX·PPTX 편집 구조(번호 붙은 보기 + op 목록 + 수정본 버전)를 HWPX 에 어떻게 옮길 수 있는지 정리했다.
마지막 절의 단계는 **확정이 아니라 선택지와 근거**다.

- 상태 표시: ✅ 확인됨 · 🔍 확인·결정 필요 · ⏸️ 나중에
- 작성: 2026-12-17
- 표기: 파일을 직접 열어 보거나 코드에서 확인한 것은 출처(저장소·파일·커밋)를 적었다. 직접 확인하지 못하고 짐작한 것은 **(추정)** 이라고 적었다.

---

## 0. 요약

| # | 결론 | 상태 |
|---|---|---|
| 1 | HWPX 는 ZIP + XML 이다. 글자는 `hp:p`(문단) → `hp:run`(서식 조각) → `hp:t`(글자) 구조라 **DOCX 의 `w:p`/`w:r`/`w:t` 와 거의 같다**. 2단계의 "run 을 이어 붙여 찾고, 달라진 글자만 고치는" 방식을 그대로 쓸 수 있다 | ✅ |
| 2 | 가장 큰 차이는 서식이다. DOCX 는 run 안에 서식(`w:rPr`)이 있지만 HWPX 는 **번호(`charPrIDRef="7"`)만 있고 실제 서식은 `header.xml` 목록**에 있다. 글자만 바꿀 때는 오히려 쉽다 (서식 열쇠 = 번호). 굵게·색을 바꿀 때는 `header.xml` 에 새 서식을 더해야 한다 | ✅ |
| 3 | 가장 위험한 함정은 **줄 배치 캐시 `hp:linesegarray`** 다. 글자를 바꾼 문단의 캐시를 남기면 한글이 글자를 겹쳐 그리거나, 글이 짧아졌을 때 **"손상되었거나 변조된 문서" 경고로 열기를 거부**한다. **바꾼 문단의 캐시만 지우면** 한글이 열 때 다시 계산한다. 문서 전체 캐시를 지우면 안 고친 쪽까지 다시 배치되어 쪽 수가 바뀔 수 있다 | ✅ (다른 개발자 실측 인용) |
| 4 | ZIP 은 지금 `ooxml.write_entries` 처럼 **원래 순서·압축 방식을 그대로 두면** mimetype(첫 항목·무압축) 규칙이 자동으로 지켜진다. `ooxml.py` 의 ZIP·XML 도우미와 `diff.py` 는 거의 그대로 쓸 수 있다. `[Content_Types].xml`·`.rels` 관련 부분은 HWPX 에 없다 (`content.hpf` 가 대신한다) | ✅ |
| 5 | 수정본 다시 읽기: 우리 파서(xberg 1.3.9)는 `Preview/PrvText.txt` 가 아니라 **본문 `section*.xml` 을 읽는다** (직접 시험). 그래서 미리보기 글자가 낡아도 `read_document` 는 새 내용을 읽는다 | ✅ |
| 6 | 한글 없이 검증: ① 우리 구조 검사 + python-hwpx 검사기(한글이 거부한다고 알려진 꼴) ② `rhwp` CLI 로 SVG/PDF 그리기(근사치) ③ **이 맥에 설치된 "Hancom Office HWP Viewer" 12.31.10** 으로 손 확인(진짜 한컴 엔진) ④ Windows 한글은 따로. Quick Look 은 HWPX 를 그리지 못한다 | ✅ / 🔍 |
| 7 | 라이브러리는 세 갈래: (A) 지금처럼 ZIP + lxml 직접, (B) python-hwpx(Apache-2.0, lxml 만 의존, 매우 활발)를 편집 엔진으로, (C) A + python-hwpx 를 **테스트 검사용**으로만. 우리 구조(번호 보기, 글자 단위 비교, 수정마다 성공·실패)에는 **A 또는 C 가 맞아 보인다** | 🔍 |

---

## 1. 조사 대상과 방법

### 1.1 대상

| 분류 | 대상 | 확인 방법 |
|---|---|---|
| 공식 | 한컴 "한글 문서 파일 형식" 공개 페이지 | 웹 페이지 (OWPML 은 KS X 6101:2011 국가표준) |
| 공식 | hancom-io/hwpx-owpml-model (C++ 모델, Apache-2.0) | README, 라이선스 (커밋 `1453388`, 2023-10-24) |
| Python 라이브러리 | airmang/python-hwpx 7.3.2 (Apache-2.0) | 코드·문서 정독 (커밋 `e621931`, 2026-12-16): `docs/known-traps.md`, `docs/owpml-deviations.md`, `docs/internals/lineseg.md`, `docs/internals/opc-packaging.md`, `src/hwpx/tools/package_validator.py`, `src/hwpx/patch.py` |
| Java 라이브러리 | neolord0/hwpxlib | 테스트 파일 (커밋 `5c41a49`): `testFile/reader_writer/*.hwpx` |
| Claude 스킬 | Canine89/hwpxskill, jkf87/hwpx-skill | `SKILL.md`, 스크립트 이름 (커밋 `cb5f25b`, `cb0caea`) |
| 렌더러 | edwardkim/rhwp (Rust/WASM, MIT), postmelee/alhangeul-macos | README, CLI 매뉴얼, 릴리스 목록, 이슈 검색 |
| 실제 사례 | Engccer/hwpx-automation #18, python-hwpx #862·#436, md2hwp 줄바꿈 문서 | 이슈 본문, 문서 |
| 우리 코드 | `backend/app/documents/editing/*`, `tools/documents.py`, `documents/formats.py`, `documents/parser.py`, `works/0*.md` | 읽기만 |

### 1.2 방법

- 저장소는 `git clone --depth 1` 로 임시 폴더에 받아 **읽기만** 했다. 받은 저장소의 코드는 실행하지 않았다.
- 샘플 HWPX 는 hwpxlib 테스트 파일(`sample1`, `SimpleTable`, `ChangeTrack`, `HeaderFooter`, `SimplePicture`)과 python-hwpx 의 한글 저장본(`mid_text_footnote`, `hyperlink_field_runs_word_import`, `memos_numbered`, `note_example`, `clickhere_gold_filled`, `Skeleton`)을 풀어서 XML 을 봤다.
- 직접 시험한 것은 하나다: 샘플을 복사해 `Preview/PrvText.txt` 와 `section0.xml` 에 서로 다른 표시 글자를 넣고, 우리 백엔드의 xberg 로 읽어서 어느 쪽 글자가 나오는지 봤다 (5.3절).

---

## 2. 패키지 구조

### 2.1 ZIP 안의 파일

`sample1.hwpx`(hwpxlib, 한글 2018 계열 `appVersion="9, 1, 1, 5656"`)의 ZIP 목록 순서 그대로다.

| 항목 | 압축 | 내용 | 고칠 때 |
|---|---|---|---|
| `mimetype` | **무압축(stored), 첫 항목** | `application/hwp+zip` 한 줄 (줄바꿈 없음) | 손대지 않는다. 우리 `formats.py` 도 이 글자로 HWPX 를 알아본다 |
| `version.xml` | 무압축 | `hv:HCFVersion` (2011 version 네임스페이스). 한글 버전·`xmlVersion` (예: `1.4`, `1.5`). 속성 이름이 **`tagetApplication`(오타)** 인 것이 정상 | 손대지 않는다 |
| `Contents/header.xml` | 압축 | 문서 전체 정의: 글꼴, 테두리/배경, **글자 모양(`charPr`) 목록, 문단 모양(`paraPr`) 목록, 스타일**, 번호·글머리표, 변경 추적 작성자 등 | 서식을 새로 만들 때만 |
| `Contents/section0.xml` … | 압축 | 본문. 구역마다 하나 (`section1.xml` …). 루트는 `hs:sec` | **주로 고치는 곳** |
| `Contents/content.hpf` | 압축 | OPF 매니페스트. `opf:manifest/opf:item`(파일 id·경로·형식), `opf:spine`(구역 순서), `opf:metadata`(제목·작성자·날짜) | 그림·구역을 더하거나 뺄 때 |
| `META-INF/container.xml` | 압축 | `content.hpf` 와 `Preview/PrvText.txt` 를 rootfile 로 선언 | 손대지 않는다 |
| `META-INF/manifest.xml` | 압축 | 보통 비어 있다. **암호 문서는 여기에 `odf:encryption-data`** 가 들어 있다 (python-hwpx `tests/data/encrypted/pw-ascii.hwpx` 에서 확인) | 암호 문서 판별에 쓴다 |
| `META-INF/container.rdf` | 압축 | 새 판(Skeleton, 한글 2024)에만 있다 | 손대지 않는다 |
| `settings.xml` | 압축 | `ha:HWPApplicationSetting` — 커서 위치(`CaretPosition`) 등 | 손대지 않는다 |
| `Preview/PrvText.txt` | 압축 | 미리보기 글자. **UTF-8, 줄바꿈 CRLF**, 표 칸은 `<글>` 처럼 꺾쇠로 감싼다 (샘플 4개에서 확인) | 4.2절 |
| `Preview/PrvImage.png` | 무압축 | 첫 쪽 썸네일 | 4.2절 |
| `BinData/image1.jpg` … | 파일마다 | 그림 등 바이너리. `content.hpf` 의 `opf:item id="image1"` 으로 등록하고 본문은 `hc:img binaryItemIDRef="image1"` 로 가리킨다 (`SimplePicture.hwpx`) | 그림을 넣을 때 |
| `Scripts/` | | 문서 스크립트(매크로 비슷한 것)가 있을 수 있다 (한컴 블로그 구조도) **(추정: 샘플에서는 못 봄)** | 🔍 DOCX 의 `.docm` 처럼 거절할지 |

DOCX 와 비교:

| DOCX | HWPX | 비고 |
|---|---|---|
| `[Content_Types].xml` | `Contents/content.hpf` 의 `opf:item media-type` | 파일 형식 등록 |
| `_rels/*.rels` (관계 id) | `content.hpf` 의 item id (그림은 `binaryItemIDRef`) | HWPX 는 관계 파일이 없다 |
| `word/document.xml` 하나 | `section0.xml`, `section1.xml` … 구역마다 | 구역을 넘는 문단 번호를 이어 매겨야 한다 |
| `word/styles.xml`, `numbering.xml` | `header.xml` 하나에 모두 | |
| `docProps/core.xml` | `content.hpf` 의 `opf:metadata` | |
| (없음) | `Preview/*` | 미리보기 캐시 |

### 2.2 네임스페이스와 판

| 접두 | 2011 URI (실제 문서 대부분) | 하는 일 |
|---|---|---|
| `hs` | `http://www.hancom.co.kr/hwpml/2011/section` | 구역 루트 `hs:sec` |
| `hp` | `…/2011/paragraph` | 문단·run·글자·표·그림·컨트롤 |
| `hh` | `…/2011/head` | `header.xml` 의 정의들 |
| `hc` | `…/2011/core` | 공통 타입 (`hc:img`, 행렬, 좌표, `hc:fillBrush`) |
| `ha` | `…/2011/app` | `settings.xml` |
| `hhs`, `hm`, `hpf`, `hv` | history, master-page, `schema/2011/hpf`, version | |
| `hp10`, `hwpunitchar`, `ooxmlchart` | `…/2016/paragraph`, `…/2016/HwpUnitChar`, `…/2016/ooxmlchart` | 2016 확장. 2011 본체와 **함께** 선언된다 |

- ✅ 실제 한글 저장본은 **2011 본체 + 2016 확장** 조합이다. python-hwpx 의 47개 샘플 모두 이렇고, 한컴 공식 모델 저장소도 같다 (`docs/owpml-deviations.md` DEV-001).
- ✅ 2024 판 스키마는 `http://www.owpml.org/owpml/2024/…` 를 쓴다. 그러나 그 URI 를 쓴 실제 문서는 python-hwpx 도 찾지 못해 합성 파일로만 시험한다 (같은 문서).
- ✅ 루트 요소에 **쓰지 않는 네임스페이스까지 15개쯤 모두 선언**되어 있다 (`sample1` 의 `hs:sec`). lxml 로 다시 쓰면 루트의 선언은 그대로 남는다. 새 요소를 만들 때 **원본 요소의 네임스페이스를 따라** 만들어야 2011/2016/2024 문서가 섞이지 않는다 (python-hwpx 의 쓰기 전략, DEV-001).
- ✅ 2016 확장은 `hp:switch` / `hp:case hp:required-namespace="…/2016/HwpUnitChar"` / `hp:default` 로 **같은 값을 두 벌** 적는 데 쓰인다 (문단 모양의 여백·줄 간격, 탭). 실제 문서 237개 중 236개에 있다 (DEV-018, DEV-022). 서식 정의를 고칠 일이 생기면 두 벌을 같이 고쳐야 한다. DOCX 의 `mc:AlternateContent` 와 같은 문제다.
- ✅ 스키마와 실제가 다른 곳이 많다 (python-hwpx 가 48개 넘게 기록). 예: 스키마에는 `trackchangeConfig` 인데 실제는 **`trackchageConfig`(오타)** (DEV-026), `hp:linesegarray` 는 스키마에 **아예 없다** (DEV-027). 그래서 **스키마 검증을 통과 기준으로 쓰면 안 되고**, "실제 한글 저장본과 같은 모양인가" 를 기준으로 삼아야 한다.

---

## 3. 본문 구조

### 3.1 문단·run·글자

`ChangeTrack.hwpx`, `hyperlink_field_runs_word_import.hwpx` 등에서 확인한 모양이다.

```xml
<hp:p id="0" paraPrIDRef="3" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">
  <hp:run charPrIDRef="0"><hp:t>매출 </hp:t></hp:run>
  <hp:run charPrIDRef="7"><hp:t>120</hp:t></hp:run>         <!-- 7번 글자 모양 (예: 굵게) -->
  <hp:run charPrIDRef="0"><hp:t>억 원<hp:tab width="3112" leader="0" type="1"/>비고</hp:t></hp:run>
  <hp:linesegarray>                                          <!-- 줄 배치 캐시 (4.1절) -->
    <hp:lineseg textpos="0" vertpos="0" vertsize="1000" textheight="1000" baseline="850"
                spacing="600" horzpos="0" horzsize="42520" flags="393216"/>
  </hp:linesegarray>
</hp:p>
```

| 요소 | 뜻 | DOCX 대응 | 우리 글자 모델에서 |
|---|---|---|---|
| `hp:p@paraPrIDRef` | 문단 모양 번호 (`header.xml` 의 `hh:paraPr`) | `w:pPr` (인라인) | 문단 서식 |
| `hp:p@styleIDRef` | 스타일 번호 (`hh:style`, 예: 0 바탕글, 2 개요 1) | `w:pStyle` | 보기의 `(개요 1)` 표시 |
| `hp:p@pageBreak`, `columnBreak` | 쪽·단 나누기 | `w:br w:type="page"` | 문단 속성 |
| `hp:p@id` | 문단 id. **겹쳐도 된다** (표 칸 문단은 거의 다 `0`, 본문은 큰 난수) | `w14:paraId` | 번호로 쓰지 않는다 |
| `hp:run@charPrIDRef` | 글자 모양 번호 | `w:rPr` (인라인) | **서식 열쇠** |
| `hp:t` | 글자. **안에 다른 요소가 섞인다** (아래) | `w:t` (글자만) | 글자 |
| `hp:t` 안의 `hp:tab` | 탭 | `w:tab` (run 직속) | `\t` |
| `hp:t` 안의 `hp:lineBreak` | 문단 안 줄바꿈 (Shift+Enter) | `w:br` | `⏎` |
| `hp:t` 안의 `hp:nbSpace`, `hp:fwSpace`, `hp:hyphen` | 묶음 빈칸, 고정폭 빈칸, 하이픈 | `w:noBreakHyphen` 등 | 🔍 글자로 펼칠지 벽으로 둘지 |
| `hp:t` 안의 `hp:markpenBegin/End` | 형광펜 범위 (길이 없음) | (없음, 서식) | 길이 없는 표시 — 그대로 둔다 |
| `hp:t` 안의 `hp:insertBegin/End`, `hp:deleteBegin/End` | **변경 추적** 범위 (3.7절) | `w:ins`/`w:del` | 추적 문단은 거절 |
| `hp:run` 안의 `hp:ctrl` | 컨트롤: 필드 시작·끝, 각주, 머리글, 쪽 번호, 단 설정, 책갈피 … | `w:fldChar`, `w:footnoteReference` … | 벽 또는 경계 |
| `hp:run` 안의 `hp:tbl`, `hp:pic`, `hp:rect`, `hp:equation`, `hp:container` … | **표·그림·도형이 run 안에 있다** | `w:tbl` 은 문단 형제, 그림은 `w:drawing` | 벽 (`￼`) |
| `hp:linesegarray` | 줄 배치 캐시 | `w:lastRenderedPageBreak` 와 비슷한 "그려 본 결과" | **글자를 바꾼 문단은 지운다** |

- ✅ `hp:t` 의 섞인 내용은 python-hwpx 도 "줄바꿈·빈칸 요소는 run 직속과 `hp:t` 안 둘 다 스키마상 가능하지만 실제는 전부 `hp:t` 안" 이라고 기록했다 (DEV-017). lxml 로 보면 글자가 `hp:t.text` 와 각 자식의 `.tail` 에 나뉘어 있다. **DOCX 의 "run 안 `w:t` 여러 개" 보다 한 단계 더 쪼개진 구조**라 펼치기 코드는 새로 짜야 한다.
- ✅ 한글은 `hp:t` 에 담을 수 없는 제어 문자(U+0000~U+0008, U+000B, U+000C, U+000E~U+001F, U+FFFE, U+FFFF)가 있다. python-hwpx 는 이런 문자를 알리지 않고 지운다 (`docs/known-traps.md`). 우리는 **거절하거나 바꿔서 알리는 쪽**이 우리 원칙("말없이 바꾸지 않는다")에 맞다 **(추정)**.

### 3.2 서식 번호와 `header.xml` 목록

`sample1/Contents/header.xml` 의 뼈대:

```
hh:head version="1.4" secCnt="1"
  hh:beginNum (쪽·각주·그림·표 시작 번호)
  hh:refList
    hh:fontfaces itemCnt="7"        언어별 글꼴 목록
    hh:borderFills itemCnt="2"      테두리·배경 (id 1 부터)
    hh:charProperties itemCnt="8"   글자 모양 hh:charPr (id 0 부터)
    hh:tabProperties itemCnt="2"
    hh:numberings itemCnt="1"       (id 1 부터)
    hh:paraProperties itemCnt="16"  문단 모양 hh:paraPr
    hh:styles itemCnt="18"          스타일 hh:style (바탕글, 본문, 개요 1~10, 쪽 번호, 머리말, 각주, 미주, 메모, 차례 …)
    (hh:trackChanges, hh:trackChangeAuthors, hh:memoProperties … 있을 때만)
  hh:compatibleDocument targetProgram="HWP201X"
  hh:docOption
  hh:trackchageConfig flags="56"
```

- 글자 모양 예: `<hh:charPr id="7" height="1000" textColor="#FF0000" …><hh:fontRef hangul="1" …/>…<hh:italic/>…</hh:charPr>`. 크기는 1/100 pt (`1000` = 10pt). 굵게·기울임은 `hh:bold`, `hh:italic` 자식이 **있으면 켜짐**.
- 스타일 예: `<hh:style id="2" type="PARA" name="개요 1" engName="Outline 1" paraPrIDRef="10" charPrIDRef="0" …/>`. 스타일이 문단·글자 모양 번호를 가리킨다.
- ✅ **한글은 정의를 id 가 아니라 목록 안의 자리로 찾는다.** `charPrIDRef="7"` 은 "id 가 7인 것" 이 아니라 "여덟째 `hh:charPr`" 이다. 정의를 목록 가운데에 끼우면 한글과 다른 프로그램이 서로 다른 서식을 읽는다. 한글 저장본 1,960개는 모두 id 가 자리 순서였다 (python-hwpx `src/hwpx/oxml/definition_order.py`, `docs/known-traps.md`, 2026-12-02 Mac 한글 실측). → **새 서식은 목록 끝에, 다음 id 로** 붙여야 한다.
- `itemCnt` 는 목록 개수다. 정의를 더하면 같이 고친다 (python-hwpx `header_part.py` 가 그렇게 한다). 한글이 틀린 `itemCnt` 를 어떻게 다루는지는 확인하지 못했다 🔍.
- `hh:head@secCnt` 는 구역 수다. 맞지 않으면 한글이 열기를 거부한다고 python-hwpx 검사기가 적었다 (`package_validator.py` "hh:head secCnt is missing; Hancom refuses to open"). 구역을 더하거나 빼지 않으면 상관없다.

DOCX 와 가장 다른 점:

| | DOCX | HWPX |
|---|---|---|
| 글자 서식이 있는 곳 | run 안 `w:rPr` (복사하면 같이 따라온다) | `header.xml` 목록. run 은 번호만 |
| 글자 바꾸기의 서식 열쇠 | `w:rPr` 의 직렬화 바이트 (`docx._format_key`) | `charPrIDRef` 문자열 하나 |
| 새 글자의 서식 상속 | 앞 run 의 `w:rPr` 를 복사 | 앞 run 의 `charPrIDRef` 를 그대로 (복사할 것이 없다) |
| 굵게로 바꾸기 (`op: "format"`) | run 의 `w:rPr` 에 `w:b` 추가 | 원래 `charPr` 를 복사해 `hh:bold` 를 넣은 새 `charPr` 를 **목록 끝에** 더하고 run 번호를 바꾼다. 같은 모양이 이미 있으면 그것을 쓴다 |
| 스타일 바꾸기 (`set_style`) | `w:pStyle` 만 바꾸면 Word 가 스타일을 따른다 | `styleIDRef` 와 함께 스타일의 `paraPrIDRef`·`charPrIDRef` 도 문단·run 에 적어야 한다 **(추정: python-hwpx `docs/mutation-semantics.md` 가 문단을 만들 때 세 번호를 함께 물려받는다고 적음. 한글에서 스타일 번호만 바꾸면 어떻게 보이는지는 미확인)** 🔍 |

### 3.3 구역 설정 (`hp:secPr`)

- ✅ 쪽 크기·여백·각주 모양·쪽 테두리는 **첫 문단의 첫 run 안 `hp:secPr`** 에 있다. 단 설정(`hp:colPr`)도 그 뒤 `hp:ctrl` 에 있다 (`sample1`, `SimpleTable`).
- 그래서 **첫 문단을 지우면 구역 설정이 사라진다.** python-hwpx 는 구역 설정이 중간 문단에 있으면 한글이 그 자리에서 새 쪽을 연다고 기록했다 (README "한/글에서 열리는가", #912).
- → `delete_paragraph`·`move_paragraph`·`merge` 에서 구역 설정을 가진 문단은 지우지 말고 글만 비우거나, 거절한다.

### 3.4 표

`SimpleTable.hwpx` 의 3×3 표 (왼쪽 위 2×2 가 합쳐짐):

```xml
<hp:p …><hp:run charPrIDRef="0">
  <hp:tbl id="1137126797" rowCnt="3" colCnt="3" repeatHeader="1" pageBreak="CELL" borderFillIDRef="3" …>
    <hp:sz width="19029" height="8657" …/><hp:pos treatAsChar="0" …/>…
    <hp:tr>
      <hp:tc borderFillIDRef="3" …>
        <hp:subList vertAlign="CENTER" …><hp:p …><hp:run charPrIDRef="0"><hp:t>1</hp:t></hp:run>…</hp:p></hp:subList>
        <hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="2" rowSpan="2"/>
        <hp:cellSz width="12688" height="5772"/><hp:cellMargin …/>
      </hp:tc>
      <hp:tc …>…<hp:cellAddr colAddr="2" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/>…</hp:tc>
    </hp:tr>
    <hp:tr><!-- 합쳐진 칸에 가려진 자리는 hp:tc 가 아예 없다 -->
      <hp:tc …>…<hp:cellAddr colAddr="2" rowAddr="1"/>…</hp:tc>
    </hp:tr>
    …
```

| | DOCX | HWPX |
|---|---|---|
| 표의 자리 | 문단과 같은 줄 (`w:body` 의 형제) | **문단 안 run 안** (`hp:p > hp:run > hp:tbl`). 표를 담은 "닻 문단" 이 따로 있다 |
| 칸 위치 | 순서와 `gridSpan` 을 세어 계산 | **`hp:cellAddr` 에 행·열이 적혀 있다** |
| 합친 칸 | 가로 `gridSpan`, 세로 `vMerge` (가려진 칸도 `w:tc` 가 있다) | `hp:cellSpan colSpan/rowSpan`. **가려진 칸은 `hp:tc` 가 없다** |
| 칸 안 글 | `w:tc > w:p` | `hp:tc > hp:subList > hp:p` |
| 행·열 수 | 세지 않는다 | `rowCnt`·`colCnt` 를 적는다 |

- 보기에서 칸 위치(`(표1 2행 3열)`)는 `cellAddr` 를 그대로 쓰면 된다. DOCX 보다 쉽다.
- 행 넣기·지우기는 DOCX 보다 할 일이 많다: `rowCnt`, 뒤 행들의 `rowAddr`, 걸쳐 있는 `rowSpan`, 표 높이(`hp:sz height`)를 같이 고친다. python-hwpx 검사기는 `rowCnt`/`colCnt`/`cellAddr` 가 맞지 않는 표(`_table_grid_problem`)와 `hp:tr`·`hp:tc` 가 빠진 표("Hancom refuses to open")를 잡는다.
- ✅ **글자처럼 취급한 표(`treatAsChar="1"`)와 `pageBreak="NONE"` 표는 쪽에서 나뉘지 않는다.** 칸에 글을 많이 채우면 쪽 아래로 잘린다 (python-hwpx `docs/known-traps.md`, Mac 한글 확인 2026-11-30). 양식 문서에서 흔하다. → 칸 글이 크게 늘면 결과에 "표가 쪽을 넘을 수 있다" 고 알리는 것을 검토 (PPTX 의 "상자를 넘칠 수 있다" 와 같은 방식) 🔍.
- 칸 문단의 `hp:linesegarray` 도 본문과 같이 다룬다 (python-hwpx `table_patch.py` 는 채운 칸 문단의 캐시만 지운다).

### 3.5 머리글·바닥글, 각주·미주

```xml
<!-- 머리글: 본문 문단의 run 안 컨트롤 (HeaderFooter.hwpx) -->
<hp:ctrl><hp:header id="1" applyPageType="BOTH">
  <hp:subList vertAlign="TOP" textWidth="42520" textHeight="4252" …>
    <hp:p … styleIDRef="10"><hp:run charPrIDRef="2"><hp:t>머리말 테스트</hp:t></hp:run></hp:p>
  </hp:subList></hp:header></hp:ctrl>

<!-- 각주: 본문 글자 사이의 컨트롤 (mid_text_footnote.hwpx) -->
<hp:ctrl><hp:footNote number="1" suffixChar="41" instId="1249809662">
  <hp:subList …><hp:p … styleIDRef="15">
    <hp:run charPrIDRef="3"><hp:ctrl><hp:autoNum num="1" numType="FOOTNOTE">…</hp:autoNum></hp:ctrl><hp:t> 각주 글</hp:t></hp:run>
  </hp:p></hp:subList></hp:footNote></hp:ctrl>
```

- 머리글·바닥글은 별도 파일이 아니라 **본문 문단 안 컨트롤**이다 (`applyPageType` BOTH/EVEN/ODD). 그 문단이 있는 쪽부터 적용된다. 한글 저장본 68개 모두 이 자리에만 두었다 (python-hwpx DEV-033).
- 머리글 안 문단에는 `hp:linesegarray` 가 **없는** 경우가 있다 (`HeaderFooter.hwpx`). 캐시가 없는 것도 정상이다.
- 쪽 번호는 머리글·바닥글 안의 자동 번호(`hp:autoNum numType="PAGE"`)이거나 `hp:pageNum` 컨트롤이다. 벽으로 다룬다.
- 각주·미주(`hp:footNote`, `hp:endNote`)는 본문 글자 사이 컨트롤이고 안에 문단 목록이 있다. 번호(`number`, `hp:autoNum`)는 한글이 열 때 다시 매긴다 (python-hwpx known-traps "쪽마다 새로 매기는 각주").
- 보기 번호는 DOCX 결정 9 처럼 본문 다음에 `(머리글 1)`·`(각주 1)` 로 이어 매길 수 있다.

### 3.6 그림, 필드·누름틀·하이퍼링크, 메모

| 요소 | 모양 (확인한 샘플) | 고칠 때 |
|---|---|---|
| 그림 | `hp:run > hp:pic > … hc:img binaryItemIDRef="image1"` + `content.hpf` 의 `opf:item id="image1" href="BinData/image1.jpg" isEmbeded="1"` (`SimplePicture`) | 넣기: BinData 파일 + item 등록 + `hp:pic`(필수 자식 많음). python-hwpx 검사기: `hp:pic` 에 `hc:img` 가 없으면 거부, 렌더링 행렬이 없으면 충돌 |
| 누름틀 (양식 칸) | `hp:ctrl > hp:fieldBegin type="CLICK_HERE" id=… fieldid=…` … 글자 … `hp:ctrl > hp:fieldEnd beginIDRef=…` (`sample1`, `clickhere_gold_filled`) | **시작·끝 사이 글자(채운 값)는 고쳐도 된다.** 안내문은 `hp:stringParam name="Command"` 의 `Clickhere:set:44:Direction:wstring:2:수학 …` 처럼 **길이가 앞에 붙은 문자열**이라 직접 고치면 길이도 맞춰야 한다 (DEV-037) |
| 하이퍼링크 | `fieldBegin type="HYPERLINK"` (주소는 `hp:stringParam name="Path"`), 링크 글자 run, `fieldEnd` (`hyperlink_field_runs_word_import`) | DOCX 의 `w:hyperlink` 처럼 **경계를 넘는 바꾸기는 거절**, 안에서만 허용. `fieldBegin` 은 링크 앞 run 에, `fieldEnd` 는 링크 글 run 에 있다 (DEV-030) |
| 메모 | 두 모양이 있다: ① `fieldBegin type="MEMO"` 안 `hp:subList` 에 메모 글, 범위 글자, `fieldEnd` (`note_example`, `memos_numbered`, 한글 2024 저장본) ② `hp:memogroup` 이 **구역 바로 아래**(문단 형제)에 있는 모양 (DEV-042, 237개 중 24개) | 보기에서 메모를 보여주려면 둘 다 읽어야 한다. 메모 달기는 ①이 한글 2024 저장 모양 |
| 필드 짝 | `fieldEnd@beginIDRef` 가 `fieldBegin@id` 를 가리킨다 | 짝이 깨지면 한글이 열기를 거부하거나 충돌한다 (검사기: "hp:fieldEnd missing beginIDRef; Hancom refuses to open", 끝이 시작보다 앞이면 오류) |

### 3.7 변경 추적

`ChangeTrack.hwpx`:

```xml
<!-- section0.xml: hp:t 안에 범위 표시가 섞인다. 지운 글자("추적")도 그대로 남아 있다 -->
<hp:t>변경<hp:deleteBegin Id="2" TcId="2"/> 추적<hp:deleteEnd Id="2" TcId="2" paraend="0"/> <hp:tab …/><hp:insertBegin Id="1" TcId="1"/>인간은<hp:insertEnd Id="1" TcId="1" paraend="0"/></hp:t>

<!-- header.xml -->
<hh:trackChanges itemCnt="2">
  <hh:trackChange type="Insert" date="2023-02-07T10:21:00Z" authorID="1" hide="0" id="1"/>
  <hh:trackChange type="Delete" date="2023-02-07T10:21:00Z" authorID="1" hide="0" id="2"/>
</hh:trackChanges>
<hh:trackChangeAuthors itemCnt="1"><hh:trackChangeAuthor name="fff" mark="1" id="0"/></hh:trackChangeAuthors>
```

- DOCX 는 지운 글자가 `w:del > w:delText` 로 감싸져 있어 구분이 쉽다. **HWPX 는 지운 글자가 평범한 글자 사이에 표시만 붙어 있다.** 보기를 만들 때 `deleteBegin`~`deleteEnd` 사이 글자를 지금 글자로 보여주면 안 된다.
- 기록 정보(종류·작성자·날짜)는 `header.xml` 에 있고 본문은 `TcId` 로 가리킨다.
- `paraend="1"` 은 문단 끝(문단 나누기)까지 걸친 기록으로 보인다 **(추정)**.
- → DOCX 2단계 결정 3 처럼 **추적 표시가 있는 문단은 거절**로 시작하는 것이 안전하다. 수락·거절·추적으로 고치기는 ⏸️.

---

## 4. 고칠 때의 함정

### 4.1 줄 배치 캐시 `hp:linesegarray` — 가장 중요

**무엇인가.** 한글이 저장할 때 계산해 둔 줄 나눔 결과다. `hp:lineseg` 하나가 한 줄이고, `textpos` 는 "이 줄이 문단 글자의 몇 번째에서 시작하는가" 다. 스키마에는 없지만 실제 문서 237개 중 213개(90%)에 있다 (python-hwpx DEV-027).

**글자를 바꾸고 캐시를 남기면 생기는 일 (실제 사례):**

| 사례 | 증상 | 출처 |
|---|---|---|
| 두 줄 문단(`textpos` 0, 58)을 5글자로 **줄인** 뒤 lxml 로 저장 | 한글이 **"문서가 손상되었거나 변조되었을 가능성이 있습니다… [문서 보안 설정]을 [낮음]으로"** 경고, 한컴 COM `Open` 이 False. 그 lineseg 를 지우자 정상으로 열림. 한 줄짜리 문단을 줄인 것은 문제없었다. **구조 검사·텍스트 추출은 모두 통과**해 자동 검사로 못 잡았다 | Engccer/hwpx-automation #18 |
| 문단 글을 바꾸고 캐시를 남김 | 한글이 **옛 줄 자리에 새 글자를 그려 글자가 겹친다**. 캐시를 지운 같은 문단은 정상 (AI중점학교 신청서, 2026-07-07 실측) | python-hwpx `docs/internals/lineseg.md`, `src/hwpx/patch.py` `_strip_paragraph_layout_cache` |
| 줄바꿈(`hp:lineBreak`)을 넣고 캐시를 남김 | Mac 한글이 줄바꿈을 그리지 않는다 (2026-12-02) | python-hwpx `docs/known-traps.md` |
| 생성기가 한 줄짜리 캐시를 넣음 | 긴 문장이 다음 줄로 안 넘어가고 **자간을 줄여 한 줄에 욱여넣는다**. 일반 문단에서 캐시를 빼자 정상 | md2hwp 1.2.7 `docs/Line_Wrapping_Fix.md` |
| 캐시 신뢰 정도가 판마다 다름 | Windows 한글 2024 는 **한 줄짜리 캐시만 믿고**(108/108) 여러 줄 캐시는 다시 배치(418/418). Mac 한글 12.30 은 **여러 줄 캐시도 그대로 그린다**(64/64) | python-hwpx `package_validator.py` `_check_line_seg_tail_coverage` 주석 |

**지워도 되는가.** ✅ 된다. 캐시가 없는 문단은 한글이 열 때 다시 계산한다 (python-hwpx README: "내용이 바뀐 문단은 줄 배치 정보를 지워 두고, 한/글이 파일을 열 때 다시 배치하게 합니다". 이 방식으로 고친 1,352개 문서가 Windows 한글 2024 에서 모두 열렸고 1,349개는 쪽 수도 같았다).

**어디까지 지우는가.**

| 선택지 | 장점 | 단점 | 쓰는 곳 |
|---|---|---|---|
| (가) **바꾼 문단의 캐시만** 지운다 | 안 고친 곳은 바이트까지 그대로. 쪽 배치가 거의 안 바뀐다 | 바꾼 문단을 빠짐없이 기록해야 한다 | python-hwpx (모든 편집 경로) |
| (나) 구역 전체 캐시를 지운다 | 단순하다 | **안 고친 쪽까지 다시 배치되어 쪽 수가 바뀌고 글자가 겹쳤다** — python-hwpx 가 예전에 이렇게 했다가 버그로 보고 되돌렸다 (`docs/internals/lineseg.md` "전부 지우기가 오히려 버그") | Canine89/hwpxskill `finalize_hwpx.py --strip-linesegarray` |
| (다) 캐시를 새로 계산해 쓴다 | 한글 없이도 배치가 맞다 | 글꼴 측정이 필요하다. python-hwpx 도 "실험" (`write_line_caches`) | |

→ **(가)를 기본으로 하고**, 저장 직전에 "글자 길이보다 큰 `textpos` 가 남은 문단" 을 찾아 지우는 안전망을 두는 것이 python-hwpx 의 방식이다 (`_strip_section_layout_caches`). 우리 구조에서는 편집기가 "바꾼 문단" 을 이미 알고 있으므로(DOCX 의 `Change` 목록) (가)가 자연스럽다.

- 바꾼 문단이 표 칸·머리글·각주 안이면 **가장 안쪽 `hp:p` 의 캐시**를 지운다. 그 문단을 담은 바깥 닻 문단의 캐시는 남긴다 (python-hwpx `body_patch.py` "가장 안쪽 `<hp:p>` 단위").
- 그림을 옮기거나 크기를 바꾸면 그 그림이 걸린 문단의 캐시만 지우면 된다. 둘레 문단 캐시는 한글이 믿지 않고 다시 배치한다 (python-hwpx known-traps, 2026-11-17 그림 19가지 조작).
- 탭 폭(`hp:tab@width`)도 한글이 다시 계산한다. 새 탭은 폭 없이 `<hp:tab/>` 로 써도 된다 (같은 문서).

### 4.2 미리보기 (`Preview/PrvText.txt`, `PrvImage.png`)

- 탐색기 미리보기·썸네일용 캐시다. 한글이 문서를 여는 데는 쓰지 않는다 **(추정: python-hwpx·Canine89 모두 편집 때 그대로 복사하고, 그렇게 고친 문서들이 한글에서 열렸다)**.
- python-hwpx 검사기는 `PrvText.txt` 가 없으면 "macOS Hancom compatibility may require it" 경고를 낸다. 그래서 **지우지 말고 둔다.** `container.xml` 이 rootfile 로 선언하고 있기도 하다.
- ✅ 우리 파서(xberg)는 미리보기 글자가 아니라 본문을 읽는다 (5.3절). 그래서 미리보기가 낡아도 `read_document` 는 맞다.
- 선택지: (가) 그대로 둔다 — 탐색기에서 옛 글이 보일 수 있다. (나) `PrvText.txt` 만 새 본문 글자로 다시 쓴다 (UTF-8, CRLF, 앞부분만. 쉽다). (다) `PrvImage.png` 도 다시 그린다 (렌더러 필요) 또는 python-hwpx `clear_preview` 처럼 1×1 흰 그림으로 바꾼다. 🔍 — (나)가 비용 대비 낫다 **(추정)**.

### 4.3 ZIP: mimetype 순서·무압축

- 규칙: `mimetype` 은 **첫 항목, 무압축**. 출처마다 강도가 다르다. 위키독스 해설은 "순서가 밀리거나 압축되면 한글이 거부" 라고 하고, python-hwpx 7.2.0 은 "한글이 그런 파일도 연다" 며 경고로 낮췄다 (`docs/internals/opc-packaging.md`). 어느 쪽이든 지키면 된다.
- ✅ 우리 `ooxml.write_entries` 는 **원래 항목의 순서·이름·날짜·압축 방식을 그대로** 쓰므로 고친 파일에서 자동으로 지켜진다. `version.xml`·`PrvImage.png` 도 원본에서 무압축이다.
- 새 문서를 만들 때(`added`)는 지금 `write_entries` 가 새 항목을 `ZIP_DEFLATED` 로 **뒤에** 붙인다. 새 HWPX 는 템플릿 ZIP 을 바탕으로 만들면 이 문제가 없다. 처음부터 만든다면 mimetype 을 첫 항목·`ZIP_STORED` 로 넣는 코드가 필요하다.
- 한컴 저장본의 XML 선언은 `<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>` (`?>` 앞 빈칸). `ooxml.serialize` 는 원본 선언을 그대로 붙이므로 맞다. python-hwpx 수리 도구는 `standalone="yes"` 를 다시 붙여 "변조처럼 보이지 않게" 한다고 적었다.

### 4.4 글자 수가 바뀔 때

| 문제 | 설명 | 대응 |
|---|---|---|
| 줄 배치 캐시 | 4.1절 | 바꾼 문단 캐시 지우기 |
| 쪽 수 변화 | 글이 늘면 쪽이 밀린다. 차례(목차)의 쪽 번호는 한글이 다시 계산해야 맞다 (`dirty="1"` 이면 열 때 다시 만든다, python-hwpx known-traps) | 결과에 알림 정도. 목차 고치기는 ⏸️ |
| 표가 쪽을 넘음 | 글자처럼 취급한 표는 나뉘지 않고 잘린다 (3.4절) | 칸 글이 많이 늘면 알림 🔍 |
| 칸 높이 | 칸 높이(`cellSz height`)는 한글이 열 때 글에 맞춰 늘리는 것으로 보인다 **(추정: python-hwpx `auto_grow_*` 샘플 이름)** | 손대지 않는다 |
| 누름틀 안내문 | `Command` 문자열의 길이 접두 | 안내문은 고치지 않는다 (채운 값만) |
| 미리보기 | 4.2절 | |

### 4.5 ID 참조 일관성

| 참조 | 가리키는 곳 | 깨지는 경우 |
|---|---|---|
| `charPrIDRef`, `paraPrIDRef`, `styleIDRef`, `borderFillIDRef` | `header.xml` 목록의 **자리** | 목록 가운데에 끼우기 (4.1·3.2절) |
| `fieldEnd@beginIDRef` | `fieldBegin@id` | 필드 시작이나 끝 하나만 지우기 (문단 지우기·합치기 때) |
| `hc:img@binaryItemIDRef` | `content.hpf` 의 `opf:item@id` | 그림을 지우고 BinData 를 남기거나 그 반대 |
| `TcId`, `authorID` | `header.xml` 변경 추적 목록 | 추적 기록 지우기 |
| `hp:tbl@id`, `hp:pic@id`, `instid`, `fieldBegin@id` | 문서 안에서 겹치지 않아야 하는 것으로 보인다 **(추정)** | 문단·표·슬라이드를 **복제**할 때 (python-hwpx `body_patch.py` 는 복제할 때 "id 재작성") |
| `hp:p@id` | 겹쳐도 된다 (표 칸 문단은 대부분 `0`) | |
| `secCnt`, `opf:spine` | 구역 수·순서. 구역 id 는 `section0`~`sectionN-1` 순서여야 한다 (검사기 "Hancom reads them in the order of their ids") | 구역 더하기·빼기 |

python-hwpx 는 모든 `*IDRef` 속성의 종류를 표 하나로 모아 두었다 (`src/hwpx/oxml/id_references.py`). 구조 수정 단계에서 참고 자료로 좋다.

### 4.6 한글 판별 호환

- 판 정보: `version.xml` 의 `appVersion` (예: 한글 2018 `9, 1, 1, 5656`, 한글 2024 `13, 0, 0, 1408`), `xmlVersion` 1.4·1.5, `header.xml` 의 `version`, `compatibleDocument targetProgram="HWP201X"`.
- 같은 파일도 Windows 한글과 Mac 한글의 동작이 다르다 (캐시 신뢰, 4.1절). **확인은 적어도 두 환경에서** 해야 한다.
- 일부 옛 한컴오피스는 HWPX 를 인식하지 못한다 (wikidocs 해설). 우리가 받는 파일은 이미 HWPX 이므로 큰 문제는 아니다.
- 새 문서를 만들 때 어떤 판의 모양을 따를지 정해야 한다. python-hwpx Skeleton 은 한글 2024(13.0) 저장본이다.

### 4.7 한글이 "손상된 파일" 로 보거나 죽는 경우 (알려진 것)

python-hwpx `src/hwpx/tools/package_validator.py` 의 오류 메시지에서 모았다. 대부분 그 프로젝트가 실제 한글로 확인한 것이다.

| 분류 | 경우 |
|---|---|
| 줄 캐시 | 글자 길이보다 큰 `textpos` 가 남음 (손상 경고), `hp:lineseg` 에 `textpos` 가 없음 (충돌) |
| 필드 | `fieldBegin` 에 `id` 없음, `fieldEnd` 에 `beginIDRef` 없음, 끝이 시작보다 앞 (거부) |
| 목록 | `hp:subList` 안에 `hp:p` 가 하나도 없음 (충돌). 칸·머리글·각주를 비울 때 **빈 문단 하나는 남겨야** 한다 |
| 표 | `hp:tr`·`hp:tc` 가 빠짐, 필수 속성 없음 (거부) |
| 그림·도형 | `hp:pic` 에 `hc:img` 없음 (거부), 렌더링 행렬 없음 (충돌), 사각형 꼭짓점 없음 (거부) |
| 패키지 | `container.xml` rootfile 에 `media-type` 없음, `content.hpf` 에 item 이 없음, 구역 수(`secCnt`)와 실제 구역 수가 다름 (거부) |
| 매개변수 | `hp:parameterset` 안 `booleanParam`, 개수(`cnt`)와 실제가 다름 (충돌) |
| 구조 | 빈 `hp:t` 는 괜찮다 (한글 저장본에도 `<hp:t/>` 가 흔하다) |

DOCX 의 `ooxml.package_problems` 처럼 **원본과 비교해 새로 생긴 문제만** 잡는 검사를 HWPX 에도 만들면, 이 표가 첫 검사 목록이 된다.

---

## 5. 한글 프로그램 없이 검증하는 방법

### 5.1 수단 비교

| 수단 | 무엇을 확인하나 | 맥 | 리눅스(Docker) | 한계 |
|---|---|---|---|---|
| **우리 구조 검사** (새로 만들 것) | ZIP·XML 이 읽히는지, mimetype, 필드 짝, 참조 대상, 바꾼 문단 캐시 제거, 임시 속성 | ✅ | ✅ | 우리가 아는 함정만 잡는다 |
| **XML 비교** (원본 ↔ 수정본) | 바꾼 문단 말고는 바이트까지 같은지 (DOCX 왕복 테스트와 같은 방식) | ✅ | ✅ | 의도한 변경이 맞게 그려지는지는 모른다 |
| **python-hwpx 검사기** (`validate_editor_open_safety`, 패키지 검사) | 4.7절 목록 전체 | ✅ | ✅ | 정적 검사. "한글로 열어 보지는 않는다" 고 스스로 밝힘. 7.x 가 매우 빨리 바뀐다 |
| **다른 라이브러리로 다시 읽기** | python-hwpx·rhwp `export-text` 로 글자를 뽑아 의도한 글과 같은지 | ✅ | ✅ | Engccer #18 처럼 텍스트 추출은 통과하고 한글만 거부하는 경우가 있다 |
| **xberg 다시 파싱** (지금 수정본 처리에 이미 있음) | 수정본 본문이 새 글자인지 | ✅ | ✅ | 같은 이유 |
| **rhwp CLI** (`export-svg`/`export-pdf`, MIT, v0.9.2 2026-12-06 맥·리눅스 바이너리 배포) | 쪽 모양을 그려 원본과 이미지 비교 | ✅ (설치 필요) | ✅ | **자체 조판 엔진이라 한글과 다르다.** 저장 캐시가 없는 문단은 자기 계산으로 그리므로 캐시를 지운 문단은 다르게 보일 수 있다 (rhwp 이슈 #7666, #7857 "저장 LINE_SEG 없는 …") |
| **Hancom Office HWP Viewer (맥)** | 진짜 한컴 엔진으로 열리는지·손상 경고·그려진 모양. **이 맥에 12.31.10 이 설치되어 있다** (`/Applications/Hancom Office HWP Viewer.app`, Mac App Store) | ✅ 손으로 | ❌ | 손 확인만. Quick Look 확장이 없어 `qlmanage` 로 자동화할 수 없다 (번들에 `PlugIns` 없음). 보기 전용이라 "다시 저장해 비교" 는 못 한다 |
| **한컴독스 (웹)** | 웹 한글로 열기 (무료 계정, HWP·HWPX 지원) | ✅ 손으로 | | 파일을 한컴 서버에 올린다. 시험 문서만 쓴다 |
| **알한글 (alhangeul-macos)** | Quick Look·썸네일·PDF | ✅ | ❌ | 안쪽이 rhwp 라 rhwp 와 같은 한계 |
| **LibreOffice + H2Orestart** (GPL-3, Debian 패키지 `libreoffice-h2orestart`) | HWPX → PDF | △ | ✅ | 가져오기 필터라 한글과 다르다. 이 맥의 headless LibreOffice 는 한글을 빠뜨렸다 (DOCX 작업 기록) |
| **Windows 한글** | 최종 확인 (COM 으로 자동화 가능) | ❌ | ❌ | 이 맥에 없다. 따로 하는 손 확인 |
| macOS Quick Look | | ❌ | | HWPX 를 그리지 못한다 (`qlmanage -m plugins` 에 hwp 없음) |

### 5.2 권장 조합 (안)

1. **자동 테스트 (`make test`)**: 우리 구조 검사 + 원본 ↔ 수정본 XML 비교 + 다시 읽기. 필요하면 python-hwpx 검사기를 개발 의존성으로 넣어 "새로 생긴 문제 없음" 을 확인한다 (C안, 6.4절).
2. **개발 중 눈 확인**: 이 맥의 **Hancom Office HWP Viewer** 로 원본·수정본을 열어 손상 경고가 없는지, 바꾼 곳만 달라졌는지 본다. 화면 캡처로 나란히 비교. rhwp `export-svg` 는 보조 (빠르지만 근사치).
3. **단계 끝의 확인**: Windows 한글 (가능할 때). Windows 와 Mac 의 캐시 동작이 다르므로 4.1절 같은 변경은 두 곳에서 보는 것이 좋다.
4. 시험 문서는 **한글로 저장한 실제 문서**를 쓴다. 코드로 만든 HWPX 는 캐시·스위치·여러 줄 문단이 없어 문제가 안 드러난다 (DOCX 때 배운 것과 같다). 공개 샘플: hwpxlib `testFile/reader_writer/*.hwpx`(한글 저장본), python-hwpx `tests/fixtures/hancom_saved/*.hwpx`(1,279개, 한글 2024 저장본 다수). **라이선스 확인 뒤** 우리 fixture 로 몇 개 가져온다 🔍.

### 5.3 xberg 가 읽는 곳 (직접 시험)

- 시험: hwpxlib `sample1.hwpx` 를 복사해 `Preview/PrvText.txt` 를 `PREVIEWONLYMARK` 로, `section0.xml` 의 "우리는" 을 `SECTIONMARK` 로 바꿨다. 백엔드 가상환경의 xberg 1.3.9 로 읽었다.
- 결과: 본문에 `SECTIONMARK` 가 있고 `PREVIEWONLYMARK` 는 없다 (`'수학\n\nSECTIONMARK 수학 이다.더'`). ✅ **xberg 는 구역 XML 을 읽는다.**
- 그래서 수정본 `content` 다시 만들기(DOCX 결정 2, `schedule_parse`)를 HWPX 에 그대로 쓸 수 있다.

---

## 6. 우리 구조에 옮기기

### 6.1 지금 구조 (읽은 코드)

| 층 | 파일 | 하는 일 |
|---|---|---|
| 서비스 | `editing/service.py` | `EDITABLE_KINDS` (TXT·MD·CSV·DOCX·PPTX), `load_editable` 이 형식별로 `EditableDocx`/`EditablePptx` 를 만든다, `create_revision` 이 수정본을 새 행(revision+1)으로 저장하고 `schedule_parse` 를 시간 제한 안에서 기다린다, `create_new_document`·`NEW_DOCUMENT_KINDS` (docx 는 Markdown 입력) |
| 형식별 편집기 | `editing/docx.py` (`DocxDocument.from_bytes`·`paragraphs`·`view`·`apply_some`·`to_bytes`), `editing/pptx.py` | 문단 펼치기(`_flatten` → `_Glyph`), 벽, 글자 단위 바꾸기, 구조 op |
| 공통 | `editing/ooxml.py` | `read_entries`/`write_entries`(원래 바이트 복사), `parse_xml`(외부 엔티티 차단), `serialize`(원본 선언 유지), `.rels`·`[Content_Types]`·`package_problems` |
| 공통 | `editing/diff.py` | `diff_ops(old, new, keys, walls)`: **형식을 모른다**. 글자마다 서식 열쇠와 벽 여부만 받는다 |
| 공통 | `editing/text.py` | `Edit`(op 와 인자), `Change`, `EditError`, `EDIT_OPS` |
| 도구 | `tools/documents.py` | `view_document_for_edit(document_id, start, query, formatting, slide)`, `edit_document(document_id, edits, track_changes)`, `create_document`, `create_presentation` |
| 형식 판별 | `documents/formats.py` | ZIP 의 `mimetype` 이 `application/hwp+zip` 이면 HWPX. HWPML(XML `.hwp`), HWP5(CFB) 따로 |

### 6.2 같은 것과 다른 것

| 항목 | DOCX/PPTX | HWPX | 판단 |
|---|---|---|---|
| 번호 붙은 보기 `[p12]` | 본문 → 표 칸 → 머리글·바닥글 순 | 구역마다 본문 → 표 칸(닻 문단 안) → 머리글·바닥글(컨트롤) → 각주. 구역을 넘어 이어 매긴다 | 같다 |
| 칸 위치 표시 | 순서·`gridSpan` 계산 | `cellAddr` 그대로 | 더 쉽다 |
| 스타일 이름 표시 `(개요 1)` | `w:pStyle` → styles.xml | `styleIDRef` → `hh:style@name` | 같다 |
| 문단 펼치기 | run → `w:t` 여러 개 | run → `hp:t` → 글자·`hp:tab`·`hp:lineBreak`·표시가 섞인 내용 | **새로 짠다** |
| 서식 열쇠 | `w:rPr` 바이트 | `charPrIDRef` | 더 쉽다 |
| 글자 단위 비교 (`diff.diff_ops`) | | 그대로 | **재사용** |
| 넣는 글자 서식 상속 | 앞 run `w:rPr` 복사 | 앞 run 번호 복사 | 같다 |
| 벽 | 그림·필드·각주 번호·링크 경계 | 표·그림·도형·수식(`hp:run` 직속), 각주·필드·쪽 번호(`hp:ctrl`), 링크·누름틀 경계 | 같은 생각 |
| 저장 후 할 일 | 없음 | **바꾼 문단의 `hp:linesegarray` 지우기** | 새로 더한다 |
| ZIP 쓰기 | `write_entries` | 그대로 | **재사용** |
| 패키지 검사 | `package_problems` (`.rels`, Content_Types) | `content.hpf` item·spine, `secCnt`, 필드 짝, 캐시 | **새로 짠다** (같은 "원본 대비 새 문제만" 방식) |
| 매크로 거절 | `.docm` (`has_macros`) | 암호(`manifest.xml` 의 `encryption-data`), 배포용 문서, 🔍 `Scripts/` | 새 판별 |
| 굵게·색 (`format`) | run 에 속성 | `header.xml` 에 새 `charPr` (끝에 붙이기) | 일이 더 많다 |
| 문단 넣기·지우기 | `w:p` 복제 | `hp:p` 복제 + 캐시 지우기 + 첫 문단 `secPr` 보호 + 필드 짝 확인 | 비슷, 함정 더 있음 |
| 표 행·열 | 칸 복제 | 칸 복제 + `rowCnt`/`colCnt`/`cellAddr`/`rowSpan`/크기 | 일이 더 많다 |
| 변경 추적으로 고치기 | `w:ins`/`w:del` | `hp:insertBegin/End` + `header.xml` 기록 | ⏸️ |
| 메모 | `comments.xml` | `fieldBegin type="MEMO"` (+ `memogroup`) | ⏸️ |
| 수정본 다시 읽기 | xberg | xberg (본문을 읽는다, 5.3절) | 같다 |
| 손 확인 | Quick Look | Hancom Office HWP Viewer (손), rhwp (근사) | 다르다 |

### 6.3 `ooxml.py` 재사용

| 함수 | HWPX 에 | 메모 |
|---|---|---|
| `read_entries`, `write_entries` | ✅ 그대로 | 원래 순서·압축 방식 유지 → mimetype 규칙 자동 |
| `parse_xml`, `serialize`, `damaged` | ✅ 그대로 | 원본 선언(`standalone="yes" ?>`) 유지 |
| `resolve`, `rels_name`, `relationships`, `main_part` | ❌ | HWPX 는 `.rels` 가 없다. 본문 찾기는 `content.hpf` 의 spine |
| `has_macros`, `package_problems` | ❌ | HWPX 용을 따로 |
| `NEW_DECLARATION` | 비슷 | 한컴은 `standalone="yes" ?>` (빈칸) |

- 선택지: (가) `ooxml.py` 에서 ZIP·XML 부분을 `package.py`(이름만 바꾼 공통 모듈)로 빼고 `ooxml.py` 는 OOXML 전용으로 둔다. (나) 이름은 그대로 두고 HWPX 에서 `ooxml.read_entries` 등을 그냥 부른다. — (가)가 이름이 정확하지만 DOCX·PPTX 테스트를 다시 돌려야 한다. PPTX 때 "공통 부분을 먼저 뽑아낸다" 고 정한 것(03.pptx.md 결정 5)과 같은 판단이다 🔍.
- `docx.py` 의 `WALL`, `LINE_BREAK`, `ParagraphView` 는 `pptx.py` 도 가져다 쓴다. HWPX 도 같은 글자·같은 보기 모양을 쓰면 모델이 형식마다 다른 규칙을 배우지 않아도 된다.

### 6.4 라이브러리 선택지

| 안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| **A. ZIP + lxml 직접** | DOCX·PPTX 와 같은 방식. `hwpx.py` 를 새로 쓴다 | 우리 구조(번호 보기, 수정마다 성공·실패, 벽, 원본 바이트 보존)에 그대로 맞는다. 새 의존성 없음 (`lxml` 이미 있음). 함정은 python-hwpx 문서로 미리 알 수 있다 | 함정을 우리가 직접 막아야 한다 |
| **B. python-hwpx 를 편집 엔진으로** | `HwpxDocument.open` → 편집 API → `to_bytes` | 함정 처리(캐시, 정의 순서, 필드, 표 구조)가 이미 있다. Apache-2.0, 의존성 `lxml` 하나. Windows·Mac 한글 실측 결과 공개 | **API 가 매우 빨리 바뀐다** (2026-11-26 ~ 12-15 사이 8판, 7.0 에서 이름 대량 제거, 8.0 에서 기본값 바뀔 예정). 우리 "보기 번호 ↔ 글자 목록" 모델과 python-hwpx 객체 모델을 맞추는 층이 또 필요하다. 저장 때 우리가 모르는 정리(캐시 쓸기, 경고)가 일어난다. 새 의존성 2주 규칙상 지금 쓸 수 있는 판은 7.1.0(12-03) 이하 |
| **C. A + python-hwpx 를 검사용으로만** | 편집은 A, 테스트에서 python-hwpx 검사기로 수정본을 검사 | 편집은 우리 손에 두고, 남이 쌓은 "한글이 거부하는 꼴" 목록을 공짜로 쓴다. 개발 의존성이라 운영 이미지에 안 들어간다 | 검사기도 판마다 바뀐다 (버전 고정) |

- 참고: python-hwpx 위의 MCP 서버(airmang/python-hwpx-automation), Claude 스킬(Canine89/hwpxskill, jkf87/hwpx-skill)은 모두 **"원본에서 고칠 XML 만 바꾸고 나머지는 복사"** 하는 방식이다. Canine89 의 `edit_hwpx.py` 는 `mimetype`·`content.hpf`·`header.xml`·`settings.xml`·`Preview/*`·`BinData/*` 를 그대로 복제하고 `section0.xml` 의 글자만 고친다 (`SKILL.md`). 우리 A 안과 같은 방향이다.
- 이 프로젝트의 메모("다른 코드를 참고해 설계를 정하지 않는다")에 따라, python-hwpx 는 **함정 목록과 검사 항목의 근거**로 쓰고 코드 구조를 옮기지는 않는 것이 맞다 **(추정: 사용자 의도 해석)**.

### 6.5 새 문서 만들기 (Markdown → HWPX)

DOCX 는 `docx_create.py` 가 **코드로 만든 최소 양식**에 Markdown 본문을 얹는다. PPTX 는 **바이너리 기본 템플릿**(`assets/deck-default.pptx`)을 쓴다.

| 안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| **가. 한글 저장본 템플릿 + 본문만 생성** | `assets/hwpx-default.hwpx`(한글로 저장한 빈 문서)를 두고 `section0.xml` 만 새로 쓴다. 필요한 글자 모양(굵게·기울임·코드)은 `header.xml` 목록 끝에 더한다 | 헤더(글꼴·스타일·번호)가 한글이 만든 그대로라 안전하다. PPTX 와 같은 방식 | 한글이 없어 템플릿을 직접 저장할 수 없다. 후보: python-hwpx `src/hwpx/data/Skeleton.hwpx`(한글 2024 13.0 저장본, 스타일 23개: 바탕글·본문·개요 1~10·쪽 번호·머리말·각주·미주·메모·차례·캡션, Apache-2.0 — 가져오면 NOTICE 표기 필요) 🔍 |
| 나. 코드로 header.xml 까지 생성 | DOCX 방식 | 바이너리를 저장소에 안 둔다 | `header.xml` 이 4만 바이트 넘는 정의 덩어리다 (글꼴 7개 언어 × …, `hp:switch` 두 벌). 직접 쓰면 4.7절 함정을 밟기 쉽다 |
| 다. 사용자 양식 (`template_document_id`) | 올린 HWPX 의 헤더·쪽 설정·머리글을 두고 본문만 바꾼다 (DOCX 묶음 3 과 같음) | 기관 양식을 그대로 쓴다 — 한국 공문서에서 가장 쓸모 있다 | 첫 문단의 `secPr`·머리글 컨트롤을 지켜야 한다 |

Markdown 대응 (가안):

| Markdown | HWPX |
|---|---|
| `#`~`######` | 스타일 `개요 1`~`개요 6` (`styleIDRef` + 그 스타일의 `paraPrIDRef`·`charPrIDRef`). 🔍 한글의 개요 스타일은 **자동 번호(1. 가. …)가 붙는다** — 원하지 않으면 번호 없는 제목 문단 모양을 따로 만든다 |
| 본문 | `바탕글` 또는 `본문` |
| 굵게·기울임 | 새 `charPr` (`hh:bold`, `hh:italic`) — 목록 끝에 다음 id |
| 표 | `hp:tbl` (python-hwpx 경고: 글자처럼 취급 표는 쪽을 넘지 못한다. 큰 표는 `treatAsChar="0"`·`pageBreak="CELL"`) |
| 글머리표·번호 목록 | `hh:numbering`/`hh:bullet` + 문단 모양의 `heading`. 🔍 한글 기본 모양과 다르게 보이는 함정이 있다 (python-hwpx known-traps "목록 기본 모양", "번호 목록을 문단마다 따로 적용하면 번호가 이어지지 않는다") |
| 링크 | `fieldBegin type="HYPERLINK"` … `fieldEnd` |
| 그림 | `BinData` + `content.hpf` item + `hp:pic` ⏸️ |
| 줄 캐시 | **넣지 않는다** (md2hwp: 한 줄 캐시는 자간을 줄여 욱여넣게 만든다) |

### 6.6 도구 인터페이스

- 새 도구는 필요 없다. `view_document_for_edit`·`edit_document`·`create_document` 의 설명에 "Hangul (HWPX)" 를 더하고, `EDITABLE_KINDS`·`load_editable` 에 `EditableHwpx` 를 더한다.
- `start`·`query`·`paragraph`·`replace_all` 은 DOCX 와 같은 뜻으로 쓴다. `track_changes` 는 처음엔 HWPX 에서 거절 (⏸️).
- HWP(바이너리)는 지금처럼 "HWPX 로 저장해 다시 올려 달라" 고 안내한다. HWPML 은 쓰임이 드물어 뒤로 (⏸️).

---

## 7. 구현 단계 초안 (선택지)

DOCX 2단계처럼 작은 단계로 나누고, 단계마다 `make test`·`make lint` 를 통과시킨다.

| # | 내용 | 검증 |
|---|---|---|
| 0 | **시험 문서 준비**: 공개 한글 저장본 몇 개(제목·굵게 섞인 문장, 두 줄 넘는 문단, 표와 합친 칸, 머리글·쪽 번호, 각주, 누름틀, 링크, 그림, 변경 추적)를 라이선스 확인 뒤 `works/files/`·`backend/tests/fixtures/` 로. 특수 상황은 테스트의 XML 조각으로 | 각 파일을 Hancom Office HWP Viewer 로 열어 본다 |
| 1 | **공통 모듈 정리**: ZIP·XML 도우미를 형식 중립 이름으로 (6.3절 (가)) 또는 그대로 | DOCX·PPTX 테스트가 그대로 통과 |
| 2 | **읽기·보기** `editing/hwpx.py`: 패키지 열기(`content.hpf` spine 으로 구역 찾기, 암호·배포용 거절), 문단 펼치기(`hp:t` 섞인 내용, 벽, 추적 표시), 번호 보기(본문·표 칸·머리글·각주), 스타일 이름 | 단위 테스트: 보기 문자열, 지운 추적 글자가 안 보이는지, 칸 위치가 `cellAddr` 와 같은지. xberg 본문과 보기 글자가 크게 다르지 않은지 |
| 3 | **글자 바꾸기**: `diff.diff_ops` 재사용, 서식 열쇠 = `charPrIDRef`, 넣는 글자 상속, 빈 run·빈 `hp:t` 정리, **바꾼 문단(가장 안쪽 `hp:p`)의 캐시 지우기**, 제어 문자 거절, 링크·누름틀 경계 | 단위: run 걸친 바꾸기, 굵은 글 일부, 탭·줄바꿈. 왕복: 안 고친 ZIP 항목·문단이 바이트까지 같은지, 바꾼 문단에만 캐시가 없는지 |
| 4 | **HWPX 구조 검사** (`package_problems` 의 HWPX 판): 4.7절 목록 + "원본 대비 새 문제만" | 일부러 깨뜨린 조각(필드 짝, 빈 subList, 남은 큰 `textpos`)을 잡는지. 선택: python-hwpx 검사기를 개발 의존성으로 두고 수정본에 새 오류가 없는지 (C안) |
| 5 | **서비스·도구 연결**: `EDITABLE_KINDS`, `load_editable`, 수정본 저장, `schedule_parse` 대기, 도구 설명·시스템 프롬프트 | fake 모델 E2E (보기 → 수정 → 서식 유지, 벽 거절). 실제 Postgres·MinIO 로 v2·v3 |
| 6 | **손 검증**: 원본·수정본을 Hancom Office HWP Viewer 로 열어 경고 없음·바꾼 곳만 다름 확인. 특히 **두 줄 넘는 문단을 짧게·길게** 바꾼 경우. rhwp `export-svg` 비교는 보조. Windows 한글 확인은 가능할 때 | 손 확인 기록 |
| 7 | 이후 (고도화, 따로 설계): 문단 넣기·지우기·나누기·합치기(`secPr` 보호, 필드 짝), 글자 서식(`charPr` 끝에 붙이기), 표 행·열, 새 문서 생성(6.5절), 미리보기 글자 갱신, 메모·변경 추적 | 형식별 |

- 2·3단계를 먼저 하면 **"DOCX 알고리즘이 세 번째 형식에서도 통하는가"** 가 바로 검증된다 (PPTX 때와 같은 논리).
- 새 문서 생성을 앞당길지는 사용 목적에 달렸다. 한국 공공·학교 문서는 "기관 양식에 채우기"(6.5절 다안, 누름틀 채우기)가 많다 **(추정: 조사한 스킬·MCP 대부분이 양식 채우기를 첫 기능으로 내세움)**.

---

## 8. 정할 것

| # | 항목 | 선택지 | 상태 |
|---|---|---|---|
| 1 | 라이브러리 | A(직접) / B(python-hwpx 엔진) / C(직접 + 검사용) | 🔍 |
| 2 | 공통 모듈 | `ooxml.py` 에서 ZIP·XML 부분 분리 / 그대로 부르기 | 🔍 |
| 3 | 첫 범위 | 본문 + 표 + 머리글·바닥글 (DOCX 2단계와 같게) / 각주 포함 | 🔍 |
| 4 | `hp:nbSpace`·`hp:fwSpace`·`hp:hyphen` | 글자로 펼침 / 벽 | 🔍 |
| 5 | 미리보기 | 그대로 / `PrvText.txt` 만 갱신 / 그림도 | 🔍 |
| 6 | 줄 캐시 | 바꾼 문단만 지우기 + 큰 `textpos` 안전망 (권장) / 구역 전체 | 🔍 (권장안 있음) |
| 7 | 거절할 문서 | 암호·배포용 (확실) / `Scripts/` 있는 문서 / 변경 추적 문단 | 🔍 |
| 8 | 표 넘침 알림 | 칸 글이 크게 늘면 알림 / 안 함 | 🔍 |
| 9 | 시험 문서 출처 | hwpxlib·python-hwpx 공개 샘플 (라이선스 확인) / 직접 만들 방법 없음 | 🔍 |
| 10 | 새 문서 템플릿 | Skeleton.hwpx 가져오기(NOTICE) / 코드 생성 / 사용자 양식만 | ⏸️ (생성 단계에서) |
| 11 | 손 검증 환경 | 맥 Hancom Viewer (있음) / 한컴독스 / Windows 한글 | 🔍 |

---

## 9. 출처

### 저장소 (읽은 커밋)

- airmang/python-hwpx `e621931` (7.3.2, Apache-2.0) — `README.md`, `docs/known-traps.md`, `docs/owpml-deviations.md`, `docs/mutation-semantics.md`, `docs/internals/lineseg.md`, `docs/internals/opc-packaging.md`, `src/hwpx/tools/package_validator.py`, `src/hwpx/patch.py`, `src/hwpx/oxml/definition_order.py`, `src/hwpx/oxml/id_references.py`, `src/hwpx/oxml/namespaces.py`, `src/hwpx/_document/ns/parts.py`, `src/hwpx/data/Skeleton.hwpx`, `probes/dev027_lineseg_cache_undeclared.py`, `scripts/visualcomplete-baseline/`, `tests/data/encrypted/*.hwpx`, `tests/fixtures/hancom_saved/*.hwpx` — https://github.com/airmang/python-hwpx
  - 이슈 #862 (Windows 검증 묶음), #436 — https://github.com/airmang/python-hwpx/issues
  - PyPI 배포 날짜 — https://pypi.org/project/python-hwpx/
- neolord0/hwpxlib `5c41a49` — `testFile/reader_writer/{sample1,SimpleTable,ChangeTrack,HeaderFooter,SimplePicture}.hwpx` — https://github.com/neolord0/hwpxlib
- hancom-io/hwpx-owpml-model `1453388` (Apache-2.0) — `README.md` — https://github.com/hancom-io/hwpx-owpml-model
- Canine89/hwpxskill `cb5f25b` — `SKILL.md` — https://github.com/Canine89/hwpxskill
- jkf87/hwpx-skill `cb0caea` — `assets/*.hwpx` (미리보기 인코딩 확인) — https://github.com/jkf87/hwpx-skill
- edwardkim/rhwp (MIT) — README, `packaging/crates-io/README_PACKAGE.md`, `mydocs/manual/cli_commands.md`, 릴리스 v0.9.2, 이슈 #7666·#7857 — https://github.com/edwardkim/rhwp
- postmelee/alhangeul-macos (MIT) — README — https://github.com/postmelee/alhangeul-macos
- chrisryugj/kordoc — README (서식 보존 패치·양식 채우기) — https://github.com/chrisryugj/kordoc
- Engccer/hwpx-automation 이슈 #18 (줄 캐시 → 손상 경고) — https://github.com/Engccer/hwpx-automation/issues/18

### 문서·페이지

- 한컴 한글 문서 파일 형식 공개 (OWPML = KS X 6101:2011, 이용 조건) — https://store.hancom.com/etc/hwpDownload.do
- md2hwp 1.2.7 줄바꿈 수정 기록 — https://app.unpkg.com/md2hwp@1.2.7/files/docs/Line_Wrapping_Fix.md
- 위키독스 "HWPX — 공문 백 장을 몇 초에 만드는 법" (mimetype 규칙) — https://wikidocs.net/393350
- H2Orestart (LibreOffice HWP/HWPX 가져오기) — https://extensions.libreoffice.org/en/extensions/show/27504 , https://packages.ubuntu.com/noble/libreoffice-h2orestart
- 한컴독스 (웹 한글, 무료 계정) — https://apps.apple.com/KR/app/id1611732182 , https://infoarounds.com/%EC%9D%BC%EC%83%81%EC%86%8D-%ED%95%84%EC%9A%94%EC%A0%95%EB%B3%B4/hancomdocs-hwp-view-edit-download-guide/
- 한컴 블로그 (HWPX 패키지 구조도) — https://blog.hancom.com/en/?p=1184

### 이 프로젝트

- `backend/app/documents/editing/{service,docx,pptx,ooxml,diff,text,docx_create}.py`, `backend/app/tools/documents.py`, `backend/app/documents/{formats,parser}.py`
- `works/00.document-editing.md`, `works/02.docx.md`, `works/03.pptx.md`, `works/04.xlsx.md`, `works/pptx/04-tools-and-libraries.md`
- 직접 시험: xberg 1.3.9 가 `section0.xml` 을 읽고 `Preview/PrvText.txt` 는 읽지 않음 (2026-12-17)
- 이 맥에 설치된 앱: `/Applications/Hancom Office HWP Viewer.app` 12.31.10 (`com.haansoft.HancomOfficeViewer.Mac`, hwp·hwpx 문서 형식 등록, Quick Look 확장 없음)
