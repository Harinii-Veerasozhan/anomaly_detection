import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// For local development: `npm run dev` on port 5173 proxies the API to the backend on 8000.
export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    proxy: {
      "/api": { target: "http://localhost:8000", ws: true, changeOrigin: true },
    },
  },
});
