import type { NextConfig } from "next";

// Self-hosted (Docker / `next start`): /api/* is proxied to FastAPI so the browser talks
// to a single origin; rewrites are resolved at build time, so set BACKEND_URL before
// `next build`. On Vercel the browser calls the API directly via NEXT_PUBLIC_API_URL.
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
const direct = Boolean(process.env.NEXT_PUBLIC_API_URL);

const nextConfig: NextConfig = {
  output: process.env.VERCEL ? undefined : "standalone",
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return direct ? [] : [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
