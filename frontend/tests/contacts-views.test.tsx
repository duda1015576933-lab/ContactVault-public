import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactsPage from "../src/pages/ContactsPage";

afterEach(() => vi.restoreAllMocks());

const base = {
  aliases: [],
  tags: [],
  follow_cycle_days: null,
  last_contact_at: "2026-11-01T10:00:00",
};

test("shows message and fact counts on cards", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({ overdue: [], due_soon: [], birthdays: [], quiet: [] });
  vi.spyOn(api, "getContacts").mockResolvedValue({
    items: [
      {
        ...base,
        id: 1,
        primary_name: "有内容的人",
        message_count: 120,
        fact_count: 8,
        last_text: "最近在准备换工作",
      },
    ],
    total: 1,
  });
  render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
  expect(await screen.findByText("有内容的人")).toBeTruthy();
  expect(screen.getByText("120 条消息")).toBeTruthy();
  expect(screen.getByText("8 条画像")).toBeTruthy();
  expect(screen.getByText(/最近在准备换工作/)).toBeTruthy();
});

test("empty vault stays empty and offers opt-in demo", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({ overdue: [], due_soon: [], birthdays: [], quiet: [] });
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [], total: 0 });
  const seed = vi.spyOn(api, "seedDemo").mockResolvedValue({ contact_id: 2, created: true });
  render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
  expect(await screen.findByText("还没有联系人，去导入聊天记录吧")).toBeTruthy();
  expect(seed).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: /先看一份示例档案/ })).toBeTruthy();
});
