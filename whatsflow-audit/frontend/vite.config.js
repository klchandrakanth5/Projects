/**
 * Vite configuration for WhatsFlow Audit React.js SPA.
 * [Part: Frontend Build & Dev Server API Proxy]
 */

// Import React Vite plugin for JSX compilation and Fast Refresh.
import react from "@vitejs/plugin-react";

// Import defineConfig helper for typed Vite configuration.
import { defineConfig } from "vite";

// Export Vite configuration with dev proxy forwarding /api and /r to Django backend.
export default defineConfig({
  // Enable React plugin.
  plugins: [react()],
  // Configure local dev server proxy so Brave/browser CORS shields never block localhost API calls.
  server: {
    proxy: {
      // Forward all DRF API and OpenAPI doc requests to Django on port 8000.
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      // Forward tracked customer redirect URLs (/r/<token>/) to Django on port 8000.
      "/r": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
