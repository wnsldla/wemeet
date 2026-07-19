from services.evaluator import EvaluationOutcome, evaluate_item


def analyze_video(guideline_items: list, video, campaign) -> list[tuple[object, EvaluationOutcome]]:
    return [(item, evaluate_item(item, video, campaign)) for item in guideline_items]

