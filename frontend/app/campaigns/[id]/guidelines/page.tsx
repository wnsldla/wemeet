"use client";

import { useParams } from "next/navigation";

import GuidelineInput from "@/components/GuidelineInput";
import PageHeader from "@/components/PageHeader";


export default function GuidelinesPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 2 · Guidelines" title="가이드라인 입력" description="PDF·DOCX 또는 직접 입력한 원문을 CLOVA Studio가 표준 평가 항목으로 정규화합니다." backHref={`/campaigns/${id}`} backLabel="캠페인" />
      <div className="step-indicator"><span>1. 기본 정보</span><span className="active">2. 가이드라인</span><span>3. 체크리스트</span><span>4. 영상 평가</span></div>
      <GuidelineInput campaignId={id} />
    </div>
  );
}
