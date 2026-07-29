import re
from dataclasses import dataclass


@dataclass(frozen=True)
class EvaluationOutcome:
    status: str
    is_approved: bool
    score_awarded: float
    evidence_text: str
    rejection_reason_code: str | None
    needs_human_review: bool
    confidence: float


def _normalized(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").casefold()).strip()


def _quoted_phrases(text: str) -> list[str]:
    patterns = [r"['\"]([^'\"]+)['\"]", r"[‘’]([^‘’]+)[‘’]", r"[“”]([^“”]+)[“”]"]
    phrases: list[str] = []
    for pattern in patterns:
        phrases.extend(match.strip() for match in re.findall(pattern, text) if match.strip())
    return phrases


def _hashtags(text: str) -> list[str]:
    return re.findall(r"#[0-9A-Za-z가-힣_]+", text)


def _success(item, evidence: str, confidence: float = 0.9) -> EvaluationOutcome:
    return EvaluationOutcome("PASS", True, float(item.score_weight), evidence, None, False, confidence)


def _failure(item, evidence: str, reason: str, confidence: float = 0.85) -> EvaluationOutcome:
    return EvaluationOutcome("FAIL", False, 0.0, evidence, reason, False, confidence)


def _review(evidence: str) -> EvaluationOutcome:
    return EvaluationOutcome(
        "HUMAN_REVIEW", False, 0.0, evidence, "HUMAN_REVIEW_REQUIRED", True, 0.35
    )


def _target_keywords(item, campaign) -> list[str]:
    quoted = _quoted_phrases(item.requirement_text)
    if quoted:
        return quoted
    hashtags = _hashtags(item.requirement_text)
    if hashtags:
        return hashtags
    if item.group == "required_object_exposure":
        object_terms = [term for term in ("패키지", "로고") if term in item.requirement_text]
        if object_terms:
            return object_terms
    return [
        str(name).strip()
        for name in (getattr(campaign, "product_names", None) or [])
        if str(name).strip()
    ]


def _evaluate_length(item, video) -> EvaluationOutcome:
    if video.duration_seconds is None:
        return _failure(item, "영상 길이가 입력되지 않았습니다.", "INVALID_VIDEO_LENGTH", 0.95)

    requirement = item.requirement_text
    duration = float(video.duration_seconds)
    range_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:~|-|부터)\s*(\d+(?:\.\d+)?)\s*초", requirement)
    if range_match:
        lower, upper = map(float, range_match.groups())
        passed = lower <= duration <= upper
        condition = f"{lower:g}~{upper:g}초"
    else:
        constraints = re.findall(r"(\d+(?:\.\d+)?)\s*초\s*(이상|이하|초과|미만)", requirement)
        if not constraints:
            return _review("영상 길이 기준의 숫자 조건을 자동으로 해석할 수 없습니다.")
        checks = []
        for raw_value, operator in constraints:
            value = float(raw_value)
            checks.append(
                duration >= value if operator == "이상" else
                duration <= value if operator == "이하" else
                duration > value if operator == "초과" else
                duration < value
            )
        passed = all(checks)
        condition = ", ".join(f"{value}초 {operator}" for value, operator in constraints)

    evidence = f"입력된 영상 길이 {duration:g}초를 기준({condition})과 비교했습니다."
    return _success(item, evidence, 0.98) if passed else _failure(
        item, evidence, "INVALID_VIDEO_LENGTH", 0.98
    )


# Which extracted evidence field each group is judged against, its failure code,
# and whether an empty field means "cannot judge" rather than "absent".
EVIDENCE_SOURCE_BY_GROUP = {
    "required_mention": ("transcript_text", "MISSING_REQUIRED_MENTION", True),
    "on_screen_text": ("ocr_text", "MISSING_ON_SCREEN_TEXT", True),
    "audio_track": ("transcript_text", "INVALID_AUDIO_TRACK", True),
    "required_object_exposure": (
        "detected_objects_text",
        "MISSING_REQUIRED_OBJECT_EXPOSURE",
        True,
    ),
    "required_phrase": ("caption_text", "MISSING_REQUIRED_PHRASE", False),
}


def evaluate_item(item, video, campaign) -> EvaluationOutcome:
    group = item.group
    requirement = item.requirement_text

    if group == "tone_and_mood":
        return _review(f"'{requirement}' 항목은 MVP의 텍스트 규칙만으로 판단할 수 없어 사람 검수가 필요합니다.")

    if group == "video_length":
        return _evaluate_length(item, video)

    if group == "other_brand_exposure":
        source = _normalized(video.detected_objects_text)
        if not source:
            return _review(
                "타 브랜드 노출 여부를 판단할 시각 분석 증거가 없습니다."
            )
        indicators = ("competitor", "other_brand", "other brand", "타브랜드", "타 브랜드", "경쟁사", "다른 브랜드")
        found = next((word for word in indicators if _normalized(word) in source), None)
        if found:
            return _failure(
                item,
                f"detected_objects_text에서 타 브랜드 의심 표현 '{found}'이 발견되었습니다.",
                "OTHER_BRAND_EXPOSURE",
                0.95,
            )
        return _success(item, "detected_objects_text에서 타 브랜드 노출 의심 표현이 발견되지 않았습니다.", 0.85)

    if group == "prohibited_expression":
        source = _normalized(" ".join((video.caption_text, video.transcript_text, video.ocr_text)))
        targets = _quoted_phrases(requirement)
        if not targets:
            targets = [word for word in ("욕설", "비속어") if word in requirement]
        if not targets:
            return _review("금지 대상 표현을 요구사항에서 구체적으로 추출할 수 없습니다.")
        if not source:
            return _review(
                "금지 표현 포함 여부를 판단할 자막, 음성 전사 또는 OCR 증거가 없습니다."
            )
        found = next((target for target in targets if _normalized(target) in source), None)
        if found:
            return _failure(item, f"입력 텍스트에서 금지 표현 '{found}'이 발견되었습니다.", "PROHIBITED_EXPRESSION", 0.9)
        return _success(item, f"입력 텍스트에서 금지 표현({', '.join(targets)})이 발견되지 않았습니다.", 0.85)

    evidence_source = EVIDENCE_SOURCE_BY_GROUP.get(group)
    if evidence_source is None:
        return _review(
            f"'{group}' 항목은 MVP의 텍스트 규칙만으로 판단할 수 없어 사람 검수가 필요합니다."
        )

    targets = _target_keywords(item, campaign)
    if not targets:
        return _review("평가에 사용할 핵심 키워드를 추출할 수 없습니다.")

    source_name, reason, requires_evidence = evidence_source
    source = _normalized(getattr(video, source_name, ""))

    if requires_evidence and not source:
        return _review(
            f"{source_name}가 비어 있어 필수 요구사항의 충족 여부를 판단할 수 없습니다."
        )

    found = next((target for target in targets if _normalized(target) in source), None)
    if found:
        return _success(item, f"{source_name}에서 필수 키워드 '{found}'이 발견되었습니다.")
    return _failure(
        item,
        f"{source_name}에서 필수 키워드({', '.join(targets)})를 찾지 못했습니다.",
        reason,
    )
