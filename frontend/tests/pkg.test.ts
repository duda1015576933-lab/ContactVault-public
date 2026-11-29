/**
 * 打包产物健康检查（PKG-01～05）。
 *
 * 单元测试跑的是源码，无法发现「dist 里 index.html 引用了不存在的 assets」这类
 * 发布事故。这里直接读 frontend/dist/index.html，校验入口与静态资源是否齐全。
 * dist 未构建时用 it.skip 明确跳过（附原因），不静默通过。
 */

import { existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// vitest 在 jsdom 下 import.meta.url 不保证是 file: 协议，改用 cwd 探测。
// 兼容两种启动方式：frontend 目录内运行，或仓库根目录用 --prefix 运行。
const candidates = [
  path.resolve(process.cwd(), "dist"),
  path.resolve(process.cwd(), "frontend", "dist"),
];
const distDir = candidates.find((dir) => existsSync(path.join(dir, "index.html")));
const distReady = Boolean(distDir);
const indexFile = distDir ? path.join(distDir, "index.html") : "";

const SKIP_REASON =
  "frontend/dist/index.html 不存在：请先在 frontend 目录执行 `npm run build` 后再运行打包检查（PKG-01～05）";

if (!distReady) {
  describe("packaged dist (PKG)", () => {
    it.skip(SKIP_REASON, () => {
      // 不会执行；保留占位以让报告中明确出现 skip 原因
    });
  });
} else {
  const html = readFileSync(indexFile, "utf8");
  const assetUrls = Array.from(
    new Set(html.match(/\/assets\/[A-Za-z0-9._-]+\.(?:js|css)/g) ?? [])
  );

  function assetPath(url: string): string {
    return path.join(distDir as string, url.replace(/^\//, ""));
  }

  describe("packaged dist (PKG)", () => {
    it("PKG-01：index.html 存在且包含 root 挂载点", () => {
      expect(html).toContain('id="root"');
      expect(html).toMatch(/<html[^>]+lang="zh-CN"/);
      expect(html).toContain("<title>人脉档案 · ContactVault</title>");
    });

    it("PKG-02：至少引用一个 JS 与一个 CSS 资源", () => {
      expect(assetUrls.length).toBeGreaterThanOrEqual(2);
      expect(assetUrls.some((url) => url.endsWith(".js"))).toBe(true);
      expect(assetUrls.some((url) => url.endsWith(".css"))).toBe(true);
    });

    it("PKG-03：每个被引用的 assets 文件都存在且非空", () => {
      expect(assetUrls.length).toBeGreaterThan(0);
      for (const url of assetUrls) {
        const file = assetPath(url);
        expect(existsSync(file), `缺少打包资源：${url}`).toBe(true);
        expect(statSync(file).size, `打包资源为空：${url}`).toBeGreaterThan(0);
      }
    });

    it("PKG-04：入口脚本以 module 方式加载并带 crossorigin", () => {
      const scriptTags = html.match(/<script[^>]*src="\/assets\/[^"]+\.js"[^>]*>/g) ?? [];
      expect(scriptTags).toHaveLength(1);
      expect(scriptTags[0]).toContain('type="module"');
      expect(scriptTags[0]).toContain("crossorigin");
    });

    it("PKG-05：样式表引用带 crossorigin，且没有引用外部 CDN 脚本/样式", () => {
      const linkTags = html.match(/<link[^>]*href="\/assets\/[^"]+\.css"[^>]*>/g) ?? [];
      expect(linkTags).toHaveLength(1);
      expect(linkTags[0]).toContain('rel="stylesheet"');
      expect(linkTags[0]).toContain("crossorigin");
      expect(html).not.toMatch(/<script[^>]+src="https?:\/\//);
      expect(html).not.toMatch(/<link[^>]+href="https?:\/\/[^"]+\.css"/);
    });

    it("PKG-06：引用路径全部落在 dist/assets 目录内", () => {
      for (const url of assetUrls) {
        expect(url.startsWith("/assets/"), `资源不在 /assets 下：${url}`).toBe(true);
        expect(path.dirname(assetPath(url))).toBe(
          path.join(distDir as string, "assets")
        );
      }
    });
  });
}