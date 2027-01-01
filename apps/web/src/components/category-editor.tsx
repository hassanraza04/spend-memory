"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useState } from "react";

import { ApiClient } from "../lib/api";

const api = new ApiClient();

export function CategoryEditor({ transactionIds, onSaved }: Readonly<{ transactionIds: string[]; onSaved?: (label: string) => void }>) {
  const [label, setLabel] = useState("");
  const [state, setState] = useState<"ready" | "saving" | "saved" | "failed">("ready");

  async function createAndApply() {
    if (!label.trim() || transactionIds.length === 0) return;
    setState("saving");
    try {
      const category = await api.createCategory(label.trim());
      await Promise.all(transactionIds.map((transactionId) => api.setTransactionCategory(transactionId, category.category_id)));
      setLabel("");
      setState("saved");
      onSaved?.(category.label);
    } catch {
      setState("failed");
    }
  }

  return <section className="category-editor" aria-label="Create a category">
    <p className="eyebrow">New category</p>
    <p>Create a label and apply it to these {transactionIds.length} selected {transactionIds.length === 1 ? "entry" : "entries"} only.</p>
    <label>New category name<input aria-label="New category name" value={label} onChange={(event) => setLabel(event.target.value)} /></label>
    <button className="button secondary" type="button" disabled={!label.trim() || transactionIds.length === 0 || state === "saving"} onClick={() => void createAndApply()}>Create and apply category</button>
    {state === "saved" && <p className="save-status" role="status">Category applied to the selected entries.</p>}
    {state === "failed" && <p className="save-status" role="status">The category could not be saved.</p>}
  </section>;
}
