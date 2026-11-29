import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import TodayPage from "../src/pages/TodayPage";

const STATS = { contacts: 12, messages: 345, facts: 67, db_bytes: 1024 };

beforeEach(() => {
  // 统计请求必须在挂载期确定性完成：若它晚于卸载才 settle，
  // TodayPage 的 `if (alive)` 分支命中数会随调度漂移（覆盖率抖动来源）。
  vi.spyOn(api, "getDataStats").mockResolvedValue(STATS);
});

afterEach(() => vi.restoreAllMocks());

function renderPage() {
  return render(
    <MemoryRouter>
      <TodayPage />
    </MemoryRouter>
  );
}

async function flushMount() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

test("shows empty state when nothing to do", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [],
  });
  renderPage();
  await flushMount();
  expect(await screen.findByText("今天没有要处理的事")).toBeTruthy();
});

test("lists overdue contact and birthdays", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [
      {
        id: 7,
        primary_name: "老王",
        aliases: [],
        follow_cycle_days: 30,
        last_contact_at: "2026-10-01T10:00:00",
        next_due_at: "2026-10-31T10:00:00",
      },
    ],
    due_soon: [],
    birthdays: [
      { id: 8, primary_name: "小李", value: "11月28日", date: "2026-11-28", days: 2, last_contact_at: null },
    ],
    quiet: [],
  });
  renderPage();
  await flushMount();
  expect(await screen.findByText("老王")).toBeTruthy();
  expect(screen.getAllByText(/逾期/).length).toBeGreaterThan(0);
  expect(screen.getByText("小李")).toBeTruthy();
  expect(screen.getByText(/2 天后/)).toBeTruthy();
});

test("snooze action calls backend", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [
      { id: 9, primary_name: "老同学", last_contact_at: "2024-01-01T10:00:00", days: 400, has_cycle: false },
    ],
  });
  const snooze = vi.spyOn(api, "snoozeContact").mockResolvedValue({ snoozed_until: "2026-12-04" });
  renderPage();
  await flushMount();
  fireEvent.click(await screen.findByRole("button", { name: "稍后 7 天" }));
  expect(snooze).toHaveBeenCalledWith(9, 7);
});

test("quiet list shows only staleness, no last message quote", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [
      {
        id: 9,
        primary_name: "老同学",
        last_contact_at: "2024-01-01T10:00:00",
        days: 400,
        has_cycle: false,
        last_text: "好久不见，最近在忙什么",
      },
    ],
  });
  renderPage();
  await flushMount();
  expect(await screen.findByText("老同学")).toBeTruthy();
  expect(screen.queryByText(/好久不见/)).toBeNull();
});
