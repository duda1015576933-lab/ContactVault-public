/**
 * EX-17：待确认区「软偏好候选」标注。
 *
 * 产品口径（D2=C 不重抽 × D3=B 按字段分批）：403 条软偏好候选保持 pending，
 * 不得接受 / 批量拒绝 / 删除，UI 只加标注「旧单句结果、未复核、不可用于简报」。
 * 因此本文件同时守住两件事：
 * 1. 标注出现 / 不误伤硬事实；
 * 2. 交互不变——「用这条」「都不要」仍可点击，「用这条」真的发出 accept 请求。
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import { SOFT_PREFERENCE_FIELDS, isSoftPreferenceField } from "../src/constants";
import ContactPage from "../src/pages/ContactPage";

afterEach(() => vi.restoreAllMocks());

const CONTACT: api.Contact = {
  id: 7,
  primary_name: "张三",
  aliases: [],
  tags: ["同事"],
  follow_cycle_days: 30,
  last_contact_at: "2026-01-05T09:01:00",
  next_due_at: null,
  wechat_id: null,
  is_starred: 0,
  tier: "unknown",
  relation: "friend",
  relation_source: "manual",
  archived: 0,
  is_demo: 0,
  message_count: 2,
  fact_count: 1,
  last_text: "最近在准备科目三",
};

/** 软偏好：活动偏好（126 条里的一小部分样本）。 */
const SOFT_GROUP: api.PendingGroup = {
  field: "活动偏好",
  module: "喜好",
  known: true,
  count: 2,
  candidates: [
    { id: 11, value: "吉他", confidence: 0.9, quote: "我最近在学吉他", observed_at: "2026-01-05T09:01:00" },
    { id: 12, value: "游泳", confidence: 0.8, quote: null, observed_at: null },
  ],
};

/** 硬事实：近况，不属于软偏好，不应被标注贬低。 */
const HARD_GROUP: api.PendingGroup = {
  field: "正在忙的事",
  module: "近况",
  known: true,
  count: 1,
  candidates: [
    {
      id: 21,
      value: "准备科目三",
      confidence: 0.95,
      quote: "最近在准备科目三",
      observed_at: "2026-01-05T09:01:00",
    },
  ],
};

/** 清单外补入的软偏好：审美偏好（原始统计清单漏列，共 23 条的样本）。 */
const AESTHETIC_GROUP: api.PendingGroup = {
  field: "审美偏好",
  module: "喜好",
  known: true,
  count: 1,
  candidates: [
    { id: 31, value: "喜欢极简风", confidence: 0.82, quote: "我比较喜欢极简风", observed_at: "2026-01-05T09:01:00" },
  ],
};

function mockPage(groups: api.PendingGroup[]) {
  vi.spyOn(api, "getContact").mockResolvedValue(CONTACT);
  vi.spyOn(api, "getProfile").mockResolvedValue({ modules: [], total: 0, expired_total: 0 });
  vi.spyOn(api, "getPendingGroups").mockResolvedValue({ groups });
  vi.spyOn(api, "getFacts").mockResolvedValue({ items: [] });
  vi.spyOn(api, "getEvents").mockResolvedValue({ items: [] });
  vi.spyOn(api, "getMessages").mockResolvedValue({ items: [], next_offset: null });
  vi.spyOn(api, "getSuggest").mockResolvedValue({ items: [], reason: "" });
  vi.spyOn(api, "getBrief").mockRejectedValue(new Error("no brief"));
  vi.spyOn(api, "getCoverage").mockRejectedValue(new Error("no coverage"));
  vi.spyOn(api, "estimateExtract").mockRejectedValue(new Error("no estimate"));
}

function renderContactPage() {
  return render(
    <MemoryRouter initialEntries={["/contacts/7"]}>
      <Routes>
        <Route path="/contacts/:id" element={<ContactPage />} />
      </Routes>
    </MemoryRouter>
  );
}

test("软偏好常量覆盖 8 个字段，判定只认这 8 个", () => {
  expect([...SOFT_PREFERENCE_FIELDS]).toEqual([
    "活动偏好",
    "生活状况",
    "物质偏好",
    "知识偏好",
    "社交偏好",
    "感官偏好",
    "审美偏好",
    "价值偏好",
  ]);
  // 清单外补入的两个字段必须在内，否则 23 条候选会被漏标
  expect(SOFT_PREFERENCE_FIELDS).toContain("审美偏好");
  expect(SOFT_PREFERENCE_FIELDS).toContain("价值偏好");
  expect(SOFT_PREFERENCE_FIELDS).toHaveLength(8);
  expect(SOFT_PREFERENCE_FIELDS.every((field) => isSoftPreferenceField(field))).toBe(true);
  expect(isSoftPreferenceField("正在忙的事")).toBe(false);
  expect(isSoftPreferenceField("")).toBe(false);
});

test("清单外补入的审美偏好同样触发标注（防再次漏标）", async () => {
  mockPage([AESTHETIC_GROUP]);
  renderContactPage();

  const notice = await screen.findByRole("note", { name: "软偏好候选说明" });
  expect(notice.textContent).toContain("旧单句结果、未复核、不可用于简报");
  expect(notice.textContent).toContain("审美偏好");

  fireEvent.click(screen.getByRole("button", { name: "展开待确认" }));
  expect(await screen.findByText("旧单句·未复核")).toBeTruthy();
});

test("含软偏好 pending 时，待确认区显示旧单句标注", async () => {
  mockPage([SOFT_GROUP]);
  renderContactPage();

  const notice = await screen.findByRole("note", { name: "软偏好候选说明" });
  expect(notice.textContent).toContain("旧单句结果、未复核、不可用于简报");
  expect(notice.textContent).toContain("等 v0.3.0 重抽或手动逐条采用");
  // 只点名实际存在的软偏好字段，不铺满 6 个
  expect(notice.textContent).toContain("活动偏好");
  expect(notice.textContent).not.toContain("生活状况");
});

test("只含硬事实 pending 时，不出现软偏好标注（不误伤）", async () => {
  mockPage([HARD_GROUP]);
  renderContactPage();

  const section = await screen.findByRole("region", { name: "待确认要点" });
  expect(screen.queryByRole("note", { name: "软偏好候选说明" })).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "展开待确认" }));
  expect(within(section).getByText("正在忙的事")).toBeTruthy();
  expect(within(section).queryByText("旧单句·未复核")).toBeNull();
  expect(within(section).getByRole("button", { name: "用这条" })).toBeTruthy();
});

test("标注不影响交互：用这条 / 都不要 仍可用，且点击仍是 accept", async () => {
  mockPage([SOFT_GROUP]);
  const bulk = vi.spyOn(api, "bulkDecide").mockResolvedValue({ updated: 1 });
  renderContactPage();

  expect(await screen.findByRole("note", { name: "软偏好候选说明" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "展开待确认" }));

  const accepts = await screen.findAllByRole("button", { name: "用这条" });
  // 候选没有被过滤 / 隐藏：2 条候选 → 2 个「用这条」
  expect(accepts).toHaveLength(SOFT_GROUP.count);
  for (const button of accepts) {
    expect(button).not.toBeDisabled();
  }
  const rejects = screen.getAllByRole("button", { name: "都不要" });
  expect(rejects).toHaveLength(1);
  expect(rejects[0]).not.toBeDisabled();

  fireEvent.click(accepts[0]);
  await waitFor(() => expect(bulk).toHaveBeenCalledWith([11], "accept"));

  // 整行可点：点候选文本行也能直接触发 accept，且按钮不重复触发
  bulk.mockClear();
  fireEvent.click(screen.getByText("游泳"));
  await waitFor(() => expect(bulk).toHaveBeenCalledTimes(1));
  expect(bulk).toHaveBeenCalledWith([12], "accept");
});

test("软硬混合时，说明只点名软偏好字段并同时保留硬事实分组", async () => {
  mockPage([HARD_GROUP, SOFT_GROUP]);
  renderContactPage();

  const notice = await screen.findByRole("note", { name: "软偏好候选说明" });
  expect(notice.textContent).toContain("以下软偏好类候选");
  expect(notice.textContent).toContain("活动偏好");
  expect(notice.textContent).not.toContain("正在忙的事");

  const section = screen.getByRole("region", { name: "待确认要点" });
  fireEvent.click(screen.getByRole("button", { name: "展开待确认" }));
  // 只有软偏好分组带头部徽标，硬事实分组没有
  expect(within(section).getAllByText("旧单句·未复核")).toHaveLength(1);
  expect(within(section).getByText("正在忙的事")).toBeTruthy();
});