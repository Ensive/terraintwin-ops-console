import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 4173,
    proxy: { "/api": { target: process.env.TERRAIN_API_PROXY || 'http://127.0.0.1:4180', ws: true } },
  },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
