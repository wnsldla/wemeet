"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";

import { fetchJson } from "@/lib/api";


type Props = {
  campaignId: number;
  campaignName: string;
  onDeleted?: (campaignId: number) => void;
  redirectTo?: string;
  className?: string;
};


export default function CampaignDeleteButton({
  campaignId,
  campaignName,
  onDeleted,
  redirectTo,
  className = "",
}: Props) {
  const router = useRouter();
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  async function deleteCampaign() {
    const confirmed = window.confirm(
      `“${campaignName}” 캠페인을 삭제할까요?\n가이드라인, 체크리스트, 영상과 평가 결과도 함께 삭제됩니다.`,
    );
    if (!confirmed) return;

    setDeleting(true);
    setError("");
    try {
      await fetchJson<void>(`/campaigns/${campaignId}`, { method: "DELETE" });
      onDeleted?.(campaignId);
      if (redirectTo) router.push(redirectTo);
      router.refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "캠페인을 삭제하지 못했습니다.");
      setDeleting(false);
    }
  }

  return (
    <div className={`campaign-delete-control ${className}`.trim()}>
      <button
        className="button button-danger button-small"
        type="button"
        onClick={deleteCampaign}
        disabled={deleting}
        aria-label={`${campaignName} 캠페인 삭제`}
      >
        {deleting ? "삭제 중…" : "삭제"}
      </button>
      {error && <span className="delete-error" role="alert">{error}</span>}
    </div>
  );
}
