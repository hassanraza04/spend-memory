import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const root = resolve(__dirname, "../..");
const dataRoot = resolve(root, ".playwright/worker-0");
const apiPort = process.env.PLAYWRIGHT_API_PORT ?? "8000";
const webPort = process.env.PLAYWRIGHT_WEB_PORT ?? "3000";

export default defineConfig({
  testDir: "tests/e2e",
  fullyParallel: false,
  workers: 1,
  timeout: 60_000,
  expect: {
    timeout: 10_000,
    toHaveScreenshot: { pathTemplate: "{testDir}/{testFilePath}-snapshots/{arg}-{platform}{ext}" },
  },
  use: {
    baseURL: `http://127.0.0.1:${webPort}`,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: `mkdir -p ${dataRoot} && UV_CACHE_DIR=.uv-cache SPEND_MEMORY_APP_DATA_ROOT=${dataRoot} SPEND_MEMORY_DATA_DIRECTORY=${dataRoot}/data DUCKDB_PATH=${dataRoot}/spend-memory.duckdb SPEND_MEMORY_ALLOWED_WEB_ORIGIN=http://127.0.0.1:${webPort} uv run uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port ${apiPort}`,
      cwd: root,
      url: `http://127.0.0.1:${apiPort}/api/v1/health`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "ignore",
    },
    {
      command: `SPEND_MEMORY_API_URL=http://127.0.0.1:${apiPort} pnpm --dir apps/web build && SPEND_MEMORY_API_URL=http://127.0.0.1:${apiPort} pnpm --dir apps/web start --port ${webPort}`,
      cwd: root,
      url: `http://127.0.0.1:${webPort}`,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
      stderr: "ignore",
    },
  ],
});
