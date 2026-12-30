/**
 * 前端集成（链路 6-2）：档案页加载 → 编辑 → 保存 → 服务端回写后重新渲染。
 *
 * 断言点：11 个接口协同、PATCH 请求体、保存后页面真实刷新、消息/改名冲突两类错误态。
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import App from "../../src/App";
import { createFakeServer, shellRoutes, type Route, type ServerReply } from "./fakeServer";

const CONTACT = {
  id: 7,
  primary_name: "张三",
  aliases: [] as string[],
  tags: ["同事"],
  follow_cycle_days: 30,
  last_contact_at: "2026-01-05T09:01:00",
  next_due_at: null,
  wechat_id: null,
  is_starred: 0,
  tier: "unknown",
  relation: "friend",
  relation_source: "manual",
  is_demo: 0,
  archived: 0,
  message_count: 2,
  fact_count: 1,
  last_text: "最近在准备科目三",
};

const PROFILE = {
  modules: [
    {
      module: "近况",
      fields: [
        {
          id: 1,
          field: "正在忙的事",
          value: "准备科目三",
          confidence: 0.9,
          quote: "最近在准备科目三",
          observed_at: "2026-01-05T09:01:00",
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

const BRIEF = {
  relation: "friend" as const,
  relation_label: "朋友",
  max_age_days: 180,
  empty_text: "还没有可用的近况",
  empty_reason: "no_facts" as const,
  quality: {
    level: null,
    label: "",
    max_age_days: 180,
    latest_fact_at: null,
    field_completeness: 0,
    missing_fields: [] as string[],
    pending_ratio: 0,
    suggest_retry: false,
  },
  summary: {
    line: "上次聊到备考，距今 3 天。",
    tone: "recent" as const,
    messages: 2,
    years: 0,
    days_since_last: 3,
    recent_90: 2,
    contact_at: null,
    contact_source: null,
    message_at: "2026-01-05T09:01:00",
  },
  moments: [],
  omitted_old_count: 0,
  cautions: [],
  has_facts: false,
  recent_talk: [],
};

const ESTIMATE = {
  messages: 2,
  total_messages: 2,
  all_messages: 2,
  window_total: 2,
  covered_messages: 2,
  coverage: 1,
  est_seconds_min: 1,
  est_seconds_max: 2,
  cold_start: false,
  has_more: false,
  remaining: 0,
  chunks: 1,
  chars: 20,
  est_tokens: 19,
  est_seconds: 2,
  since: null,
  limit: 500,
  watermark: null,
  provider: { kind: "ollama" as const, host: "本机 Ollama", model: "qwen2.5:7b" },
};

function contactRoutes(): Route[] {
  return [
    ...shellRoutes(),
    {
      method: "GET",
      path: /^\/api\/contacts\/7$/,
      handle: (_req, state) => ({ body: state.contact }),
    },
    {
      method: "PATCH",
      path: /^\/api\/contacts\/7$/,
      handle: (req, state): ServerReply => {
        state.patchBody = req.body;
        if (state.rejectPatch) {
          return { status: 409, body: { detail: "已存在同名联系人：李四" } };
        }
        state.contact = { ...state.contact, ...req.body };
        return { body: state.contact };
      },
    },
    {
      method: "GET",
      path: /^\/api\/contacts\/7\/messages$/,
      handle: (_req, state): ServerReply => {
        if (state.messagesError) return { status: 500, body: "Internal Server Error" };
        return {
          body: {
            items: [
              {
                id: 1,
                contact_id: 7,
                ts: "2026-01-05T09:00:00",
                sender: "我",
                text: "最近怎么样",
              },
              {
                id: 2,
                contact_id: 7,
                ts: "2026-01-05T09:01:00",
                sender: "对方",
                text: "最近在准备科目三",
              },
            ],
            next_offset: null,
          },
        };
      },
    },
    { method: "GET", path: /^\/api\/contacts\/7\/profile$/, handle: () => ({ body: PROFILE }) },
    { method: "GET", path: /^\/api\/contacts\/7\/pending$/, handle: () => ({ body: { groups: [] } }) },
    {
      method: "GET",
      path: /^\/api\/contacts\/7\/facts$/,
      handle: (req) =>
        req.query.get("status") === "pending" ? { body: { items: [] } } : { body: { items: [] } },
    },
    { method: "GET", path: /^\/api\/contacts\/7\/events$/, handle: () => ({ body: { items: [] } }) },
    { method: "GET", path: /^\/api\/contacts\/7\/brief$/, handle: () => ({ body: BRIEF }) },
    {
      method: "GET",
      path: /^\/api\/contacts\/7\/coverage$/,
      handle: () => ({
        body: {
          latest_fact_at: null,
          latest_fact_days_ago: null,
          newest_message_at: "2026-01-05T09:01:00",
          total_messages: 2,
          messages_since_fact: 0,
          needs_extract: false,
          suggested_limit: 0,
        },
      }),
    },
    {
      method: "GET",
      path: /^\/api\/contacts\/7\/suggest$/,
      handle: () => ({ body: { items: [], reason: "no_recent_context" } }),
    },
    {
      method: "GET",
      path: /^\/api\/extract\/contacts\/7\/estimate$/,
      handle: () => ({ body: ESTIMATE }),
    },
  ];
}

let server: ReturnType<typeof createFakeServer>;

beforeEach(() => {
  window.location.hash = "#/contacts/7";
});

afterEach(() => {
  server?.restore();
});

describe("档案页集成", () => {
  test("加载档案 → 编辑姓名/标签/关系 → 保存后服务端状态与页面同步刷新", async () => {
    server = createFakeServer(contactRoutes(), { contact: { ...CONTACT } });
    render(<App />);

    // 概览：姓名、标签、画像字段与聊天记录全部来自服务端
    expect(
      await screen.findByRole("heading", { name: "张三" }, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(screen.getByText("同事")).toBeInTheDocument();
    expect(await screen.findByText("最近在准备科目三", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("正在忙的事")).toBeInTheDocument();
    expect(screen.getByText("准备科目三")).toBeInTheDocument();
    expect(screen.getByText("上次聊到备考，距今 3 天。")).toBeInTheDocument();

    // 打开编辑弹窗
    fireEvent.click(screen.getByRole("button", { name: "编辑姓名/标签/关系" }));
    expect(await screen.findByText("编辑姓名、标签与关系", {}, { timeout: 5000 })).toBeInTheDocument();
    expect((screen.getByLabelText("姓名") as HTMLInputElement).value).toBe("张三");
    expect((screen.getByLabelText("标签") as HTMLInputElement).value).toBe("同事");

    fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "李四" } });
    fireEvent.change(screen.getByLabelText("标签"), {
      target: { value: "同事，羽毛球" },
    });
    fireEvent.change(screen.getByLabelText("关系"), { target: { value: "colleague" } });
    fireEvent.click(screen.getByRole("button", { name: "保存资料" }));

    await waitFor(() => expect(server.state.patchBody).toBeTruthy(), { timeout: 5000 });
    // 表单值被正确拆分并原样提交（中文逗号也算分隔符）
    expect(server.state.patchBody).toEqual({
      primary_name: "李四",
      tags: ["同事", "羽毛球"],
      aliases: [],
      relation: "colleague",
    });

    // 保存成功后重新拉取档案：标题与标签随之更新
    expect(await screen.findByRole("heading", { name: "李四" }, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("羽毛球")).toBeInTheDocument();
    expect(screen.queryByText("编辑姓名、标签与关系")).not.toBeInTheDocument();
    expect((server.state.contact as typeof CONTACT).primary_name).toBe("李四");
    expect(server.unmatched).toEqual([]);
  });

  test("错误态：聊天记录 500 与改名冲突都有可读提示且不误改页面", async () => {
    server = createFakeServer(contactRoutes(), {
      contact: { ...CONTACT },
      messagesError: true,
      rejectPatch: true,
    });
    render(<App />);

    // 档案本身能读到，但消息链路失败 → 顶部出现可读提示 + 重试入口
    expect(
      await screen.findByRole("heading", { name: "张三" }, { timeout: 5000 }),
    ).toBeInTheDocument();
    expect(await screen.findByText("聊天记录暂时读不出来", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("服务暂时出了点问题，请稍后重试")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "重新读取" })).toBeInTheDocument();

    // 改名冲突：409 的 detail 原样展示，弹窗保持打开，数据未变
    fireEvent.click(screen.getByRole("button", { name: "编辑姓名/标签/关系" }));
    await screen.findByText("编辑姓名、标签与关系", {}, { timeout: 5000 });
    fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "李四" } });
    fireEvent.click(screen.getByRole("button", { name: "保存资料" }));

    expect(await screen.findByText("已存在同名联系人：李四", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("编辑姓名、标签与关系")).toBeInTheDocument();
    expect((server.state.contact as typeof CONTACT).primary_name).toBe("张三");
    expect((screen.getByLabelText("姓名") as HTMLInputElement).value).toBe("李四");
    expect(server.unmatched).toEqual([]);
  });
});