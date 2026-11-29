import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import App from "../src/App";
import { DisclaimerDialog } from "../src/components/DisclaimerDialog";
import ImportPage from "../src/pages/ImportPage";

const ACK_KEY = "cv.disclaimer.v2";
const RISK_KEY = "cv.wechat.risk.v1";
const RISK_TEXT = /读取本机微信数据库存在合规不确定性，后果由我承担/;
const LOCK_HINT = /需先在首次使用须知中确认「本机微信库读取风险」/;

beforeEach(() => {
  // 同意状态存在 localStorage，用例之间必须清干净，否则相互污染。
  window.localStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  window.location.hash = "";
});

test("未勾选直读风险时主按钮禁用，勾选后才允许提交 wechatRisk=true", () => {
  const onAccept = vi.fn();
  render(<DisclaimerDialog open onAccept={onAccept} />);

  const checkbox = screen.getByRole("checkbox", { name: RISK_TEXT });
  const primary = screen.getByRole("button", { name: "我已知晓，开始使用" });

  // 初始态：勾选未选中、主按钮不可用，且点击不会产生任何同意
  expect(checkbox).not.toBeChecked();
  expect(primary).toBeDisabled();
  fireEvent.click(primary);
  expect(onAccept).not.toHaveBeenCalled();

  // 勾选后主按钮解锁，并且回调明确带上 wechatRisk=true
  fireEvent.click(checkbox);
  expect(checkbox).toBeChecked();
  expect(primary).toBeEnabled();
  fireEvent.click(primary);
  expect(onAccept).toHaveBeenCalledTimes(1);
  expect(onAccept).toHaveBeenLastCalledWith({ wechatRisk: true });
});

test("仅使用文件导入无需勾选即可提交 wechatRisk=false", () => {
  const onAccept = vi.fn();
  render(<DisclaimerDialog open onAccept={onAccept} />);

  const onlyFiles = screen.getByRole("button", { name: "仅使用文件导入" });
  // 次按钮不受勾选限制，始终可点
  expect(onlyFiles).toBeEnabled();
  expect(screen.getByRole("checkbox", { name: RISK_TEXT })).not.toBeChecked();

  fireEvent.click(onlyFiles);
  expect(onAccept).toHaveBeenCalledTimes(1);
  expect(onAccept).toHaveBeenLastCalledWith({ wechatRisk: false });
  // 主按钮从未被点击，也不应产生「已接受直读风险」的调用
  expect(onAccept).not.toHaveBeenCalledWith({ wechatRisk: true });
});

test("ImportPage 在缺少风险同意时禁用微信目录 tab，写入同意后解锁", async () => {
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: true });
  const { rerender } = render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
  await act(async () => {
    await Promise.resolve();
  });

  const lockedTab = screen.getByRole("tab", { name: "微信目录" });
  expect(lockedTab).toBeDisabled();
  expect(lockedTab).toHaveAttribute("aria-disabled", "true");
  expect(screen.getByText(LOCK_HINT)).toBeVisible();
  // 禁用状态下点击无效，面板不会出现
  fireEvent.click(lockedTab);
  expect(screen.queryByRole("heading", { name: "读取微信目录" })).not.toBeInTheDocument();

  // 模拟用户在须知中确认风险后写入本地同意，再重新渲染本页
  window.localStorage.setItem(RISK_KEY, "1");
  rerender(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
  await act(async () => {
    await Promise.resolve();
  });

  const unlockedTab = screen.getByRole("tab", { name: "微信目录" });
  expect(unlockedTab).toBeEnabled();
  expect(unlockedTab).not.toHaveAttribute("aria-disabled");
  expect(screen.queryByText(LOCK_HINT)).not.toBeInTheDocument();

  fireEvent.click(unlockedTab);
  expect(unlockedTab).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("heading", { name: "读取微信目录" })).toBeVisible();
});

test("改选仅使用文件导入会撤销直读风险同意并重新锁住微信 tab", async () => {
  // 模拟「曾勾选过风险」的用户：本地与后端都已是已同意状态。
  window.location.hash = "#/import";
  window.localStorage.setItem(RISK_KEY, "1");
  vi.spyOn(api, "getLockStatus").mockResolvedValue({
    enabled: false,
    locked: false,
    timeout_minutes: 5,
  });
  vi.spyOn(api, "getMeta").mockResolvedValue({
    disclaimer_acked: false,
    wechat_read_risk_acked: true,
  });
  const ackSpy = vi.spyOn(api, "ackDisclaimer").mockResolvedValue({ ok: true });
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: true });
  const revokeSpy = vi.spyOn(api, "revokeWechatRiskAck").mockResolvedValue({
    ok: true,
    kind: "wechat_risk",
    value: false,
  });

  vi.useFakeTimers();
  try {
    render(<App />);
    // 首屏 500ms 后才探测 /api/meta；推进时间让「已同意风险」落到本地
    await act(async () => {
      await vi.advanceTimersByTimeAsync(600);
    });
    expect(window.localStorage.getItem(RISK_KEY)).toBe("1");
    expect(screen.getByRole("tab", { name: "微信目录" })).toBeEnabled();

    fireEvent.click(screen.getByRole("button", { name: "仅使用文件导入" }));
    await act(async () => {
      await Promise.resolve();
    });

    // 本地键必须消失，后端撤销接口必须被调用，隐私声明仍照常写入
    expect(window.localStorage.getItem(RISK_KEY)).toBeNull();
    expect(window.localStorage.getItem(ACK_KEY)).toBe("1");
    expect(ackSpy).toHaveBeenCalledWith("disclaimer");
    expect(revokeSpy).toHaveBeenCalledTimes(1);

    // 撤销后 ImportPage 重渲染：微信目录 tab 重新变为 disabled
    const relockedTab = screen.getByRole("tab", { name: "微信目录" });
    expect(relockedTab).toBeDisabled();
    expect(relockedTab).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText(LOCK_HINT)).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});
test("服务端直读开关默认关闭时不解锁，点击开启后解锁", async () => {
  window.localStorage.setItem(RISK_KEY, "1");
  vi.spyOn(api, "getWechatDirect").mockResolvedValue({ enabled: false });
  const setSpy = vi.spyOn(api, "setWechatDirect").mockResolvedValue({ enabled: true });

  render(
    <MemoryRouter>
      <ImportPage />
    </MemoryRouter>
  );
  await act(async () => {
    await Promise.resolve();
  });

  expect(screen.getByRole("tab", { name: "微信目录" })).toBeDisabled();
  expect(screen.getByText(/微信直读默认关闭/)).toBeVisible();

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "开启微信直读" }));
    await Promise.resolve();
  });

  expect(setSpy).toHaveBeenCalledWith(true, true);
  expect(screen.getByRole("tab", { name: "微信目录" })).toBeEnabled();
});
