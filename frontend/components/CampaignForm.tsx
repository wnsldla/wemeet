"use client";

import type { FormEvent } from "react";
import { useState } from "react";
import { useRouter } from "next/navigation";

import { fetchJson } from "@/lib/api";
import type { Campaign } from "@/lib/types";


export default function CampaignForm() {
  const router = useRouter();
  const [form, setForm] = useState({ name: "", brand_name: "", product_name: "" });
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const campaign = await fetchJson<Campaign>("/campaigns", {
        method: "POST",
        body: JSON.stringify(form),
      });
      router.push(`/campaigns/${campaign.id}/guidelines`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "캠페인을 만들지 못했습니다.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="form-card" onSubmit={onSubmit}>
      <div className="form-grid">
        <label className="field field-wide">
          <span>캠페인명</span>
          <input
            required
            placeholder="예: 선크림 UGC 캠페인"
            value={form.name}
            onChange={(event) => setForm({ ...form, name: event.target.value })}
          />
        </label>
        <label className="field">
          <span>브랜드명</span>
          <input
            required
            placeholder="예: Carrots Beauty"
            value={form.brand_name}
            onChange={(event) => setForm({ ...form, brand_name: event.target.value })}
          />
        </label>
        <label className="field">
          <span>제품명</span>
          <input
            required
            placeholder="예: 선크림"
            value={form.product_name}
            onChange={(event) => setForm({ ...form, product_name: event.target.value })}
          />
          <small>제품명은 음성·자막·객체 평가의 기본 키워드로 사용됩니다.</small>
        </label>
      </div>
      {error && <p className="alert alert-error" role="alert">{error}</p>}
      <div className="form-actions">
        <button className="button button-primary" disabled={submitting} type="submit">
          {submitting ? "만드는 중…" : "캠페인 만들고 계속하기"}
        </button>
      </div>
    </form>
  );
}

