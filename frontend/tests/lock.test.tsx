import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import * as api from "../src/api";
import { LockScreen } from "../src/components/LockScreen";

afterEach(() => {
  vi.restoreAllMocks();
});

function setup() {
  const onUnlocked = vi.fn();
  render(<LockScreen onUnlocked={onUnlocked} />);
  const input = screen.getByLabelText("PIN") as HTMLInputElement;
  const button = screen.getByRole("button") as HTMLButtonElement;
  const form = input.closest("form") as HTMLFormElement;
  return { onUnlocked, input, button, form };
}

function enterPin(input: HTMLInputElement, pin: string) {
  fireEvent.change(input, { target: { value: pin } });
}

test("限流文案原样透传，输入框仍可编辑，且不会进入应用", async () => {
  const unlock = vi
    .spyOn(api, "unlockApp")
    .mockRejectedValue(new Error("尝试次数过多，请 30 秒后再试"));
  const { onUnlocked, input, button, form } = setup();

  enterPin(input, "1234");
  expect(button).toBeEnabled();
  fireEvent.submit(form);

  await waitFor(() =>
    expect(screen.getByRole("alert")).toHaveTextContent("尝试次数过多，请 30 秒后再试")
  );
  expect(unlock).toHaveBeenCalledTimes(1);
  expect(unlock).toHaveBeenCalledWith("1234");
  expect(onUnlocked).not.toHaveBeenCalled();

  // 失败后 PIN 被清空，但输入框本身未禁用，可以立刻改输入
  expect(input).toHaveValue("");
  expect(input).toBeEnabled();
  enterPin(input, "5678");
  expect(input).toHaveValue("5678");
  // 输入即清除上一次错误，按钮随 PIN 长度恢复可用
  expect(screen.queryByText("尝试次数过多，请 30 秒后再试")).not.toBeInTheDocument();
  expect(button).toBeEnabled();
});

test("正确 PIN 调用一次解锁回调并清空输入", async () => {
  const unlock = vi
    .spyOn(api, "unlockApp")
    .mockResolvedValue({ ok: true, locked: false });
  const { onUnlocked, input, button, form } = setup();

  enterPin(input, "2468");
  fireEvent.submit(form);

  await waitFor(() => expect(onUnlocked).toHaveBeenCalledTimes(1));
  expect(unlock).toHaveBeenCalledTimes(1);
  expect(unlock).toHaveBeenCalledWith("2468");
  expect(input).toHaveValue("");
  expect(button).toHaveTextContent("解锁");
  expect(screen.getByRole("alert")).toHaveTextContent("");
});

test("限流后不实现倒计时/客户端锁定：重新输入即可再次尝试", async () => {
  const unlock = vi
    .spyOn(api, "unlockApp")
    .mockRejectedValueOnce(new Error("尝试次数过多，请 30 秒后再试"))
    .mockResolvedValueOnce({ ok: true, locked: false });
  const { onUnlocked, input, button, form } = setup();

  enterPin(input, "1111");
  fireEvent.submit(form);
  expect(await screen.findByRole("alert")).toHaveTextContent("尝试次数过多，请 30 秒后再试");

  // 当前实现没有倒计时，也没有「锁定 30 秒」的禁用态：失败后输入框可用、按钮可点
  expect(input).toBeEnabled();
  enterPin(input, "2222");
  expect(button).toBeEnabled();
  expect(button).toHaveTextContent("解锁");
  fireEvent.submit(form);

  await waitFor(() => expect(onUnlocked).toHaveBeenCalledTimes(1));
  expect(unlock).toHaveBeenCalledTimes(2);
  expect(unlock).toHaveBeenLastCalledWith("2222");
});

test("PIN 不足 4 位时本地拦截，不发起请求", async () => {
  const unlock = vi.spyOn(api, "unlockApp");
  const { onUnlocked, input, button, form } = setup();

  enterPin(input, "12");
  expect(button).toBeDisabled();
  fireEvent.submit(form);

  expect(await screen.findByRole("alert")).toHaveTextContent("PIN 至少 4 位数字");
  expect(unlock).not.toHaveBeenCalled();
  expect(onUnlocked).not.toHaveBeenCalled();
});

test("输入框只保留数字，满 4 位后解锁按钮才可用", () => {
  const { input, button } = setup();

  expect(button).toBeDisabled();
  enterPin(input, "1a2b3c4!");
  expect(input).toHaveValue("1234");
  expect(button).toBeEnabled();
});

test("请求进行中显示解锁中并禁用输入，完成后恢复", async () => {
  let resolveUnlock: (value: { ok: boolean; locked: boolean }) => void = () => undefined;
  const pending = new Promise<{ ok: boolean; locked: boolean }>((resolve) => {
    resolveUnlock = resolve;
  });
  vi.spyOn(api, "unlockApp").mockReturnValue(pending);
  const { onUnlocked, input, button, form } = setup();

  enterPin(input, "1357");
  fireEvent.submit(form);

  await waitFor(() => expect(button).toHaveTextContent("解锁中…"));
  expect(input).toBeDisabled();
  expect(button).toBeDisabled();
  expect(onUnlocked).not.toHaveBeenCalled();

  resolveUnlock({ ok: true, locked: false });
  await waitFor(() => expect(onUnlocked).toHaveBeenCalledTimes(1));
  expect(button).toHaveTextContent("解锁");
  expect(input).toBeEnabled();
});