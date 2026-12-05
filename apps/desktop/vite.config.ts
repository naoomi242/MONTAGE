import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// En développement, l'interface (port 5173) parle au moteur Python (port 8765).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8765", ws: true },
    },
  },
});
