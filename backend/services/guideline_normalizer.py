import re
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class NormalizedGuideline:
    item_id: str
    guideline_type: str
    group: str
    requirement_text: str
    detection_method: str
    critical_flag: bool
    score_weight: float
    pass_condition: str
    fail_condition: str

    def to_dict(self) -> dict:
        return asdict(self)


def split_guideline_text(raw_text: str) -> list[str]:
    sentences: list[str] = []
    for line in raw_text.replace("\r\n", "\n").split("\n"):
        clean_line = line.strip().lstrip("-•· ").strip()
        if not clean_line:
            continue
        parts = re.split(r"(?<=[.!?])\s+", clean_line)
        sentences.extend(part.strip() for part in parts if part.strip())
    return sentences


def _contains(text: str, words: tuple[str, ...]) -> bool:
    lowered = text.casefold().replace(" ", "")
    return any(word.casefold().replace(" ", "") in lowered for word in words)


def _classify(sentence: str) -> tuple[str, str, str, bool]:
    is_other_brand = _contains(sentence, ("타 브랜드", "타브랜드", "다른 브랜드", "경쟁사", "other_brand", "competitor"))
    is_prohibited = _contains(sentence, ("금지", "안 된다", "안된다", "하지 말", "금물", "노출되면 안"))
    is_optional = _contains(
        sentence,
        (
            "권장",
            "추천",
            "선택",
            "참고",
            "가능하면",
            "optional",
            "recommended",
            "suggested",
            "preferably",
            "works best",
        ),
    )

    if is_other_brand:
        return "dont", "other_brand_exposure", "vision_ai", True
    if is_prohibited:
        return "dont", "prohibited_expression", "multimodal_ai", True
    if _contains(sentence, ("밝은", "밝고", "자연스러운", "분위기", "톤앤매너", "tone and manner")):
        guideline_type = "extra" if is_optional else "do"
        return guideline_type, "tone_and_mood", "human_review", False
    if _contains(sentence, ("영상 길이", "초 이상", "초 이하", "초과", "미만")):
        return "do", "video_length", "rule_based", False
    if _contains(sentence, ("해시태그", "멘션", "캡션", "hashtag")) or "#" in sentence:
        return "do", "required_phrase", "rule_based", False
    if _contains(sentence, ("자막", "화면 문구", "화면문구", "온스크린", "텍스트")):
        return "do", "on_screen_text", "ocr", False
    if _contains(sentence, ("제품명", "언급", "말하다", "말해야", "발화")):
        return "do", "required_mention", "asr", False
    if _contains(sentence, ("패키지", "로고", "제품 노출", "제품이 노출", "제품을 노출")):
        return "do", "required_object_exposure", "vision_ai", False
    return "do", "specific_action_or_scene", "human_review", False


def _build_conditions(sentence: str, guideline_type: str) -> tuple[str, str]:
    if guideline_type == "dont":
        return (
            f"영상에서 다음 금지 대상이 확인되지 않음: {sentence}",
            f"영상에서 다음 금지 대상이 확인됨: {sentence}",
        )
    if guideline_type == "extra":
        return (
            f"영상에서 다음 권장 연출이 확인됨: {sentence}",
            f"다음 권장 연출이 확인되지 않지만 필수 가이드 위반은 아님: {sentence}",
        )
    return (
        f"영상에서 다음 필수 내용이 확인됨: {sentence}",
        f"영상에서 다음 필수 내용이 확인되지 않음: {sentence}",
    )


def normalize_guidelines(raw_text: str) -> list[dict]:
    counters = {"do": 0, "dont": 0, "extra": 0}
    prefixes = {"do": "DO", "dont": "DONT", "extra": "EXTRA"}
    normalized: list[dict] = []

    for sentence in split_guideline_text(raw_text):
        guideline_type, group, detection_method, critical_flag = _classify(sentence)
        pass_condition, fail_condition = _build_conditions(sentence, guideline_type)
        counters[guideline_type] += 1
        item_id = f"{prefixes[guideline_type]}_{counters[guideline_type]:03d}"
        item = NormalizedGuideline(
            item_id=item_id,
            guideline_type=guideline_type,
            group=group,
            requirement_text=sentence,
            detection_method=detection_method,
            critical_flag=critical_flag,
            score_weight=0.5 if guideline_type == "extra" else 1.0,
            pass_condition=pass_condition,
            fail_condition=fail_condition,
        )
        normalized.append(item.to_dict())

    return normalized
