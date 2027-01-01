import { readFileSync } from "node:fs";

import { expect, it } from "vitest";

import nextConfig from "../../next.config";

it("waits longer than the slowest statement the API will read", () => {
  const repository = readFileSync("../api/spend_memory/storage/repository.py", "utf8");
  const seconds = (name: string) => Number(repository.match(new RegExp(`${name}: float = ([\\d.]+)`))?.[1]);
  const reading = seconds("pdf_preflight_timeout_seconds") + seconds("parser_timeout_seconds");

  expect(nextConfig.experimental?.proxyTimeout).toBeGreaterThanOrEqual((reading + 60) * 1000);
});
