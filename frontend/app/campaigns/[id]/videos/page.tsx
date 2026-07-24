"use client";

import { useParams } from "next/navigation";

import PageHeader from "@/components/PageHeader";
import VideoUploadForm from "@/components/VideoUploadForm";


export default function VideosPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 4 · Video" title="MP4 · JSON · 프롬프트 평가" description="MP4에서 대표 프레임과 음성 증거를 추출하고, 정규화 JSON 및 캠페인 프롬프트와 결합해 항목별 판정 근거를 생성합니다." backHref={`/campaigns/${id}`} backLabel="캠페인" />
      <div className="step-indicator"><span>1. 기본 정보</span><span>2. 가이드라인</span><span>3. 체크리스트</span><span className="active">4. 영상 평가</span></div>
      <VideoUploadForm campaignId={id} />
    </div>
  );
}
