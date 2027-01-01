const demoWorkspaceKey = "spend-memory-demo-workspace";

export function demoWorkspaceIsMarked(): boolean {
  try {
    return window.localStorage?.getItem(demoWorkspaceKey) === "true";
  } catch {
    return false;
  }
}

export function markDemoWorkspace(isDemo: boolean) {
  try {
    if (isDemo) window.localStorage?.setItem(demoWorkspaceKey, "true");
    else window.localStorage?.removeItem(demoWorkspaceKey);
  } catch {
    // Local storage can be unavailable in private browsing.
  }
}
