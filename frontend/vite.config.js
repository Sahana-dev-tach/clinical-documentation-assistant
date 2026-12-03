import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    // A fake base URL for tests only; fetch is always mocked, so nothing is contacted.
    env: { VITE_API_BASE_URL: "http://backend.test" },
    setupFiles: ["./src/test/setup.js"],
  },
});
