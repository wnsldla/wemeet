"use client";

import { useParams } from "next/navigation";

import PageHeader from "@/components/PageHeader";
import VideoUploadForm from "@/components/VideoUploadForm";


export default function VideosPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 4 · Video" title="UGC 영상 컨텐츠 평가" backHref={`/campaigns/${id}`} backLabel="캠페인" />
      <div className="step-indicator"><span>1. 기본 정보</span><span>2. 가이드라인</span><span>3. 체크리스트</span><span className="active">4. UGC 영상 컨텐츠 평가</span></div>
      <VideoUploadForm campaignId={id} />
    </div>
  );
}
