import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // deploy/: a self-contained server.js for the Docker image
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
};

export default nextConfig;
