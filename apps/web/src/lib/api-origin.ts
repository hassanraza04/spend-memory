function isLocalOrigin(origin: string) {
  try {
    const url = new URL(origin);
    return url.protocol === "http:"
      && ["127.0.0.1", "localhost", "[::1]", "api"].includes(url.hostname);
  } catch {
    return false;
  }
}

export function localApiOrigin(value = process.env.SPEND_MEMORY_API_URL): string {
  const origin = value ?? "http://127.0.0.1:8000";
  if (!isLocalOrigin(origin)) throw new Error("SPEND_MEMORY_API_URL must be a local API origin");
  return origin;
}
