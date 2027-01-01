import type { NextConfig } from "next";

import { localApiOrigin } from "./src/lib/api-origin";

const apiOrigin = localApiOrigin();

const nextConfig: NextConfig = {
  experimental: {
    // Longer than the slowest import: the PDF check (5 s) and parser (180 s) limits
    // in the API's ImportLimits, plus saving the rows and refreshing activity.
    proxyTimeout: 300_000,
  },
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }];
  },
};

export default nextConfig;
