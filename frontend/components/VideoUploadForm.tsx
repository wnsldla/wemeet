"use client";

import type { FormEvent } from "react";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { fetchJson } from "@/lib/api";
import type { FullResult, Video } from "@/lib/types";


// Space CLOVA requests out between videos so a large batch doesn't burst past
// the rate limit (HTTP 429). The backend still retries, this just smooths it.
const BETWEEN_VIDEO_DELAY_MS = 2000;
const VIDEO_METADATA_TIMEOUT_MS = 5000;

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const VERDICT_LABEL: Record<string, string> = {
  pass: "통과",
  revision_request: "수정 요청",
  fail: "반려",
  human_review: "사람 검수 필요",
};

type ItemStage =
  | "queued"
  | "uploading"
  | "analyzing"
  | "done"
  | "failed"
  | "error";

type UploadItem = {
  key: string;
  filename: string;
  stage: ItemStage;
  videoId: number | null;
  verdict: string | null;
  score: number | null;
  message: string;
};


function waitForMediaEvent(
  video: HTMLVideoElement,
  eventName: "loadedmetadata",
): Promise<void> {
  return new Promise((resolve, reject) => {
    const timeoutId = window.setTimeout(() => {
      cleanup();
      reject(new Error("브라우저 영상 정보 판독 시간이 초과되었습니다."));
    }, VIDEO_METADATA_TIMEOUT_MS);

    function cleanup() {
      window.clearTimeout(timeoutId);
      video.removeEventListener(eventName, handleSuccess);
      video.removeEventListener("error", handleError);
    }
    function handleSuccess() {
      cleanup();
      resolve();
    }
    function handleError() {
      cleanup();
      reject(new Error("브라우저에서 MP4를 읽지 못했습니다."));
    }
    video.addEventListener(eventName, handleSuccess, { once: true });
    video.addEventListener("error", handleError, { once: true });
  });
}


async function readVideoDuration(file: File): Promise<number | null> {
  const objectUrl = URL.createObjectURL(file);
  const video = document.createElement("video");
  video.preload = "metadata";
  video.muted = true;
  video.playsInline = true;

  try {
    const metadataReady = waitForMediaEvent(video, "loadedmetadata");
    video.src = objectUrl;
    video.load();
    await metadataReady;
    return (
      Number.isFinite(video.duration) && video.duration > 0
        ? video.duration
        : null
    );
  } catch {
    // Browser metadata is advisory only. The server performs the authoritative
    // MP4/container/duration validation, so a browser codec mismatch must not
    // block an otherwise valid upload.
    return null;
  } finally {
    video.pause();
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(objectUrl);
  }
}


export default function VideoUploadForm({ campaignId }: { campaignId: number }) {
  const router = useRouter();
  const [files, setFiles] = useState<File[]>([]);
  const [items, setItems] = useState<UploadItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function updateItem(key: string, patch: Partial<UploadItem>) {
    setItems((current) =>
      current.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
  }

  async function processFile(file: File, key: string): Promise<number | null> {
    updateItem(key, { stage: "uploading", message: "MP4를 업로드하는 중…" });
    const body = new FormData();
    body.append("file", file);
    try {
      const detectedDuration = await readVideoDuration(file);
      if (detectedDuration) {
        body.append("duration_seconds", String(detectedDuration));
      }
      const video = await fetchJson<Video>(`/campaigns/${campaignId}/videos`, {
        method: "POST",
        body,
      });
      updateItem(key, {
        stage: "analyzing",
        videoId: video.id,
        message: "장면 프레임 추출 · 시각 분석 · 최종 평가 중…",
      });
      const result = await fetchJson<FullResult>(`/videos/${video.id}/analyze`, {
        method: "POST",
        body: JSON.stringify({ prompt_text: "" }),
      });
      const evaluationFailed =
        result.video_result.evaluation_status === "failed";
      updateItem(key, {
        stage: evaluationFailed ? "failed" : "done",
        videoId: result.video_result.video_id,
        verdict: result.video_result.final_verdict,
        score: result.video_result.score,
        message: evaluationFailed
          ? result.video_result.evaluation_error ??
            result.video_result.summary_text
          : result.video_result.summary_text,
      });
      return result.video_result.video_id;
    } catch (caught) {
      updateItem(key, {
        stage: "error",
        videoId: null,
        message: caught instanceof Error ? caught.message : "영상을 처리하지 못했습니다.",
      });
      return null;
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (files.length === 0) return;
    setBusy(true);
    setError("");

    const newItems: UploadItem[] = files.map((file, index) => ({
      key: `${Date.now()}-${index}-${file.name}`,
      filename: file.name,
      stage: "queued",
      videoId: null,
      verdict: null,
      score: null,
      message: "대기 중…",
    }));
    setItems((current) => [...newItems, ...current]);
    setFiles([]);

    let singleResultVideoId: number | null = null;
    for (let index = 0; index < files.length; index += 1) {
      const resultVideoId = await processFile(files[index], newItems[index].key);
      if (files.length === 1) {
        singleResultVideoId = resultVideoId;
      }
      if (index < files.length - 1) {
        await delay(BETWEEN_VIDEO_DELAY_MS);
      }
    }

    setBusy(false);
    if (singleResultVideoId !== null) {
      router.push(`/videos/${singleResultVideoId}/result`);
    }
  }

  return (
    <div className="video-upload-wrap">
      <form className="form-card" onSubmit={upload}>
        <div className="section-heading">
          <h2>MP4 업로드 · 평가</h2>
          <p>서버가 장면 전환 지점과 일정 간격 프레임을 추출해 영상 전체를 평가합니다.</p>
        </div>
        <label className="file-drop">
          <input
            required={files.length === 0}
            type="file"
            accept=".mp4,video/mp4"
            multiple
            onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
          />
          <span className="file-icon">↑</span>
          <strong>{files.length > 0 ? `${files.length}개 영상 선택됨` : "영상 파일을 선택하세요"}</strong>
          <small>{files.length > 0 ? files.map((file) => file.name).join(", ") : "MP4를 올리면 FFmpeg가 전체 구간 프레임을 만들고 HCX-005가 5장씩 분석합니다."}</small>
        </label>
        {error && <p className="alert alert-error" role="alert">{error}</p>}
        <div className="form-actions">
          <button className="button button-primary" disabled={files.length === 0 || busy} type="submit">
            {busy ? "업로드 · 평가 중…" : "영상 업로드 · 평가"}
          </button>
        </div>
      </form>

      {items.length > 0 && (
        <div className="upload-progress-list">
          {items.map((item) => (
            <div className={`upload-progress-item stage-${item.stage}`} key={item.key}>
              <div className="upload-progress-file">
                <strong>{item.filename}</strong>
                <small>{item.message}</small>
              </div>
              <div className="upload-progress-status">
                {item.stage === "done" && item.verdict ? (
                  <>
                    <span className={`history-verdict verdict-${item.verdict}`}>{VERDICT_LABEL[item.verdict] ?? item.verdict}</span>
                    <strong>{Math.round(item.score ?? 0)}점</strong>
                    {item.videoId !== null && (
                      <Link className="button button-ghost button-small" href={`/videos/${item.videoId}/result`}>결과 보기</Link>
                    )}
                  </>
                ) : item.stage === "failed" ? (
                  <>
                    <span className="history-verdict verdict-human_review">자동 평가 실패 · 사람 검수 필요</span>
                    {item.videoId !== null && (
                      <Link className="button button-ghost button-small" href={`/videos/${item.videoId}/result`}>실패 결과 보기</Link>
                    )}
                  </>
                ) : item.stage === "error" ? (
                  <>
                    <span className="history-verdict verdict-fail">요청 실패</span>
                  </>
                ) : (
                  <span className="history-verdict verdict-pending">
                    {item.stage === "uploading" ? "업로드 중" : item.stage === "analyzing" ? "평가 중" : "대기 중"}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
