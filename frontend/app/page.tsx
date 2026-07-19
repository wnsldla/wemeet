"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import CampaignDeleteButton from "@/components/CampaignDeleteButton";
import PageHeader from "@/components/PageHeader";
import VideoUploadForm from "@/components/VideoUploadForm";
import { fetchJson } from "@/lib/api";
import type { Campaign } from "@/lib/types";


export default function DashboardPage() {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchJson<Campaign[]>("/campaigns")
      .then((data) => {
        setCampaigns(data);
        setSelectedCampaignId(data[0]?.id ?? null);
      })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "캠페인을 불러오지 못했습니다."))
      .finally(() => setLoading(false));
  }, []);

  function removeCampaign(campaignId: number) {
    setCampaigns((current) => {
      const remaining = current.filter((campaign) => campaign.id !== campaignId);
      setSelectedCampaignId((selected) => (
        selected === campaignId ? (remaining[0]?.id ?? null) : selected
      ));
      return remaining;
    });
  }

  return (
    <>
      <section className="home-hero">
        <span className="eyebrow">UGC 콘텐츠 검수</span>
        <h1>영상을 올리고<br />가이드 준수 여부를 확인하세요.</h1>
        <p>캠페인을 선택한 뒤 영상과 분석 텍스트를 입력하면 항목별 판정과 수정 사유를 확인할 수 있습니다.</p>
      </section>

      <section className="quick-upload-section">
        <div className="quick-upload-heading">
          <div>
            <span className="eyebrow">Quick upload</span>
            <h2>영상 업로드</h2>
            <p>가이드 체크리스트가 등록된 캠페인을 선택하세요.</p>
          </div>
          {campaigns.length > 0 && (
            <label className="campaign-picker">
              <span>캠페인</span>
              <select
                value={selectedCampaignId ?? ""}
                onChange={(event) => setSelectedCampaignId(Number(event.target.value))}
              >
                {campaigns.map((campaign) => (
                  <option key={campaign.id} value={campaign.id}>{campaign.name}</option>
                ))}
              </select>
            </label>
          )}
        </div>
        {loading && <div className="loading-card">캠페인을 불러오는 중…</div>}
        {error && <p className="alert alert-error" role="alert">백엔드 연결을 확인해 주세요. {error}</p>}
        {!loading && !error && campaigns.length === 0 && (
          <div className="empty-state"><h2>먼저 캠페인을 만들어 주세요</h2><p>가이드라인과 체크리스트가 있어야 영상을 평가할 수 있습니다.</p><Link className="button button-primary" href="/campaigns/new">새 캠페인 만들기</Link></div>
        )}
        {selectedCampaignId !== null && (
          <VideoUploadForm key={selectedCampaignId} campaignId={selectedCampaignId} />
        )}
      </section>

      <section className="campaign-section">
        <PageHeader eyebrow="Campaigns" title="캠페인" description="진행 중인 UGC 검수 캠페인을 선택하세요." />
        <div className="campaign-grid">
          {campaigns.map((campaign) => (
            <div className="campaign-card-wrap" key={campaign.id}>
              <Link href={`/campaigns/${campaign.id}`} className="campaign-card">
                <div className="campaign-card-top"><span className="campaign-index">#{String(campaign.id).padStart(3, "0")}</span></div>
                <h2>{campaign.name}</h2><p>{campaign.brand_name}</p>
                <div className="product-tag">평가 제품 · {campaign.product_name}</div>
                <small>{new Date(campaign.created_at).toLocaleDateString("ko-KR")}</small>
              </Link>
              <CampaignDeleteButton
                campaignId={campaign.id}
                campaignName={campaign.name}
                onDeleted={removeCampaign}
                className="campaign-card-delete"
              />
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
