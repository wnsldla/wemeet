import CampaignForm from "@/components/CampaignForm";
import PageHeader from "@/components/PageHeader";


export default function NewCampaignPage() {
  return (
    <div className="content-narrow">
      <PageHeader eyebrow="Step 1 · Campaign" title="새 캠페인 만들기" description="평가의 기준이 될 캠페인, 브랜드, 제품 정보를 입력하세요." backHref="/" backLabel="캠페인 목록" />
      <div className="step-indicator"><span className="active">1. 기본 정보</span><span>2. 가이드라인</span><span>3. 체크리스트</span><span>4. UGC 영상 컨텐츠 평가</span></div>
      <CampaignForm />
    </div>
  );
}

