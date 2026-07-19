"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import ItemResultTable from "@/components/ItemResultTable";
import PageHeader from "@/components/PageHeader";
import ResultSummary from "@/components/ResultSummary";
import { fetchJson } from "@/lib/api";
import type { FullResult, Video } from "@/lib/types";


export default function ResultPage() {
  const params = useParams<{ videoId: string }>();
  const videoId = Number(params.videoId);
  const [result, setResult] = useState<FullResult | null>(null);
  const [video, setVideo] = useState<Video | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([
      fetchJson<FullResult>(`/videos/${videoId}/result`),
      fetchJson<Video>(`/videos/${videoId}`),
    ]).then(([resultData, videoData]) => { setResult(resultData); setVideo(videoData); })
      .catch((caught) => setError(caught instanceof Error ? caught.message : "결과를 불러오지 못했습니다."));
  }, [videoId]);

  if (error) return <div className="content-narrow"><p className="alert alert-error">{error}</p><Link className="button button-ghost" href="/">캠페인 목록</Link></div>;
  if (!result || !video) return <div className="loading-card">평가 결과를 불러오는 중…</div>;

  return (
    <div className="content-wide">
      <PageHeader eyebrow={`Result · Video #${videoId}`} title="평가 결과" description={`${video.filename}의 체크리스트별 판정 결과입니다.`} backHref={`/campaigns/${video.campaign_id}`} backLabel="캠페인" />
      <ResultSummary result={result.video_result} />
      <section className="result-section">
        <div className="section-heading"><span className="eyebrow">Item details</span><h2>항목별 평가</h2><p>각 판정의 근거와 미통과 사유 코드를 확인하세요.</p></div>
        <ItemResultTable items={result.item_results} />
      </section>
      <div className="bottom-actions"><Link className="button button-ghost" href={`/campaigns/${video.campaign_id}/checklist`}>체크리스트 보기</Link><Link className="button button-primary" href={`/campaigns/${video.campaign_id}/videos`}>다른 영상 평가</Link></div>
    </div>
  );
}

