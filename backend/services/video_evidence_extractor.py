import base64
import json
import os
from pathlib import Path

import httpx

from services.video_evaluation_pipeline import (
    VideoEvaluationError,
    _build_chat_request_body,
    _request_clova_content,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]
FRAME_PROMPT_PATH = BACKEND_DIR / "prompts" / "video_frame_analysis_prompt.txt"
RAW_FRAME_RESPONSE_PATH = (
    BACKEND_DIR / "debug_outputs" / "latest_video_frame_analysis_response.json"
)
MAX_FRAME_COUNT = 5
AUTO_FRAME_OCR_MARKER = "[AUTO_FRAME_OCR]"
AUTO_FRAME_ANALYSIS_MARKER = "[AUTO_FRAME_ANALYSIS]"


def _frame_mime_type(frame_path: Path) -> str:
    return {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
    }.get(frame_path.suffix.lower(), "image/jpeg")


def resolve_video_path(video) -> Path:
    path = Path(video.file_path)
    resolved = path.resolve() if path.is_absolute() else (BACKEND_DIR / path).resolve()
    if not resolved.exists():
        raise VideoEvaluationError("업로드한 MP4 파일을 찾을 수 없습니다.", 404)
    return resolved


def find_video_frame_paths(video) -> list[Path]:
    video_path = resolve_video_path(video)
    return sorted(
        video_path.parent.glob(f"{video_path.stem}_frame_*")
    )[:MAX_FRAME_COUNT]


def _frame_timestamp(index: int, count: int, duration_seconds: float | None) -> float | None:
    if not duration_seconds or duration_seconds <= 0:
        return None
    ratios = (0.05, 0.25, 0.5, 0.75, 0.95)
    ratio = ratios[index] if index < len(ratios) else (index + 1) / (count + 1)
    return round(float(duration_seconds) * ratio, 3)


def build_frame_analysis_messages(
    frame_paths: list[Path],
    duration_seconds: float | None,
    prompt_text: str,
) -> list[dict]:
    messages: list[dict] = [{"role": "system", "content": prompt_text}]
    frame_count = len(frame_paths)
    for index, frame_path in enumerate(frame_paths):
        encoded = base64.b64encode(frame_path.read_bytes()).decode("ascii")
        data_uri = f"data:{_frame_mime_type(frame_path)};base64,{encoded}"
        timestamp = _frame_timestamp(index, frame_count, duration_seconds)
        timestamp_label = (
            f"{timestamp:g}초 부근"
            if timestamp is not None
            else f"대표 프레임 {index + 1}"
        )
        final_note = (
            "이 프레임까지 포함해 요청된 JSON만 반환하세요."
            if index == frame_count - 1
            else "이 프레임의 증거를 기억하고 다음 프레임도 확인하세요."
        )
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "dataUri": {"data": data_uri},
                    },
                    {
                        "type": "text",
                        "text": (
                            f"MP4에서 추출한 {index + 1}/{frame_count} 프레임이며 "
                            f"{timestamp_label}입니다. {final_note}"
                        ),
                    },
                ],
            }
        )
    return messages


def _strip_code_fence(content: str) -> str:
    stripped = content.strip().lstrip("\ufeff")
    if stripped.startswith("```"):
        lines = stripped.splitlines()[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    return stripped


def parse_frame_analysis_response(content: str) -> tuple[str, str]:
    cleaned = _strip_code_fence(content)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise VideoEvaluationError(
            "대표 프레임 분석 결과가 올바른 JSON 형식이 아닙니다."
        ) from exc

    frames = payload.get("frames") if isinstance(payload, dict) else None
    if not isinstance(frames, list):
        raise VideoEvaluationError("대표 프레임 분석 JSON에 frames 배열이 없습니다.")

    visible_texts: list[str] = []
    for frame in frames:
        if not isinstance(frame, dict):
            continue
        value = frame.get("visible_text")
        if isinstance(value, str) and value.strip():
            visible_texts.append(value.strip())
        elif isinstance(value, list):
            visible_texts.extend(
                str(item).strip()
                for item in value
                if str(item).strip()
            )

    ocr_text = "\n".join(dict.fromkeys(visible_texts))
    visual_evidence = json.dumps(payload, ensure_ascii=False, indent=2)
    return ocr_text, visual_evidence


def _merge_automatic_evidence(existing: str, marker: str, automatic: str) -> str:
    existing = (existing or "").strip()
    automatic = automatic.strip()
    if not automatic or marker in existing:
        return existing
    if existing:
        return f"{existing}\n\n{marker}\n{automatic}"
    return f"{marker}\n{automatic}"


def _analyze_frames(video, frame_paths: list[Path]) -> tuple[str, str]:
    api_key = os.getenv("CLOVA_STUDIO_API_KEY", "").strip()
    if not api_key:
        raise VideoEvaluationError(
            "MP4 대표 프레임 분석에는 CLOVA_STUDIO_API_KEY가 필요합니다.",
            503,
        )
    if not FRAME_PROMPT_PATH.exists():
        raise VideoEvaluationError("대표 프레임 분석 프롬프트를 찾을 수 없습니다.", 500)

    model = os.getenv("VIDEO_FRAME_MODEL", "HCX-005").strip() or "HCX-005"
    if model.upper() != "HCX-005":
        raise VideoEvaluationError(
            "이미지 입력을 지원하는 VIDEO_FRAME_MODEL=HCX-005를 사용해야 합니다.",
            500,
        )
    base_url = os.getenv(
        "CLOVA_STUDIO_BASE_URL",
        "https://clovastudio.stream.ntruss.com",
    ).rstrip("/")
    max_tokens = min(
        int(os.getenv("VIDEO_FRAME_MAX_TOKENS", "4096")),
        4096,
    )
    prompt_text = FRAME_PROMPT_PATH.read_text(encoding="utf-8").strip()
    messages = build_frame_analysis_messages(
        frame_paths,
        video.duration_seconds,
        prompt_text,
    )
    content = _request_clova_content(
        base_url,
        model,
        api_key,
        _build_chat_request_body(messages, model, max_tokens),
    )
    RAW_FRAME_RESPONSE_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_FRAME_RESPONSE_PATH.write_text(
        _strip_code_fence(content),
        encoding="utf-8",
    )
    return parse_frame_analysis_response(content)


def _speech_upload_url(invoke_url: str) -> str:
    normalized = invoke_url.rstrip("/")
    if normalized.endswith("/recognizer/upload"):
        return normalized
    return f"{normalized}/recognizer/upload"


def _recognize_speech(video_path: Path) -> str:
    invoke_url = os.getenv("CLOVA_SPEECH_INVOKE_URL", "").strip()
    secret = os.getenv("CLOVA_SPEECH_SECRET", "").strip()
    if not invoke_url or not secret:
        return ""

    params = {
        "language": os.getenv("CLOVA_SPEECH_LANGUAGE", "ko-KR").strip() or "ko-KR",
        "completion": "sync",
        "callback": "",
        "fullText": True,
    }
    try:
        with video_path.open("rb") as media:
            response = httpx.post(
                _speech_upload_url(invoke_url),
                headers={
                    "Accept": "application/json;UTF-8",
                    "X-CLOVASPEECH-API-KEY": secret,
                },
                files={
                    "media": (
                        video_path.name,
                        media,
                        "video/mp4",
                    ),
                    "params": (
                        None,
                        json.dumps(params, ensure_ascii=False),
                        "application/json",
                    ),
                },
                timeout=600.0,
            )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError, OSError) as exc:
        raise VideoEvaluationError("MP4 음성 자동 인식에 실패했습니다.") from exc

    text = payload.get("text") if isinstance(payload, dict) else None
    if isinstance(text, str) and text.strip():
        return text.strip()
    segments = payload.get("segments") if isinstance(payload, dict) else None
    if isinstance(segments, list):
        transcript = " ".join(
            str(segment.get("text", "")).strip()
            for segment in segments
            if isinstance(segment, dict) and str(segment.get("text", "")).strip()
        )
        if transcript:
            return transcript
    return ""


def enrich_video_evidence(video) -> None:
    video_path = resolve_video_path(video)
    if not (video.transcript_text or "").strip():
        transcript = _recognize_speech(video_path)
        if transcript:
            video.transcript_text = transcript

    frame_paths = find_video_frame_paths(video)
    frame_mode = os.getenv("VIDEO_FRAME_ANALYSIS", "auto").strip().lower()
    if frame_mode not in {"auto", "on", "off"}:
        raise VideoEvaluationError(
            "VIDEO_FRAME_ANALYSIS는 auto, on, off 중 하나여야 합니다.",
            500,
        )
    if frame_mode == "off" or not frame_paths:
        return
    if frame_mode == "auto" and not os.getenv("CLOVA_STUDIO_API_KEY", "").strip():
        return

    ocr_text, visual_evidence = _analyze_frames(video, frame_paths)
    video.ocr_text = _merge_automatic_evidence(
        video.ocr_text,
        AUTO_FRAME_OCR_MARKER,
        ocr_text,
    )
    video.detected_objects_text = _merge_automatic_evidence(
        video.detected_objects_text,
        AUTO_FRAME_ANALYSIS_MARKER,
        visual_evidence,
    )
