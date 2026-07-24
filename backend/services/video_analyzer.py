from services.evaluator import EvaluationOutcome
from services.video_evaluation_pipeline import run_video_evaluation


def analyze_video(
    guideline_items: list,
    video,
    campaign,
    custom_prompt_text: str = "",
) -> list[tuple[object, EvaluationOutcome]]:
    return run_video_evaluation(
        guideline_items,
        video,
        campaign,
        custom_prompt_text,
    )
