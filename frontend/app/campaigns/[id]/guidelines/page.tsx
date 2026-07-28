"use client";

import { useParams } from "next/navigation";

import GuidelineInput from "@/components/GuidelineInput";
import PageHeader from "@/components/PageHeader";


export default function GuidelinesPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 2 · Guidelines" title="가이드라인 입력" description="가이드라인을 파일 혹은 텍스트로 입력해주세요." backHref={`/campaigns/${id}`} backLabel="캠페인" />
      <div className="step-indicator"><span>1. 기본 정보</span><span className="active">2. 가이드라인</span><span>3. 체크리스트</span><span>4. UGC 영상 컨텐츠 평가</span></div>
      <GuidelineInput campaignId={id} />
    </div>
  );
}
