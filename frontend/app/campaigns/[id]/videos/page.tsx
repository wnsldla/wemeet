"use client";

import { useParams } from "next/navigation";

import PageHeader from "@/components/PageHeader";
import VideoUploadForm from "@/components/VideoUploadForm";


export default function VideosPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 4 · Video" title="영상 업로드 · 평가" description="영상 파일과 AI 분석 결과로 가정할 텍스트를 함께 입력하세요." backHref={`/campaigns/${id}`} backLabel="캠페인" />
      <div className="step-indicator"><span>1. 기본 정보</span><span>2. 가이드라인</span><span>3. 체크리스트</span><span className="active">4. 영상 평가</span></div>
      <VideoUploadForm campaignId={id} />
    </div>
  );
}

