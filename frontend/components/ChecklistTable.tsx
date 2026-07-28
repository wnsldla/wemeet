"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { API_BASE_URL, fetchJson } from "@/lib/api";
import type { GuidelineItem } from "@/lib/types";


const METHODS = ["rule_based", "ocr", "asr", "vision_ai", "multimodal_ai", "human_review"] as const;
const SAVE_DELAY_MS = 600;


function guidelinePayload(item: GuidelineItem) {
  return {
    alternative_group_id: item.alternative_group_id,
    source_page: item.source_page,
    guideline_type: item.guideline_type,
    original_clause: item.original_clause,
    applicable_product: item.applicable_product,
    requirement_text: item.requirement_text,
    detection_method: item.detection_method,
    group: item.group,
    pass_condition: item.pass_condition,
    fail_condition: item.fail_condition,
    critical_flag: item.critical_flag,
    score_weight: Number(item.score_weight),
    need_human_check: item.need_human_check,
  };
}


function FieldName({ children }: { children: string }) {
  return <span className="compact-field-name">{children}</span>;
}


export default function ChecklistTable({
  campaignId,
  initialItems,
}: {
  campaignId: number;
  initialItems: GuidelineItem[];
}) {
  const [items, setItems] = useState(initialItems);
  const [savingIds, setSavingIds] = useState<Set<number>>(() => new Set());
  const [message, setMessage] = useState("");
  const [adding, setAdding] = useState(false);
  const saveTimers = useRef(new Map<number, ReturnType<typeof setTimeout>>());
  const pendingItems = useRef(new Map<number, GuidelineItem>());

  const updateLocalItem = useCallback((id: number, patch: Partial<GuidelineItem>) => {
    setItems((current) => current.map((item) => item.id === id ? { ...item, ...patch } : item));
  }, []);

  const saveItem = useCallback(async (item: GuidelineItem) => {
    setSavingIds((current) => new Set(current).add(item.id));
    setMessage("자동 저장 중...");
    try {
      const saved = await fetchJson<GuidelineItem>(`/guideline-items/${item.id}`, {
        method: "PUT",
        body: JSON.stringify(guidelinePayload(item)),
      });
      updateLocalItem(item.id, saved);
      if (pendingItems.current.get(item.id) === item) pendingItems.current.delete(item.id);
      setMessage("변경사항이 저장되었습니다.");
    } catch (caught) {
      setMessage(caught instanceof Error ? caught.message : "자동 저장에 실패했습니다.");
    } finally {
      setSavingIds((current) => {
        const next = new Set(current);
        next.delete(item.id);
        return next;
      });
    }
  }, [updateLocalItem]);

  const scheduleSave = useCallback((item: GuidelineItem) => {
    const existingTimer = saveTimers.current.get(item.id);
    if (existingTimer) clearTimeout(existingTimer);
    const timer = setTimeout(() => {
      saveTimers.current.delete(item.id);
      void saveItem(item);
    }, SAVE_DELAY_MS);
    saveTimers.current.set(item.id, timer);
  }, [saveItem]);

  function update(id: number, patch: Partial<GuidelineItem>) {
    const currentItem = items.find((item) => item.id === id);
    if (!currentItem) return;

    const updatedItem = { ...currentItem, ...patch };
    pendingItems.current.set(id, updatedItem);
    updateLocalItem(id, patch);
    scheduleSave(updatedItem);
  }

  function flushSave(id: number) {
    const existingTimer = saveTimers.current.get(id);
    if (existingTimer) clearTimeout(existingTimer);
    saveTimers.current.delete(id);

    const item = pendingItems.current.get(id) ?? items.find((current) => current.id === id);
    if (item) void saveItem(item);
  }

  async function addItem() {
    setAdding(true);
    setMessage("새 항목을 추가하는 중...");
    try {
      const created = await fetchJson<GuidelineItem>(
        `/campaigns/${campaignId}/guideline-items`,
        { method: "POST" },
      );
      setItems((current) => [...current, created]);
      setMessage("새 항목을 추가했습니다. 내용을 입력해 주세요.");
    } catch (caught) {
      setMessage(caught instanceof Error ? caught.message : "항목을 추가하지 못했습니다.");
    } finally {
      setAdding(false);
    }
  }

  async function deleteItem(item: GuidelineItem) {
    const confirmed = window.confirm(
      `“${item.item_id}” 평가 항목을 삭제할까요?\n이 항목의 평가 결과도 함께 삭제됩니다.`,
    );
    if (!confirmed) return;

    const existingTimer = saveTimers.current.get(item.id);
    if (existingTimer) clearTimeout(existingTimer);
    saveTimers.current.delete(item.id);
    pendingItems.current.delete(item.id);

    setMessage("항목을 삭제하는 중...");
    try {
      await fetchJson<void>(`/guideline-items/${item.id}`, { method: "DELETE" });
      setItems((current) => current.filter((current_item) => current_item.id !== item.id));
      setMessage("항목을 삭제했습니다.");
    } catch (caught) {
      setMessage(caught instanceof Error ? caught.message : "항목을 삭제하지 못했습니다.");
    }
  }

  useEffect(() => {
    const persistPendingItems = () => {
      saveTimers.current.forEach((timer) => clearTimeout(timer));
      saveTimers.current.clear();
      pendingItems.current.forEach((item) => {
        void fetch(`${API_BASE_URL}/guideline-items/${item.id}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(guidelinePayload(item)),
          keepalive: true,
        }).catch(() => undefined);
      });
    };

    window.addEventListener("pagehide", persistPendingItems);
    return () => {
      window.removeEventListener("pagehide", persistPendingItems);
      persistPendingItems();
    };
  }, []);

  if (!items.length) {
    return (
      <div className="empty-state">
        <h2>변환된 평가 항목이 없습니다</h2>
        <p>먼저 가이드라인 문서를 업로드하거나 내용을 입력해 주세요.</p>
        <button className="button button-primary button-small" type="button" onClick={addItem} disabled={adding}>
          {adding ? "추가 중..." : "빈 평가 항목 추가"}
        </button>
        {message && <p className="save-message" role="status">{message}</p>}
      </div>
    );
  }

  return (
    <section className="normalized-panel compact-normalized-panel">
      <div className="table-toolbar normalized-toolbar">
        <span><strong>{items.length}</strong>개 평가 항목</span>
        <div className="normalized-toolbar-actions">
          {(savingIds.size > 0 || message) && (
            <span className="save-message" role="status">
              {savingIds.size > 0 ? "저장 중..." : message}
            </span>
          )}
          <button className="button button-primary button-small" type="button" onClick={addItem} disabled={adding}>
            {adding ? "추가 중..." : "＋ 항목 추가"}
          </button>
        </div>
      </div>

      <div className="compact-normalized-list">
        {items.map((item) => (
          <article className="compact-normalized-item" key={item.id}>
            <div className="compact-main-row">
              <span className={`type-chip type-${item.guideline_type}`}>{item.item_id}</span>

              <label className="compact-field source">
                <FieldName>source_page</FieldName>
                <input
                  value={item.source_page}
                  title={item.source_page}
                  onChange={(event) => update(item.id, { source_page: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} source_page`}
                />
              </label>

              <label className="compact-field product">
                <FieldName>applicable_product</FieldName>
                <input
                  value={item.applicable_product}
                  title={item.applicable_product}
                  onChange={(event) => update(item.id, { applicable_product: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} applicable_product`}
                />
              </label>

              <label className="compact-field type">
                <FieldName>guideline_type</FieldName>
                <select
                  value={item.guideline_type}
                  onChange={(event) => update(item.id, { guideline_type: event.target.value as GuidelineItem["guideline_type"] })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} guideline_type`}
                >
                  <option value="do">do</option>
                  <option value="dont">dont</option>
                  <option value="extra">extra</option>
                </select>
              </label>

              <label className="compact-field method">
                <FieldName>detection_method</FieldName>
                <select
                  value={item.detection_method}
                  onChange={(event) => update(item.id, { detection_method: event.target.value as GuidelineItem["detection_method"] })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} detection_method`}
                >
                  {METHODS.map((method) => <option key={method} value={method}>{method}</option>)}
                </select>
              </label>

              <label className="compact-field requirement">
                <FieldName>requirement_text</FieldName>
                <input
                  value={item.requirement_text}
                  title={item.requirement_text}
                  onChange={(event) => update(item.id, { requirement_text: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} requirement_text`}
                />
              </label>

              <label className="compact-checkbox">
                <FieldName>critical_flag</FieldName>
                <input
                  type="checkbox"
                  checked={item.critical_flag}
                  onChange={(event) => update(item.id, { critical_flag: event.target.checked })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} critical_flag`}
                />
              </label>

              <label className="compact-checkbox">
                <FieldName>need_human_check</FieldName>
                <input
                  type="checkbox"
                  checked={item.need_human_check}
                  onChange={(event) => update(item.id, { need_human_check: event.target.checked })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} need_human_check`}
                />
              </label>

              <label className="compact-field weight">
                <FieldName>score_weight</FieldName>
                <input
                  type="number"
                  min="0.1"
                  step="0.1"
                  value={item.score_weight}
                  onChange={(event) => update(item.id, { score_weight: Number(event.target.value) })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} score_weight`}
                />
              </label>
            </div>

            <div className="compact-sub-row">
              <label className="compact-field alternative">
                <FieldName>alternative_group_id</FieldName>
                <input
                  value={item.alternative_group_id}
                  title={item.alternative_group_id}
                  placeholder="ALT_001"
                  onChange={(event) => update(item.id, { alternative_group_id: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} alternative_group_id`}
                />
              </label>

              <label className="compact-field original">
                <FieldName>original_clause</FieldName>
                <input
                  value={item.original_clause}
                  title={item.original_clause}
                  onChange={(event) => update(item.id, { original_clause: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} original_clause`}
                />
              </label>

              <label className="compact-field group">
                <FieldName>group</FieldName>
                <input
                  value={item.group}
                  title={item.group}
                  onChange={(event) => update(item.id, { group: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} group`}
                />
              </label>

              <label className="compact-field pass">
                <FieldName>pass_condition</FieldName>
                <input
                  value={item.pass_condition}
                  title={item.pass_condition}
                  onChange={(event) => update(item.id, { pass_condition: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} pass_condition`}
                />
              </label>

              <label className="compact-field fail">
                <FieldName>fail_condition</FieldName>
                <input
                  value={item.fail_condition}
                  title={item.fail_condition}
                  onChange={(event) => update(item.id, { fail_condition: event.target.value })}
                  onBlur={() => flushSave(item.id)}
                  aria-label={`${item.item_id} fail_condition`}
                />
              </label>
            </div>

            <div className="compact-item-footer">
              <button
                className="button button-danger button-small"
                type="button"
                onClick={() => deleteItem(item)}
                aria-label={`${item.item_id} 항목 삭제`}
              >
                항목 삭제
              </button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
