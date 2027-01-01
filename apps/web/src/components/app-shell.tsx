"use client";
/* eslint-disable no-unused-vars -- the base ESLint preset does not understand TypeScript callback parameter names. */

import { useSyncExternalStore, type MouseEvent, type ReactNode } from "react";

import { demoWorkspaceIsMarked } from "../lib/demo-workspace";
import { toWorkspaceHref, workspaceViewFrom, type WorkspaceView } from "../lib/url-state";
import { ThemeToggle } from "./theme-toggle";

const sections: readonly [WorkspaceView, string][] = [
  ["this-month", "This month"],
  ["all-activity", "All activity"],
  ["people-places", "People & places"],
  ["compare", "Compare"],
  ["needs-review", "Needs review"],
  ["data", "Data"],
];

function navigateWithinWorkspace(event: MouseEvent<HTMLAnchorElement>, view: WorkspaceView, onNavigate?: (view: WorkspaceView) => void) {
  if (!onNavigate || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  onNavigate(view);
}

function subscribeToNothing() {
  return () => {};
}

function browserSearch() {
  return window.location.search;
}

function serverSearch() {
  return "";
}

export function AppShell({ children, heldCount = 0, onNavigate }: Readonly<{ children: ReactNode; heldCount?: number; onNavigate?: (view: WorkspaceView) => void }>) {
  const params = new URLSearchParams(useSyncExternalStore(subscribeToNothing, browserSearch, serverSearch));
  const activeView = workspaceViewFrom(params);

  return (
    <div className="app-shell">
      <header className="masthead">
        <a className="wordmark" href={toWorkspaceHref({}, "this-month")} aria-label="Spend Memory home" onClick={(event) => navigateWithinWorkspace(event, "this-month", onNavigate)}>
          <span>Spend</span> Memory
        </a>
        {typeof window !== "undefined" && demoWorkspaceIsMarked() && <p className="demo-label">Synthetic demo</p>}
        <a className="import-link" href={toWorkspaceHref({}, "import")} aria-current={activeView === "import" ? "page" : undefined} onClick={(event) => navigateWithinWorkspace(event, "import", onNavigate)}>Import</a>
        <ThemeToggle />
      </header>
      <nav className="section-strip" aria-label="Workspace sections">
        {sections.filter(([view]) => view !== "needs-review" || heldCount > 0 || activeView === view).map(([view, label]) => (
          <a key={view} href={toWorkspaceHref({}, view)} aria-current={activeView === view ? "page" : undefined} onClick={(event) => navigateWithinWorkspace(event, view, onNavigate)}>
            {view === "needs-review" && heldCount > 0 ? `${label} (${heldCount})` : label}
          </a>
        ))}
      </nav>
      <main className="workspace">{children}</main>
    </div>
  );
}
