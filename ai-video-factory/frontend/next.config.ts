import type { NextConfig } from "next";

// ブラウザからは同一オリジンの /api/* を呼び、Next.js が FastAPI に転送する。
// こうすると <video src="/api/files/..."> も同一オリジンで再生でき、APIキーはブラウザに一切出ない。
const API_ORIGIN = process.env.API_ORIGIN ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_ORIGIN}/api/:path*` }];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
};

export default nextConfig;
