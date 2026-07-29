"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import CampaignDeleteButton from "@/components/CampaignDeleteButton";
import VideoDeleteButton from "@/components/VideoDeleteButton";
import PageHeader from "@/components/PageHeader";
import { fetchJson } from "@/lib/api";
import type { Campaign, CampaignVideoHistory } from "@/lib/types";


const VERDICT_LABEL = {
  pass: "통과",
  revision_request: "수정 요청",
  fail: "반려",
  human_review: "사람 검수 필요",
} as const;


export default function CampaignDetailPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [videoHistory, setVideoHistory] = useState<CampaignVideoHistory[] | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState(false);
  const [editForm, setEditForm] = useState({
    name: "",
    brand_name: "",
    product_name: "",
    creator_native_language: "",
    official_event_name: "",
  });
  const [savingEdit, setSavingEdit] = useState(false);
  const [editError, setEditError] = useState("");

  useEffect(() => {
    if (Number.isNaN(id)) return;
    Promise.all([
      fetchJson<Campaign>(`/campaigns/${id}`),
      fetchJson<CampaignVideoHistory[]>(`/campaigns/${id}/video-history`),
    ])
      .then(([campaignData, historyData]) => {
        setCampaign(campaignData);
        setVideoHistory(historyData);
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "캠페인을 불러오지 못했습니다."));
  }, [id]);

  function startEditing() {
    if (!campaign) return;
    setEditForm({
      name: campaign.name,
      brand_name: campaign.brand_name,
      product_name: campaign.product_name,
      creator_native_language: campaign.creator_native_language,
      official_event_name: campaign.official_event_name,
    });
    setEditError("");
    setEditing(true);
  }

  async function saveEditing() {
    setSavingEdit(true);
    setEditError("");
    try {
      const updated = await fetchJson<Campaign>(`/campaigns/${id}`, {
        method: "PUT",
        body: JSON.stringify(editForm),
      });
      setCampaign(updated);
      setEditing(false);
    } catch (caught) {
      setEditError(caught instanceof Error ? caught.message : "캠페인을 수정하지 못했습니다.");
    } finally {
      setSavingEdit(false);
    }
  }

  function handleVideoDeleted(videoId: number) {
    setVideoHistory((current) =>
      current ? current.filter((video) => video.id !== videoId) : current,
    );
  }

  if (error) return <p className="alert alert-error">{error}</p>;
  if (!campaign) return <div className="loading-card">캠페인을 불러오는 중…</div>;

  return (
    <div className="content-wide">
      <PageHeader eyebrow={`Campaign #${campaign.id}`} title={campaign.name} description="가이드라인 등록부터 영상 평가까지 순서대로 진행하세요." backHref="/" backLabel="캠페인 목록" />
      {editing ? (
        <section className="form-card campaign-edit-card">
          <div className="form-grid">
            <label className="field field-wide">
              <span>캠페인명</span>
              <input
                required
                value={editForm.name}
                onChange={(event) => setEditForm({ ...editForm, name: event.target.value })}
              />
            </label>
            <label className="field">
              <span>브랜드명</span>
              <input
                required
                value={editForm.brand_name}
                onChange={(event) => setEditForm({ ...editForm, brand_name: event.target.value })}
              />
            </label>
            <label className="field">
              <span>제품명</span>
              <input
                required
                value={editForm.product_name}
                onChange={(event) => setEditForm({ ...editForm, product_name: event.target.value })}
              />
            </label>
            <label className="field">
              <span>크리에이터 모국어 (선택)</span>
              <input
                placeholder="예: 스페인어"
                value={editForm.creator_native_language}
                onChange={(event) => setEditForm({ ...editForm, creator_native_language: event.target.value })}
              />
            </label>
            <label className="field">
              <span>공식 행사명 (선택)</span>
              <input
                placeholder="예: Seoul Seafood Festival 2026"
                value={editForm.official_event_name}
                onChange={(event) => setEditForm({ ...editForm, official_event_name: event.target.value })}
              />
            </label>
          </div>
          {editError && <p className="alert alert-error" role="alert">{editError}</p>}
          <div className="form-actions campaign-edit-actions">
            <button className="button button-ghost" type="button" onClick={() => setEditing(false)} disabled={savingEdit}>취소</button>
            <button className="button button-primary" type="button" onClick={saveEditing} disabled={savingEdit || !editForm.name || !editForm.brand_name || !editForm.product_name}>
              {savingEdit ? "저장 중…" : "기본 정보 저장"}
            </button>
          </div>
        </section>
      ) : (
        <section className="campaign-overview">
          <div><span>브랜드</span><strong>{campaign.brand_name}</strong></div>
          <div><span>평가 제품</span><strong>{campaign.product_name}</strong></div>
          <div><span>크리에이터 모국어</span><strong>{campaign.creator_native_language || "미입력"}</strong></div>
          <div><span>공식 행사명</span><strong>{campaign.official_event_name || "미입력"}</strong></div>
          <div><span>생성일</span><strong>{new Date(campaign.created_at).toLocaleDateString("ko-KR")}</strong></div>
        </section>
      )}
      <div className="campaign-management">
        {!editing && (
          <button className="button button-ghost button-small" type="button" onClick={startEditing}>기본 정보 수정</button>
        )}
        <CampaignDeleteButton
          campaignId={campaign.id}
          campaignName={campaign.name}
          redirectTo="/"
        />
      </div>
      <section className="action-grid">
        <Link href={`/campaigns/${id}/guidelines`} className="action-card"><span className="action-number">01</span><div><h2>가이드라인 입력</h2><p>브랜드 원문을 평가 가능한 문장으로 분류합니다.</p></div><span className="action-arrow">→</span></Link>
        <Link href={`/campaigns/${id}/checklist`} className="action-card"><span className="action-number">02</span><div><h2>체크리스트 확인</h2><p>유형, 판정 방식, 중요도와 배점을 검토합니다.</p></div><span className="action-arrow">→</span></Link>
        <Link href={`/campaigns/${id}/videos`} className="action-card action-card-accent"><span className="action-number">03</span><div><h2>영상 업로드 · 평가</h2><p>영상과 임시 분석 텍스트로 적합도를 계산합니다.</p></div><span className="action-arrow">→</span></Link>
      </section>
      <section className="video-history-section">
        <div className="video-history-heading">
          <div>
            <span className="eyebrow">Evaluation history</span>
            <h2>영상별 평가 이력</h2>
            <p>이 캠페인에서 업로드하고 평가한 영상을 다시 확인할 수 있습니다.</p>
          </div>
          <Link className="button button-ghost button-small" href={`/campaigns/${id}/videos`}>새 영상 평가</Link>
        </div>
        {videoHistory === null ? (
          <div className="loading-card">영상 이력을 불러오는 중…</div>
        ) : videoHistory.length === 0 ? (
          <div className="empty-state compact-empty"><h3>아직 평가한 영상이 없습니다</h3><p>첫 영상을 업로드하고 평가를 시작해 보세요.</p></div>
        ) : (
          <div className="video-history-list">
            {videoHistory.map((video) => {
              const content = (
                <>
                  <div className="history-file">
                    <span className="history-video-id">VIDEO #{String(video.id).padStart(3, "0")}</span>
                    <h3>{video.filename}</h3>
                    <small>{new Date(video.created_at).toLocaleString("ko-KR")}{video.duration_seconds !== null ? ` · ${video.duration_seconds}초` : ""}</small>
                  </div>
                  <div className="history-result">
                    {video.analyzed && video.final_verdict ? (
                      <>
                        <span className={`history-verdict verdict-${video.final_verdict}`}>{VERDICT_LABEL[video.final_verdict]}</span>
                        <strong>{Math.round(video.score ?? 0)}점</strong>
                      </>
                    ) : (
                      <span className="history-verdict verdict-pending">평가 전</span>
                    )}
                  </div>
                  <span className="history-arrow" aria-hidden="true">{video.analyzed ? "→" : ""}</span>
                </>
              );
              return (
                <div className="video-history-row" key={video.id}>
                  {video.analyzed ? (
                    <Link className="video-history-item" href={`/videos/${video.id}/result`}>{content}</Link>
                  ) : (
                    <div className="video-history-item history-pending">{content}</div>
                  )}
                  <VideoDeleteButton
                    videoId={video.id}
                    filename={video.filename}
                    onDeleted={handleVideoDeleted}
                  />
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
