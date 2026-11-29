import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "vitest";

// jsdom 不做布局计算，宽度挤压类回归只能靠 CSS 契约守护：
// 全局 input/select/textarea{width:100%} 会让 flex 行内的 select 撑满并把它旁边的
// .pick-item 压成 0 宽（表现为姓名逐字竖排）。见 base.css 的控件规则。
function block(css: string, selector: string): string {
  const start = css.indexOf(selector + " {");
  if (start < 0) throw new Error(`selector not found: ${selector}`);
  const end = css.indexOf("}", start);
  return css.slice(start, end);
}

test("挑选页关系下拉不得继承 100% 宽度", () => {
  const css = readFileSync(resolve(__dirname, "../src/styles/relation.css"), "utf8");
  const rule = block(css, ".pick-row__relation");
  expect(rule).toContain("width: auto");
  expect(rule).toContain("white-space: nowrap");
  expect(rule).toContain("min-width");
});

test("挑选行留出左右内边距，下拉不贴列表外框", () => {
  const css = readFileSync(resolve(__dirname, "../src/styles/relation.css"), "utf8");
  const rule = block(css, ".pick-row");
  expect(rule).toContain("padding");
});

test("挑选行元信息不换行", () => {
  const css = readFileSync(resolve(__dirname, "../src/styles/pages.css"), "utf8");
  const rule = block(css, ".pick-item__meta");
  expect(rule).toContain("white-space: nowrap");
});

test(".pick-row .pick-item 保留可收缩的 flex 宽度", () => {
  const css = readFileSync(resolve(__dirname, "../src/styles/relation.css"), "utf8");
  const rule = block(css, ".pick-row .pick-item");
  expect(rule).toContain("flex: 1");
  expect(rule).toContain("min-width: 0");
});