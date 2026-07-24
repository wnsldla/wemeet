"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import ChecklistTable from "@/components/ChecklistTable";
import PageHeader from "@/components/PageHeader";
import { API_BASE_URL, fetchJson } from "@/lib/api";
import type { GuidelineItem } from "@/lib/types";


export default function ChecklistPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const [items, setItems] = useState<GuidelineItem[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetchJson<GuidelineItem[]>(`/campaigns/${id}/guidelines`)
      .then(setItems)
      .catch((caught) => setError(caught instanceof Error ? caught.message : "정규화 결과를 불러오지 못했습니다."));
  }, [id]);

  return (
    <div className="content-full">
      <PageHeader
        eyebrow="Step 3 · Normalized Guidelines"
        title="정규화 가이드라인"
        description="문서에서 추출된 평가 항목을 한눈에 확인하고 필요한 칸만 바로 수정합니다."
        backHref={`/campaigns/${id}`}
        backLabel="캠페인으로"
      />
      <div className="step-indicator">
        <span>1. 기본 정보</span>
        <span>2. 가이드라인</span>
        <span className="active">3. 정규화 결과</span>
        <span>4. 영상 평가</span>
      </div>

      {error && <p className="alert alert-error">{error}</p>}
      {items === null ? (
        <div className="loading-card">정규화 결과를 불러오는 중...</div>
      ) : (
        <>
          <div className="csv-download-card">
            <div>
              <strong>CLOVA CSV 원본</strong>
              <p>방금 PDF/DOCX 정규화에 사용된 최신 CLOVA 응답을 그대로 내려받을 수 있습니다.</p>
            </div>
            <div className="csv-download-actions">
              <a className="debug-download-link" href={`${API_BASE_URL}/guidelines/latest-clova-response`} download>
                원본 CSV 다운로드
              </a>
              <a className="debug-download-link secondary" href={`${API_BASE_URL}/guidelines/latest-clova-repair-response`} download>
                재수정 응답 다운로드
              </a>
            </div>
          </div>
          <ChecklistTable initialItems={items} />
        </>
      )}

      <div className="bottom-actions">
        <Link className="button button-ghost" href={`/campaigns/${id}/guidelines`}>가이드 다시 입력</Link>
        <Link className="button button-primary" href={`/campaigns/${id}/videos`}>영상 평가로 계속</Link>
      </div>
    </div>
  );
}
