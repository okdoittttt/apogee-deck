# 11. 1단계 설계 초안: 기반 (읽기 · 보기 · 구조 검사)

`10-plan.md` 의 0단계(시험 문서·확인 환경)와 1단계(기반) 설계.
에이전트가 PPTX 를 **정확히 읽고, 고칠 위치를 번호로 보여 주고, 파일이 망가지지 않았는지 검사**하는 부품을 만든다.
이 단계에서는 아직 고치지 않는다. 2단계(글자 수정)와 3단계(슬라이드 구조)가 이 부품 위에 올라간다.

- 상태 표시: ✅ 결정됨 · 🔍 확인·결정 필요 · ⏸️ 나중에
- 작성: 2026-12-07 (설계 초안, 구현 전)
- 기준 코드: `backend/app/documents/editing/docx.py`(6,547줄), `service.py`, `app/tools/documents.py`

---

## 1. 목표와 범위

| 넣는 것 (1단계) | 빼는 것 (뒤 단계) |
|---|---|
| PPTX 열기·저장 (손대지 않은 부분은 바이트 그대로) | 글자 고치기 (2단계) |
| 슬라이드 순서, 숨긴 슬라이드, 레이아웃 이름 | 슬라이드 복제·지우기·옮기기 (3단계) |
| 도형 훑기: 텍스트 상자·자리표시자, 그룹(중첩), 표, 그림(대체 글자), 노트 | 차트·SmartArt 안 글자 읽기 (있다는 것만 표시) |
| 보기 도구(`view_document_for_edit`)의 PPTX 버전, 찾기(`query`) | 슬라이드 마스터·레이아웃 자체의 글자 |
| 구조 검사 (관계, Content Types, 슬라이드 목록, ID) | XSD 스키마 검사 (결정 6) |
| DOCX 와 같이 쓰는 공통 모듈 `ooxml.py` | 미리보기 (4단계) |

**1단계가 끝나면:** 사용자가 PPTX 를 올리고 "3번 슬라이드에 뭐라고 써 있어?" 나 "이 발표자료 고쳐 줘" 라고 하면,
에이전트가 보기 도구로 슬라이드·문단 번호가 붙은 내용을 정확히 본다. 고치기를 요청하면 "아직 못 고친다" 고 답한다.

---

## 2. 0단계: 시험 문서와 확인 환경

### 2.1 확인 환경 (이 맥에서 찾은 것)

| 도구 | 있음 | 쓰임 |
|---|---|---|
| **Microsoft PowerPoint** | ✅ `/Applications/Microsoft PowerPoint.app` | 시험 문서 만들기, 수정본이 "복구" 를 묻지 않고 열리는지 확인. 🔍 라이선스가 있어 편집·저장이 되는지 (결정 1) |
| Keynote | ✅ | 다른 프로그램에서도 열리는지 |
| Quick Look (`qlmanage`) | ✅ | 썸네일로 눈 비교 (DOCX 는 한글이 잘 나왔다). 🔍 PPTX 한글도 되는지 |
| LibreOffice (`soffice`) | ✅ | 시험 문서 원본을 글로 관리할 때 (`.fodp` → `.pptx`). 이 맥에서는 한글이 빠질 수 있어 눈 확인에는 쓰지 않는다 |

PowerPoint 가 있다는 것이 가장 중요하다. 지금까지 DOCX 는 Word 없이 LibreOffice·Quick Look 으로만 확인해서 "Word 로 열기" 가 계속 남은 확인으로 쌓였다.

### 2.2 시험 문서

| 문서 | 만드는 방법 | 담을 것 |
|---|---|---|
| `fixtures/deck-ko.pptx` (주 시험 문서) | **PowerPoint 로 만든다** (결정 1) | 제목 슬라이드, 제목+내용(글머리 수준 1·2, 굵게 섞인 문장, 링크), 2단 비교, 표(병합 칸 포함), 그림(대체 글자), 그룹 도형(그룹 안에 그룹), 이름 붙인 텍스트 상자, 슬라이드 번호·날짜 필드, 노트, 숨긴 슬라이드, 차트 1개, SmartArt 1개, **슬라이드 순서를 바꾼 상태로 저장**(파일 이름 번호 ≠ 화면 순서) |
| `fixtures/deck-libre.pptx` | LibreOffice 로 저장 (원본 `fixtures/src/deck-libre.fodp`, DOCX 의 `review-*.fodt` 와 같은 방식) | 다른 프로그램이 만든 XML 모양 (PowerPoint 와 다르다) |
| 손으로 쓴 XML | 테스트 코드 안 | 경계 사례: 빈 문단, `a:br`, 수식, `mc:AlternateContent`, 깨진 관계 |
| `works/files/` 손 테스트용 | PowerPoint | 실제로 쓸 법한 발표자료 하나 (손 테스트에서 사용자가 앱에 올려 볼 것) |

- 회사 문서는 쓰지 않는다 (public 저장소).
- 시험 문서를 PowerPoint 로 만드는 일은 🔍 사용자가 할지, 제가 체크리스트대로 만들지 정한다 (결정 1).

---

## 3. PPTX 안에서 1단계가 읽어야 할 것

`03.pptx.md` 3절의 설명을 옮기고 보탰다.

### 3.1 파일 구성

```
[Content_Types].xml           각 파일이 무엇인지 (Default: 확장자별, Override: 파일별)
_rels/.rels                   → ppt/presentation.xml
ppt/presentation.xml          슬라이드 목록(sldIdLst), 슬라이드 크기, 마스터 목록
ppt/_rels/presentation.xml.rels
ppt/slides/slide1.xml …       슬라이드 (파일 이름 번호 ≠ 화면 순서)
ppt/slides/_rels/slide1.xml.rels   → 레이아웃, 노트, 그림, 차트 …
ppt/slideLayouts/slideLayout2.xml  레이아웃 ("제목 및 내용") → 마스터
ppt/slideMasters/slideMaster1.xml  마스터 (자리표시자의 기본 위치·글꼴)
ppt/notesSlides/notesSlide1.xml    발표자 노트
ppt/charts/chart1.xml, ppt/diagrams/…, ppt/media/…
```

### 3.2 슬라이드 순서

`presentation.xml` 의 `<p:sldIdLst><p:sldId id="256" r:id="rId2"/>…` 순서가 화면 순서다.
`r:id` 를 `presentation.xml.rels` 에서 찾아 파일로 간다. `id`(256 이상)는 슬라이드를 옮겨도 바뀌지 않으므로 **보기에 슬라이드 ID 로 보여 준다** (번호가 밀려도 모델이 같은 슬라이드를 가리킬 수 있게).

숨긴 슬라이드: `<p:sld show="0">`.

### 3.3 슬라이드 안의 도형

```xml
<p:spTree>
  <p:sp>                          텍스트 상자·자리표시자
    <p:nvSpPr><p:cNvPr id="2" name="제목 1"/>…<p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
    <p:txBody><a:bodyPr/><a:p><a:r><a:rPr b="1"/><a:t>글자</a:t></a:r></a:p></p:txBody>
  </p:sp>
  <p:grpSp>…</p:grpSp>             그룹 (안에 p:sp, p:grpSp 가 또 있다)
  <p:graphicFrame>                 표(a:tbl) · 차트(c:chart) · SmartArt(dgm:relIds) · OLE
  <p:pic>                          그림 (p:cNvPr 의 descr 가 대체 글자)
  <p:cxnSp>                        연결선 (글자 없음)
  <mc:AlternateContent>            새 기능 + 옛 프로그램용 사본. Choice 만 읽는다
</p:spTree>
```

### 3.4 자리표시자의 종류는 레이아웃에서 물려받는다

슬라이드의 `<p:ph idx="1"/>` 처럼 종류(`type`)가 없는 자리표시자는 본문(`body`)이다. 위치·크기가 비어 있으면 레이아웃 → 마스터에서 같은 `idx`(또는 `type`)를 찾아 물려받는다.
1단계에서는 **종류 이름**(제목, 부제목, 본문, 날짜, 바닥글, 슬라이드 번호)만 정하면 되고, 위치·크기 상속은 2단계 넘침 경고 때 필요한 만큼 따라간다.

| `p:ph type` | 보기 표시 |
|---|---|
| `title`, `ctrTitle` | 제목 |
| `subTitle` | 부제목 |
| 없음, `body`, `obj` | 본문 |
| `dt`, `ftr`, `sldNum` | 날짜 · 바닥글 · 슬라이드 번호 (보기에서 숨김, 결정 4) |
| 자리표시자 아님 | 텍스트 상자 "이름" (이름이 기본값 "TextBox 3" 이면 그냥 텍스트 상자) |

### 3.5 문단 안의 글자

| 요소 | 보기 |
|---|---|
| `a:r` 안의 `a:t` | 글자 |
| `a:br` | `⏎` (DOCX 의 문단 안 줄바꿈과 같은 표시) |
| `a:fld` (슬라이드 번호·날짜) | 결과 글자 그대로 보이되 고칠 수 없는 자리 (DOCX 필드와 같음) |
| 수식 (`a14:m`) | `￼` |
| `a:endParaRPr` | 보이지 않음 (문단 끝 서식) |

---

## 4. 공통 모듈 `ooxml.py`

DOCX 와 PPTX 는 둘 다 "ZIP 안의 XML + 관계 파일" 이다. 이 부분을 두 벌로 만들지 않도록 공통 모듈로 뺀다.

### 4.1 옮길 것 (지금 `docx.py` 에 있는 것)

| 지금 `docx.py` | `ooxml.py` 로 | 비고 |
|---|---|---|
| `_parse_xml` | `parse_xml(data, kind)` | 오류 문구의 "Word document" 를 형식 이름으로 |
| `_serialize`, `_DECLARATION` | `serialize` | 원본 XML 선언 유지 |
| `_resolve`, `_rels_name` | `resolve`, `rels_name` | |
| `from_bytes` 의 ZIP 읽기, 매크로 검사 | `read_package(data, kind)` → 항목 목록 | `.docm`/`.pptm`(`macroEnabled`) 거절 |
| `to_bytes` 의 ZIP 쓰기 | `write_package(entries, changed, added, removed)` | 순서·이름·날짜·압축 방식 원본 따름 |
| `_relationships`, `_related_type` | `relationships(part)`, `related(part, type)` | |
| (새로) | `content_type(name)` | `[Content_Types].xml` 읽기 |
| (새로) | `check_package(before, after)` | 구조 검사 (6절) |

`docx.py` 는 이름만 바꿔 가져다 쓴다 (`from app.documents.editing.ooxml import parse_xml as _parse_xml` 처럼). **동작은 하나도 바꾸지 않고**, DOCX 테스트 전부가 그대로 통과하는지로 확인한다.

### 4.2 옮기지 않는 것 (지금은)

글자 바꾸기 알고리즘(문단을 글자 목록으로 펼치기, 글자 단위 비교, run 쓰기)은 WordprocessingML(`w:`) 태그와 얽혀 있다.
PPTX(`a:`)에서 같은 알고리즘을 쓰려면 이 부분을 "태그를 모르는" 모양으로 떼어야 하는데, 이건 **2단계에서 실제로 필요할 때** 정한다 (결정 3).
1단계 보기에는 글자를 펼치기만 하면 되므로 PPTX 용으로 작게 새로 쓴다.

---

## 5. 읽기 모델과 보기

### 5.1 `PptxDocument`

`DocxDocument` 와 같은 모양으로 둔다 (도구와 서비스가 형식만 보고 고를 수 있게).

```python
class PptxDocument:
    @classmethod
    def from_bytes(cls, data: bytes) -> "PptxDocument": ...   # 1단계
    @property
    def slides(self) -> list[Slide]: ...                       # 1단계
    @property
    def paragraphs(self) -> list[Paragraph]: ...                # 1단계
    def view(self, first, limit, max_chars=None, query=None, slide=None) -> ParagraphView: ...  # 1단계
    def properties(self) -> dict[str, str]: ...                 # 1단계 (슬라이드 수·크기)
    def apply_some(self, edits, ...) -> tuple[list[Change], list[EditError]]: ...  # 2단계
    def to_bytes(self) -> bytes: ...                            # 1단계 (바꾼 것 없으면 원본과 같은 내용)
```

| 자료 | 담는 것 |
|---|---|
| `Slide` | 화면 순서 번호(1부터), 슬라이드 ID(`sldId/@id`), 파일 이름, 레이아웃 이름, 숨김, 노트 파일 |
| `Paragraph` | 덱 전체 번호(1부터), 슬라이드 번호, 위치 표시(제목/본문/표1 2행 3열/노트/텍스트 상자 "이름"), 글머리 수준, 글자, 요소 |
| `ShapeNote` | 글자가 없는 개체 설명 줄: 그림(이름·대체 글자), 차트, SmartArt, 동영상 등 |

### 5.2 도형 순서

슬라이드 안의 도형은 **`spTree` 의 순서**(앞에서 뒤로 쌓인 순서)로 읽는다.
이 순서는 PowerPoint 의 "읽기 순서"(화면 읽기 프로그램이 읽는 순서)와 같고, 도형을 옮겨도 바뀌지 않는다.
위치(위→아래, 왼→오)로 다시 정렬하면 사람 눈에 가깝지만, 겹친 도형에서 순서가 흔들린다 (결정 5).

노트는 슬라이드 도형 뒤에 붙인다.

### 5.3 보기 모양

```
Document: 하반기-보고.pptx (document_id: …, PPTX, revision 0)
(문서 정보: 슬라이드 12장 · 16:9)
Paragraphs 1-24 of 96. Call again with start=25 to see more.

=== 슬라이드 1 [id 256] · 레이아웃 "제목 슬라이드" ===
[p1] (제목) 2026 하반기 영업 보고
[p2] (부제목) 영업팀 · 2026.12.

=== 슬라이드 2 [id 259] · 레이아웃 "제목 및 내용" ===
[p3] (제목) 매출 요약
[p4] (본문) 매출 120억 원 달성
[p5] (본문 · 수준 2) 서울 52억, 부산 31억
(그림 "로고": 회사 로고)
[p6] (노트) 서울 성장을 강조한다

=== 슬라이드 3 [id 257] · 레이아웃 "제목만" · 숨김 ===
[p7] (제목) 지역별 실적
[p8] (표1 1행 1열) 지역
[p9] (표1 1행 2열) 매출
…
(차트 1: 아직 고칠 수 없음)
```

- **번호는 덱 전체에 이어 매긴다** (`p1, p2, …`, 결정 2). DOCX 와 같은 `[p12]` 모양이라 `edit_document` 의 `paragraph` 인자와 "번호를 `old_text` 에 넣지 말라" 는 검사를 그대로 쓴다.
- 슬라이드 머리 줄에 **화면 순서 번호와 바뀌지 않는 ID** 를 함께 둔다. 사용자는 "3번 슬라이드" 라고 말하고, 구조가 바뀐 뒤에도 ID 로 같은 슬라이드를 찾을 수 있다.
- 빈 문단은 번호만 차지하고 보이지 않는다 (DOCX 와 같음). 빈 자리표시자는 `(본문, 비어 있음)` 으로 보여 준다 (채울 수 있게).
- 날짜·바닥글·슬라이드 번호 자리표시자는 숨긴다 (결정 4).
- 긴 덱은 DOCX 처럼 `start` 로 나눠 본다. 끊는 곳은 문단 단위지만, **슬라이드 머리 줄은 그 슬라이드의 첫 문단과 함께** 보여 준다.

### 5.4 보기 도구 인자

| 인자 | DOCX | PPTX |
|---|---|---|
| `start` | 문단 번호 | 문단 번호 (같음) |
| `query` | 찾을 글자 | 같음. 맞는 문단과 그 슬라이드 머리 줄 |
| `formatting` | 서식 줄 | ⏸️ 2단계 이후 |
| `slide` (새로) | — | 이 슬라이드(화면 번호)부터 보기. "5번 슬라이드 고쳐 줘" 에서 바로 간다 (결정 7) |

---

## 6. 구조 검사

**왜:** 렌더링이 된다고 정상 파일이 아니다. PowerPoint 는 LibreOffice·Keynote 가 너그럽게 여는 파일도 "복구가 필요하다" 며 거부한다.
그래서 수정본을 저장하기 전에 **우리 코드가 구조를 검사**한다 (2단계부터 매번 실행, 1단계에서는 검사기만 만들고 시험 문서로 확인).

### 6.1 검사 항목

| # | 검사 | 실패 예 |
|---|---|---|
| 1 | 모든 XML 이 읽히는지 | 태그가 깨짐 |
| 2 | 내부 관계의 대상 파일이 있는지 | 슬라이드를 지웠는데 관계가 남음 |
| 3 | 모든 파일이 `[Content_Types].xml` 에 등록됐는지 | 새 슬라이드 파일의 Override 누락 |
| 4 | `sldIdLst` ↔ `presentation.xml.rels` ↔ 슬라이드 파일이 맞는지 | 목록에 없는 슬라이드, 파일 없는 목록 |
| 5 | 슬라이드 ID 가 겹치지 않고 256 이상인지 | 복제할 때 ID 를 그대로 복사 |
| 6 | 슬라이드 안 도형 ID(`cNvPr/@id`)가 겹치지 않는지 | 도형 복제 |
| 7 | 슬라이드 → 레이아웃 → 마스터 연결이 있는지 | 레이아웃 관계 누락 |
| 8 | 노트 ↔ 슬라이드 서로 가리키는지 | 복제한 슬라이드가 원래 노트를 공유 |
| 9 | 우리가 단 임시 속성(`okdoit-…`)이 남지 않았는지 | 수정 중 오류 |

- **원본을 기준선으로 쓴다:** 원본에 원래 있던 문제는 실패로 치지 않고, **새로 생긴 문제만** 실패로 본다 (Anthropic 스킬의 `--original` 과 같은 발상). LibreOffice 가 만든 파일은 원래 규칙을 조금씩 어기는 경우가 있다.
- 실패하면 수정본을 저장하지 않고, 에이전트에게 "무엇이 깨졌는지" 를 돌려준다 (우리 코드의 버그이므로 로그에도 남긴다).
- 참고 자료: Anthropic pptx 스킬 v3 `scripts/office/validators/base.py`·`pptx.py` (Apache 2.0). 코드를 가져오면 고지를 남기고, 항목만 참고하면 새로 쓴다 (결정 6).
- XSD 스키마 검사는 하지 않는다 (스키마 파일 수 MB, 느림, 표준을 어기는 실제 파일이 많음). PowerPoint 로 여는 손 확인으로 보완한다.

---

## 7. 연결

| 위치 | 바꿀 것 |
|---|---|
| `editing/service.py` | `EditablePptx(source, document)`. 보기만 되는 형식과 고칠 수 있는 형식을 나눈다: `VIEWABLE_KINDS = EDITABLE_KINDS ∪ {PPTX}`. 1단계에서 `edit_document` 에 PPTX 를 주면 "PowerPoint 는 아직 볼 수만 있다" 오류 |
| `tools/documents.py` | `view_document_for_edit` 의 PPTX 분기, 설명에 PowerPoint 추가, `slide` 인자, `PPTX_VIEW_LEGEND` (위치 표시 설명) |
| `prompts/system.md` | 1단계에서는 그대로 둔다 ("PowerPoint 는 아직 못 고친다"). 보기 도구 설명만으로 충분하다. 2단계에서 고친다 |
| 업로드 파싱 | 바꾸지 않는다 (`read_document` 는 지금처럼 파싱 결과를 읽는다) |
| 압축 폭탄 방어 | 업로드 때 `formats._check_zip` 를 이미 거친다. 수정본도 같은 검사를 거치는지 확인만 |

---

## 8. 검증

### 자동 테스트

| 종류 | 내용 |
|---|---|
| 공통화 | `ooxml.py` 로 옮긴 뒤 DOCX 테스트 전부 그대로 통과 |
| 왕복 | 열고 바로 저장하면 모든 ZIP 항목이 바이트까지 같음 |
| 순서 | 슬라이드 순서를 바꾼 문서에서 보기 순서 = 화면 순서, 숨김 표시 |
| 도형 | 그룹 중첩, 표(병합 칸), 그림 대체 글자, 차트·SmartArt 표시, 노트, `mc:AlternateContent` 는 한 번만 |
| 자리표시자 | 종류 이름, `type` 없는 자리표시자 = 본문, 날짜·번호 숨김 |
| 보기 | 나눠 보기(`start`), 찾기(`query`), `slide` 인자, 슬라이드 머리 줄이 첫 문단과 함께 |
| 검사기 | 일부러 깨뜨린 파일 9가지가 각각 잡히는지, 원본에 있던 문제는 무시하는지 |
| 도구 | fake 모델 E2E: PPTX 첨부 → 보기 도구 결과, 고치기 요청 → "아직 볼 수만 있다" |
| 방어 | `.pptm` 거절, 깨진 ZIP·XML 오류 문구 |

### 손 확인

- 시험 문서를 PowerPoint 에서 연 화면과 보기 결과를 나란히 놓고 순서·위치 표시가 맞는지.
- 앱에서 실제 모델로 "이 발표자료 3번 슬라이드 내용 알려 줘", "5번 슬라이드 제목 바꿔 줘" (→ 아직 못 고친다는 답).

---

## 9. 정할 것

**결정 (2026-12-07):** 1 은 아래 9.1 처럼 진행, 2~8 은 추천안 그대로 ✅. PowerPoint 는 편집·저장 가능한 라이선스가 있다.

### 9.1 시험 문서 (결정 1 진행 상황)

- 사용자가 `works/files/deck-ko.pptx` 를 만들었다 (Claude 가 만든 생성 스크립트 `works/files/make_deck.py` 는 참고용).
- 체크리스트 내용은 모두 들어 있다: 10장, 파일 이름 번호 ≠ 화면 순서(예: 3번째 화면 = `slide5.xml`), 9번째 숨김, 표 병합, 그림 대체 글자, 3겹 그룹, 필드, 노트, 차트, SmartArt.
- 다만 **python-pptx 로 만든 파일이고 PowerPoint 로 저장한 적은 없다.** `docProps/core.xml` 에 "generated using python-pptx" 가 있고, `app.xml` 의 "Microsoft Macintosh PowerPoint" 는 python-pptx 기본 틀에 들어 있던 값이다 (슬라이드 수 0). SmartArt 는 스크립트가 XML 을 손으로 써서 넣었다.
- → ✅ **PowerPoint 로 열어 다른 이름으로 저장한 사본**을 주 시험 문서로 쓴다: `works/files/우리 동네 공공 자전거 이용 현황.pptx` (2026-12-07). PowerPoint 에서 문제없이 열린다. 3단계에서 `backend/tests/fixtures/deck-ko.pptx` 로 복사해 쓴다.
- python-pptx 원본과 생성 스크립트는 작업 폴더에서 지워졌다. 다른 도구가 만든 모양의 시험 문서는 5단계(생성)에서 우리가 만든 파일로 대신한다.

| # | 항목 | 추천 | 다른 안 |
|---|---|---|---|
| 1 | 시험 문서 만들기 | **사용자가 PowerPoint 로 2.2 체크리스트대로 만들어 준다** (PowerPoint 를 자동 조작하지 않는다). 라이선스가 있는지 먼저 확인 | 제가 LibreOffice 로만 만들기 (PowerPoint 모양을 시험 못 함) |
| 2 | 문단 번호 | **덱 전체 이어 매기기** (`p7`) + 슬라이드 머리 줄에 화면 번호·ID | 슬라이드별 (`s3.p1`) |
| 3 | 글자 알고리즘 공통화 | **1단계는 패키지 계층만.** 글자 알고리즘은 2단계에서 `docx.py` 를 보고 정한다 | 1단계에서 함께 |
| 4 | 날짜·바닥글·슬라이드 번호 자리표시자 | **보기에서 숨긴다** (고칠 일이 거의 없고 모델을 헷갈리게 함) | 보여 준다 |
| 5 | 도형 순서 | **`spTree` 순서** (PowerPoint 읽기 순서, 안정적) | 위치(위→아래, 왼→오) 순서 |
| 6 | 구조 검사 코드 | **항목만 참고해 새로 쓴다** (우리 `ooxml.py` 모양에 맞게, 9개 항목만) | Anthropic 스킬 v3 코드를 고지와 함께 가져오기 |
| 7 | 보기 도구 `slide` 인자 | **넣는다** (PPTX 만) | `start`·`query` 만 |
| 8 | 1단계만 따로 합칠지 | **1단계와 2단계를 이어서 만들고 함께 사용자에게 보인다.** 1단계만으로는 "볼 수만 있는" 기능이라 쓸모가 작다. 커밋은 단계마다 나눈다 | 1단계만 먼저 써 보기 |

---

## 10. 구현 순서 (안)

각 단계에서 `make test`·`make lint` 가 통과하는 상태를 유지한다.

| # | 내용 |
|---|---|
| 1 | 시험 문서 준비 (결정 1), `fixtures/` 에 추가 |
| 2 | `ooxml.py` 로 패키지 계층 옮기기 + DOCX 테스트 전부 통과 확인 (동작 변경 없음) |
| 3 | `editing/pptx.py`: 열기, 슬라이드 순서, 레이아웃 이름, 숨김, 왕복 저장 + 테스트 |
| 4 | 도형 훑기 (자리표시자 종류, 그룹, 표, 그림, 차트·SmartArt 표시, 노트) + 글자 펼치기 + 테스트 |
| 5 | 보기 문자열 (`start`, `query`, `slide`, 슬라이드 머리 줄) + 테스트 |
| 6 | `ooxml.check_package` 구조 검사 (원본 기준선) + 깨뜨린 파일 테스트 |
| 7 | 서비스·도구 연결 (`EditablePptx`, `VIEWABLE_KINDS`, 보기 도구 PPTX 분기, 범례) + E2E |
| 8 | 손 확인 (PowerPoint 화면과 보기 결과 비교), `docs/features/document-editing.md` 에 PPTX 보기 추가 |

---

## 11. 위험

| 위험 | 대응 |
|---|---|
| `docx.py` 에서 옮기다가 DOCX 동작이 바뀜 | 이름만 바꿔 가져오고 로직은 그대로. DOCX 테스트(수백 개)가 안전망. 공통화는 커밋을 따로 나눈다 (`refactor:`) |
| PowerPoint 가 만든 XML 이 생각보다 다양함 (확장 태그, `mc:AlternateContent`) | 주 시험 문서를 PowerPoint 로 만든다. 모르는 요소는 건드리지 않고 지나간다 |
| 덱 전체 번호가 길어짐 (100장이면 문단 수백 개) | `slide` 인자와 `query` 로 바로 찾아가게 하고, 도구 설명에 그렇게 쓰라고 적는다 |
| 레이아웃 상속을 다 따라가야 하는 경우 | 1단계는 종류 이름만. 위치·크기 상속은 2단계 넘침 경고 때 |
