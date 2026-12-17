# HWP/HWPX 라이브러리·변환 도구 조사

한/글 문서(HWPX, HWP 5.0 바이너리)를 프로그램으로 읽고, 고치고, 만드는 라이브러리와 변환 도구를 조사했다.
"어떤 라이브러리가 무엇을 할 수 있는가"를 먼저 보고, 마지막 절에 우리 앱에 주는 시사점을 정리했다.
(에이전트·MCP 서버가 도구를 어떻게 설계했는지는 이 문서의 범위가 아니다.)

> 표기: 코드에서 직접 확인한 것은 저장소·파일 경로·커밋을 적었다. 직접 확인하지 못하고 미루어 짐작한 것은 **(추정)** 이라고 적었다.
> 조사일: 2026-12-17. 별 수·다운로드 수는 이날 GitHub API·PyPI·npm 값이다.

---

## 1. 조사 대상과 방법

### 1.1 대상

| 분류 | 대상 | 언어 | 라이선스 | 확인 방법 |
|---|---|---|---|---|
| HWPX (주 후보) | airmang/python-hwpx 7.3.2 | Python | Apache-2.0 | 코드 정독 (커밋 `e621931`, 2026-12-16), 문서, 이슈 |
| HWPX | neolord0/hwpxlib 1.0.9 | Java | Apache-2.0 | 코드 일부 (커밋 `5c41a49`, 2026-11-25), 이슈 |
| HWPX+HWP | edwardkim/rhwp 0.9.2 | Rust (+WASM) | MIT | GitHub API 로 README·Cargo.toml·CLI 매뉴얼 (클론은 용량 때문에 중단) |
| HWPX+HWP | chrisryugj/kordoc 4.25.97 | TypeScript | MIT | 코드 일부 (커밋 `e8a67a1`, 2026-12-17) |
| HWPX+HWP | openhwp/openhwp | Rust | MIT | README |
| HWPX 생성 | msjang/pypandoc-hwpx 0.1.1 | Python | MIT | README |
| HWP 5.0 | neolord0/hwplib | Java | Apache-2.0 | 코드·README (커밋 `db5269f`, 2026-11-25) |
| HWP→HWPX | neolord0/hwp2hwpx | Java | Apache-2.0 | 코드·README (커밋 `2d63dac`, 2026-11-25) |
| HWP 읽기 전용 | hahnlee/hwp.js, hahnlee/hwp-rs, iyulab/unhwp, sysphere/syhwp, hwp-hwpx-parser, ohah/hwpjs | 여러 | Apache-2.0/MIT | README, 메타데이터 |
| 참고만 | pyhwp | Python | **AGPL** | 기존 결정대로 제외 |
| 변환·미리보기 | ebandal/H2Orestart 0.9.0 (LibreOffice 확장) | Java | **GPL-3.0** | README, 릴리스 |

### 1.2 방법

- 저장소는 `git clone --depth 1` 로 받아 **읽기만** 했다 (`/private/tmp/.../hwpx-research/libs/`). 설치·실행은 하지 않았다.
- 별·다운로드 수는 인기의 지표일 뿐 품질 지표가 아니다.

### 1.3 한눈에 보는 활동 지표

| 대상 | GitHub 별 | 마지막 push | 최근 다운로드 | 비고 |
|---|---|---|---|---|
| python-hwpx | 129 | 2026-12-17 | PyPI 주 9.3만 / 월 56만 | 커밋 1,717개가 한 사람(airmang). 2026-11-20 ~ 12-15 사이 릴리스 10번 |
| rhwp | 4,240 | 2026-12-16 | npm `@rhwp/core` 주 14만 | 외부 기여자 40명+ (README) |
| kordoc | 3,349 | 2026-12-17 | npm 주 11.4만 | |
| hwpxlib | 188 | 2026-11-25 | Maven | 한 사람 유지 |
| hwplib | 589 | 2026-11-25 | Maven | 2016년부터 이어 온 대표 Java 라이브러리 |
| hwp.js | 1,306 | 2025-01-10 | | 사실상 정체 |
| hwp-rs (hahnlee) | 230 | 2022-11-11 | | 정체 |
| H2Orestart | 202 | 2026-12-16 | Debian/Ubuntu 패키지 있음 | |

---

## 2. HWPX 라이브러리

### 2.1 python-hwpx (airmang) — 가장 유력한 후보

"python-docx 가 .docx 를 다루듯 한/글 문서를 다룬다"는 순수 Python 라이브러리다. **의존성은 `lxml` 하나**다
(`pyproject.toml`: `dependencies = ["lxml>=4.9,<7"]`). Python 3.10 이상. 소스 약 13만 줄, 테스트 파일 563개.

#### 코드 구조 (`src/hwpx/`)

| 위치 | 하는 일 |
|---|---|
| `document.py` | 공개 진입점 `HwpxDocument` (`open`, `new`, `save`, `to_bytes`) |
| `opc/package.py` | ZIP 패키지 읽기·쓰기, 원본 바이트 보존 |
| `oxml/*.py` (61개 파일) | lxml 요소를 감싸는 객체 (`HwpxOxmlParagraph`, 표, 런, 머리 정의 등) |
| `_document/*.py` | 기능별 동사 (각주·메모·변경 추적·그림·도형·필드·레이아웃) |
| `patch.py`, `body_patch.py`, `table_patch.py` | 원본 바이트를 최대한 그대로 두고 필요한 곳만 끼워 고치는 "스플라이스" 편집 |
| `hwp5/*.py` | HWP 5.0 바이너리 읽기 → HWPX 모델로 변환, 그리고 (실험) HWP 5.0 쓰기 |
| `tools/package_validator.py`, `_write_guard.py` | 저장 전 "한/글이 거부할 꼴" 정적 검사 |
| `layout/`, `form_fit/` | 쪽 수·줄 위치 추정 (실험), 칸에 글이 들어가게 맞추기 |
| `data/Skeleton.hwpx` | 새 문서용 빈 템플릿 (7.5KB, 11개 ZIP 항목) |

#### 문서 객체 모델

- 객체는 **lxml 요소를 그대로 감싼다** (`oxml/paragraph.py` 의 `HwpxOxmlParagraph` 가 `ET.Element` 를 들고 있음).
  모르는 요소는 `oxml/parser.py` 의 `element_to_model` 에서 `parse_generic_element` 로 넘어가고, 원래 트리에 그대로 남는다.
  즉 python-docx 처럼 "트리 위에 얇은 껍질" 방식이라, **모르는 요소가 저장 때 사라지지 않는다.**
- 표·머리말·각주 안 문단까지 위치와 함께 훑는 `doc.text.iter_paragraphs(where={"cell"})` 같은 API 가 있다.

#### 저장 방식 — 원본 유지 vs 다시 쓰기

`save(target, mode="auto"|"patch"|"rebuild", fallback="error"|"rebuild")` (`document.py:1115`, `mutation_report.py:40`).

- 고치지 않은 **파트(ZIP 항목)는 원본 바이트 그대로** 둔다. 고친 파트만 다시 직렬화한다 (ROADMAP "원칙").
  고친 파트 **안**에서 손대지 않은 곳까지 바이트로 지키는 것은 "목표"이지 아직 약속은 아니다.
- `mode="patch", fallback="error"` 로 저장하면, 손대지 않은 파트가 바이트까지 같게 남지 못할 때
  `PreservationDowngradeError` 를 내고 **아무것도 쓰지 않는다** (`_document/persistence.py` `_resolve_grade`).
- 저장 결과로 `MutationReport` (바뀐 파트, 보존 등급, 검증 결과)를 돌려준다.
- 저장 전에 "열림 안전 검사"(`validate_editor_open_safety`)를 돌린다. 한/글이 거부한다고 알려진 XML 조합을 찾는 **정적 검사**이고, 한/글로 실제 열어 보지는 않는다.
- 이 방식은 우리 `ooxml.py` 의 목표("바꾼 부분 말고는 아무것도 달라지지 않는 것")와 같다.

#### 레이아웃 캐시(`hp:linesegarray`) 처리

HWPX 문단에는 한/글이 계산해 둔 줄 배치 정보(`linesegarray`)가 붙어 있다. python-hwpx 의 처리 (`oxml/_line_caches.py`, `docs/known-traps.md`):

- 편집 API 는 **글이 바뀐 문단의 캐시만 지운다.** 한/글은 캐시의 줄 수를 믿고 새 글을 옛 줄 자리에 눌러 그리므로, "틀린 캐시는 캐시가 없는 것보다 나쁘다".
- 안전망: 읽을 때 각 캐시와 그 문단 내용의 해시를 기억해 두고(`TrackedCaches`), 저장할 때 내용이 달라진 문단의 캐시는 지운다. 사용자가 `.element` 로 XML 을 직접 고쳐도 걸린다 (7.3.0부터).
- 직접 XML 로 `<hp:lineBreak/>` 를 넣고 캐시를 남기면 한/글이 줄바꿈을 그리지 않는다 (known-traps, 2026-12-02 Mac 한/글).
- 손대지 않은 문단의 캐시는 남긴다. kordoc 도 같은 규칙을 쓴다: "어긋난 캐시는 한컴 변조 경고를 띄우고, 손대지 않은 문단의 캐시까지 지우면 자체 조판이 없는 뷰어가 쪽 전체를 다시 짜 깨진다" (`kordoc/src/roundtrip/patcher.ts:224`).
- 실험 기능으로 확실한 문단에만 캐시를 새로 쓰는 `write_line_caches` 도 있다.

#### 새 문서 만들기

`HwpxDocument.new()` 는 내장 템플릿 `data/Skeleton.hwpx` 를 연다 (`templates.py`). 만들 때 메타데이터(작성자, 날짜)만 바꾸고 나머지는 템플릿 바이트 그대로다.
스타일은 이름으로 지정하며 없는 이름이면 바로 오류가 난다 (`doc.add_paragraph("…", style="개요 2")`).

```python
from hwpx import HwpxDocument

doc = HwpxDocument.open("신청서.hwpx")          # .hwp 도 같은 API 로 열림
doc.tables[0].cell(0, 1).text = "홍길동"
report = doc.save("신청서-작성.hwpx", mode="patch", fallback="error")

doc = HwpxDocument.new()
p = doc.add_paragraph("2026 운영계획"); p.alignment = "CENTER"; p.runs[-1].size = 16
t = doc.add_table(2, 2); t.cell(0, 0).text = "기간"
doc.save("계획.hwpx")
```

#### 지원 범위 (README·`docs/support-matrix.md`)

| 기능 | 지원 |
|---|---|
| 문단 글자, 런 | 읽기·수정·생성 |
| 글자 서식(charPr), 문단 서식(paraPr) | 읽기·수정. 새 정의는 머리 목록 **끝**에 다음 id 로 붙인다 |
| 표 | 칸 읽고 쓰기, 행·열 넣기·지우기, 칸 합치기·나누기, 테두리·채우기, 중첩 표 |
| 머리말·꼬리말, 쪽 설정, 쪽 번호 | 지원 |
| 각주·미주 | 지원 (`doc.notes.add_footnote`) |
| 그림, 도형, 수식, 차트 | 지원 (저수준 `add_raw` 는 필수 하위 요소를 안 만들어 한/글이 거부할 수 있음) |
| 메모, 변경 추적 | 지원 (`_add_tracked_insert/delete/replace`, `doc.notes.add_memo`) |
| 누름틀(양식 필드), 차례, 책갈피, 하이퍼링크, 문서 병합 | 지원 |
| HWP 5.0 | 읽어서 HWPX 로 저장. 옮기지 못한 내용은 `doc.conversion_report`. `.hwp` 쓰기는 **실험** |

#### 검증

- README: 7.0.3 으로 문서 1,381건(공개 79, 엔진 생성 780, 비공개 복제 522)의 첫 낱말을 바꿔 patch 저장한 1,352건을 **Windows 한/글 2024 가 모두 열었다** (2026-12-04, `docs/measurements/2026-12-04-windows-hangul-corpus.json`). 고치지 않고 저장한 859건 중 856건이 원본과 바이트까지 같았다.
- "열린다"는 확인이지 "화면이 같다"는 확인이 아니다. 엔진은 쪽 배치를 하지 않는다 (README).

#### 라이선스·출처

- Apache-2.0. `NOTICE` 에 "다른 프로젝트의 동작을 참고만 하고 코드는 베끼지 않았다(clean-room)"고 적었다: hwp-ops(Apache), kordoc(MIT), hancom-io/hwpx-owpml-model(Apache), rhwp(MIT) 등.
- `src/` 에서 `pyhwp` 문자열은 나오지 않는다 (grep). HWP 5.0 부분은 한컴 공개 문서를 참고했다고 적었다.

#### 위험 요소

| 위험 | 근거 |
|---|---|
| **API 가 자주, 크게 바뀐다** | `docs/migration-4.0.md` ~ `migration-7.0.md` (7.0 이주 문서만 72KB). 이슈 #935 "8.0 범위: 공개 표면 축소". 7.0.0(11-20) → 7.3.2(12-15) 한 달에 릴리스 10번 |
| 사실상 한 사람 | 기여 1,717 대 그다음 10 이하 |
| 덩치 | 13만 줄. 우리가 쓰는 건 일부인데 전부 들어온다. 버그가 나면 읽기 어렵다 |
| 열린 버그 예 | #1018 짝 없는 `deleteBegin` 뒤 본문이 지워짐 (plain 추출), #1015 HWP→HWPX 때 BinData 무압축으로 크기 2배 |
| 렌더 없음 | 미리보기·시각 검증은 따로 필요 |

### 2.2 hwpxlib (neolord0, Java)

- HWPX 전체를 **타입 있는 Java 객체 모델**로 SAX 파싱하고, 저장 때 그 모델로 XML 을 다시 쓴다.
- **모르는 요소는 버려진다.** 근거: `reader/common/ElementReader.java:36` 의 기본 `childElement` 가 아무것도 안 하고, 각 Reader 의 `switch` 에 없는 이름은 무시된다 (예: 문단 Reader 는 `hp_run`, `hp_linesegarray` 만 받음). 실제로 이슈 #31~#34 가 "새 태그(`markpenEnd`, `unknownchar`, 하이픈, 변경 추적)를 만나면 NPE" 류다. → round-trip 보존은 약하다.
- 장점: 오래 다듬은 스펙 대응, hwplib·hwp2hwpx 와 한 묶음. 단점: JVM 필요, 우리 Python 백엔드와 프로세스 경계가 생김.
- API 모양: `HWPXFile f = HWPXReader.fromFilepath(path); … HWPXWriter.toFilepath(f, out);`

### 2.3 rhwp (edwardkim, Rust + WASM)

- HWP 5.0·HWPX·HML 을 읽어 공통 IR(중간 표현)로 만들고, **조판(쪽 나누기)과 렌더링까지 하는 엔진**이다. 뷰어·웹 에디터·브라우저 확장·VS Code 확장이 있다.
- 저장: HWP 편집 저장, "HWPX/HML 의미 보존 저장", HWPX→HWP 경로. IR 에서 다시 직렬화하는 방식이라 원본 바이트 보존형은 아니다 **(추정)**. 대신 `serialize_hwpx_with_report` 가 `ContentLossReport` 로 잃은 내용을 알려 준다 (`packaging/crates-io/README_PACKAGE.md`).
- **CLI 로 SVG·PDF·PNG 내보내기**가 된다: `rhwp export-svg`, `export-pdf`, `export-png`(`native-skia` feature). 리눅스 x86_64 를 검증 대상으로 적었다. 한글 글꼴은 `--font-path`/`RHWP_FONT_PATH` 로 준다 (`mydocs/manual/cli_commands.md`).
- 배포: crates.io `rhwp` 0.9.2, npm `@rhwp/core` 0.9.2 (MIT). **Python 바인딩은 없다** (`bindings/` 에 Flutter, Native, csharp, swift 만).
- 의존 글꼴·벤더 코드는 OFL·Apache·MIT 등 (`THIRD_PARTY_LICENSES.md`). GPL 표기는 보이지 않았다.

### 2.4 kordoc (chrisryugj, TypeScript)

- 주력은 HWP·HWPX·PDF 등을 Markdown 으로 읽기. 그 밖에 Markdown→HWPX/HWP 생성, **서식 보존 패치**, HWP→HWPX 변환, 양식 채우기.
- 편집 방식이 독특하다: 문서를 Markdown 으로 뽑고, 고친 Markdown 과 원래 Markdown 의 차이를 원본 XML/레코드 위치에 되돌려 끼운다 (`src/roundtrip/patcher.ts`, `source-map.ts`, `hwp5-patch.ts`). 적용 못 한 편집은 "건너뛴 사유"로 보고한다.
- ZIP 은 바뀐 항목만 다시 쓰고 나머지 로컬 레코드·중앙 디렉터리는 원본 바이트를 복사한다 (`src/roundtrip/zip-patch.ts` 머리 주석). 우리 `ooxml.py` 와 같은 생각.
- **HWP 5.0 바이너리도 제자리 패치**한다 (`hwp5-edit-apply.ts`, `ole-surgeon.ts`). 공개된 것 중 HWP 쓰기를 실사용 수준으로 하는 드문 예.
- 의존성: `cfb`, `jszip`(MIT/GPL-3 이중 → MIT 선택), `markdown-it`, `zod`, MCP SDK. HWP 출력은 peer `@rhwp/core` 필요.
- README 측정: HWP 5.x→HWPX 변환 264쌍에서 속성 일치 99.21%, 글 264/264. 자체 조판의 글 위치 일치 95.9%.
- Python 에서는 Node 프로세스를 띄워 써야 한다 (Python SDK 는 "상주 엔진 워커" 방식).

### 2.5 그 밖

| 대상 | 내용 |
|---|---|
| openhwp (Rust, MIT) | `hwp`(읽기), `hwpx`(읽기/쓰기), `ir`(HWP↔HWPX) 크레이트. git 의존성으로만 배포, 2025-12 이후 조용함 |
| pypandoc-hwpx (Python, MIT) | Pandoc AST → HWPX **생성 전용**. 참조 `blank.hwpx` 의 스타일·쪽 설정을 복제. 기존 문서 편집은 안 함. Pandoc 바이너리 필요 |
| hancom-io/hwpx-owpml-model (C++, Apache) | 한컴이 공개한 OWPML 모델 헤더. 스키마 참고 자료로 쓸 만함 (2023 이후 갱신 없음) |
| 에이전트용 스킬들 (jkf87/hwpx-skill MIT, Canine89/hwpxskill **라이선스 없음**, claw-hwp MIT 등) | 대부분 위 라이브러리나 템플릿 XML 위에 얹은 것 **(추정)**. 라이선스 없는 저장소는 코드를 가져다 쓰면 안 된다 |

---

## 3. HWP 5.0 바이너리 라이브러리

HWP 5.0 은 MS 복합 문서(CFB/OLE) 안에 zlib 압축된 레코드 스트림이 든 형식이다. 읽기 라이브러리는 많지만 **쓰기(저장)** 가 되는 것은 적다.

| 대상 | 언어·라이선스 | 읽기 | 쓰기 | 비고 |
|---|---|---|---|---|
| hwplib | Java, Apache-2.0 | ○ | **○** (객체 모델에서 다시 씀) | 2016~ 꾸준. 샘플: 글자 모양, 표 삽입·셀 병합·행 삭제, 그림, 필드 채우기, 파일 합치기. 암호 문서·렌더는 안 됨 (README). CFB 는 Apache POI |
| python-hwpx `hwp5/` | Python, Apache-2.0 | ○ (→HWPX 모델) | △ 실험 | 원본 경로·기존 `.hwp` 덮어쓰기 금지, `conversion_report` 가 비어 있지 않으면 쓰기 거부 (`docs/support-matrix.md:44`) |
| rhwp | Rust, MIT | ○ | ○ (HWP 편집 저장) | 렌더까지. Python 바인딩 없음 |
| kordoc | TS, MIT | ○ | ○ (제자리 패치·생성) | 생성은 `@rhwp/core` 필요 |
| hwp.js | TS, Apache-2.0 | ○ (뷰어) | × | 2025-01 이후 정체 |
| hwp-rs / libhwp (hahnlee) | Rust·Python 바인딩, Apache-2.0 | ○ | × | 2022 이후 정체 |
| unhwp (iyulab) | Rust, MIT, PyPI 있음 | ○ (→Markdown) | × | 추출 전용, C-ABI |
| syhwp, hwp-hwpx-parser | Python, MIT/Apache | ○ | × | 추출 전용 |
| ohah/hwpjs | JS/WASM(Zig), MIT | ○ | CFB 저수준 쓰기 | 에디터 지향, 아직 초기 **(추정)** |
| pyhwp | Python, **AGPL** | ○ | × | 제외 (기존 결정) |

### 3.1 HWP → HWPX 변환 수단

| 수단 | 라이선스 | 실행 형태 | 특징 |
|---|---|---|---|
| python-hwpx `HwpxDocument.open("x.hwp").save("x.hwpx")` | Apache-2.0 | **우리 프로세스 안** (lxml 만) | 못 옮긴 것은 `conversion_report` 에 개수로. 이슈 #1015: BinData 무압축으로 크기 2배 |
| kordoc `npx kordoc to-hwpx` | MIT | Node 하위 프로세스 | 한글 저장본 264쌍 대조 속성 일치 99.21% (자체 측정) |
| hwp2hwpx (hwplib+hwpxlib) | Apache-2.0 | JVM 하위 프로세스 | `Hwp2Hwpx.toHWPX(HWPReader.fromFile(p))`. 2026-10 "한글 저장본과 대조한 차이 10가지 수정" PR 반영 |
| rhwp | MIT | Rust CLI/라이브러리 | IR 경유 |
| LibreOffice + H2Orestart | **GPL-3.0** 확장 | soffice 하위 프로세스 | HWP→ODT 모델→HWPX (v0.9.0 부터 HWPX 저장은 "실험"). ODT 모델을 거치므로 한/글 고유 요소 손실이 클 것 **(추정)** |

---

## 4. 미리보기·검증 수단 (리눅스)

| 수단 | 라이선스 | 입력 | 출력 | 메모 |
|---|---|---|---|---|
| **rhwp CLI** | MIT | HWP, HWPX | SVG / PDF / PNG(`native-skia`) | 한/글 방식 조판을 직접 구현. 리눅스 x86_64 검증 대상. 한글 글꼴(함초롬 등) 공급 필요 |
| kordoc render | MIT | HWP, HWPX | PNG 등 | 내부에 rhwp(`@rhwp/core`)·puppeteer 를 peer 로 씀 |
| LibreOffice + H2Orestart | LO: MPL/LGPL, 확장: **GPL-3.0** | HWP, HWPX | PDF | `apt install libreoffice-h2orestart`. `SAL_DISABLESKIA=1` 권장 (EMF/WMF 그림에서 비정상 종료). 한글 글꼴이 없으면 글자가 빠짐 (우리 DOCX 확인 때 겪은 것과 같은 문제 **(추정)**) |
| python-hwpx 열림 안전 검사 | Apache-2.0 | HWPX | 보고서 | 렌더 아님. "한/글이 거부할 꼴"을 정적으로 찾는 검사 |
| python-hwpx-automation `render-pdf` | Apache-2.0 | HWPX | PDF/PNG | **실제 한컴오피스가 필요** (Windows/macOS). 리눅스 서버에서는 불가 **(추정)** |

진짜 기준(한/글로 열어 보기)은 리눅스에서 할 수 없다. 리눅스에서 할 수 있는 것은 "구조 검사 + 근사 렌더"까지다.

---

## 5. 비교 표

| 기준 | python-hwpx | hwpxlib | rhwp | kordoc | 우리가 lxml 로 직접 |
|---|---|---|---|---|---|
| 언어 / 우리 백엔드에 붙이기 | Python, pip 한 줄 | Java, JVM | Rust, CLI·WASM | Node | 그대로 |
| 라이선스 | Apache-2.0 | Apache-2.0 | MIT | MIT | — |
| HWPX 읽기·수정 | ○ 넓음 | ○ | ○ | ○ (Markdown 차이 방식) | 우리가 만든 만큼 |
| HWPX 새로 만들기 | ○ 내장 Skeleton | ○ | ○ | ○ (공문서 프리셋) | 템플릿 필요 |
| 모르는 요소 보존 | ○ lxml 트리 유지 | × 버림 | 손실 보고 (IR 재직렬화) | ○ 문자열 스플라이스 | ○ |
| 손대지 않은 파트 바이트 보존 | ○ (`mode="patch"`) | × | × **(추정)** | ○ | ○ (`ooxml.py` 방식 재사용) |
| linesegarray 처리 | 바뀐 문단만 지움 + 저장 때 안전망 | 모델에 보관 | 자체 조판 | 바뀐 문단만 지움 | 같은 규칙을 직접 구현해야 함 |
| HWP 5.0 | 읽기→HWPX, 쓰기 실험 | (hwplib) | 읽기·쓰기 | 읽기·패치·생성 | × |
| 렌더(미리보기) | × | × | **○ SVG/PDF/PNG** | ○ (rhwp 경유) | × |
| 한/글 실측 검증 | 1,352건 열림 (공개 기록) | 없음 | 시각 회귀 CI | 짝 문서 대조 | 우리가 해야 함 |
| 유지 위험 | API 변동 큼, 1인 | 1인, 느림 | 활발, 큼 | 활발 | 우리 몫 |

---

## 6. 어느 길이든 지켜야 할 HWPX 규칙 (라이브러리 문서에서 얻은 것)

직접 구현하든 라이브러리를 쓰든 알아야 하는 형식 규칙이다. 주로 python-hwpx `docs/known-traps.md` 의 실측 기록에서 왔다.

1. **글이 바뀐 문단의 `hp:linesegarray` 는 지운다. 손대지 않은 문단의 것은 남긴다.** (위 2.1)
2. **한/글은 머리 정의(`charPr`, `paraPr` 등)를 id 가 아니라 목록 자리로 찾는다.** `charPrIDRef="7"` 은 "여덟째 정의"다. 새 정의는 반드시 목록 끝에, 자리와 같은 id 로 붙인다. 개수 속성(`itemCnt`)도 맞춰야 한다 **(추정, 스키마상)**.
3. 탭 폭(`hp:tab/@width`)은 한/글이 다시 계산하므로 폭 없이 써도 된다.
4. 필수 하위 요소가 빠진 도형·컨트롤은 한/글이 문서째 거부한다. 새 개체는 한/글 저장본에서 뜬 견본 XML 을 기반으로 만든다.
5. ZIP 은 `mimetype` 이 첫 항목, 무압축(STORED). 원본 순서·압축 방식을 따르면 자동으로 지켜진다 (kordoc `zip-patch.ts`, 우리 `ooxml.py` 와 같음).
6. 그림을 지워도 `BinData`·매니페스트·`hh:binItem` 은 남는다. 지울 때 함께 정리해야 파일에 흔적이 안 남는다.
7. 암호·배포용 문서는 읽을 수 없다. 거부하고 알린다.
8. 한컴 공개 문서를 참고해 구현했다면 "본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다." 문구를 남기는 것이 관례다 (hwplib, hwpxlib, rhwp 계열, python-hwpx NOTICE 모두 표기).

---

## 7. 우리 앱에 주는 시사점

### (a) 라이브러리를 쓸까, DOCX/PPTX 처럼 lxml 로 직접 고칠까

**직접 구현 쪽 근거**

- 우리 편집 계층(`docx.py` 6,430줄, `pptx.py` 2,692줄)은 이미 "고친 항목만 다시 쓰고 나머지는 원본 바이트 복사"(`ooxml.py`) 구조다. HWPX 도 ZIP+XML 이라 ZIP 쪽 도우미는 그대로 쓸 수 있다. 다만 HWPX 는 OPC 관계(`.rels`) 대신 `Contents/content.hpf`(OPF 매니페스트)를 쓰므로 관계 도우미는 새로 필요하다.
- 우리 에이전트 도구(`edit_document` 의 `op`)와 블록 ID 체계를 그대로 맞출 수 있다. python-hwpx 의 API 는 python-docx 식 객체 API 라, 어차피 그 위에 우리 op 를 다시 얹어야 한다.
- python-hwpx 는 한 달에 릴리스 10번, 메이저 판마다 큰 이주 문서가 나오고 8.0 에서 공개 표면 축소가 예고돼 있다. 깊게 의존하면 따라가는 비용이 크다.
- 우리 범위(문단 글자, 글자·문단 서식, 표 칸, 머리말·꼬리말, 각주 정도)는 HWPX 의 작은 부분이다. 6절 규칙만 지키면 직접 구현할 만하다.

**python-hwpx 를 쓰는 쪽 근거**

- 라이선스(Apache-2.0)·의존성(lxml 하나)·저장 철학(파트 단위 바이트 보존, 모르는 요소 보존)이 우리와 맞는다.
- 한/글 실측으로 쌓은 함정 지식(캐시, 머리 정의 자리, 필수 하위 요소)이 코드와 검사기에 들어 있다. 우리는 리눅스에서 한/글로 열어 볼 수 없으니 이 지식이 값지다.
- HWP→HWPX 변환과 빈 문서 템플릿이 같은 패키지에 있다.

**제안 (판단 근거와 함께)**: 편집·생성 코어는 **DOCX/PPTX 와 같은 방식으로 lxml 직접 구현**하고, python-hwpx 는 **버전을 고정한 보조 도구**로 쓴다.

- 쓰는 곳 ① `.hwp` 입력을 HWPX 로 바꾸는 변환기 (아래 b), ② 테스트·저장 직전의 "열림 안전 검사"(`validate_editor_open_safety`) 오라클.
- 빈 문서 템플릿은 한/글로 직접 저장한 빈 HWPX 를 우리 것으로 두는 것이 깔끔하다. python-hwpx 의 `Skeleton.hwpx` 를 쓰려면 Apache-2.0 고지(NOTICE)를 함께 둔다.
- 코드를 베끼지 않고 6절의 **규칙**만 참고한다 (python-hwpx 도 이렇게 했다고 NOTICE 에 적었다).
- 반대로 "빨리 넓은 기능"이 목표라면 python-hwpx 를 코어로 쓰는 것도 합리적이다. 그때는 `mode="patch", fallback="error"` 를 기본으로 하고, 버전을 `==` 로 고정하고, 우리 op → python-hwpx 호출 어댑터 층을 둔다.

### (b) HWP 바이너리를 다루는 현실적 방법과 라이선스

- **HWP 로 다시 저장하지 않는다.** 쓰기가 되는 것은 hwplib(Java), rhwp(Rust), kordoc(Node), python-hwpx(실험)뿐이고, 모두 우리 Python 프로세스 밖이거나 실험 단계다. HWP 바이너리 레코드를 직접 고치는 것은 HWPX 보다 훨씬 위험하다.
- 현실적인 흐름: **`.hwp` 를 받으면 HWPX 로 변환 → HWPX 로 편집 → 새 버전은 `.hwpx` 로 저장**하고 사용자에게 형식이 바뀐다고 알린다 (한/글 2010 이후는 HWPX 를 연다 **(추정)**).
- 변환기 선택:
  1. python-hwpx (같은 프로세스, Apache-2.0) — 붙이기 가장 쉽다. `conversion_report` 로 손실을 사용자·에이전트에게 알릴 수 있다. 이슈 #1015(파일 크기 2배) 같은 알려진 결함은 확인 필요.
  2. kordoc `to-hwpx` (Node, MIT) — 자체 측정 정확도가 가장 높게 공개돼 있으나 Docker 에 Node 가 추가된다.
  3. hwp2hwpx (JVM, Apache-2.0) — 무겁다.
  4. H2Orestart (GPL-3.0) — 아래 이유로 마지막 선택.
- 라이선스: python-hwpx·hwplib·hwpxlib·hwp2hwpx 는 Apache-2.0, rhwp·kordoc·unhwp 는 MIT 로 공개 저장소에서 쓰는 데 문제없다 (고지 유지). **pyhwp(AGPL) 는 제외 유지.** H2Orestart 는 GPL-3.0 이지만 별도 프로세스(soffice)의 확장으로 돌리고 우리 코드에 링크하지 않으면 우리 코드가 GPL 이 되지는 않는다는 것이 일반적 해석이다 **(추정, 법률 판단 아님)**. 그래도 Docker 이미지에 넣어 배포하면 그 확장의 GPL 고지·소스 제공 의무는 따른다.
- 지금의 xberg 읽기(→Markdown)는 그대로 두어도 된다. 편집용 블록 목록은 HWPX XML 에서 직접 뽑는 것이 위치 매핑에 유리하다.

### (c) 리눅스에서 미리보기·검증 수단

1. **1차 검증(필수, 가벼움)**: 구조 검사 — ZIP 규약, 매니페스트, 머리 정의 id=자리, 바뀐 문단에 캐시 없음, XML 재파싱. 테스트에서는 python-hwpx 의 열림 안전 검사를 오라클로 함께 돌린다.
2. **눈으로 보는 미리보기(선택)**: **rhwp CLI `export-svg`/`export-pdf`** 가 가장 맞다. MIT, 리눅스 검증 대상, HWP/HWPX 모두 직접 그리며 LibreOffice 처럼 ODT 모델을 거치지 않는다. 단점은 Rust 바이너리를 이미지에 넣어야 하고(빌드 또는 릴리스 바이너리), 한글 글꼴을 공급해야 한다는 것. 함초롬 글꼴의 재배포 조건은 따로 확인해야 한다 **(추정)**.
3. **대안**: LibreOffice + H2Orestart(`apt install libreoffice-h2orestart`) 로 PDF. 설치는 쉽지만 GPL 확장이고, 무겁고, 한글 글꼴을 꼭 넣어야 하며(`fonts-nanum` 등), `SAL_DISABLESKIA=1` 이 필요하다. 한/글과의 모양 차이도 rhwp 보다 클 것 **(추정)**.
4. **최종 확인**: 한/글로 열어 보는 것은 사람이 macOS/Windows 에서 한다. 개발 중에는 대표 문서 몇 개를 수동으로 열어 보는 단계를 둔다 (DOCX 때 Quick Look 으로 확인한 것과 같은 자리).

---

## 출처

- python-hwpx: https://github.com/airmang/python-hwpx (README, `docs/known-traps.md`, `docs/support-matrix.md`, `docs/mutation-semantics.md`, `ROADMAP.md`, `NOTICE`), https://pypi.org/project/python-hwpx/
- python-hwpx-automation: https://github.com/airmang/python-hwpx-automation
- hwpxlib: https://github.com/neolord0/hwpxlib · hwplib: https://github.com/neolord0/hwplib · hwp2hwpx: https://github.com/neolord0/hwp2hwpx
- rhwp: https://github.com/edwardkim/rhwp (README, `packaging/crates-io/README_PACKAGE.md`, `mydocs/manual/cli_commands.md`, `THIRD_PARTY_LICENSES.md`), https://www.npmjs.com/package/@rhwp/core
- kordoc: https://github.com/chrisryugj/kordoc (README, `src/roundtrip/`), https://www.npmjs.com/package/kordoc
- openhwp: https://github.com/openhwp/openhwp · unhwp: https://github.com/iyulab/unhwp · hwp.js: https://github.com/hahnlee/hwp.js · hwp-rs: https://github.com/hahnlee/hwp-rs · ohah/hwpjs: https://github.com/ohah/hwpjs
- pypandoc-hwpx: https://github.com/msjang/pypandoc-hwpx
- H2Orestart: https://github.com/ebandal/H2Orestart , https://packages.debian.org/h2orestart
- hwpx-owpml-model: https://github.com/hancom-io/hwpx-owpml-model
