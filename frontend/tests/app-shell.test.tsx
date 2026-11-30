import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import App from "../src/App";

vi.mock("../src/pages/TodayPage", () => ({ default: () => <div>今日页桩</div> }));
vi.mock("../src/pages/SearchPage", () => ({ default: () => <div>搜索页桩</div> }));

function renderApp() {
  return render(<App />);
}

beforeEach(() => {
  window.location.hash = "";
  vi.spyOn(api, "getLockStatus").mockResolvedValue({ enabled: false, locked: false, timeout_minutes: 5 } as never);
  vi.spyOn(api, "getMeta").mockResolvedValue({ disclaimer_acked: true, wechat_read_risk_acked: true } as never);
  window.localStorage.clear();
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  window.location.hash = "";
  vi.restoreAllMocks();
});

test("未知路由显示 404 并保留导航", async () => {
  window.location.hash = "#/definitely-missing";
  renderApp();
  expect(await screen.findByRole("heading", { name: "这页不存在" })).toBeInTheDocument();
  expect(screen.getByRole("navigation", { name: "主导航" })).toBeInTheDocument();
});

test("Ctrl+K 跳转搜索页", async () => {
  renderApp();
  await screen.findByText("今日页桩");
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  expect(await screen.findByText("搜索页桩")).toBeInTheDocument();
});

test("主内容跳过链接指向 main 区域", async () => {
  renderApp();
  await screen.findByText("今日页桩");
  const skip = screen.getByRole("link", { name: "跳到主要内容" });
  fireEvent.click(skip);
  expect(document.getElementById("main")).not.toBeNull();
});

test("免责声明事件拉起弹层并可关闭", async () => {
  renderApp();
  await screen.findByText("今日页桩");
  window.dispatchEvent(new Event("cv:disclaimer"));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toBeInTheDocument();
  const close = within(dialog).getAllByRole("button").at(-1) as HTMLElement;
  fireEvent.click(close);
});

test("应用锁生效时展示锁屏", async () => {
  vi.spyOn(api, "getLockStatus").mockResolvedValue({ enabled: true, locked: true, timeout_minutes: 5 } as never);
  renderApp();
  await waitFor(() => expect(screen.queryByText("今日页桩")).not.toBeInTheDocument());
  expect(document.body.textContent).toMatch(/PIN|锁定/);
});

test("侧栏「使用须知」打开弹层", async () => {
  renderApp();
  await screen.findByText("今日页桩");
  fireEvent.click(screen.getByRole("button", { name: "使用须知" }));
  expect(await screen.findByRole("dialog")).toBeInTheDocument();
});


test("已启用锁时可一键立即锁定", async () => {
  vi.spyOn(api, "getLockStatus").mockResolvedValue({ enabled: true, locked: false, timeout_minutes: 5 } as never);
  const lock = vi.spyOn(api, "lockApp").mockResolvedValue({ ok: true, locked: true } as never);
  renderApp();
  await screen.findByText("今日页桩");
  fireEvent.click(screen.getByRole("button", { name: "立即锁定" }));
  await waitFor(() => expect(lock).toHaveBeenCalled());
});
