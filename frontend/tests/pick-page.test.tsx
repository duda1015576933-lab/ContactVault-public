import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import PickPage from "../src/pages/PickPage";

const CONTACTS = Array.from({ length: 45 }, (_, i) => ({
  id: i + 1,
  primary_name: `联系人${i + 1}`,
  aliases: i === 0 ? ["小一"] : [],
  tags: [],
  message_count: 100 - i,
  fact_count: i % 2,
  is_starred: i === 1 ? 1 : 0,
  relation: "other",
}));

function renderPage() {
  return render(
    <MemoryRouter>
      <PickPage />
    </MemoryRouter>
  );
}

afterEach(() => vi.restoreAllMocks());

test("加载全部联系人、推荐 30 位并提示超量", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: CONTACTS as never, total: 45 });
  renderPage();
  expect(await screen.findByText("联系人1")).toBeInTheDocument();
  expect(screen.getAllByText(/已星标|条画像/).length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: "按消息数推荐 30 位" }));
  expect(screen.getAllByText(/已选/)[0]).toHaveTextContent("30");
  expect(screen.queryByText(/超过 30 位/)).not.toBeInTheDocument();
});

test("搜索过滤、逐行改关系与批量关系", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: CONTACTS as never, total: 45 });
  const saveTags = vi.spyOn(api, "saveContactTags").mockResolvedValue({ ok: true } as never);
  const bulk = vi.spyOn(api, "setRelationBulk").mockResolvedValue({ updated: 2 } as never);

  renderPage();
  await screen.findByText("联系人1");

  fireEvent.change(screen.getByPlaceholderText(/在全部/), { target: { value: "小一" } });
  expect(screen.getByText("联系人1")).toBeInTheDocument();
  expect(screen.queryByText("联系人2")).not.toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("联系人1的关系"), { target: { value: "family" } });
  await waitFor(() => expect(saveTags).toHaveBeenCalledWith(1, { relation: "family" }));

  fireEvent.change(screen.getByPlaceholderText(/在全部/), { target: { value: "" } });
  const boxes = screen.getAllByRole("checkbox");
  fireEvent.click(boxes[0]);
  fireEvent.click(boxes[1]);
  fireEvent.change(screen.getByLabelText("批量关系"), { target: { value: "colleague" } });
  fireEvent.click(screen.getByRole("button", { name: "应用到已选" }));
  await waitFor(() => expect(bulk).toHaveBeenCalled());
});

test("清空选择、再显示 40 位与保存星标", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: CONTACTS as never, total: 45 });
  const star = vi.spyOn(api, "starBulk").mockResolvedValue({ updated: 2 } as never);
  renderPage();
  await screen.findByText("联系人1");

  const more = screen.getByRole("button", { name: /再显示 40 位/ });
  fireEvent.click(more);
  expect(screen.queryByRole("button", { name: /再显示 40 位/ })).not.toBeInTheDocument();
  expect(screen.getByText("联系人45")).toBeInTheDocument();

  const boxes = screen.getAllByRole("checkbox");
  fireEvent.click(boxes[0]);
  expect(screen.getByRole("button", { name: /星标这 1 个人/ })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /星标这 1 个人/ }));
  await waitFor(() => expect(star).toHaveBeenCalledWith([1], true));

  fireEvent.click(screen.getByRole("button", { name: "清空选择" }));
  expect(screen.getAllByText(/已选/)[0]).toHaveTextContent("0");
});

test("没有匹配、读取失败与跳过", async () => {
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [], total: 0 });
  renderPage();
  expect(await screen.findByText(/没有匹配的联系人/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "稍后再选（跳过）" })).toBeInTheDocument();

  vi.spyOn(api, "getContacts").mockRejectedValue(new Error("读不到"));
  const { unmount } = renderPage();
  expect(await screen.findByRole("alert")).toHaveTextContent("读不到");
  unmount();
});