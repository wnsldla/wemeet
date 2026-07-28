"use client";

import type { FormEvent } from "react";
import { useState } from "react";
import Link from "next/link";

import { fetchJson } from "@/lib/api";
import type { FullResult, Video } from "@/lib/types";


const FRAME_RATIOS = [0.05, 0.25, 0.5, 0.75, 0.95];
// Cap the longer side so portrait videos don't produce over-tall frames that
// CLOVA rejects with "Invalid image size".
const MAX_FRAME_DIMENSION = 1280;
// Space CLOVA requests out between videos so a large batch doesn't burst past
// the rate limit (HTTP 429). The backend still retries, this just smooths it.
const BETWEEN_VIDEO_DELAY_MS = 2000;

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const VERDICT_LABEL: Record<string, string> = {
  pass: "통과",
  revision_request: "수정 요청",
  fail: "반려",
  human_review: "사람 검수 필요",
};

type ItemStage = "queued" | "uploading" | "analyzing" | "done" | "error";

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
  eventName: "loadedmetadata" | "seeked",
): Promise<void> {
  return new Promise((resolve, reject) => {
    function cleanup() {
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


function canvasToJpeg(canvas: HTMLCanvasElement): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob(
      (blob) => {
        if (blob) resolve(blob);
        else reject(new Error("대표 프레임 이미지를 만들지 못했습니다."));
      },
      "image/jpeg",
      0.82,
    );
  });
}


async function extractVideoFrames(file: File): Promise<{
  durationSeconds: number | null;
  frames: File[];
}> {
  const objectUrl = URL.createObjectURL(file);
  const video = document.createElement("video");
  video.preload = "auto";
  video.muted = true;
  video.playsInline = true;
  video.src = objectUrl;

  try {
    await waitForMediaEvent(video, "loadedmetadata");
    const durationSeconds =
      Number.isFinite(video.duration) && video.duration > 0
        ? video.duration
        : null;
    if (!durationSeconds || !video.videoWidth || !video.videoHeight) {
      return { durationSeconds, frames: [] };
    }

    const scale = Math.min(1, MAX_FRAME_DIMENSION / Math.max(video.videoWidth, video.videoHeight));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    const context = canvas.getContext("2d");
    if (!context) throw new Error("대표 프레임을 그릴 수 없습니다.");

    const frames: File[] = [];
    for (const [index, ratio] of FRAME_RATIOS.entries()) {
      const targetTime = Math.min(
        Math.max(durationSeconds * ratio, 0),
        Math.max(durationSeconds - 0.05, 0),
      );
      if (Math.abs(video.currentTime - targetTime) > 0.01) {
        video.currentTime = targetTime;
        await waitForMediaEvent(video, "seeked");
      }
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      const blob = await canvasToJpeg(canvas);
      frames.push(
        new File([blob], `frame_${String(index + 1).padStart(2, "0")}.jpg`, {
          type: "image/jpeg",
        }),
      );
    }
    return { durationSeconds, frames };
  } finally {
    video.removeAttribute("src");
    video.load();
    URL.revokeObjectURL(objectUrl);
  }
}


export default function VideoUploadForm({ campaignId }: { campaignId: number }) {
  const [files, setFiles] = useState<File[]>([]);
  const [items, setItems] = useState<UploadItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function updateItem(key: string, patch: Partial<UploadItem>) {
    setItems((current) =>
      current.map((item) => (item.key === key ? { ...item, ...patch } : item)),
    );
  }

  async function processFile(file: File, key: string) {
    updateItem(key, { stage: "uploading", message: "MP4와 대표 프레임을 업로드하는 중…" });
    const body = new FormData();
    body.append("file", file);
    try {
      const extracted = await extractVideoFrames(file);
      extracted.frames.forEach((frame) => body.append("frames", frame));
      if (extracted.durationSeconds) {
        body.append("duration_seconds", String(extracted.durationSeconds));
      }
      const video = await fetchJson<Video>(`/campaigns/${campaignId}/videos`, {
        method: "POST",
        body,
      });
      updateItem(key, {
        stage: "analyzing",
        videoId: video.id,
        message: "MP4 · JSON · 프롬프트로 평가하는 중…",
      });
      const result = await fetchJson<FullResult>(`/videos/${video.id}/analyze`, {
        method: "POST",
        body: JSON.stringify({ prompt_text: "" }),
      });
      updateItem(key, {
        stage: "done",
        verdict: result.video_result.final_verdict,
        score: result.video_result.score,
        message: result.video_result.summary_text,
      });
    } catch (caught) {
      updateItem(key, {
        stage: "error",
        message: caught instanceof Error ? caught.message : "영상을 처리하지 못했습니다.",
      });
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

    for (let index = 0; index < files.length; index += 1) {
      await processFile(files[index], newItems[index].key);
      if (index < files.length - 1) {
        await delay(BETWEEN_VIDEO_DELAY_MS);
      }
    }

    setBusy(false);
  }

  return (
    <div className="video-upload-wrap">
      <form className="form-card" onSubmit={upload}>
        <div className="section-heading">
          <h2>MP4 업로드 · 평가</h2>
        </div>
        <label className="file-drop">
          <input
            required={files.length === 0}
            type="file"
            accept="video/*"
            multiple
            onChange={(event) => setFiles(Array.from(event.target.files ?? []))}
          />
          <span className="file-icon">↑</span>
          <strong>{files.length > 0 ? `${files.length}개 영상 선택됨` : "영상 파일을 선택하세요"}</strong>
          <small>{files.length > 0 ? files.map((file) => file.name).join(", ") : "영상과 자동 추출 대표 프레임은 서버에 함께 저장됩니다."}</small>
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
                ) : item.stage === "error" ? (
                  <>
                    <span className="history-verdict verdict-fail">실패</span>
                    {item.videoId !== null && (
                      <Link className="button button-ghost button-small" href={`/videos/${item.videoId}/result`}>결과 보기</Link>
                    )}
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
