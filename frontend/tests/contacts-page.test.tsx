import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactsPage from "../src/pages/ContactsPage";

const CONTACT = {
  id: 1,
  primary_name: "张三",
  aliases: ["小张"],
  tags: ["同学", "球友", "旧同事", "第四个标签"],
  follow_cycle_days: 30,
  last_contact_at: "2026-11-20T10:00:00",
  message_count: 120,
  fact_count: 5,
  is_starred: 0,
  is_demo: 1,
  relation: "friend",
  last_text: "周五打球？",
};

function renderPage() {
  return render(
    <MemoryRouter>
      <ContactsPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  window.localStorage.clear();
  vi.spyOn(api, "getContactCounts").mockResolvedValue({ people: 3, starred: 1, archived: 2, untouched: 4, service: 5 });
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [CONTACT as never], total: 2 });
});

afterEach(() => vi.restoreAllMocks());

test("渲染联系人卡片、关系与星标按钮", async () => {
  renderPage();
  expect(await screen.findByText("张三", {}, { timeout: 2000 })).toBeInTheDocument();
  expect(screen.getByText(/别名 · 小张/)).toBeInTheDocument();
  expect(screen.getByText("示例")).toBeInTheDocument();
  expect(screen.getByText("同学")).toBeInTheDocument();
  expect(screen.getByText(/今天到期|天后到期|逾期|正常|未记录/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "星标 张三" })).toBeInTheDocument();
  expect(screen.getAllByText(/已显示/).length).toBeGreaterThan(0);
});

test("星标切换与加载更多", async () => {
  const star = vi.spyOn(api, "setStarred").mockResolvedValue({ ...CONTACT, is_starred: 1 } as never);
  const other = { ...CONTACT, id: 2, primary_name: "李四", tags: [], aliases: [], relation: "other" };
  const getContacts = vi.spyOn(api, "getContacts");
  getContacts.mockResolvedValueOnce({ items: [CONTACT as never], total: 2 });
  getContacts.mockResolvedValueOnce({ items: [other as never], total: 2 });

  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "星标 张三" }, { timeout: 2000 }));
  await waitFor(() => expect(star).toHaveBeenCalledWith(1, true));

  fireEvent.click(screen.getByRole("button", { name: "加载更多" }));
  expect(await screen.findByText("李四")).toBeInTheDocument();
});

test("视图切换、排序、关系筛选与搜索", async () => {
  const getContacts = vi.spyOn(api, "getContacts");
  getContacts.mockResolvedValue({ items: [], total: 0 });
  renderPage();
  expect(await screen.findByText("还没有联系人，去导入聊天记录吧")).toBeInTheDocument();

  fireEvent.change(screen.getByPlaceholderText("搜索姓名或别名"), { target: { value: "张" } });
  expect(await screen.findByText("没有匹配的联系人")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "清空搜索" }));

  fireEvent.change(screen.getByLabelText("排序方式"), { target: { value: "name" } });
  fireEvent.change(screen.getByLabelText("按关系筛选"), { target: { value: "family" } });

  fireEvent.click(screen.getByRole("button", { name: /星标/ }));
  expect(await screen.findByText("还没有星标联系人")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "回到我的人脉" }));

  fireEvent.click(screen.getByRole("button", { name: /已归档/ }));
  expect(await screen.findByText("没有已归档的联系人")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /待确认/ }));
  expect(await screen.findByText("没有待确认的联系人")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /服务号/ }));
  expect(await screen.findByText("没有服务号 / 机构")).toBeInTheDocument();
});

test("空档案引导（示例/导入）与密度切换", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [], total: 0 });
  const demo = vi.spyOn(api, "seedDemo").mockResolvedValue({ contact_id: 9 } as never);
  renderPage();
  expect(await screen.findByText("还没有联系人，去导入聊天记录吧")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /先看一份示例档案/ }));
  await waitFor(() => expect(demo).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: "紧凑视图" }));
  expect(screen.getByRole("button", { name: "紧凑视图（已开）" })).toBeInTheDocument();
});

test("批量选择、排队抽取与套用周期", async () => {
  const batch = vi.spyOn(api, "batchExtract").mockResolvedValue({ started: 1, skipped: 0 } as never);
  const cycle = vi.spyOn(api, "setCycleBulk").mockResolvedValue({ updated: 1 } as never);
  renderPage();
  await screen.findByText("张三", {}, { timeout: 2000 });

  fireEvent.click(screen.getByRole("button", { name: "批量操作" }));
  fireEvent.click(screen.getByLabelText("选择 张三"));
  fireEvent.click(screen.getByRole("button", { name: /排队抽取/ }));
  await waitFor(() => expect(batch).toHaveBeenCalled());
  expect(await screen.findByText(/已排队 1 位/)).toBeInTheDocument();

  fireEvent.click(screen.getByLabelText("选择 张三"));
  fireEvent.change(screen.getByDisplayValue("30 天"), { target: { value: "60" } });
  fireEvent.click(screen.getByRole("button", { name: "套用周期" }));
  await waitFor(() => expect(cycle).toHaveBeenCalledWith([1], 60));

  fireEvent.click(screen.getByRole("button", { name: "清空周期" }));
  await waitFor(() => expect(cycle).toHaveBeenCalledWith([1], null));

  fireEvent.click(screen.getAllByRole("button", { name: "退出批量" })[0]);
  expect(screen.queryByRole("region", { name: "批量操作" })).not.toBeInTheDocument();
});

test("已归档联系人取消归档，错误态可重试", async () => {
  const unarchive = vi.spyOn(api, "archiveContact").mockResolvedValue({ ok: true } as never);
  const getContacts = vi.spyOn(api, "getContacts");
  getContacts.mockResolvedValue({ items: [{ ...CONTACT, id: 3 } as never], total: 1 });
  renderPage();
  await screen.findByText("张三", {}, { timeout: 2000 });

  fireEvent.click(screen.getByRole("button", { name: /已归档/ }));
  const btn = await screen.findByRole("button", { name: "取消归档" });
  fireEvent.click(btn);
  await waitFor(() => expect(unarchive).toHaveBeenCalledWith(3, false));

  getContacts.mockRejectedValue(new Error("后端挂了"));
  fireEvent.click(screen.getAllByRole("button", { name: /我的人脉/ })[0]);
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.getByText("联系人读不出来")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
});