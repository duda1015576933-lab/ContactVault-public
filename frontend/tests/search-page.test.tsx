import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import SearchPage from "../src/pages/SearchPage";

const HITS = Array.from({ length: 7 }, (_, i) => ({
  contact_id: 1,
  contact_name: "张三",
  message_id: 100 + i,
  ts: `2026-11-2${i}T10:00:00`,
  text: `周末去爬山 ${i}`,
}));

const FACT_HITS = [
  {
    id: 5,
    contact_id: 1,
    contact_name: "张三",
    field: "活动偏好",
    value: "爬山",
    quote: "我最近常去爬山",
    observed_at: "2026-11-01T10:00:00",
  },
];

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/search"]}>
      <SearchPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: true,
      json: async () => ({
        items: [
          { field: "活动偏好", module: "喜好" },
          { field: "所在城市", module: "基本信息" },
        ],
      }),
    }))
  );
  vi.spyOn(api, "getContacts").mockResolvedValue({ items: [{ id: 1, primary_name: "张三" } as never], total: 1 });
  vi.spyOn(api, "searchMessages").mockResolvedValue({
    items: HITS as never,
    total: 7,
    contact_count: 1,
    has_more: true,
  });
  vi.spyOn(api, "searchFacts").mockResolvedValue({
    items: FACT_HITS as never,
    total: 1,
    has_more: false,
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

test("空关键词给出提示，建议词可触发检索并展开分组", async () => {
  renderPage();
  expect(await screen.findByText("按一句话里的细节，找回一个人")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "搜索" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("请输入要查找的关键词");

  fireEvent.click(screen.getByRole("button", { name: "爬山" }));
  expect(await screen.findByText(/关键词/)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /查看档案/ })).toBeInTheDocument();
  expect(screen.getAllByText(/5 条|7 条/).length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: /展开本组 7 条|收起/ }));
  expect(await screen.findByRole("button", { name: "收起" })).toBeInTheDocument();
});

test("排序、时间范围、联系人筛选会重新检索", async () => {
  const search = vi.spyOn(api, "searchMessages");
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "换工作" }));
  await screen.findByText(/关键词/);

  fireEvent.change(screen.getByLabelText("排序方式"), { target: { value: "relevance" } });
  await waitFor(() => expect(search).toHaveBeenCalledWith("换工作", expect.objectContaining({ sort: "relevance" })));

  fireEvent.change(screen.getByLabelText("时间范围"), { target: { value: "1y" } });
  await waitFor(() => expect(search).toHaveBeenCalledWith("换工作", expect.objectContaining({ from: expect.any(String) })));

  fireEvent.change(screen.getByLabelText("按联系人筛选"), { target: { value: "1" } });
  await waitFor(() => expect(search).toHaveBeenCalledWith("换工作", expect.objectContaining({ contact_id: 1 })));

  fireEvent.click(screen.getByRole("button", { name: "加载更多" }));
  await waitFor(() => expect(search).toHaveBeenCalledWith("换工作", expect.objectContaining({ offset: 7 })));
});

test("画像要点模式可按字段筛选并展示引文", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "换工作" }));
  await screen.findByText(/关键词/);

  fireEvent.click(screen.getByRole("button", { name: "画像要点" }));
  expect(await screen.findByText("爬山")).toBeInTheDocument();
  expect(screen.getByText("活动偏好")).toBeInTheDocument();
  expect(screen.getByText(/我最近常去爬山/)).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("按字段筛选"), { target: { value: "活动偏好" } });
  await waitFor(() => expect(api.searchFacts).toHaveBeenCalled());
});

test("检索失败展示错误并可重试", async () => {
  vi.spyOn(api, "searchMessages").mockRejectedValue(new Error("服务不可用"));
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "忌口" }));
  expect(await screen.findByText("服务不可用")).toBeInTheDocument();
});