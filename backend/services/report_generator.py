from services.scoring import ScoreSummary


def verdict_label(verdict: str) -> str:
    return {
        "pass": "통과",
        "revision_request": "수정 요청",
        "fail": "반려",
        "human_review": "사람 검수 필요",
    }.get(verdict, verdict)


def generate_report_text(summary: ScoreSummary) -> str:
    return f"{verdict_label(summary.final_verdict)} · {summary.score:.1f}점 · {summary.summary_text}"

