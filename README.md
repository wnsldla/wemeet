# WeMeet UGC 가이드라인 평가 MVP

브랜드 가이드라인을 평가 가능한 JSON 체크리스트로 변환하고, UGC MP4와 캠페인 평가 프롬프트를 함께 분석해 항목별 준수 여부와 최종 판정을 보여주는 로컬 웹 프로토타입입니다.

서버의 FFmpeg가 MP4 전체 구간에서 장면 전환 지점과 일정 간격 프레임을 추출하고, HCX-005가 프레임을 5장씩 화면 글자·제품·로고·행동·분위기 증거로 변환합니다. CLOVA Speech 설정이 있으면 MP4 음성도 자동 전사하며, HCX-007은 시간순으로 합친 시각 증거 JSON과 정규화 JSON, 사용자가 입력한 평가 프롬프트를 종합해 판정합니다. 운영자가 입력하는 캡션·대본·OCR·객체 텍스트는 보조 증거로 계속 사용할 수 있습니다.

## 주요 기능

- 캠페인 생성 및 목록 조회
- 캠페인별 영상 평가 이력 조회
- 가이드 PDF·DOCX 업로드 및 CLOVA Studio 정규화
- 가이드라인 문장별 체크리스트 자동 생성
- 체크리스트 유형, 그룹, 판정 방식, 중요도, 배점, 요구사항 수정
- FFmpeg 장면 전환·전체 구간 프레임 추출 및 HCX-005 5장 단위 시각 분석
- 선택적 CLOVA Speech MP4 자동 전사
- 정규화 JSON·영상 증거·사용자 프롬프트를 결합한 HCX-007 평가
- 영상 파일, 프레임 타임라인, 보조 분석 텍스트 로컬 저장
- 체크리스트 항목별 `PASS`, `FAIL`, `HUMAN_REVIEW` 판정
- 평가 실패 시에도 결과 화면 이동, 실패 사유 보존 및 JSON 다운로드
- 총점, 필수 항목 이수율, 최종 판정, 판단 근거, 사유 코드 표시
- 운영자 항목 판정 변경 API

## 기술 스택

| 영역         | 구성                                       |
| ------------ | ------------------------------------------ |
| Frontend     | Next.js 16, React 19, TypeScript, 기본 CSS |
| Backend      | FastAPI, SQLAlchemy, Pydantic, FFmpeg      |
| Database     | SQLite (`backend/wemeet.db`)               |
| File storage | 로컬 폴더 (`backend/uploads/videos`)       |
| Test         | pytest, FastAPI TestClient                 |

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
VIDEO_EVALUATION_PROVIDER=auto
VIDEO_FRAME_ANALYSIS=auto
VIDEO_FRAME_MODEL=HCX-005
VIDEO_MAX_UPLOAD_BYTES=524288000
VIDEO_MAX_FRAME_UPLOAD_BYTES=5242880
VIDEO_MAX_DURATION_SECONDS=600
VIDEO_UPLOAD_PROBE_TIMEOUT_SECONDS=60
VIDEO_FFMPEG_TIMEOUT_SECONDS=120
VIDEO_TIMELINE_INTERVAL_SECONDS=2
VIDEO_TIMELINE_SCENE_THRESHOLD=0.3
VIDEO_TIMELINE_MAX_FRAMES=120

# 음성 자동 전사가 필요할 때만 추가
CLOVA_SPEECH_INVOKE_URL=https://clovaspeech-gw.ncloud.com/recognizer/upload
CLOVA_SPEECH_SECRET=발급받은-시크릿
CLOVA_SPEECH_LANGUAGE=ko-KR
```

기본 호출 주소와 출력 토큰 설정은 `.env.example`에 준비되어 있습니다. CLOVA는 `guideline_normalization_prompt.txt`에 정의된 18개 필드 JSON 배열을 반환하며, `pass_condition`과 `fail_condition`을 포함한 판정 기준까지 서버가 검증해 수정 화면에 저장합니다. 문서 정규화 호출이나 JSON 검증에 실패하면 로컬 규칙으로 수정 가능한 임시 항목을 만들고 체크리스트 화면으로 계속 진행합니다. 스캔 이미지 OCR은 사용하지 않으므로 PDF에 선택 가능한 텍스트가 포함되어 있어야 합니다.

`requirements.txt`의 `imageio-ffmpeg`가 Windows·macOS·Linux용 FFmpeg 실행 파일을 함께 제공하므로 보통 별도 설치는 필요 없습니다. 서버에 설치된 FFmpeg를 직접 사용하려면 `VIDEO_FFMPEG_PATH`에 실행 파일 경로를 지정할 수 있습니다. 업로드는 기본 500MB·10분으로 제한되며 서버가 실제 MP4 컨테이너, 비디오 스트림, 재생시간을 확인합니다. 수동 대표 프레임도 기본 5MB로 제한하고 실제 JPEG·PNG·WEBP 구조와 확장자 일치를 확인합니다. 추출 간격, 장면 변화 민감도, 최대 120프레임과 FFmpeg 제한시간은 `.env.example`의 `VIDEO_*` 설정으로 조정합니다. 프레임은 HCX-005에 5장씩 전달되고 해당 묶음의 정상·복구·실패 처리가 끝나면 서버에서 즉시 삭제됩니다. 배포 환경에서는 프록시나 웹 서버에도 동일한 요청 본문 크기 제한을 설정하세요.

영상 평가는 `VIDEO_EVALUATION_PROVIDER=auto`일 때 API 키가 있으면 프레임 타임라인 분석 결과, 선택적 음성 전사, 캠페인의 정규화 JSON, 기본 평가 프롬프트, 화면에서 입력한 캠페인 프롬프트를 CLOVA에 전달합니다. 프레임 묶음 하나가 실패해도 성공한 묶음은 버리지 않고 `analysis_status=partial`과 실패 구간을 JSON에 보존합니다. API 키가 없으면 기존 로컬 규칙 평가를 사용합니다. `CLOVA_SPEECH_*`를 설정하지 않아도 영상 프레임 평가는 동작하며, 음성 대본은 화면에서 보조 입력할 수 있습니다.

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

| 필드     | 값                |
| -------- | ----------------- |
| 캠페인명 | 선크림 UGC 캠페인 |
| 브랜드명 | Carrots Beauty    |
| 제품명   | 선크림            |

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

### 3. MP4와 평가 프롬프트 입력

로컬 MP4를 선택하면 브라우저가 대표 장면 5개를 자동 추출합니다. 가이드에 맞춘 별도 평가 지시가 있으면 **캠페인 평가 프롬프트**에 입력합니다. 캡션·대본·OCR·객체 입력란은 자동 분석을 보완해야 할 때만 사용합니다.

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

이 MVP에서는 `HUMAN_REVIEW` 항목을 자동 점수의 분모에서 제외합니다. 필수 `do/dont` 배점 중 사람 검수 비율이 50% 이상이면 최종 판정은 `human_review`가 됩니다.

타 브랜드 반려 흐름을 보려면 `detected_objects_text`에 `other_brand` 또는 `경쟁사`를 추가하고 다시 업로드합니다. 중요 `dont` 항목이 실패하므로 최종 판정은 `fail`입니다.

## 점수와 최종 판정

필수 만점은 `do + dont` 항목 중 자동 판정 가능한 항목의 배점 합계입니다. `HUMAN_REVIEW` 항목은 분모에서 제외하고, `extra` 항목의 통과 점수는 보너스로 더하되 최종 점수는 100점을 넘지 않습니다.

최종 판정 우선순위:

1. 중요 `dont` 항목 실패 → `fail`
2. 필수 `do/dont` 배점 기준 사람 검수 비율 50% 이상 → `human_review`
3. 70점 이상 → `pass`
4. 60점 이상 70점 미만 → `revision_request`
5. 60점 미만 → `fail`

## 주요 API

| Method     | Path                                                     | 설명                                 |
| ---------- | -------------------------------------------------------- | ------------------------------------ |
| GET        | `/health`                                                | 서버 상태                            |
| POST / GET | `/campaigns`                                             | 캠페인 생성 / 목록                   |
| GET        | `/campaigns/{campaign_id}`                               | 캠페인 상세                          |
| GET        | `/campaigns/{campaign_id}/video-history`                 | 영상별 평가 이력                     |
| POST       | `/campaigns/{campaign_id}/guidelines/normalize-document` | PDF·DOCX 텍스트 추출 및 CLOVA 정규화 |
| POST       | `/campaigns/{campaign_id}/guidelines/normalize`          | 체크리스트 생성                      |
| GET        | `/campaigns/{campaign_id}/guidelines`                    | 체크리스트 조회                      |
| GET        | `/campaigns/{campaign_id}/guidelines.json`               | 저장된 최신 체크리스트 JSON 다운로드 |
| GET        | `/campaigns/{campaign_id}/guidelines.csv`                | 저장된 최신 체크리스트 CSV 다운로드 |
| PUT        | `/guideline-items/{guideline_item_id}`                   | 항목 수정                            |
| POST / GET | `/campaigns/{campaign_id}/videos`                        | 영상 업로드 / 목록                   |
| POST       | `/videos/{video_id}/analyze`                             | 항목별 평가 실행                     |
| GET        | `/videos/{video_id}/result`                              | 평가 결과 조회                       |
| GET        | `/videos/{video_id}/evaluation.json`                     | 성공·실패 평가 결과 JSON 다운로드    |
| POST       | `/item-results/{item_result_id}/override`                | 운영자 판정 변경                     |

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
- 영상 전 구간의 프레임 단위 분석(현재 대표 장면 5개 분석)
- 로컬 Whisper·ffmpeg 기반 음성/영상 분석
- 클라우드 스토리지 및 배포 자동화
- 메시지 큐
- 결제, 정산, 크리에이터 모집
- 완성형 인포그래픽 생성

영상 증거 생성은 `backend/services/video_evidence_extractor.py`, 최종 항목 평가는 `backend/services/video_evaluation_pipeline.py`에 분리되어 있습니다. 대표 장면 기반 분석이므로 장면 사이에 잠깐 등장한 위반 요소는 놓칠 수 있으며, 근거가 불충분한 항목은 `HUMAN_REVIEW`로 남깁니다.
