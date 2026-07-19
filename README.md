# WeMeet UGC 가이드라인 평가 MVP

브랜드 가이드라인을 평가 가능한 체크리스트로 변환하고, UGC 영상과 함께 입력한 임시 분석 텍스트를 비교해 항목별 준수 여부와 최종 판정을 보여주는 로컬 웹 프로토타입입니다.

영상 OCR·ASR·Vision AI는 아직 호출하지 않습니다. 운영자가 입력한 `caption_text`, `transcript_text`, `ocr_text`, `detected_objects_text`를 분석 결과처럼 사용합니다. 가이드 PDF·DOCX에서는 텍스트를 추출하고 CLOVA Studio가 표준 평가 항목으로 정규화합니다.

## 주요 기능

- 캠페인 생성 및 목록 조회
- 캠페인별 영상 평가 이력 조회
- 가이드 PDF·DOCX 업로드 및 CLOVA Studio 정규화
- 가이드라인 문장별 체크리스트 자동 생성
- 체크리스트 유형, 그룹, 판정 방식, 중요도, 배점, 요구사항 수정
- 영상 파일과 임시 분석 텍스트 로컬 저장
- 체크리스트 항목별 `PASS`, `FAIL`, `HUMAN_REVIEW` 판정
- 총점, 필수 항목 이수율, 최종 판정, 판단 근거, 사유 코드 표시
- 운영자 항목 판정 변경 API

## 기술 스택

| 영역 | 구성 |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, 기본 CSS |
| Backend | FastAPI, SQLAlchemy, Pydantic |
| Database | SQLite (`backend/wemeet.db`) |
| File storage | 로컬 폴더 (`backend/uploads/videos`) |
| Test | pytest, FastAPI TestClient |

## 폴더 구조

```text
Wemeet/
├── backend/
│   ├── main.py                 # FastAPI 앱과 CORS 설정
│   ├── database.py             # SQLite 연결
│   ├── models.py               # SQLAlchemy 모델
│   ├── schemas.py              # API 요청/응답 모델
│   ├── routers/                # 캠페인, 가이드라인, 영상, 결과 API
│   ├── services/               # 정규화, 평가, 점수, 리포트 로직
│   ├── tests/                  # 서비스 및 전체 API 흐름 테스트
│   └── uploads/videos/         # 업로드 영상 저장 위치
├── frontend/
│   ├── app/                    # Next.js 화면과 경로
│   ├── components/             # 입력 폼, 체크리스트, 결과 UI
│   └── lib/                    # API 클라이언트와 타입
├── demo/                       # 바로 붙여 넣을 샘플 입력
└── README.md
```

## 사전 준비

- Python 3.11 이상
- Node.js 20.9 이상
- npm

백엔드와 프론트엔드는 서로 다른 터미널에서 실행합니다.

## Backend 실행

### Windows PowerShell

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

`py` 명령이 없는 환경에서는 첫 줄을 `python -m venv .venv`로 실행합니다.

### macOS / Linux

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

실행 확인:

- 상태 확인: <http://localhost:8000/health>
- API 문서: <http://localhost:8000/docs>

서버를 처음 실행하면 `backend/wemeet.db`가 자동 생성됩니다.

### CLOVA Studio 설정

`backend/.env.example`을 `backend/.env`로 복사한 뒤 CLOVA Studio에서 발급한 API 키를 입력합니다.

```env
CLOVA_STUDIO_API_KEY=nv-발급받은-키
CLOVA_STUDIO_MODEL=HCX-007
```

기본 호출 주소와 출력 토큰 설정은 `.env.example`에 준비되어 있습니다. API 키가 없으면 문서 업로드와 직접 입력 정규화 요청은 실행되지 않고 설정 안내가 표시됩니다. 스캔 이미지 OCR은 사용하지 않으므로 PDF에 선택 가능한 텍스트가 포함되어 있어야 합니다.

## Frontend 실행

새 터미널을 열고 다음을 실행합니다.

```bash
cd frontend
npm install
npm run dev
```

브라우저에서 <http://localhost:3000>을 엽니다.

API 주소를 변경하려면 `frontend/.env.local` 파일을 만들고 아래처럼 설정합니다.

```env
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

## 데모 시나리오

### 1. 캠페인 생성

| 필드 | 값 |
|---|---|
| 캠페인명 | 선크림 UGC 캠페인 |
| 브랜드명 | Carrots Beauty |
| 제품명 | 선크림 |

### 2. 가이드라인 입력

화면의 **샘플 불러오기**를 누르거나 [demo/sample-guidelines.txt](demo/sample-guidelines.txt)의 내용을 붙여 넣습니다.

```text
제품명을 영상 내에서 1회 이상 언급해야 한다.
영상 초반에 제품 패키지가 노출되어야 한다.
#carrotsbeauty 해시태그를 캡션에 포함해야 한다.
타 브랜드 제품이 노출되면 안 된다.
밝고 자연스러운 분위기로 제작해야 한다.
```

체크리스트는 다음과 같이 분류됩니다.

- 제품명 언급 → `do / required_mention / asr`
- 제품 패키지 노출 → `do / required_object_exposure / vision_ai`
- 필수 해시태그 → `do / required_phrase / rule_based`
- 타 브랜드 노출 금지 → `dont / other_brand_exposure / vision_ai / critical`
- 분위기 → `extra / tone_and_mood / human_review`

### 3. 영상과 임시 분석값 입력

아무 로컬 영상 파일을 선택하고 화면의 **샘플 값 채우기**를 누르거나 다음 값을 사용합니다.

```text
duration_seconds: 34
caption_text: 오늘 사용한 선크림 후기입니다. #carrotsbeauty
transcript_text: 오늘은 이 선크림을 직접 사용해봤습니다.
ocr_text: 촉촉한 데일리 선크림
detected_objects_text: 선크림, 제품 패키지
```

### 4. 결과 확인

예상 결과:

- 제품명 언급: `PASS`
- 제품 패키지 노출: `PASS`
- 필수 해시태그: `PASS`
- 타 브랜드 노출 금지: `PASS`
- 밝고 자연스러운 분위기: `HUMAN_REVIEW`
- 필수 항목 점수: 100점
- 최종 판정: `pass`

이 MVP에서는 `extra` 항목의 사람 검수가 최종 판정을 막지 않습니다. `do` 또는 `dont` 필수 항목이 `HUMAN_REVIEW`일 때만 최종 판정이 `human_review`가 됩니다.

타 브랜드 반려 흐름을 보려면 `detected_objects_text`에 `other_brand` 또는 `경쟁사`를 추가하고 다시 업로드합니다. 중요 `dont` 항목이 실패하므로 최종 판정은 `fail`입니다.

## 점수와 최종 판정

필수 만점은 `do + dont` 항목의 배점 합계입니다. `extra` 항목의 통과 점수는 보너스로 더하되 최종 점수는 100점을 넘지 않습니다.

최종 판정 우선순위:

1. 중요 `dont` 항목 실패 → `fail`
2. 필수 `do/dont` 항목에 사람 검수 존재 → `human_review`
3. 필수 이수율 60% 미만 → `fail`
4. 85점 이상 → `pass`
5. 70점 이상 85점 미만 → `revision_request`
6. 70점 미만 → `fail`

## 주요 API

| Method | Path | 설명 |
|---|---|---|
| GET | `/health` | 서버 상태 |
| POST / GET | `/campaigns` | 캠페인 생성 / 목록 |
| GET | `/campaigns/{campaign_id}` | 캠페인 상세 |
| GET | `/campaigns/{campaign_id}/video-history` | 영상별 평가 이력 |
| POST | `/campaigns/{campaign_id}/guidelines/normalize-document` | PDF·DOCX 텍스트 추출 및 CLOVA 정규화 |
| POST | `/campaigns/{campaign_id}/guidelines/normalize` | 체크리스트 생성 |
| GET | `/campaigns/{campaign_id}/guidelines` | 체크리스트 조회 |
| PUT | `/guideline-items/{guideline_item_id}` | 항목 수정 |
| POST / GET | `/campaigns/{campaign_id}/videos` | 영상 업로드 / 목록 |
| POST | `/videos/{video_id}/analyze` | 항목별 평가 실행 |
| GET | `/videos/{video_id}/result` | 평가 결과 조회 |
| POST | `/item-results/{item_result_id}/override` | 운영자 판정 변경 |

## 테스트

```bash
cd backend
pytest -q
```

프론트엔드 빌드 확인:

```bash
cd frontend
npm run build
```

## 현재 MVP에서 제외한 기능

- 로그인, 회원가입, 권한 관리
- 영상 OpenAI, Whisper, Vision 모델 연동
- 영상 ASR 및 객체·로고 감지
- 클라우드 스토리지 및 배포 자동화
- 메시지 큐
- 결제, 정산, 크리에이터 모집
- 완성형 인포그래픽 생성

평가 로직은 `backend/services`에 분리되어 있어 이후 실제 분석 모듈로 교체할 수 있습니다.
