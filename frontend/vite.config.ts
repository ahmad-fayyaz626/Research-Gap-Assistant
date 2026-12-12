import { defineConfig } from "vite";
export default defineConfig({
  server: {
    host: "127.0.0.1",
    proxy: { "/research": "http://127.0.0.1:8000" },
  },
});
