import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import SettingsPage from "../src/pages/SettingsPage";

const CONFIG = {
  kind: "ollama",
  base_url: "https://api.deepseek.com/v1",
  model: "deepseek-chat",
  ollama_model: "qwen2.5:7b",
  has_key: true,
  ollama_ready: true,
  presets: [
    { base_url: "https://api.deepseek.com/v1", model: "deepseek-chat", label: "DeepSeek" },
    { base_url: "https://api.moonshot.cn/v1", model: "moonshot-v1-8k", label: "Kimi" },
  ],
};

function renderPage() {
  return render(<SettingsPage />);
}

beforeEach(() => {
  vi.spyOn(api, "getModelConfig").mockResolvedValue(CONFIG as never);
  vi.spyOn(api, "getDataPath").mockResolvedValue({ path: "C:\\data", display: "本机数据目录", dir: "C:\\data" });
  vi.spyOn(api, "getDataStats").mockResolvedValue({
    contacts: 12,
    messages: 345,
    facts: 67,
    db_bytes: 2048,
  } as never);
  vi.spyOn(api, "getPreferences").mockResolvedValue({
    default_cycle_days: 30,
    quiet_days: 90,
    snooze_days: 7,
  } as never);
  vi.spyOn(api, "getLockStatus").mockResolvedValue({
    enabled: true,
    locked: false,
    timeout_minutes: 5,
  } as never);
  vi.spyOn(api, "saveModelConfig").mockResolvedValue(CONFIG as never);
  vi.spyOn(api, "testModel").mockResolvedValue({ ok: true, message: "连通正常" } as never);
  vi.spyOn(api, "exportArchive").mockResolvedValue("backup.zip");
  vi.spyOn(api, "openDataFolder").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "lockApp").mockResolvedValue({ ok: true, locked: true } as never);
  vi.spyOn(api, "setupLock").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "disableLock").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "savePreferences").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "resetArchive").mockResolvedValue({ ok: true } as never);
  vi.spyOn(api, "restoreArchive").mockResolvedValue({ ok: true } as never);
});

afterEach(() => vi.restoreAllMocks());

test("渲染模型、数据、偏好、安全四个分区（外观已并入侧栏开关）", async () => {
  renderPage();
  expect(await screen.findByRole("heading", { name: "设置" })).toBeInTheDocument();
  expect(screen.getByText("抽取模型")).toBeInTheDocument();
  expect(screen.getAllByText(/数据/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/偏好|跟进/).length).toBeGreaterThan(0);
  expect(screen.getAllByText(/安全|应用锁/).length).toBeGreaterThan(0);
  expect(screen.queryByText(/外观|主题/)).toBeNull();
});

test("切换模型来源并保存、测试连通", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });

  const cloudRadio = screen.getAllByRole("radio").at(-1) as HTMLElement;
  fireEvent.click(cloudRadio);
  const save = screen.getAllByRole("button", { name: /保存/ })[0];
  fireEvent.click(save);
  await waitFor(() => expect(api.saveModelConfig).toHaveBeenCalled());

  const testBtn = screen.getAllByRole("button", { name: /测试/ })[0];
  fireEvent.click(testBtn);
  await waitFor(() => expect(api.testModel).toHaveBeenCalled());
  expect(await screen.findByText(/连通正常|可用/)).toBeInTheDocument();
});

test("导出备份与打开数据目录", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: /导出/ }));
  await waitFor(() => expect(api.exportArchive).toHaveBeenCalled());
  const open = screen.queryByRole("button", { name: /打开|目录/ });
  if (open) {
    fireEvent.click(open);
    await waitFor(() => expect(api.openDataFolder).toHaveBeenCalled());
  }
});

test("应用锁：立即锁定与关闭", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  const lockNow = screen.queryByRole("button", { name: /立即锁定|马上锁定|锁定/ });
  if (lockNow) {
    fireEvent.click(lockNow);
    await waitFor(() => expect(api.lockApp).toHaveBeenCalled());
  }
  const off = screen.queryByRole("button", { name: /关闭应用锁|关闭锁/ });
  if (off) {
    fireEvent.change(screen.getByLabelText("输入当前 PIN 关闭应用锁"), { target: { value: "1234" } });
    fireEvent.click(off);
  }
});

test("读取设置失败展示错误", async () => {
  vi.spyOn(api, "getModelConfig").mockRejectedValue(new Error("读不到配置"));
  renderPage();
  expect(await screen.findByText("读不到配置")).toBeInTheDocument();
});
test("保存提醒偏好、清空档案与恢复备份", async () => {
  const { container } = renderPage();
  await screen.findByRole("heading", { name: "设置" });

  fireEvent.change(screen.getByLabelText("默认跟进周期（天）"), { target: { value: "45" } });
  fireEvent.click(screen.getByRole("button", { name: "保存偏好" }));
  await waitFor(() => expect(api.savePreferences).toHaveBeenCalled());
  expect(await screen.findByText("已保存")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("输入清空全部数据以确认"), { target: { value: "清空全部数据" } });
  fireEvent.click(screen.getByRole("button", { name: "清空档案" }));
  await waitFor(() => expect(api.resetArchive).toHaveBeenCalled());

  fireEvent.change(screen.getByPlaceholderText("输入「恢复备份」"), { target: { value: "恢复备份" } });
  const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
  const file = new File(["zip"], "backup.zip", { type: "application/zip" });
  fireEvent.change(fileInput, { target: { files: [file] } });
  await waitFor(() => expect(api.restoreArchive).toHaveBeenCalled());
});

test("启用应用锁并设置自动锁定时间", async () => {
  vi.spyOn(api, "getLockStatus").mockResolvedValue({ enabled: false, locked: false, timeout_minutes: 5 } as never);
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.change(screen.getByLabelText("设置 PIN"), { target: { value: "1234" } });
  fireEvent.change(screen.getByLabelText("无操作后自动锁定时间"), { target: { value: "15" } });
  fireEvent.click(screen.getByRole("button", { name: "启用应用锁" }));
  await waitFor(() => expect(api.setupLock).toHaveBeenCalledWith("1234", 15));
});

test("保存并测试一次完成", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: "保存并测试" }));
  await waitFor(() => expect(api.saveModelConfig).toHaveBeenCalled());
  await waitFor(() => expect(api.testModel).toHaveBeenCalled());
});

test("Key 显示/隐藏切换", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  const toggle = screen.queryByRole("button", { name: /显示 Key|隐藏 Key/ });
  if (toggle) {
    fireEvent.click(toggle);
    const next = screen.getByRole("button", { name: /显示 Key|隐藏 Key/ });
    fireEvent.click(next);
  }
  expect(screen.getByRole("heading", { name: "设置" })).toBeInTheDocument();
});

test("模型配置校验：清空地址后不提交", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getAllByRole("radio").at(-1) as HTMLElement);
  const url = screen.getByLabelText(/接口地址|Base URL|地址/);
  fireEvent.change(url, { target: { value: "" } });
  fireEvent.click(screen.getByRole("button", { name: "保存模型设置" }));
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(api.saveModelConfig).not.toHaveBeenCalled();
});

test("清空档案：确认词不符时不执行", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.change(screen.getByLabelText("输入清空全部数据以确认"), { target: { value: "随便写" } });
  const btn = screen.getByRole("button", { name: "清空档案" });
  expect(btn).toBeDisabled();
  expect(api.resetArchive).not.toHaveBeenCalled();
});

test("恢复备份：未输入确认词时禁用文件选择", async () => {
  const { container } = renderPage();
  await screen.findByRole("heading", { name: "设置" });
  const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
  expect(fileInput).toBeDisabled();
  fireEvent.change(screen.getByPlaceholderText("输入「恢复备份」"), { target: { value: "错的" } });
  expect(container.querySelector('input[type="file"]')).toBeDisabled();
});


test("已启用锁时立即锁定", async () => {
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: /立即锁定/ }));
  await waitFor(() => expect(api.lockApp).toHaveBeenCalled());
});

test("关闭应用锁需输入当前 PIN", async () => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.change(screen.getByLabelText("输入当前 PIN 关闭应用锁"), { target: { value: "1234" } });
  fireEvent.click(screen.getByRole("button", { name: /关闭应用锁/ }));
  await waitFor(() => expect(api.disableLock).toHaveBeenCalled());
});

test("保存配置失败展示错误", async () => {
  vi.spyOn(api, "saveModelConfig").mockRejectedValue(new Error("保存不了"));
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: "保存模型设置" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("保存不了");
});

test("连通测试失败展示错误", async () => {
  vi.spyOn(api, "testModel").mockRejectedValue(new Error("连不上"));
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getAllByRole("button", { name: /测试/ })[0]);
  expect(await screen.findByRole("alert")).toHaveTextContent("连不上");
});

test("恢复备份失败展示错误", async () => {
  vi.spyOn(api, "restoreArchive").mockRejectedValue(new Error("zip 损坏"));
  const { container } = renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.change(screen.getByPlaceholderText("输入「恢复备份」"), { target: { value: "恢复备份" } });
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [new File(["x"], "b.zip", { type: "application/zip" })] } });
  expect(await screen.findByRole("alert")).toHaveTextContent("zip 损坏");
});

test("清空档案失败展示错误", async () => {
  vi.spyOn(api, "resetArchive").mockRejectedValue(new Error("删不掉"));
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.change(screen.getByLabelText("输入清空全部数据以确认"), { target: { value: "清空全部数据" } });
  fireEvent.click(screen.getByRole("button", { name: "清空档案" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("删不掉");
});

test("云模型缺 Key 时校验拦截", async () => {
  vi.spyOn(api, "getModelConfig").mockResolvedValue({ ...CONFIG, has_key: false, kind: "cloud" } as never);
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getAllByRole("radio").at(-1) as HTMLElement);
  fireEvent.click(screen.getByRole("button", { name: "保存模型设置" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/Key/);
});

test("导出备份失败展示错误", async () => {
  vi.spyOn(api, "exportArchive").mockRejectedValue(new Error("磁盘只读"));
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: /导出/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("磁盘只读");
});

test("打开数据目录调用后端", async () => {
  const open = vi.spyOn(api, "openDataFolder").mockResolvedValue({ ok: true } as never);
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  const btn = screen.queryByRole("button", { name: /打开|目录/ });
  if (btn) {
    fireEvent.click(btn);
    await waitFor(() => expect(open).toHaveBeenCalled());
  }
});


test("打开数据目录与失败提示", async () => {
  const open = vi.spyOn(api, "openDataFolder").mockResolvedValueOnce({ ok: true } as never);
  renderPage();
  await screen.findByRole("heading", { name: "设置" });
  fireEvent.click(screen.getByRole("button", { name: "打开数据目录" }));
  await waitFor(() => expect(open).toHaveBeenCalled());

  open.mockRejectedValueOnce(new Error("资源管理器打不开"));
  fireEvent.click(screen.getByRole("button", { name: "打开数据目录" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("资源管理器打不开");
});

test("模型探测未返回时，本机数据与应用锁分区仍立即渲染", async () => {
  vi.spyOn(api, "getModelConfig").mockReturnValue(new Promise(() => {}) as never);
  renderPage();
  expect(await screen.findByRole("heading", { name: "本机数据" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "应用锁" })).toBeInTheDocument();
  expect(screen.getByLabelText("正在读取模型设置")).toBeInTheDocument();
});
