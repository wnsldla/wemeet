import type { FullResult } from "@/lib/types";


const VERDICT = {
  pass: { label: "통과", tone: "pass" },
  revision_request: { label: "수정 요청", tone: "revision" },
  fail: { label: "반려", tone: "fail" },
  human_review: { label: "사람 검수 필요", tone: "review" },
} as const;


export default function ResultSummary({ result }: { result: FullResult["video_result"] }) {
  const verdict = VERDICT[result.final_verdict];
  const completion = Math.round(result.required_completion_rate * 100);
  return (
    <section className={`result-hero result-${verdict.tone}`}>
      <div className="result-verdict">
        <span className="eyebrow">최종 판정</span>
        <h2>{verdict.label}</h2>
        <p>{result.summary_text}</p>
      </div>
      <div className="score-ring" aria-label={`총점 ${result.score}점`}>
        <strong>{Math.round(result.score)}</strong><span>/ 100</span>
      </div>
      <div className="completion-card">
        <span>필수 항목 이수율</span>
        <strong>{completion}%</strong>
        <div className="progress"><span style={{ width: `${completion}%` }} /></div>
      </div>
      {result.main_rejection_reason_codes.length > 0 && (
        <div className="reason-strip"><strong>주요 사유</strong>{result.main_rejection_reason_codes.map((code) => <code key={code}>{code}</code>)}</div>
      )}
    </section>
  );
}

