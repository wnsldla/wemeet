"use client";

import type { FormEvent } from "react";
import { useState } from "react";
import { useRouter } from "next/navigation";

import { fetchJson } from "@/lib/api";
import type { FullResult, Video } from "@/lib/types";


const FRAME_RATIOS = [0.05, 0.25, 0.5, 0.75, 0.95];
const MAX_FRAME_WIDTH = 1280;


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

    const scale = Math.min(1, MAX_FRAME_WIDTH / video.videoWidth);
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
  const router = useRouter();
  const [file, setFile] = useState<File | null>(null);
  const [fields, setFields] = useState({
    duration_seconds: "",
    caption_text: "",
    transcript_text: "",
    ocr_text: "",
    detected_objects_text: "",
  });
  const [evaluationPrompt, setEvaluationPrompt] = useState("");
  const [uploaded, setUploaded] = useState<Video | null>(null);
  const [autoFrameCount, setAutoFrameCount] = useState(0);
  const [busy, setBusy] = useState<"upload" | "analyze" | null>(null);
  const [error, setError] = useState("");

  function loadSample() {
    setFields({
      duration_seconds: "34",
      caption_text: "오늘 사용한 선크림 후기입니다. #carrotsbeauty",
      transcript_text: "오늘은 이 선크림을 직접 사용해봤습니다.",
      ocr_text: "촉촉한 데일리 선크림",
      detected_objects_text: "선크림, 제품 패키지",
    });
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) return;
    setBusy("upload");
    setError("");
    const body = new FormData();
    body.append("file", file);
    try {
      const extracted = await extractVideoFrames(file);
      extracted.frames.forEach((frame) => body.append("frames", frame));
      setAutoFrameCount(extracted.frames.length);
      const uploadFields = {
        ...fields,
        duration_seconds:
          fields.duration_seconds
          || (extracted.durationSeconds ? String(extracted.durationSeconds) : ""),
      };
      Object.entries(uploadFields).forEach(([key, value]) => {
        if (value) body.append(key, value);
      });
      const video = await fetchJson<Video>(`/campaigns/${campaignId}/videos`, { method: "POST", body });
      setUploaded(video);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "영상을 업로드하지 못했습니다.");
    } finally {
      setBusy(null);
    }
  }

  async function analyze() {
    if (!uploaded) return;
    setBusy("analyze");
    setError("");
    try {
      await fetchJson<FullResult>(`/videos/${uploaded.id}/analyze`, {
        method: "POST",
        body: JSON.stringify({ prompt_text: evaluationPrompt.trim() }),
      });
      router.push(`/videos/${uploaded.id}/result`);
    } catch (caught) {
      const message =
        caught instanceof Error ? caught.message : "분석을 실행하지 못했습니다.";
      window.sessionStorage.setItem(
        `video-evaluation-error:${uploaded.id}`,
        message,
      );
      router.push(`/videos/${uploaded.id}/result`);
    }
  }

  if (uploaded) {
    return (
      <div className="form-card upload-complete">
        <div className="success-icon">✓</div>
        <span className="eyebrow">업로드 완료</span>
        <h2>{uploaded.filename}</h2>
        <p>
          MP4와 대표 프레임 {autoFrameCount}장을 저장했습니다. 정규화 JSON,
          아래 평가 프롬프트, 자동 추출 영상 증거를 결합해 항목별 결과를 만듭니다.
        </p>
        <label className="field field-wide">
          <span>캠페인 평가 프롬프트</span>
          <textarea
            rows={8}
            placeholder="이 캠페인에서 영상과 JSON 가이드라인을 어떻게 판정할지 작성하세요. 비워두면 기본 평가 프롬프트를 사용합니다."
            value={evaluationPrompt}
            onChange={(event) => setEvaluationPrompt(event.target.value)}
          />
        </label>
        {error && <p className="alert alert-error" role="alert">{error}</p>}
        <button className="button button-primary" disabled={busy === "analyze"} onClick={analyze} type="button">
          {busy === "analyze" ? "MP4 · JSON · 프롬프트 평가 중…" : "MP4 + JSON + 프롬프트로 평가"}
        </button>
      </div>
    );
  }

  return (
    <form className="form-card" onSubmit={upload}>
      <div className="section-heading inline-heading">
        <div>
          <h2>MP4와 보조 증거</h2>
          <p>MP4에서 영상 길이와 대표 프레임 5장을 자동 추출하고 정규화 JSON에 맞춰 평가합니다.</p>
        </div>
        <button className="text-button" type="button" onClick={loadSample}>샘플 값 채우기</button>
      </div>
      <label className="file-drop">
        <input required type="file" accept="video/*" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
        <span className="file-icon">↑</span>
        <strong>{file ? file.name : "영상 파일을 선택하세요"}</strong>
        <small>영상과 자동 추출 대표 프레임은 서버에 함께 저장됩니다.</small>
      </label>
      <div className="form-grid">
        <label className="field">
          <span>영상 길이 (초)</span>
          <input type="number" min="0" step="0.1" placeholder="34" value={fields.duration_seconds} onChange={(event) => setFields({ ...fields, duration_seconds: event.target.value })} />
        </label>
        <div className="field field-note">
          <span>자동 분석</span>
          <p>대표 프레임은 HCX-005가 화면 글자·객체·장면·행동으로 변환합니다. CLOVA Speech 설정 시 MP4 음성도 자동 전사합니다.</p>
        </div>
        <label className="field field-wide"><span>캡션 / 해시태그</span><textarea rows={3} placeholder="게시글 캡션과 해시태그" value={fields.caption_text} onChange={(event) => setFields({ ...fields, caption_text: event.target.value })} /></label>
        <label className="field field-wide"><span>음성 인식 텍스트 (선택)</span><textarea rows={3} placeholder="자동 음성 인식을 사용하지 않을 때만 입력하세요." value={fields.transcript_text} onChange={(event) => setFields({ ...fields, transcript_text: event.target.value })} /></label>
        <label className="field"><span>화면 자막 보충 (선택)</span><textarea rows={4} placeholder="자동 프레임 분석에 추가할 화면 문구" value={fields.ocr_text} onChange={(event) => setFields({ ...fields, ocr_text: event.target.value })} /></label>
        <label className="field"><span>객체 / 로고 보충 (선택)</span><textarea rows={4} placeholder="자동 프레임 분석에 추가할 객체 정보" value={fields.detected_objects_text} onChange={(event) => setFields({ ...fields, detected_objects_text: event.target.value })} /></label>
      </div>
      {error && <p className="alert alert-error" role="alert">{error}</p>}
      <div className="form-actions"><button className="button button-primary" disabled={!file || busy === "upload"} type="submit">{busy === "upload" ? "업로드 중…" : "영상 업로드"}</button></div>
    </form>
  );
}
