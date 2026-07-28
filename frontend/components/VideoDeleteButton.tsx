"use client";

import { useState } from "react";

import { fetchJson } from "@/lib/api";


type Props = {
  videoId: number;
  filename: string;
  onDeleted?: (videoId: number) => void;
};


export default function VideoDeleteButton({ videoId, filename, onDeleted }: Props) {
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");

  async function deleteVideo() {
    const confirmed = window.confirm(
      `“${filename}” 영상을 삭제할까요?\n영상 파일과 평가 결과가 함께 삭제됩니다.`,
    );
    if (!confirmed) return;

    setDeleting(true);
    setError("");
    try {
      await fetchJson<void>(`/videos/${videoId}`, { method: "DELETE" });
      onDeleted?.(videoId);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "영상을 삭제하지 못했습니다.");
      setDeleting(false);
    }
  }

  return (
    <div className="video-delete-control">
      <button
        className="button button-danger button-small"
        type="button"
        onClick={deleteVideo}
        disabled={deleting}
        aria-label={`${filename} 영상 삭제`}
      >
        {deleting ? "삭제 중…" : "삭제"}
      </button>
      {error && <span className="delete-error" role="alert">{error}</span>}
    </div>
  );
}
