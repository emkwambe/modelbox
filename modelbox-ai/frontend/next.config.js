/** @type {import('next').NextConfig} */

// Where the Next.js server forwards /api/*. The browser only ever talks to
// the UI's own origin, so the backend needs no published port and no URL is
// inlined into the client bundle. This file is evaluated when the image is
// built, so the image carries the compose service name; MODELBOX_BACKEND_URL
// exists for `next dev` against a backend on localhost.
const BACKEND_URL = process.env.MODELBOX_BACKEND_URL ?? 'http://modelbox-backend:8000';

const nextConfig = {
  reactStrictMode: true,
  // Standalone output produces a minimal server bundle for the Docker image.
  output: 'standalone',
  webpack(config) {
    // Monaco names a default worker by URL in this one file, and webpack would
    // copy that module as it stands, imports and all. MonacoEditor.ts gives
    // Monaco its workers, so the default is never used: leave the URL alone.
    config.module.rules.push({
      test: /monaco-editor[\\/]esm[\\/]vs[\\/]editor[\\/]browser[\\/]services[\\/]editorWorkerService\.js$/,
      parser: { url: false },
    });
    return config;
  },
  async rewrites() {
    return [
      // The backend's liveness probe sits at /health, outside /api. Forwarding
      // it lets the appliance be monitored on its one published port. First,
      // because rewrites apply in order and the next one would claim it.
      { source: '/api/health', destination: `${BACKEND_URL}/health` },
      { source: '/api/:path*', destination: `${BACKEND_URL}/api/:path*` },
    ];
  },
};

module.exports = nextConfig;
