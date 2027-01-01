"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */
/* eslint-disable react-hooks/set-state-in-effect -- controlled fields must follow the URL-owned workspace state after navigation. */

import { useEffect, useState } from "react";

import type { WorkspaceState } from "../lib/url-state";

export function FilterControls({ state, onApply }: Readonly<{ state: WorkspaceState; onApply: (patch: Partial<WorkspaceState>) => void }>) {
  const [values, setValues] = useState(state);
  const [query, setQuery] = useState(state.query ?? "");

  useEffect(() => {
    setValues(state);
    setQuery(state.query ?? "");
  }, [state]);

  useEffect(() => {
    if (query === (state.query ?? "")) return;

    const timer = window.setTimeout(() => {
      onApply({ query: query || undefined, offset: undefined, selected: undefined });
    }, 250);

    return () => window.clearTimeout(timer);
  }, [onApply, query, state.query]);

  const update = (key: keyof WorkspaceState, value: string) => {
    setValues((current) => ({ ...current, [key]: value || undefined }));
    if (key === "query") setQuery(value);
  };

  return (
    <form className="filter-controls activity-filters" onSubmit={(event) => { event.preventDefault(); onApply({ ...values, offset: undefined, selected: undefined }); }}>
      <div className="filter-search"><label>Search activity<input aria-label="Search activity" value={query} onChange={(event) => update("query", event.target.value)} /></label></div>
      <div className="filter-fields" role="group" aria-label="Activity filter fields">
        <label>Account<input aria-label="Account" value={values.account ?? ""} onChange={(event) => update("account", event.target.value)} /></label>
        <label>Currency<input aria-label="Currency" value={values.currency ?? ""} onChange={(event) => update("currency", event.target.value.toUpperCase())} /></label>
        <label>Direction
          <select aria-label="Direction" value={values.direction ?? ""} onChange={(event) => update("direction", event.target.value)}>
            <option value="">Both ways</option><option value="debit">Sent</option><option value="credit">Received</option>
          </select>
        </label>
        <label>Sort
          <select aria-label="Sort" value={values.sort ?? "date"} onChange={(event) => update("sort", event.target.value)}>
            <option value="date">Date</option><option value="amount">Amount</option><option value="merchant">Merchant</option><option value="confidence">Confidence</option>
          </select>
        </label>
        <label>Order
          <select aria-label="Order" value={values.order ?? "desc"} onChange={(event) => update("order", event.target.value)}>
            <option value="desc">Newest first</option><option value="asc">Oldest first</option>
          </select>
        </label>
      </div>
      <div className="filter-actions">
        <details className="more-filters"><summary>More filters</summary><div>
          <label>From date<input aria-label="From date" type="date" value={values.after ?? ""} onChange={(event) => update("after", event.target.value)} /></label>
          <label>To date<input aria-label="To date" type="date" value={values.before ?? ""} onChange={(event) => update("before", event.target.value)} /></label>
          <label>Minimum amount<input aria-label="Minimum amount" type="number" min="0" value={values.amountMinMinor ?? ""} onChange={(event) => update("amountMinMinor", event.target.value)} /></label>
          <label>Maximum amount<input aria-label="Maximum amount" type="number" min="0" value={values.amountMaxMinor ?? ""} onChange={(event) => update("amountMaxMinor", event.target.value)} /></label>
          <label>Merchant<input aria-label="Merchant" value={values.merchant ?? ""} onChange={(event) => update("merchant", event.target.value)} /></label>
          <label>Category<input aria-label="Category" value={values.category ?? ""} onChange={(event) => update("category", event.target.value)} /></label>
          <label>Counterparty<input aria-label="Counterparty" value={values.counterparty ?? ""} onChange={(event) => update("counterparty", event.target.value)} /></label>
          <label>Review state<input aria-label="Review state" value={values.state ?? ""} onChange={(event) => update("state", event.target.value)} /></label>
        </div></details>
        <button className="button secondary" type="submit">Apply filters</button>
      </div>
    </form>
  );
}
