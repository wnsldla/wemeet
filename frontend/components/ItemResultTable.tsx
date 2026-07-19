import type { ItemResult } from "@/lib/types";


const STATUS_LABEL = { PASS: "통과", FAIL: "미통과", HUMAN_REVIEW: "사람 검수" };


export default function ItemResultTable({ items }: { items: ItemResult[] }) {
  return (
    <div className="result-list">
      {items.map((item) => (
        <article className={`result-item status-${item.status.toLowerCase()}`} key={item.id}>
          <div className="result-item-top">
            <div><span className="item-id">{item.item_id}</span><span className="item-group">{item.group}</span></div>
            <span className="status-badge">{STATUS_LABEL[item.status]}</span>
          </div>
          <h3>{item.requirement_text}</h3>
          <div className="evidence"><span>판단 근거</span><p>{item.evidence_text}</p></div>
          <div className="result-meta">
            <span>획득 점수 <strong>{Number(item.score_awarded.toFixed(2))}</strong></span>
            <span>확신도 <strong>{Math.round(item.confidence * 100)}%</strong></span>
            {item.rejection_reason_code && <code>{item.rejection_reason_code}</code>}
            {item.needs_human_review && <strong className="review-needed">사람 확인 필요</strong>}
          </div>
        </article>
      ))}
    </div>
  );
}
