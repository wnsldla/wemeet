"use client";

import type { FormEvent } from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { API_BASE_URL, fetchJson } from "@/lib/api";
import type { CampaignGuideline, DocumentNormalization, GuidelineItem } from "@/lib/types";


const SAMPLE = `제품명을 영상 내에서 1회 이상 언급해야 한다.
영상 초반에 제품 패키지가 노출되어야 한다.
#carrotsbeauty 해시태그를 캡션에 포함해야 한다.
타 브랜드 제품이 노출되면 안 된다.
밝고 자연스러운 분위기로 제작해야 한다.`;
const SAVE_DELAY_MS = 600;
const NORMALIZATION_WARNING_KEY_PREFIX = "wemeet-normalization-warning";


export default function GuidelineInput({ campaignId }: { campaignId: number }) {
  const router = useRouter();
  const [text, setText] = useState("");
  const [isDraftLoaded, setIsDraftLoaded] = useState(false);
  const [saveMessage, setSaveMessage] = useState("");
  const [documentMessage, setDocumentMessage] = useState("");
  const [documentWarning, setDocumentWarning] = useState("");
  const [documentBusy, setDocumentBusy] = useState(false);
  const [error, setError] = useState("");
  const [hasClovaCsv, setHasClovaCsv] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const saveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestText = useRef("");
  const hasUnsavedChanges = useRef(false);
  const isDraftLoadedRef = useRef(false);

  const saveDraft = useCallback(async (value: string) => {
    setSaveMessage("자동 저장 중…");
    try {
      await fetchJson<CampaignGuideline>(`/campaigns/${campaignId}/guideline-source`, {
        method: "PUT",
        body: JSON.stringify({ raw_guideline_text: value }),
      });
      if (latestText.current === value) hasUnsavedChanges.current = false;
      setSaveMessage("DB에 저장되었습니다.");
      return true;
    } catch (caught) {
      setSaveMessage("");
      setError(caught instanceof Error ? caught.message : "가이드라인 자동 저장에 실패했습니다.");
      return false;
    }
  }, [campaignId]);

  useEffect(() => {
    let cancelled = false;
    setError("");
    setIsDraftLoaded(false);
    isDraftLoadedRef.current = false;

    fetchJson<CampaignGuideline>(`/campaigns/${campaignId}/guideline-source`)
      .then((source) => {
        if (cancelled) return;
        const legacyDraft = window.localStorage.getItem(`wemeet-guideline-draft-${campaignId}`);
        const initialText = source.raw_guideline_text || legacyDraft || "";
        latestText.current = initialText;
        setText(initialText);
        setIsDraftLoaded(true);
        isDraftLoadedRef.current = true;

        if (!source.raw_guideline_text && legacyDraft) {
          hasUnsavedChanges.current = true;
          void saveDraft(legacyDraft).then((saved) => {
            if (saved) window.localStorage.removeItem(`wemeet-guideline-draft-${campaignId}`);
          });
        }
      })
      .catch((caught) => {
        if (cancelled) return;
        setError(caught instanceof Error ? caught.message : "저장된 가이드라인을 불러오지 못했습니다.");
        setIsDraftLoaded(true);
        isDraftLoadedRef.current = true;
      });

    return () => {
      cancelled = true;
    };
  }, [campaignId, saveDraft]);

  useEffect(() => {
    const persistPendingDraft = () => {
      if (!isDraftLoadedRef.current || !hasUnsavedChanges.current) return;
      if (saveTimer.current) clearTimeout(saveTimer.current);
      saveTimer.current = null;
      void fetch(`${API_BASE_URL}/campaigns/${campaignId}/guideline-source`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ raw_guideline_text: latestText.current }),
        keepalive: true,
      }).catch(() => undefined);
    };

    window.addEventListener("pagehide", persistPendingDraft);
    return () => {
      window.removeEventListener("pagehide", persistPendingDraft);
      persistPendingDraft();
    };
  }, [campaignId]);

  function updateText(value: string) {
    setText(value);
    latestText.current = value;
    hasUnsavedChanges.current = true;
    setError("");
    setSaveMessage("저장 대기 중…");

    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = setTimeout(() => {
      saveTimer.current = null;
      void saveDraft(value);
    }, SAVE_DELAY_MS);
  }

  function flushDraft() {
    if (saveTimer.current) clearTimeout(saveTimer.current);
    saveTimer.current = null;
    if (hasUnsavedChanges.current) void saveDraft(latestText.current);
  }

  function openChecklist(warning?: string) {
    if (warning) {
      window.sessionStorage.setItem(
        `${NORMALIZATION_WARNING_KEY_PREFIX}-${campaignId}`,
        warning,
      );
    }
    router.push(`/campaigns/${campaignId}/checklist`);
  }

  async function normalizeDocument(file: File) {
    setDocumentBusy(true);
    setDocumentMessage(`${file.name}을 읽고 CLOVA Studio로 정규화하는 중…`);
    setDocumentWarning("");
    setError("");
    setHasClovaCsv(false);
    const body = new FormData();
    body.append("file", file);
    try {
      const result = await fetchJson<DocumentNormalization>(
        `/campaigns/${campaignId}/guidelines/normalize-document`,
        { method: "POST", body },
      );
      setDocumentMessage(`${result.filename} 정규화 완료 · ${result.item_count}개 항목`);
      setDocumentWarning(result.warning ?? "");
      hasUnsavedChanges.current = false;
      openChecklist(result.warning ?? undefined);
    } catch (caught) {
      setDocumentMessage("");
      setHasClovaCsv(true);
      openChecklist(
        caught instanceof Error
          ? caught.message
          : "가이드 문서를 정규화하지 못했습니다. 수정 화면에서 다시 확인해 주세요.",
      );
    } finally {
      setDocumentBusy(false);
    }
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setHasClovaCsv(false);
    setSubmitting(true);
    try {
      if (saveTimer.current) clearTimeout(saveTimer.current);
      saveTimer.current = null;
      const draftSaved = await saveDraft(text);
      if (!draftSaved) return;
      await fetchJson<GuidelineItem[]>(`/campaigns/${campaignId}/guidelines/normalize`, {
        method: "POST",
        body: JSON.stringify({ raw_guideline_text: text }),
      });
      hasUnsavedChanges.current = false;
      openChecklist();
    } catch (caught) {
      setHasClovaCsv(true);
      openChecklist(
        caught instanceof Error
          ? caught.message
          : "체크리스트를 만들지 못했습니다. 수정 화면에서 다시 확인해 주세요.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="form-card" onSubmit={onSubmit}>
      <div className="section-heading inline-heading">
        <div>
          <h2>가이드라인 원문</h2>
          <p>PDF·DOCX를 올리거나 원문을 직접 입력하면 CLOVA Studio가 평가 항목으로 정규화합니다.</p>
        </div>
        <button className="text-button" type="button" onClick={() => updateText(SAMPLE)}>샘플 불러오기</button>
      </div>
      <label className={`pdf-drop ${documentBusy ? "is-busy" : ""}`}>
        <input
          type="file"
          accept="application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,.pdf,.docx"
          disabled={documentBusy}
          onChange={(event) => {
            const selected = event.target.files?.[0];
            if (selected) void normalizeDocument(selected);
            event.currentTarget.value = "";
          }}
        />
        <span className="pdf-icon" aria-hidden="true">DOC</span>
        <span>
          <strong>{documentBusy ? "문서를 정규화하고 있습니다" : "가이드 문서 업로드"}</strong>
          <small>PDF 또는 DOCX · 이미지 OCR은 사용하지 않습니다.</small>
        </span>
        <span className="pdf-upload-action">{documentBusy ? "처리 중…" : "파일 선택"}</span>
      </label>
      {documentMessage && <p className="pdf-status" role="status">{documentMessage}</p>}
      {documentWarning && <p className="alert alert-warning" role="status">{documentWarning}</p>}
      <label className="field">
        <span className="sr-only">가이드라인 텍스트</span>
        <textarea
          required
          rows={12}
          placeholder="브랜드 가이드라인을 붙여 넣으세요."
          value={text}
          onChange={(event) => updateText(event.target.value)}
          onBlur={flushDraft}
          disabled={!isDraftLoaded}
        />
      </label>
      <div className="helper-row">
        <span>{text.split(/\n/).filter((line) => line.trim()).length}개 문장</span>
        <span>{saveMessage || "캠페인별로 DB에 자동 저장됩니다."}</span>
      </div>
      {error && (
        <div className="alert alert-error" role="alert">
          <p>{error}</p>
          {hasClovaCsv && (
            <div className="debug-download-row">
              <a className="debug-download-link" href={`${API_BASE_URL}/guidelines/latest-clova-response`} download>
                CLOVA 원본 JSON 다운로드
              </a>
              <a className="debug-download-link secondary" href={`${API_BASE_URL}/guidelines/latest-clova-repair-response`} download>
                재수정 응답도 확인
              </a>
            </div>
          )}
        </div>
      )}
      <div className="form-actions">
        <button className="button button-primary" disabled={submitting || !isDraftLoaded || !text.trim()} type="submit">
          {submitting ? "CLOVA Studio가 정규화하는 중…" : "CLOVA Studio로 체크리스트 생성"}
        </button>
      </div>
    </form>
  );
}
