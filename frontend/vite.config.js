import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// MLHUB_API / MLHUB_PORT : lancer un second front (essais) sans gêner celui sur 5173 / 8000.
const api = process.env.MLHUB_API || "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.MLHUB_PORT) || 5173,
    // /api/v1/... relayé tel quel (le backend sert sous /api/v1), WebSocket du temps réel compris
    proxy: { "/api": { target: api, ws: true } },
  },
});
