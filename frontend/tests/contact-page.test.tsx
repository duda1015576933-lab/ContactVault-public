import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactPage from "../src/pages/ContactPage";

const CONTACT = {
  id: 1,
  primary_name: "张三",
  aliases: ["小张"],
  tags: ["同事"],
  follow_cycle_days: 30,
  last_contact_at: "2026-11-20T09:00:00",
  next_due_at: "2026-12-20T09:00:00",
  wechat_id: null,
  is_starred: 0,
  tier: "unknown",
  relation: "friend",
  relation_source: "manual",
  is_demo: 0,
  archived: 0,
  message_count: 12,
  fact_count: 3,
  last_text: "周五打球？",
};

const BRIEF = {
  relation: "friend",
  relation_label: "朋友",
  max_age_days: 180,
  empty_text: "还没有可用的近况",
  empty_reason: "no_facts",
  quality: {
    level: "recent",
    label: "较新",
    max_age_days: 180,
    latest_fact_at: "2026-11-20T09:00:00",
    field_completeness: 0.5,
    missing_fields: ["所在城市"],
    pending_ratio: 0.1,
    suggest_retry: false,
  },
  summary: {
    line: "上次聊到打球，距今 3 天。",
    tone: "recent",
    messages: 12,
    years: 0,
    days_since_last: 3,
    recent_90: 12,
    contact_at: null,
    contact_source: null,
    message_at: "2026-11-20T09:00:00",
  },
  moments: [{ text: "活动偏好：打球", field: "活动偏好", value: "打球", observed_at: "2026-11-20T09:00:00" }],
  omitted_old_count: 1,
  cautions: [{ text: "忌口：不吃辣", field: "饮食忌口", value: "不吃辣" }],
  has_facts: true,
  recent_talk: [],
};

const PROFILE = {
  modules: [
    {
      module: "近况",
      fields: [
        {
          id: 1,
          field: "正在忙的事",
          value: "准备比赛",
          confidence: 0.9,
          quote: "最近在准备比赛",
          observed_at: "2026-11-20T09:00:00",
          module: "近况",
          volatility: "ephemeral",
          history_count: 0,
          expired_count: 0,
          history: [],
        },
      ],
    },
  ],
  total: 1,
  expired_total: 0,
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/contacts/1"]}>
      <Routes>
        <Route path="/contacts/:id" element={<ContactPage />} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.spyOn(api, "getContact").mockResolvedValue(CONTACT as never);
  vi.spyOn(api, "getBrief").mockResolvedValue(BRIEF as never);
  vi.spyOn(api, "getProfile").mockResolvedValue(PROFILE as never);
  vi.spyOn(api, "getFacts").mockResolvedValue({ items: [] } as never);
  vi.spyOn(api, "getMessages").mockResolvedValue({ items: [], has_more: false, total: 0 } as never);
  vi.spyOn(api, "getEvents").mockResolvedValue({ items: [] } as never);
  vi.spyOn(api, "getCoverage").mockResolvedValue({ total: 0, window_total: 0, covered: 0, ratio: 0 } as never);
  vi.spyOn(api, "getPendingGroups").mockResolvedValue({ groups: [] } as never);
  vi.spyOn(api, "getSuggest").mockResolvedValue({ items: [], reason: "no_recent_context" } as never);
  vi.spyOn(api, "estimateExtract").mockResolvedValue({ messages: 0, chunks: 1, est_seconds: 2, provider: { kind: "ollama", model: "qwen2.5:7b" } } as never);
});

afterEach(() => vi.restoreAllMocks());

test("档案页渲染简报、画像与时间线区块", async () => {
  renderPage();
  expect(await screen.findByText("张三")).toBeInTheDocument();
  expect(screen.getAllByText(/朋友/).length).toBeGreaterThan(0);
  expect(await screen.findByText(/上次聊到打球/)).toBeInTheDocument();
  expect(screen.getByText(/活动偏好/)).toBeInTheDocument();
  expect(screen.getByText(/忌口/)).toBeInTheDocument();
});

test("记一笔：展开表单、填写并保存成功", async () => {
  const touch = vi.spyOn(api, "touchContact").mockResolvedValue({ ok: true, previous: null, followup_id: 1, event_id: 2 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  fireEvent.click(screen.getByRole("button", { name: /记一笔/ }));
  const channel = screen.getByLabelText("接触渠道") as HTMLSelectElement;
  const note = screen.getByLabelText("这次聊了什么") as HTMLInputElement;
  fireEvent.change(channel, { target: { value: "见面" } });
  fireEvent.change(note, { target: { value: "聊了比赛" } });
  fireEvent.click(screen.getByRole("button", { name: "保存记录" }));

  await waitFor(() => expect(touch).toHaveBeenCalled());
  expect(touch.mock.calls[0][1]).toMatchObject({ channel: "见面", note: "聊了比赛" });
  await waitFor(() => expect(screen.queryByRole("group", { name: "记录一次接触" })).not.toBeInTheDocument());
});

test("记一笔：保存失败提示错误", async () => {
  vi.spyOn(api, "touchContact").mockRejectedValue(new Error("网络错误"));
  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  fireEvent.click(screen.getByRole("button", { name: /记一笔/ }));
  fireEvent.click(screen.getByRole("button", { name: "保存记录" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("网络错误");
});

test("档案内跳转与关系简报区块", async () => {
  Element.prototype.scrollIntoView = vi.fn();
  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  const nav = screen.getByRole("navigation", { name: "档案内跳转" });
  const items = nav.querySelectorAll("button");
  expect(items.length).toBe(5);
  fireEvent.click(items[1]);
  expect(items[1]).toHaveAttribute("aria-current", "location");
  fireEvent.click(items[3]);
  expect(items[3]).toHaveAttribute("aria-current", "location");

  expect(screen.getByRole("region", { name: "关系简报" })).toBeInTheDocument();
});

test("服务号标记与归档操作", async () => {
  const tier = vi.spyOn(api, "setTier").mockResolvedValue(CONTACT as never);
  const archive = vi.spyOn(api, "archiveContact").mockResolvedValue(CONTACT as never);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  fireEvent.click(screen.getByRole("button", { name: "标为服务号/机构" }));
  await waitFor(() => expect(tier).toHaveBeenCalledWith(1, "service"));

  fireEvent.click(screen.getByRole("button", { name: "归档" }));
  await waitFor(() => expect(archive).toHaveBeenCalled());
});

test("待确认批量：全部采纳只取硬事实，全部忽略取全部", async () => {
  const groups = [
    { field: "所在城市", count: 2, known: true, candidates: [{ id: 11, value: "广州" }, { id: 12, value: "深圳" }] },
    { field: "活动偏好", count: 1, known: true, candidates: [{ id: 13, value: "爬山" }] },
  ];
  vi.spyOn(api, "getPendingGroups").mockResolvedValue({ groups } as never);
  const bulk = vi.spyOn(api, "bulkDecide").mockResolvedValue({ updated: 2 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  const accept = await screen.findByRole("button", { name: /全部采纳/ });
  fireEvent.click(accept);
  await waitFor(() => expect(bulk).toHaveBeenCalledWith([11, 12], "accept"));

  const reject = screen.getByRole("button", { name: "全部忽略" });
  fireEvent.click(reject);
  await waitFor(() => expect(bulk).toHaveBeenCalledWith([11, 12, 13], "reject"));
});

test("导出 Markdown 触发下载", async () => {
  const spy = vi.spyOn(api, "exportContactMarkdown").mockResolvedValue("张三.md");
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "导出 Markdown" }));
  await waitFor(() => expect(spy).toHaveBeenCalledWith(1, "张三"));
});

test("批量采纳失败时给出提示", async () => {
  vi.spyOn(api, "getPendingGroups").mockResolvedValue({
    groups: [{ field: "所在城市", count: 1, known: true, candidates: [{ id: 21, value: "广州" }] }],
  } as never);
  vi.spyOn(api, "bulkDecide").mockRejectedValue(new Error("批量失败"));
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(await screen.findByRole("button", { name: /全部采纳/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("批量失败");
});

test("档案页：手动添加要点并支持点击引用跳转原消息", async () => {
  vi.spyOn(api, "getFieldDefs").mockResolvedValue({
    modules: ["基础档案"],
    items: [{ field: "过敏", module: "基础档案", volatility: "stable", hint: "" }],
  });
  const createSpy = vi.spyOn(api, "createManualFact").mockResolvedValue({
    id: 99,
    status: "active",
    duplicate: false,
  });
  const msgSpy = vi.spyOn(api, "getMessages").mockResolvedValue({
    items: [
      { id: 42, contact_id: 1, ts: "2026-11-01T10:00:00", sender: "them", text: "我对花生过敏" },
    ],
    next_offset: null,
  });
  vi.spyOn(api, "getProfile").mockResolvedValue({
    total: 1,
    expired_total: 0,
    modules: [
      {
        module: "基础档案",
        fields: [
          {
            id: 5,
            field: "过敏",
            value: "花生",
            confidence: 0.95,
            quote: "我对花生过敏",
            observed_at: "2026-11-01T10:00:00",
            source_id: 42,
            source_type: "chat",
            module: "基础档案",
            volatility: "stable",
            history_count: 0,
            expired_count: 0,
            history: [],
          },
        ],
      },
    ],
  });

  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  // 点击引用跳回原聊天消息（已在当前页，不应重复请求）
  const quoteBtn = await screen.findByRole("button", { name: "「我对花生过敏」" });
  fireEvent.click(quoteBtn);
  expect(msgSpy).toHaveBeenCalledTimes(1);

  // 手动添加要点
  fireEvent.click(screen.getByRole("button", { name: "+ 添加要点" }));
  fireEvent.change(await screen.findByLabelText("要点内容"), { target: { value: "海鲜" } });
  fireEvent.change(screen.getByLabelText("备注或出处"), { target: { value: "当面聊到" } });
  fireEvent.click(screen.getByRole("button", { name: "保存要点" }));
  await waitFor(() =>
    expect(createSpy).toHaveBeenCalledWith(1, {
      field: expect.any(String),
      value: "海鲜",
      quote: "当面聊到",
    })
  );
});
