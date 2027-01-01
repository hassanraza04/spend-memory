"use client";

import { useEffect, useState } from "react";

import { ApiClient } from "../lib/api";
import { markDemoWorkspace } from "../lib/demo-workspace";
import { StatementImport } from "./statement-import";

const api = new ApiClient();

export function ImportView({ onImported, onCleared }: Readonly<{ onImported?: () => void; onCleared?: () => void }>) {
  const [record, setRecord] = useState<"checking" | "demo" | "own" | "unknown">("checking");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    void api.getWorkspaceContext().then(({ isDemo = false }) => {
      if (!current) return;
      markDemoWorkspace(isDemo);
      setRecord(isDemo ? "demo" : "own");
    }).catch(() => { if (current) setRecord("unknown"); });
    return () => { current = false; };
  }, [attempt]);

  return (
    <section className="record-view" aria-labelledby="import-title">
      <p className="eyebrow">Your private record</p>
      <h1 id="import-title">Import a statement</h1>
      <p className="intro">Add another month or account. Your statements stay on this device.</p>
      <div className="start-choice primary-choice import-panel">
        {record === "unknown" ? <>
          <p role="status">Your local record could not be checked.</p>
          <button className="button secondary" type="button" onClick={() => { setRecord("checking"); setAttempt((value) => value + 1); }}>Try again</button>
        </> : <StatementImport ready={record === "own"} demoIsActive={record === "demo"} onDemoChange={(isDemo) => setRecord(isDemo ? "demo" : "own")} onCleared={onCleared} onRecordChanged={onImported} />}
      </div>
    </section>
  );
}
