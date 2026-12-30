import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ContactPage from "../src/pages/ContactPage";

const CONTACT = {
  id: 1,
  primary_name: "张三",
  aliases: [],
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
  fact_count: 1,
  last_text: "周五打球？",
};

const BRIEF = {
  relation: "friend",
  relation_label: "朋友",
  max_age_days: 180,
  empty_text: "还没有可用的近况",
  empty_reason: "no_facts",
  quality: {
    level: null,
    label: "",
    max_age_days: 180,
    latest_fact_at: null,
    field_completeness: 0,
    missing_fields: [],
    pending_ratio: 0,
    suggest_retry: false,
  },
  summary: { line: "", tone: "none", messages: 0, years: 0, days_since_last: 0, recent_90: 0, contact_at: null, contact_source: null, message_at: null },
  moments: [],
  omitted_old_count: 0,
  cautions: [],
  has_facts: false,
  recent_talk: [],
};

const PROFILE = { modules: [], total: 0, expired_total: 0 };

const MESSAGES = [
  { id: 101, contact_id: 1, source_id: 1, ts: "2026-11-20T09:00:00", sender: "them", text: "周五打球？" },
  { id: 102, contact_id: 1, source_id: 1, ts: "2026-11-20T09:05:00", sender: "me", text: "行" },
];

const EVENTS = [{ id: 7, contact_id: 1, ts: "2026-11-21T10:00:00", kind: "touch", title: "记了一笔", detail: "电话聊了比赛" }];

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
  vi.spyOn(api, "getFacts").mockResolvedValue({ modules: [], total: 0, expired_total: 0 } as never);
  vi.spyOn(api, "getMessages").mockResolvedValue({ items: MESSAGES, next_offset: 200 } as never);
  vi.spyOn(api, "getEvents").mockResolvedValue({ items: EVENTS } as never);
  vi.spyOn(api, "getCoverage").mockResolvedValue({ messages: 2, window_total: 2, all_messages: 2, covered_messages: 2, coverage: 1, chunks: 1, est_seconds: 1, provider: null } as never);
  vi.spyOn(api, "getPendingGroups").mockResolvedValue({
    groups: [
      { field: "所在城市", count: 1, known: true, candidates: [{ id: 31, value: "广州", quote: "我在广州", observed_at: "2026-11-20T09:00:00" }] },
      { field: "活动偏好", count: 1, known: true, candidates: [{ id: 32, value: "爬山", quote: "去爬山", observed_at: "2026-11-20T09:00:00" }] },
    ],
  } as never);
  vi.spyOn(api, "getSuggest").mockResolvedValue({ items: [], reason: "no_recent_context" } as never);
  vi.spyOn(api, "estimateExtract").mockResolvedValue({ messages: 2, chunks: 1, est_seconds: 2, provider: { kind: "ollama", model: "qwen2.5:7b" } } as never);
  Element.prototype.scrollIntoView = vi.fn();
  window.confirm = vi.fn(() => true);
});

afterEach(() => vi.restoreAllMocks());

test("时间线渲染消息与事件，并能加载更早", async () => {
  const more = vi.spyOn(api, "getMessages");
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  expect(await screen.findByText("周五打球？")).toBeInTheDocument();
  expect(screen.getByText("行")).toBeInTheDocument();
  expect(screen.getByText("记了一笔")).toBeInTheDocument();
  expect(screen.getByText("电话聊了比赛")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /加载更早/ }));
  await waitFor(() => expect(more).toHaveBeenCalledWith(1, 200, undefined, 200));
});

test("展开待确认后可单条采用与整组忽略", async () => {
  const bulk = vi.spyOn(api, "bulkDecide").mockResolvedValue({ updated: 1 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "展开待确认" }));
  fireEvent.click((await screen.findAllByRole("button", { name: "用这条" }))[0]);
  await waitFor(() => expect(bulk).toHaveBeenCalledWith([31], "accept"));
  fireEvent.click(screen.getAllByRole("button", { name: "都不要" })[0]);
  await waitFor(() => expect(bulk).toHaveBeenCalledWith([31], "reject"));
});

test("编辑姓名标签关系并保存", async () => {
  const save = vi.spyOn(api, "saveContactTags").mockResolvedValue(CONTACT as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "编辑姓名/标签/关系" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("标签"), { target: { value: "同事,球友" } });
  const submit = screen.getAllByRole("button").find((b) => /保存/.test(b.textContent ?? ""));
  if (submit) fireEvent.click(submit);
  await waitFor(() => expect(save).toHaveBeenCalled());
});
test("云端抽取：确认发送后才启动任务", async () => {
  vi.spyOn(api, "estimateExtract").mockResolvedValue({
    messages: 3,
    chunks: 1,
    est_seconds: 3,
    provider: { kind: "cloud", host: "api.deepseek.com", model: "deepseek-chat" },
  } as never);
  const start = vi.spyOn(api, "startExtractTask").mockResolvedValue({
    id: "t1",
    status: "running",
    duplicate: false,
    messages: 0,
    inserted: 0,
    pending: 0,
    dropped: 0,
  } as never);
  vi.spyOn(api, "getExtractTask").mockResolvedValue({
    id: "t1",
    status: "running",
    messages: 0,
    inserted: 0,
    pending: 0,
    dropped: 0,
  } as never);

  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "抽取新内容" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认并开始" }));
  await waitFor(() => expect(start).toHaveBeenCalled());
});

test("画像要点可编辑保存与删除", async () => {
  vi.spyOn(api, "getProfile").mockResolvedValue({
    modules: [
      {
        module: "近况",
        fields: [
          {
            id: 5,
            field: "所在城市",
            value: "广州",
            confidence: 0.9,
            quote: "我在广州",
            observed_at: "2026-11-20T09:00:00",
            module: "近况",
            volatility: "stable",
            history_count: 0,
            expired_count: 0,
            history: [],
          },
        ],
      },
    ],
    total: 1,
    expired_total: 0,
  } as never);
  const patch = vi.spyOn(api, "patchFact").mockResolvedValue({ ok: true } as never);
  const remove = vi.spyOn(api, "deleteFact").mockResolvedValue({ ok: true } as never);

  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  const editBtns = await screen.findAllByRole("button", { name: "修改所在城市" });
  fireEvent.click(editBtns[0]);
  fireEvent.change(screen.getAllByLabelText("修改所在城市")[0], { target: { value: "深圳" } });
  fireEvent.click(screen.getByRole("button", { name: "保存修改" }));
  await waitFor(() => expect(patch).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "删除所在城市" }));
  await waitFor(() => expect(remove).toHaveBeenCalled());
});

test("旧版字段可一键驳回", async () => {
  vi.spyOn(api, "getFacts").mockResolvedValue({
    items: [{ id: 1, field: "爱好", value: "爬山", legacy: true }],
  } as never);
  const reject = vi.spyOn(api, "rejectLegacyFacts").mockResolvedValue({ deleted: 1 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(await screen.findByRole("button", { name: "驳回旧字段" }));
  await waitFor(() => expect(reject).toHaveBeenCalledWith(1));
});

test("提示补抽最近消息可启动抽取", async () => {
  vi.spyOn(api, "getCoverage").mockResolvedValue({
    needs_extract: true,
    latest_fact_at: null,
    total_messages: 1200,
    suggested_limit: 500,
    messages_since_fact: 1200,
    provider: { kind: "ollama", host: "本机", model: "qwen2.5:7b" },
  } as never);
  const start = vi.spyOn(api, "startExtractTask").mockResolvedValue({
    id: "t2",
    status: "running",
    duplicate: false,
    messages: 0,
    inserted: 0,
    pending: 0,
    dropped: 0,
  } as never);
  vi.spyOn(api, "getExtractTask").mockResolvedValue({ id: "t2", status: "running", messages: 0, inserted: 0, pending: 0, dropped: 0 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(await screen.findByRole("button", { name: /补抽最近 500 条/ }));
  await waitFor(() => expect(start).toHaveBeenCalled());
});


test("画像历史可展开查看旧值", async () => {
  vi.spyOn(api, "getProfile").mockResolvedValue({
    modules: [
      {
        module: "近况",
        fields: [
          {
            id: 6,
            field: "所在城市",
            value: "广州",
            confidence: 0.9,
            quote: "我在广州",
            observed_at: "2026-11-20T09:00:00",
            module: "近况",
            volatility: "stable",
            history_count: 1,
            expired_count: 0,
            history: [{ id: 9, value: "深圳", observed_at: "2026-06-01T09:00:00", quote: "我在深圳" }],
          },
        ],
      },
    ],
    total: 1,
    expired_total: 0,
  } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(await screen.findByRole("button", { name: /历史 1 条/ }));
  expect(await screen.findByText("深圳")).toBeInTheDocument();
});

test("删除联系人需确认后调用接口", async () => {
  const del = vi.spyOn(api, "deleteContact").mockResolvedValue({ ok: true } as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "删除联系人" }));
  expect(del).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "确认删除联系人" }));
  await waitFor(() => expect(del).toHaveBeenCalled());
});

test("服务号档案可切回个人", async () => {
  vi.spyOn(api, "getContact").mockResolvedValue({ ...CONTACT, tier: "service" } as never);
  const tier = vi.spyOn(api, "setTier").mockResolvedValue(CONTACT as never);
  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "标为个人" }));
  await waitFor(() => expect(tier).toHaveBeenCalled());
});

test("抽取任务运行时显示进度并可取消", async () => {
  vi.spyOn(api, "estimateExtract").mockResolvedValue({
    messages: 3,
    chunks: 1,
    est_seconds: 3,
    total_messages: 10,
    provider: { kind: "ollama", host: "本机", model: "qwen2.5:7b" },
  } as never);
  vi.spyOn(api, "startExtractTask").mockResolvedValue({
    id: "t9",
    status: "running",
    duplicate: false,
    messages: 2,
    inserted: 1,
    pending: 1,
    dropped: 0,
    done: 1,
    total: 3,
  } as never);
  vi.spyOn(api, "getExtractTask").mockResolvedValue({
    id: "t9",
    status: "running",
    messages: 2,
    inserted: 1,
    pending: 1,
    dropped: 0,
    done: 1,
    total: 3,
  } as never);
  const cancel = vi.spyOn(api, "cancelExtractTask").mockResolvedValue({ ok: true } as never);

  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(screen.getByRole("button", { name: "抽取新内容" }));

  expect(await screen.findByRole("progressbar")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "停止抽取" }));
  await waitFor(() => expect(cancel).toHaveBeenCalledWith("t9"));
});

test("删除画像要点后可撤销", async () => {
  vi.spyOn(api, "getProfile").mockResolvedValue({
    modules: [
      {
        module: "近况",
        fields: [
          {
            id: 7,
            field: "所在城市",
            value: "广州",
            confidence: 0.9,
            quote: "我在广州",
            observed_at: "2026-11-20T09:00:00",
            module: "近况",
            volatility: "stable",
            history_count: 0,
            expired_count: 0,
            history: [],
          },
        ],
      },
    ],
    total: 1,
    expired_total: 0,
  } as never);
  vi.spyOn(api, "deleteFact").mockResolvedValue({ ok: true } as never);
  const restore = vi.spyOn(api, "restoreFact").mockResolvedValue({ ok: true } as never);

  renderPage();
  await screen.findByRole("heading", { name: "张三" });
  fireEvent.click(await screen.findByRole("button", { name: "删除所在城市" }));
  fireEvent.click(await screen.findByRole("button", { name: "撤销" }));
  await waitFor(() => expect(restore).toHaveBeenCalled());
});

test("云端模式下补抽最近 500 条与全量重抽都必须先弹确认", async () => {
  vi.spyOn(api, "estimateExtract").mockResolvedValue({
    messages: 500,
    total_messages: 1200,
    chunks: 4,
    est_seconds: 16,
    est_seconds_min: 12,
    est_seconds_max: 20,
    cold_start: false,
    provider: { kind: "cloud", host: "api.deepseek.com", model: "deepseek-chat" },
  } as never);
  vi.spyOn(api, "getCoverage").mockResolvedValue({
    needs_extract: true,
    latest_fact_at: "2026-10-01T00:00:00",
    total_messages: 1200,
    suggested_limit: 500,
    messages_since_fact: 500,
  } as never);
  const start = vi.spyOn(api, "startExtractTask").mockResolvedValue({
    id: "t-cloud",
    status: "running",
    duplicate: false,
    messages: 0,
    inserted: 0,
    pending: 0,
    dropped: 0,
  } as never);
  vi.spyOn(api, "getExtractTask").mockResolvedValue({
    id: "t-cloud",
    status: "running",
    messages: 0,
    inserted: 0,
    pending: 0,
    dropped: 0,
  } as never);

  renderPage();
  await screen.findByRole("heading", { name: "张三" });

  // 补抽最近 500 条 → 不能直接启动，必须弹出确认弹窗
  fireEvent.click(await screen.findByRole("button", { name: /补抽最近 500 条/ }));
  expect(start).not.toHaveBeenCalled();
  expect(await screen.findByRole("alertdialog", { name: "抽取前的发送确认" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  expect(start).not.toHaveBeenCalled();

  // 切换到全量档 → 点击全量重抽 → 仍然全量重抽 → 仍必须弹出云端确认弹窗
  fireEvent.click(screen.getByRole("checkbox", { name: /同时抽取喜好与生活偏好/ }));
  fireEvent.click(screen.getByRole("button", { name: "全量重抽" }));
  fireEvent.click(await screen.findByRole("button", { name: "仍然全量重抽" }));
  expect(start).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "确认并开始" }));
  await waitFor(() =>
    expect(start).toHaveBeenCalledWith(
      1,
      expect.objectContaining({ full: true, mode: "full" })
    )
  );
});
