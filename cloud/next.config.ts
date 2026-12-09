import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Servidor autocontenido (.next/standalone) para la imagen de Docker de la VPS (Dockerfile).
  // Vercel lo ignora.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    // `forbidden()` y app/forbidden.tsx: las páginas protegidas responden 403 a quien
    // no tiene el rol (src/lib/auth/guards.ts, guardPage).
    authInterrupts: true,
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
