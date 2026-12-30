import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactsPage from "../src/pages/ContactsPage";
import SearchPage from "../src/pages/SearchPage";
import SettingsPage from "../src/pages/SettingsPage";

afterEach(() => vi.restoreAllMocks());

const base = { aliases: [], tags: [], follow_cycle_days: null };

test("settings save does not crash without presets in response", async () => {
  vi.spyOn(api, "getModelConfig").mockResolvedValue({
    kind: "ollama",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
    ollama_model: "qwen2.5:7b",
    has_key: false,
    ollama_ready: true,
  } as never);
  vi.spyOn(api, "saveModelConfig").mockResolvedValue({
    kind: "ollama",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
    ollama_model: "qwen2.5:7b",
    has_key: false,
    ollama_ready: true,
  } as never);
  vi.spyOn(api, "getDataPath").mockResolvedValue({ path: "C:/x.db", dir: "C:/" });
  vi.spyOn(api, "getDataStats").mockResolvedValue({ contacts: 1, messages: 2, facts: 3, db_bytes: 1 });
  render(
    <MemoryRouter>
      <SettingsPage />
    </MemoryRouter>
  );
  fireEvent.click(await screen.findByRole("button", { name: /保存模型设置/ }));
  expect(await screen.findByText(/已保存/)).toBeTruthy();
});

test("starring refreshes counts and reorders list", async () => {
  vi.spyOn(api, "getToday").mockResolvedValue({ overdue: [], due_soon: [], birthdays: [], quiet: [] });
  const getContacts = vi
    .spyOn(api, "getContacts")
    .mockResolvedValueOnce({
      items: [{ ...base, id: 1, primary_name: "甲", is_starred: 0 }],
      total: 1,
    })
    .mockResolvedValue({
      items: [{ ...base, id: 1, primary_name: "甲", is_starred: 1 }],
      total: 1,
    });
  const counts = vi.spyOn(api, "getContactCounts").mockResolvedValue({ people: 1, starred: 1 });
  vi.spyOn(api, "setStarred").mockResolvedValue({ ...base, id: 1, primary_name: "甲", is_starred: 1 });
  render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
  fireEvent.click(await screen.findByRole("button", { name: "星标 甲" }));
  await waitFor(() => expect(counts).toHaveBeenCalled());
  await waitFor(() => expect(screen.getByRole("button", { name: "取消星标 甲" })).toBeTruthy());
});

test("clearing search input resets stale results", async () => {
  vi.spyOn(api, "searchMessages").mockResolvedValue({
    items: [
      { message_id: 1, contact_id: 2, contact_name: "乙", ts: "2026-01-01T10:00:00", text: "一条普通聊天" },
    ],
    total: 1,
    has_more: false,
  });
  render(
    <MemoryRouter>
      <SearchPage />
    </MemoryRouter>
  );
  const input = screen.getByLabelText("搜索");
  fireEvent.change(input, { target: { value: "命中" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  expect(await screen.findByText("一条普通聊天")).toBeTruthy();
  fireEvent.change(input, { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  await waitFor(() => expect(screen.queryByText("一条普通聊天")).toBeNull());
  expect(screen.getByText("请输入要查找的关键词")).toBeTruthy();
});
