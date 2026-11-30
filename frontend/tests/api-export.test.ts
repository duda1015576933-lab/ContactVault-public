import { afterEach, expect, test, vi } from "vitest";
import { exportContactMarkdown } from "../src/api";

afterEach(() => {
  vi.restoreAllMocks();
  // @ts-expect-error 测试里临时挂的桩
  delete globalThis.fetch;
});

test("导出 Markdown 解析 RFC5987 文件名并触发下载", async () => {
  const clicked: string[] = [];
  const createElement = document.createElement.bind(document);
  vi.spyOn(document, "createElement").mockImplementation((tag: string) => {
    const el = createElement(tag) as HTMLElement;
    if (tag === "a") {
      Object.defineProperty(el, "click", {
        value: () => clicked.push((el as HTMLAnchorElement).download),
      });
    }
    return el;
  });
  // @ts-expect-error jsdom 未实现
  URL.createObjectURL = vi.fn(() => "blob:cv");
  // @ts-expect-error jsdom 未实现
  URL.revokeObjectURL = vi.fn();

  globalThis.fetch = vi.fn(async () => ({
    ok: true,
    headers: new Headers({
      "Content-Disposition": "attachment; filename*=UTF-8''%E6%A0%B7%E4%BE%8B%E7%94%B2.md",
    }),
    blob: async () => new Blob(["# 样例甲"], { type: "text/markdown" }),
  })) as unknown as typeof fetch;

  const name = await exportContactMarkdown(1, "兜底名");
  expect(name).toBe("样例甲.md");
  expect(clicked).toContain("样例甲.md");
});

test("导出 Markdown 失败时抛错", async () => {
  globalThis.fetch = vi.fn(async () => ({
    ok: false,
    json: async () => ({ detail: "联系人不存在" }),
    text: async () => JSON.stringify({ detail: "联系人不存在" }),
  })) as unknown as typeof fetch;

  await expect(exportContactMarkdown(9, "x")).rejects.toThrow(/联系人不存在/);
});