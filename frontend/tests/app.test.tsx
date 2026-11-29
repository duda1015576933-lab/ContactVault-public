import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import App from "../src/App";

beforeEach(() => {
  // 首屏请求必须确定性完成：否则它们的 then/catch 分支会随调度在卸载前后浮动，
  // 直接表现为 App.tsx 行/分支覆盖率跨次漂移（EX-05 定位到的抖动文件）。
  vi.spyOn(api, "getLockStatus").mockResolvedValue({
    enabled: false,
    locked: false,
    timeout_minutes: 5,
  });
  vi.spyOn(api, "getMeta").mockResolvedValue({ disclaimer_acked: true });
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [],
  });
  vi.spyOn(api, "getDataStats").mockResolvedValue({
    contacts: 0,
    messages: 0,
    facts: 0,
    db_bytes: 0,
  });
});

afterEach(() => vi.restoreAllMocks());

async function flushMount() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

test("app renders navigation without an external router wrapper", async () => {
  render(<App />);
  await flushMount();
  // 桌面与移动导航同时在 DOM 中，取第一个即可
  expect((await screen.findAllByRole("link", { name: "联系人" })).length).toBeGreaterThan(0);
  expect(screen.getAllByRole("link", { name: "导入" }).length).toBeGreaterThan(0);
  expect(screen.getByRole("navigation", { name: "移动端主导航" })).toBeTruthy();
});

test("backend failure shows a readable error instead of a blank page", async () => {
  vi.mocked(api.getToday).mockRejectedValue(new Error("网络不可用"));
  vi.mocked(api.getDataStats).mockRejectedValue(new Error("网络不可用"));
  vi.mocked(api.getLockStatus).mockRejectedValue(new Error("网络不可用"));

  render(<App />);
  await flushMount();

  expect(await screen.findByText("今日提醒暂时读不出来")).toBeTruthy();
  expect(screen.getByRole("alert")).toBeTruthy();
});

test("delayed backend probe marks ready and records the disclaimer ack", async () => {
  vi.useFakeTimers();
  try {
    vi.mocked(api.getMeta).mockResolvedValue({ disclaimer_acked: true });
    render(<App />);
    // 探测被刻意延后 500ms（避免与首屏请求抢数据库连接），必须显式推进时间
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(api.getMeta).toHaveBeenCalledTimes(1);
    // 同意内容随「双同意」升级，本地键也升到 v2
    expect(window.localStorage.getItem("cv.disclaimer.v2")).toBe("1");
  } finally {
    vi.useRealTimers();
  }
});