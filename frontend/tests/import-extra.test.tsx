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
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: false } as never);
  vi.spyOn(api, "addNote").mockResolvedValue({ ok: true, contact_id: 1, fact_ids: [] } as never);
  vi.spyOn(api, "previewImport").mockResolvedValue({
    kind: "txt",
    path: "chat.txt",
    total_rows: 2,
    columns: ["ts", "sender", "text"],
    mapping: { ts: "时间", sender: "发送人", text: "内容" },
    warnings: [],
    sample: [{ ts: "2026-01-01T10:00:00", sender: "我", text: "你好" }],
    contact_guess: "样例甲",
  } as never);
  vi.spyOn(api, "commitImport").mockResolvedValue({ contact_id: 1, inserted: 2, skipped: 0 } as never);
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

test("文件导入：粘贴路径预览失败提示", async () => {
  vi.spyOn(api, "previewImport").mockRejectedValue(new Error("文件不存在"));
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  fireEvent.change(screen.getByLabelText(/文件路径/), { target: { value: "D:\\nope.txt" } });
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("文件不存在");
});

test("文件导入：预览成功后可以确认入库", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  fireEvent.change(screen.getByLabelText(/文件路径/), { target: { value: "D:\\chat.txt" } });
  fireEvent.click(screen.getByRole("button", { name: "预览" }));
  await waitFor(() => expect(api.previewImport).toHaveBeenCalledWith("D:\\chat.txt"));
  const commit = await screen.findByRole("button", { name: "确认导入" });
  fireEvent.click(commit);
  await waitFor(() => expect(api.commitImport).toHaveBeenCalled());
});

test("同名联系人：预览后确认时询问归属", async () => {
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: true, contact_id: 9 } as never);
  const commit = vi.spyOn(api, "commitImport").mockResolvedValue({ inserted: 2, created_contact: 0 } as never);

  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.change(screen.getByLabelText(/文件路径/), { target: { value: "D://chat.txt" } });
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
  vi.spyOn(api, "lookupContact").mockResolvedValue({ exists: true, contact_id: 9 } as never);
  const commit = vi.spyOn(api, "commitImport").mockResolvedValue({ inserted: 1, created_contact: 1 } as never);

  renderPage();
  await screen.findByRole("heading", { name: "导入" });
  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "样例甲" } });
  fireEvent.change(screen.getByLabelText(/文件路径/), { target: { value: "D://chat.txt" } });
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

test("录音路径可转写成记录内容", async () => {
  vi.spyOn(api, "transcribeAudio").mockResolvedValue({ text: "电话里聊到换工作" } as never);
  await openNoteTab();
  fireEvent.change(screen.getByLabelText("录音文件路径"), { target: { value: "D://note.m4a" } });
  fireEvent.click(screen.getByRole("button", { name: /转写/ }));
  await waitFor(() => expect(api.transcribeAudio).toHaveBeenCalled());
  expect((screen.getByLabelText("记录内容") as HTMLTextAreaElement).value).toContain("换工作");
});
