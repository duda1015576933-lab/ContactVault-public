import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import ImportPage from "../src/pages/ImportPage";

const RISK_KEY = "cv.wechat.risk.v1";

function renderPage() {
  return render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  window.localStorage.clear();
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: true });
  vi.spyOn(api, "scanWechat").mockResolvedValue([
    { version: "4.0", account_dir: "C:\\wx\\wxid_a", display_root: "C:\\wx" },
  ]);
  vi.spyOn(api, "startWechatImportTask").mockResolvedValue({
    id: "wx-task-1",
    status: "running",
    stage: "decrypting",
    stage_label: "正在解密消息库副本…",
    done: 0,
    total: 2,
    contacts: 0,
    messages: 0,
    skipped: 0,
    error: "",
  });
  vi.spyOn(api, "getWechatImportTask").mockResolvedValue({
    id: "wx-task-1",
    status: "done",
    stage: "done",
    stage_label: "导入完成",
    done: 2,
    total: 2,
    contacts: 2,
    messages: 30,
    skipped: 1,
    last_rowid: 9,
    repaired: false,
    error: "",
  });
  vi.spyOn(api, "cancelWechatImportTask").mockResolvedValue({ ok: true });
  vi.spyOn(api, "cleanupMeFacts").mockResolvedValue({ deleted: 3 });
  vi.spyOn(api, "addNote").mockResolvedValue({ event_id: 11, contact_id: 1 });
  vi.spyOn(api, "uploadAudio").mockResolvedValue({
    path: "C:\\data\\uploads\\audio\\a.wav",
    name: "a.wav",
    size: 128,
  });
  vi.spyOn(api, "transcribeAudio").mockResolvedValue({ text: "转写结果", language: "zh" });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

test("三个入口均可切换并渲染对应面板", async () => {
  window.localStorage.setItem(RISK_KEY, "1");
  renderPage();

  expect(await screen.findByRole("heading", { name: "从文件导入" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /下载模板|模板/ })).toBeInTheDocument();

  fireEvent.click(await screen.findByRole("tab", { name: "微信目录" }));
  expect(await screen.findByRole("heading", { name: "读取微信目录" })).toBeInTheDocument();
  expect(screen.getByLabelText("微信数据目录")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "手动记录" }));
  expect(await screen.findByRole("heading", { name: "手动记一笔" })).toBeInTheDocument();
});

test("微信目录：扫描出账号后可导入", async () => {
  window.localStorage.setItem(RISK_KEY, "1");
  renderPage();

  fireEvent.click(await screen.findByRole("tab", { name: "微信目录" }));
  fireEvent.change(await screen.findByLabelText("微信数据目录"), { target: { value: "C:\\wx" } });
  fireEvent.click(screen.getByRole("button", { name: /扫描账号/ }));
  await waitFor(() => expect(api.scanWechat).toHaveBeenCalledWith("C:\\wx"));

  const start = await screen.findByRole("button", { name: "开始导入" });
  fireEvent.click(start);
  await waitFor(() => expect(api.startWechatImportTask).toHaveBeenCalled());
  expect(await screen.findByRole("button", { name: "取消导入" })).toBeInTheDocument();
  expect(await screen.findByText(/微信导入：新增 30 条/)).toBeInTheDocument();
});

test("微信目录：导入中可取消", async () => {
  window.localStorage.setItem(RISK_KEY, "1");
  vi.spyOn(api, "getWechatImportTask").mockResolvedValue({
    id: "wx-task-1",
    status: "cancelled",
    stage: "cancelled",
    stage_label: "已取消导入，临时解密副本已清理",
    done: 0,
    total: 2,
    contacts: 0,
    messages: 0,
    skipped: 0,
    error: "",
  });
  renderPage();

  fireEvent.click(await screen.findByRole("tab", { name: "微信目录" }));
  fireEvent.change(await screen.findByLabelText("微信数据目录"), { target: { value: "C:\\wx" } });
  fireEvent.click(screen.getByRole("button", { name: /扫描账号/ }));
  await waitFor(() => expect(api.scanWechat).toHaveBeenCalledWith("C:\\wx"));

  fireEvent.click(await screen.findByRole("button", { name: "开始导入" }));
  fireEvent.click(await screen.findByRole("button", { name: "取消导入" }));
  await waitFor(() => expect(api.cancelWechatImportTask).toHaveBeenCalledWith("wx-task-1"));
  expect(await screen.findByText(/已取消微信导入/)).toBeInTheDocument();
});

test("手动记一笔：保存记录与转写音频", async () => {
  renderPage();
  fireEvent.click(await screen.findByRole("tab", { name: "手动记录" }));
  expect(await screen.findByRole("heading", { name: "手动记一笔" })).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("联系人"), { target: { value: "张三" } });
  fireEvent.change(screen.getByLabelText("记录内容"), { target: { value: "周六一起爬山" } });
  fireEvent.click(screen.getByRole("button", { name: "保存记录" }));
  await waitFor(() => expect(api.addNote).toHaveBeenCalled());

  fireEvent.change(screen.getByLabelText("选择录音文件"), {
    target: { files: [new File(["RIFF"], "a.wav", { type: "audio/wav" })] },
  });
  await waitFor(() => expect(api.uploadAudio).toHaveBeenCalled());
  await waitFor(() => expect(api.transcribeAudio).toHaveBeenCalledWith("C:\\data\\uploads\\audio\\a.wav"));
});

test("扫描失败展示可读错误", async () => {
  window.localStorage.setItem(RISK_KEY, "1");
  vi.spyOn(api, "scanWechat").mockRejectedValue(new Error("目录不存在"));
  renderPage();
  fireEvent.click(await screen.findByRole("tab", { name: "微信目录" }));
  fireEvent.change(await screen.findByLabelText("微信数据目录"), { target: { value: "C:////wx" } });
  fireEvent.click(await screen.findByRole("button", { name: /扫描账号/ }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("目录不存在");
});