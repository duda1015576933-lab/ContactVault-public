import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./tests/setup.ts",
    globals: true,
    // 覆盖率插桩会显著拖慢 jsdom 集成用例；5s 默认值在 5 轮门禁里会误报超时。
    testTimeout: 20000,
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/main.tsx"],
      reporter: ["text", "json", "clover"],
      reportsDirectory: "./coverage",
      // 不做硬阈值：阈值由 scripts/quality-gate.ps1 统一断言，
      // 避免补测完成前就把 CI 卡死（技术债见 docs/前端覆盖率技术债.md）。
    },
  },
});
