import type { NextConfig } from "next";

// Proxy optionnel : avec BACKEND_URL (serveur) et NEXT_PUBLIC_API_URL=/api
// (navigateur), l'API est servie par le domaine du frontend. Le cookie de
// session reste ainsi sur un seul domaine (sinon : HTTP 401 en ligne).
const backendUrl = process.env.BACKEND_URL?.replace(/\/+$/, "");

const nextConfig: NextConfig = {
  async rewrites() {
    return backendUrl
      ? [{ source: "/api/:path*", destination: `${backendUrl}/:path*` }]
      : [];
  },
};

export default nextConfig;
