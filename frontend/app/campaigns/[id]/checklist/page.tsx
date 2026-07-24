"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import ChecklistTable from "@/components/ChecklistTable";
import PageHeader from "@/components/PageHeader";
import { API_BASE_URL, fetchJson } from "@/lib/api";
import type { GuidelineItem } from "@/lib/types";


const NORMALIZATION_WARNING_KEY_PREFIX = "wemeet-normalization-warning";


export default function ChecklistPage() {
  const params = useParams<{ id: string }>();
  const id = Number(params.id);
  const [items, setItems] = useState<GuidelineItem[] | null>(null);
  const [error, setError] = useState("");
  const [normalizationWarning, setNormalizationWarning] = useState("");

  useEffect(() => {
    const warningKey = `${NORMALIZATION_WARNING_KEY_PREFIX}-${id}`;
    const savedWarning = window.sessionStorage.getItem(warningKey);
    if (savedWarning) {
      setNormalizationWarning(savedWarning);
      window.sessionStorage.removeItem(warningKey);
    }

    fetchJson<GuidelineItem[]>(`/campaigns/${id}/guidelines`)
      .then(setItems)
      .catch((caught) => setError(caught instanceof Error ? caught.message : "정규화 결과를 불러오지 못했습니다."));
  }, [id]);

  return (
    <div className="content-full">
      <PageHeader
        eyebrow="Step 3 · Normalized Guidelines"
        title="정규화 가이드라인"
        description="CLOVA가 만든 JSON 평가 항목을 확인하고 필요한 필드를 바로 수정합니다."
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
      {normalizationWarning && (
        <p className="alert alert-warning" role="status">
          {normalizationWarning} 저장된 항목이 있다면 아래에서 바로 수정할 수 있습니다.
        </p>
      )}
      {items === null ? (
        <div className="loading-card">정규화 결과를 불러오는 중...</div>
      ) : (
        <>
          {items.length > 0 && (
            <div className="csv-download-card">
              <div>
                <strong>정규화 결과 다운로드</strong>
                <p>현재 화면에서 수정해 저장한 최신 가이드라인을 JSON 또는 CSV로 내려받습니다.</p>
              </div>
              <div className="csv-download-actions">
                <a className="debug-download-link" href={`${API_BASE_URL}/campaigns/${id}/guidelines.json`} download>
                  결과 JSON 다운로드
                </a>
                <a className="debug-download-link secondary" href={`${API_BASE_URL}/campaigns/${id}/guidelines.csv`} download>
                  CSV도 다운로드
                </a>
              </div>
            </div>
          )}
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
