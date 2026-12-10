import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { eventValidatorAlias } from "./build/event-validator.mjs";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: eventValidatorAlias() },
  worker: { format: "es" },
  define: {
    'import.meta.env.VITE_TERRAIN_PREVIEW': JSON.stringify(process.env.VITE_TERRAIN_PREVIEW ?? 'false'),
  },
  server: {
    host: "127.0.0.1",
    port: 4173,
    proxy: { "/api": { target: process.env.TERRAIN_API_PROXY || 'http://127.0.0.1:4180', ws: true } },
  },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
