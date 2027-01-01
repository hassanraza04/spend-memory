"use client";

import { useState } from "react";

import { ApiClient, ApiClientError } from "../lib/api";
import { demoWorkspaceIsMarked, markDemoWorkspace } from "../lib/demo-workspace";
import { StatementImport } from "./statement-import";

type DemoState = "none" | "loading" | "active" | "blocked" | "failed";

const api = new ApiClient();

export function FirstRun({ onReady, onDemoReady, ready = true }: Readonly<{ onReady?: () => void; onDemoReady?: () => void; ready?: boolean }> = {}) {
  const [demoState, setDemoState] = useState<DemoState>(() => (
    typeof window !== "undefined" && demoWorkspaceIsMarked() ? "active" : "none"
  ));

  async function startDemo() {
    setDemoState("loading");
    try {
      await api.resetDemo();
      markDemoWorkspace(true);
      setDemoState("active");
      onDemoReady?.();
      onReady?.();
    } catch (error) {
      setDemoState(error instanceof ApiClientError && error.code === "non_demo_imports_present" ? "blocked" : "failed");
    }
  }

  async function clearDemo() {
    await api.deleteLocalData();
    markDemoWorkspace(false);
    setDemoState("none");
  }

  return (
    <section className="first-run" aria-labelledby="monthly-question">
      <p className="eyebrow">Your private record</p>
      <h1 id="monthly-question">What happened this month?</h1>
      <p className="intro">Start with a statement, or take a quiet look around with made-up records.</p>

      <div className="start-choices">
        <article className="start-choice primary-choice">
          <p className="choice-number">01</p>
          <h2>Bring in a statement</h2>
          <p>Your statements stay on this device.</p>
          <StatementImport ready={ready} demoIsActive={demoState === "active"} onClearDemo={clearDemo} onImported={onReady} />
        </article>
        <article className="start-choice">
          <p className="choice-number">02</p>
          <h2>See how it feels</h2>
          <p>Explore synthetic demo data. It is clearly labelled and never mixes with your own records.</p>
          <button className="button secondary" type="button" onClick={() => void startDemo()} disabled={!ready || demoState === "loading" || demoState === "active"}>
            Explore the synthetic demo
          </button>
          <p className="import-status" aria-live="polite">
            {demoState === "loading" && "Preparing the synthetic demo."}
            {demoState === "blocked" && "The demo cannot replace your imported records."}
            {demoState === "failed" && "We could not prepare the synthetic demo. Try again."}
          </p>
        </article>
      </div>
    </section>
  );
}
