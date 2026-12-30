import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import TodayPage from "../src/pages/TodayPage";

function renderPage() {
  return render(
    <MemoryRouter>
      <TodayPage />
    </MemoryRouter>
  );
}

const FULL_TODAY = {
  overdue: [
    {
      id: 1,
      primary_name: "张三",
      aliases: [],
      follow_cycle_days: 30,
      last_contact_at: "2026-10-01T10:00:00",
      next_due_at: "2026-10-31T10:00:00",
    },
  ],
  due_soon: [
    {
      id: 2,
      primary_name: "李四",
      aliases: [],
      follow_cycle_days: 14,
      last_contact_at: "2026-11-20T10:00:00",
      next_due_at: "2026-12-04T10:00:00",
    },
  ],
  birthdays: [
    {
      id: 3,
      primary_name: "王五",
      value: "12月1日",
      date: "2026-12-01",
      days: 2,
      last_contact_at: null,
    },
  ],
  quiet: [
    {
      id: 4,
      primary_name: "赵六",
      last_contact_at: "2024-01-01T10:00:00",
      days: 400,
      has_cycle: false,
      last_text: "好久不见",
    },
  ],
};

afterEach(() => vi.restoreAllMocks());

test("展示逾期、即将到期、生日与久未联系，并可标记已联系后撤销", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue(FULL_TODAY as never);
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 3, messages: 10, facts: 2, db_bytes: 1024 } as never);
  const touch = vi.spyOn(api, "touchContact").mockResolvedValue({
    previous: "2026-10-01T10:00:00",
    followup_id: 1,
    event_id: 2,
  } as never);
  const undo = vi.spyOn(api, "undoTouch").mockResolvedValue({ ok: true } as never);

  renderPage();
  expect(await screen.findByText("张三")).toBeInTheDocument();
  expect(screen.getByText("李四")).toBeInTheDocument();
  expect(screen.getByText("王五")).toBeInTheDocument();
  expect(screen.getByText("赵六")).toBeInTheDocument();
  expect(screen.getAllByText(/逾期/).length).toBeGreaterThan(0);
  expect(screen.getByText(/2 天后/)).toBeInTheDocument();

  fireEvent.click(screen.getAllByRole("button", { name: "已联系" })[0]);
  await waitFor(() => expect(touch).toHaveBeenCalledWith(1, { channel: "微信" }));
  const undoBtn = await screen.findByRole("button", { name: /撤销/ });
  fireEvent.click(undoBtn);
  await waitFor(() => expect(undo).toHaveBeenCalled());
});

test("snooze 与 90 天内不提醒调用后端", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue(FULL_TODAY as never);
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 3, messages: 10, facts: 2, db_bytes: 1024 } as never);
  const snooze = vi.spyOn(api, "snoozeContact").mockResolvedValue({ snoozed_until: "2026-12-06" } as never);

  renderPage();
  await screen.findByText("张三");
  fireEvent.click(screen.getAllByRole("button", { name: /稍后 7 天/ })[0]);
  await waitFor(() => expect(snooze).toHaveBeenCalledWith(1, 7));
  fireEvent.click(screen.getAllByRole("button", { name: "90 天内不提醒" })[0]);
  await waitFor(() => expect(snooze).toHaveBeenCalledWith(1, 90));
});

test("空态与读取失败重试", async () => {
  const getToday = vi.spyOn(api, "getToday");
  getToday.mockResolvedValue({ overdue: [], due_soon: [], birthdays: [], quiet: [] } as never);
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 5, messages: 0, facts: 0, db_bytes: 0 } as never);
  renderPage();
  expect(await screen.findByText("今天没有要处理的事")).toBeInTheDocument();

  getToday.mockRejectedValue(new Error("后端挂了"));
  const { unmount } = renderPage();
  expect(await screen.findByText("今日提醒暂时读不出来")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
  unmount();
});
test("今日列表「稍后 7 天」调用延后接口", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [
      {
        id: 3,
        primary_name: "样例乙",
        last_contact_at: "2026-11-01T09:00:00",
        days: 20,
        has_cycle: true,
        due_in_days: 0,
      },
    ],
    birthdays: [],
    quiet: [],
  } as never);
  const snooze = vi.spyOn(api, "snoozeContact").mockResolvedValue({ snoozed_until: "2026-12-01" } as never);

  renderPage();
  await screen.findByText("样例乙");
  fireEvent.click(screen.getByRole("button", { name: "稍后 7 天" }));
  await waitFor(() => expect(snooze).toHaveBeenCalled());
});

test("空库显示三步引导与抽取入口", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [],
  } as never);
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 0, messages: 0, facts: 0 } as never);

  renderPage();
  expect(await screen.findByText(/三步，把聊天变成能用的档案/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /打开抽取队列/ })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /去导入/ })).toBeInTheDocument();
});

test("很久没聊支持只看星标与已设关系筛选，以及按关系套用默认周期", async () => {
  const getTodaySpy = vi.spyOn(api, "getToday").mockResolvedValue({
    overdue: [],
    due_soon: [],
    birthdays: [],
    quiet: [
      {
        id: 10,
        primary_name: "星标老友",
        last_contact_at: "2025-01-01T10:00:00",
        days: 200,
        has_cycle: false,
        is_starred: true,
        relation: "friend",
      },
    ],
    quiet_total: 1,
    quiet_days: 90,
    quiet_limit: 12,
    default_cycle_days: 30,
    snooze_days: 7,
    relation_cycle_candidates: 2,
  } as never);
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 2, messages: 10, facts: 1, db_bytes: 512 } as never);
  const applySpy = vi.spyOn(api, "applyRelationCycles").mockResolvedValue({ updated: 2 });

  renderPage();
  expect(await screen.findByText("星标老友")).toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("只看星标与已设关系"));
  await waitFor(() => expect(getTodaySpy).toHaveBeenCalledWith(true));

  fireEvent.click(screen.getByRole("button", { name: /按关系套用默认周期/ }));
  await waitFor(() => expect(applySpy).toHaveBeenCalledTimes(1));
  expect(await screen.findByText("已为 2 位联系人套用默认周期。")).toBeInTheDocument();
});
