import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ImportPage from "../src/pages/ImportPage";

function renderPage() {
  return render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  window.localStorage.setItem("cv.wechat.risk.v1", "1");
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: false });
  vi.spyOn(api, "addNote").mockResolvedValue({ event_id: 5, contact_id: 1 });
  vi.spyOn(api, "uploadImport").mockResolvedValue({
    path: "C:\\data\\uploads\\chat.txt",
    name: "chat.txt",
    stem: "样例甲",
    size: 32,
  });
  vi.spyOn(api, "uploadAudio").mockResolvedValue({
    path: "C:\\data\\uploads\\audio\\note.m4a",
    name: "note.m4a",
    size: 64,
  });
  vi.spyOn(api, "getModelConfig").mockResolvedValue({
    kind: "ollama",
    base_url: "",
    model: "",
    ollama_model: "qwen2.5:7b",
    has_key: false,
    ollama_ready: true,
    presets: [],
  });
  vi.spyOn(api, "extractNote").mockResolvedValue({
    contact_id: 1,
    event_id: 5,
    inserted: 1,
    pending: 0,
    dropped: 0,
  });
  vi.spyOn(api, "previewImport").mockResolvedValue({
    kind: "txt",
    total_rows: 2,
    columns: ["ts", "sender", "text"],
    mapping: { ts: "时间", sender: "发送人", text: "内容" },
    warnings: [],
    sample: [{ ts: "2026-01-01T10:00:00", sender: "我", text: "你好" }],
    contact_guess: "样例甲",
  });
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: false, contact_id: null });
  vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 1,
    created_contact: true,
    ambiguous_existing: false,
    inserted: 2,
    skipped: 0,
  });
});

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

async function openNoteTab() {
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  fireEvent.click(screen.getByRole("tab", { name: /手动记录/ }));
  await waitFor(() => expect(screen.getByLabelText("记录内容")).toBeInTheDocument());
}

test("手动记录：空内容时保存按钮禁用", async () => {
  await openNoteTab();
  const btn = screen.getByRole("button", { name: /保存记录/ }) as HTMLButtonElement;
  expect(btn).toBeDisabled();
});

test("手动记录：填写后保存成功并清空", async () => {
  await openNoteTab();
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.change(screen.getByLabelText("记录内容"), { target: { value: "周六爬山" } });
  fireEvent.click(screen.getByRole("button", { name: /保存记录/ }));
  await waitFor(() => expect(api.addNote).toHaveBeenCalled());
  expect(await screen.findByText("记录已保存")).toBeInTheDocument();
  expect((screen.getByLabelText("记录内容") as HTMLTextAreaElement).value).toBe("");
});

test("手动记录：保存失败展示错误", async () => {
  vi.spyOn(api, "addNote").mockRejectedValue(new Error("磁盘已满"));
  await openNoteTab();
  fireEvent.change(screen.getByLabelText("记录内容"), { target: { value: "x" } });
  fireEvent.click(screen.getByRole("button", { name: /保存记录/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("磁盘已满");
});

test("文件导入：上传后预览失败提示", async () => {
  vi.spyOn(api, "previewImport").mockRejectedValue(new Error("文件不存在"));
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["x"], "chat.txt", { type: "text/plain" })] },
  });
  await screen.findByText(/已选择：chat\.txt/);
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("文件不存在");
});

test("文件导入：预览成功后可以确认入库", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["x"], "chat.txt", { type: "text/plain" })] },
  });
  await screen.findByText(/已选择：chat\.txt/);
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  await waitFor(() => expect(api.previewImport).toHaveBeenCalledWith("C:\\data\\uploads\\chat.txt"));
  const commit = await screen.findByRole("button", { name: "确认导入" });
  fireEvent.click(commit);
  await waitFor(() => expect(api.commitImport).toHaveBeenCalled());
});

test("文件导入：多文件批量队列顺序导入", async () => {
  vi.spyOn(api, "uploadImport")
    .mockResolvedValueOnce({ path: "C:\\u\\a.csv", name: "a.csv", stem: "甲", size: 10 })
    .mockResolvedValueOnce({ path: "C:\\u\\b.md", name: "b.md", stem: "乙", size: 12 });
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: {
      files: [
        new File(["a"], "a.csv", { type: "text/csv" }),
        new File(["b"], "b.md", { type: "text/markdown" }),
      ],
    },
  });
  expect(await screen.findByText(/批量导入队列（2 个文件）/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "全部导入（2 个文件）" }));
  expect(await screen.findByText(/批量导入完成：共导入 4 条消息，涉及 2 位联系人/)).toBeInTheDocument();
});

test("文件导入：多人 CSV 拆档与发送人归一传参", async () => {
  vi.spyOn(api, "previewImport").mockResolvedValue({
    kind: "csv",
    total_rows: 3,
    columns: ["联系人", "时间", "发送人", "内容"],
    mapping: { contact: "联系人", ts: "时间", sender: "发送人", text: "内容" },
    warnings: [],
    sample: [{ ts: "2026-01-01T10:00:00", sender: "老王", text: "你好", contact: "老王" }],
    contact_guess: "all",
    senders: ["老王", "小明"],
    contacts_detected: [
      { name: "老王", count: 2, existing_id: null },
      { name: "老李", count: 1, existing_id: 9 },
    ],
  });
  const commit = vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 1,
    created_contact: true,
    contacts_created: 1,
    contacts_updated: 1,
    multi_contact: true,
    ambiguous_existing: false,
    inserted: 3,
    skipped: 0,
  });

  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["x"], "all.csv", { type: "text/csv" })] },
  });
  await screen.findByText(/已选择：all\.csv/);
  fireEvent.click(screen.getByRole("button", { name: "预览" }));

  expect(await screen.findByRole("region", { name: "多人会话检测" })).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("发送人中哪个是你"), { target: { value: "小明" } });
  fireEvent.click(screen.getByRole("button", { name: "确认导入" }));

  await waitFor(() =>
    expect(commit).toHaveBeenCalledWith(
      expect.objectContaining({
        split_by_contact: true,
        self_sender: "小明",
      })
    )
  );
  expect(await screen.findByText(/已导入 3 条，新建联系人 1 个，归入现有 1 个/)).toBeInTheDocument();
});

test("同名联系人：预览后确认时询问归属", async () => {
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: true, contact_id: 9 });
  const commit = vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 9,
    created_contact: false,
    ambiguous_existing: true,
    inserted: 2,
    skipped: 0,
  });

  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["x"], "chat.txt", { type: "text/plain" })] },
  });
  await screen.findByText(/已选择：chat\.txt/);
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认导入" }));

  const dialog = await screen.findByRole("alertdialog", { name: "同名联系人处理" });
  fireEvent.click(Array.from(dialog.querySelectorAll("button")).find((b) => /归入/.test(b.textContent ?? "")) as HTMLElement);
  await waitFor(() =>
    expect(commit).toHaveBeenCalledWith(
      expect.objectContaining({ contact_id: 9 })
    )
  );
});

test("同名联系人：可选新建同名联系人", async () => {
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: true, contact_id: 9 });
  const commit = vi.spyOn(api, "commitImport").mockResolvedValue({
    source_id: 1,
    contact_id: 10,
    created_contact: true,
    ambiguous_existing: false,
    inserted: 1,
    skipped: 0,
  });

  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, {
    target: { files: [new File(["x"], "chat.txt", { type: "text/plain" })] },
  });
  await screen.findByText(/已选择：chat\.txt/);
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认导入" }));
  const dialog = await screen.findByRole("alertdialog", { name: "同名联系人处理" });
  fireEvent.click(Array.from(dialog.querySelectorAll("button")).find((b) => /新建/.test(b.textContent ?? "")) as HTMLElement);
  await waitFor(() =>
    expect(commit).toHaveBeenCalledWith(
      expect.objectContaining({ new_contact: true })
    )
  );
  expect(await screen.findByText(/已导入 1 条/)).toBeInTheDocument();
});

test("录音文件上传可转写成记录内容，保存后可提炼画像要点", async () => {
  vi.spyOn(api, "transcribeAudio").mockResolvedValue({ text: "电话里聊到换工作", language: "zh" });
  await openNoteTab();
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.change(screen.getByLabelText("选择录音文件"), {
    target: { files: [new File(["audio"], "note.m4a", { type: "audio/mp4" })] },
  });
  await waitFor(() => expect(api.uploadAudio).toHaveBeenCalled());
  await waitFor(() => expect(api.transcribeAudio).toHaveBeenCalled());
  expect((screen.getByLabelText("记录内容") as HTMLTextAreaElement).value).toContain("换工作");

  fireEvent.click(screen.getByRole("button", { name: /保存记录/ }));
  const extractBtn = await screen.findByRole("button", { name: "从这条记录提炼画像要点" });
  fireEvent.click(extractBtn);
  await waitFor(() => expect(api.extractNote).toHaveBeenCalledWith(5, { mode: "facts_only" }));
  expect(await screen.findByText(/提炼完成：新增 1 条/)).toBeInTheDocument();
});
