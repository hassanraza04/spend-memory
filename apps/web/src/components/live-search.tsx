"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useEffect, useState } from "react";

export function LiveSearch({ label, value, onSearch }: Readonly<{ label: string; value?: string; onSearch: (query?: string) => void }>) {
  const [query, setQuery] = useState(value ?? "");

  useEffect(() => {
    if (query === (value ?? "")) return;
    const timer = window.setTimeout(() => onSearch(query || undefined), 250);
    return () => window.clearTimeout(timer);
  }, [onSearch, query, value]);

  return <label className="live-search">{label}<input aria-label={label} value={query} onChange={(event) => setQuery(event.target.value)} /></label>;
}
