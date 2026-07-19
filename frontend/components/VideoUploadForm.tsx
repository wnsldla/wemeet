"use client";

import type { FormEvent } from "react";
import { useState } from "react";
import { useRouter } from "next/navigation";

import { fetchJson } from "@/lib/api";
import type { FullResult, Video } from "@/lib/types";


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
  const [uploaded, setUploaded] = useState<Video | null>(null);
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
    Object.entries(fields).forEach(([key, value]) => { if (value) body.append(key, value); });
    try {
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
      await fetchJson<FullResult>(`/videos/${uploaded.id}/analyze`, { method: "POST" });
      router.push(`/videos/${uploaded.id}/result`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "분석을 실행하지 못했습니다.");
      setBusy(null);
    }
  }

  if (uploaded) {
    return (
      <div className="form-card upload-complete">
        <div className="success-icon">✓</div>
        <span className="eyebrow">업로드 완료</span>
        <h2>{uploaded.filename}</h2>
        <p>영상과 임시 분석 텍스트를 저장했습니다. 이제 체크리스트와 비교해 결과를 만들 수 있습니다.</p>
        {error && <p className="alert alert-error" role="alert">{error}</p>}
        <button className="button button-primary" disabled={busy === "analyze"} onClick={analyze} type="button">
          {busy === "analyze" ? "항목별로 평가하는 중…" : "분석 실행하고 결과 보기"}
        </button>
      </div>
    );
  }

  return (
    <form className="form-card" onSubmit={upload}>
      <div className="section-heading inline-heading">
        <div><h2>영상과 분석 정보</h2><p>실제 AI 분석 대신 아래 텍스트를 평가 입력값으로 사용합니다.</p></div>
        <button className="text-button" type="button" onClick={loadSample}>샘플 값 채우기</button>
      </div>
      <label className="file-drop">
        <input required type="file" accept="video/*" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
        <span className="file-icon">↑</span>
        <strong>{file ? file.name : "영상 파일을 선택하세요"}</strong>
        <small>파일은 backend/uploads/videos에 로컬 저장됩니다.</small>
      </label>
      <div className="form-grid">
        <label className="field">
          <span>영상 길이 (초)</span>
          <input type="number" min="0" step="0.1" placeholder="34" value={fields.duration_seconds} onChange={(event) => setFields({ ...fields, duration_seconds: event.target.value })} />
        </label>
        <div className="field field-note"><span>입력 가이드</span><p>결과가 잘 드러나도록 제품명, 필수 문구, 보이는 객체를 구체적으로 적어 주세요.</p></div>
        <label className="field field-wide"><span>캡션 / 해시태그</span><textarea rows={3} placeholder="게시글 캡션과 해시태그" value={fields.caption_text} onChange={(event) => setFields({ ...fields, caption_text: event.target.value })} /></label>
        <label className="field field-wide"><span>음성 인식 텍스트 (transcript)</span><textarea rows={3} placeholder="영상에서 말한 내용을 입력하세요." value={fields.transcript_text} onChange={(event) => setFields({ ...fields, transcript_text: event.target.value })} /></label>
        <label className="field"><span>화면 자막 (OCR)</span><textarea rows={4} placeholder="화면에 표시된 문구" value={fields.ocr_text} onChange={(event) => setFields({ ...fields, ocr_text: event.target.value })} /></label>
        <label className="field"><span>감지 객체 / 로고</span><textarea rows={4} placeholder="선크림, 제품 패키지" value={fields.detected_objects_text} onChange={(event) => setFields({ ...fields, detected_objects_text: event.target.value })} /></label>
      </div>
      {error && <p className="alert alert-error" role="alert">{error}</p>}
      <div className="form-actions"><button className="button button-primary" disabled={!file || busy === "upload"} type="submit">{busy === "upload" ? "업로드 중…" : "영상 업로드"}</button></div>
    </form>
  );
}

