/** @type {import('next').NextConfig} */
const nextConfig = {
  // `output: standalone` emits a self-contained server with only the modules
  // actually imported. Without it the runtime image needs the full node_modules
  // tree, which roughly triples the image for no benefit.
  output: "standalone",

  // The dashboard is bound to loopback, so no public asset CDN is involved and
  // there is nothing to optimize for. Kept explicit so the intent is not read
  // as an oversight.
  poweredByHeader: false,

  reactStrictMode: true,
};

export default nextConfig;
