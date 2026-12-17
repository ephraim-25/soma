import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The frontend talks to the backend over plain HTTP on localhost;
  // no Next rewrites needed — NEXT_PUBLIC_API_URL is read client-side.
};

export default nextConfig;
