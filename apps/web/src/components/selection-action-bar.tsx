"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useState } from "react";

import type { Category } from "../lib/api";

export function SelectionActionBar({ selectedCount, categories, onAssignCategory, onGroup, onExclude, onClear }: Readonly<{
  selectedCount: number;
  categories: Category[];
  onAssignCategory: (categoryId: string) => void;
  onGroup: () => void;
  onExclude: () => void;
  onClear: () => void;
}>) {
  const disabled = selectedCount === 0;
  const [categoryId, setCategoryId] = useState("");
  return <section className="selection-action-bar" aria-label="Selected activity actions">
    <p><strong>{selectedCount}</strong> {selectedCount === 1 ? "entry" : "entries"} selected</p>
    <label>Category for selected activity<select aria-label="Category for selected activity" value={categoryId} disabled={disabled} onChange={(event) => setCategoryId(event.target.value)}><option value="">Choose a category</option>{categories.map((category) => <option key={category.category_id} value={category.category_id}>{category.label}</option>)}</select></label>
    <button className="button secondary" type="button" disabled={disabled || !categoryId} onClick={() => { onAssignCategory(categoryId); setCategoryId(""); }}>Assign category</button>
    <button className="button secondary" type="button" disabled={disabled} onClick={onGroup}>Group selected</button>
    <button className="button secondary" type="button" disabled={disabled} onClick={onExclude}>Exclude selected</button>
    <button className="button text-button" type="button" disabled={disabled} onClick={onClear}>Clear selection</button>
  </section>;
}
