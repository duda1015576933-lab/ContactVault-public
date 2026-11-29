import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { Toast } from "../src/components/Toast";

/** Toast 的自动消失窗口（与来源实现一致：4200ms）。 */
const AUTO_DISMISS_MS = 4200;

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  // 先卸载（在假计时器仍然生效时执行 clearTimeout 清理），再恢复真实计时器，
  // 避免残留的假计时器泄漏到下一个用例。
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("Toast", () => {
  test("ok tone renders a status message with the decorative check icon", () => {
    render(<Toast message="已导出 12 位联系人" onDone={() => {}} />);

    const toast = screen.getByRole("status");
    expect(toast).toHaveClass("toast");
    expect(toast).not.toHaveClass("toast--error");
    expect(toast).toHaveTextContent("已导出 12 位联系人");

    const icons = toast.querySelectorAll("svg");
    expect(icons).toHaveLength(1);
    // 图标纯装饰：不能被读屏软件重复朗读
    expect(icons[0]).toHaveAttribute("aria-hidden", "true");
    // check 图标只有一个 <path>，alert 图标是三个
    expect(icons[0].querySelectorAll("path")).toHaveLength(1);
  });

  test("error tone switches to the alert role and error styling", () => {
    render(<Toast message="导出失败，请稍后再试" tone="error" onDone={() => {}} />);

    const toast = screen.getByRole("alert");
    expect(toast).toHaveClass("toast", "toast--error");
    expect(toast).toHaveTextContent("导出失败，请稍后再试");
    // error 语义只能落在 alert 上，普通 status 不应同时存在
    expect(screen.queryByRole("status")).toBeNull();
    expect(toast.querySelectorAll("svg")).toHaveLength(1);
    expect(toast.querySelectorAll("svg path")).toHaveLength(3);
  });

  test("calls onDone only after the full 4.2s window elapses", () => {
    const onDone = vi.fn();
    render(<Toast message="已锁定" onDone={onDone} />);

    act(() => {
      vi.advanceTimersByTime(AUTO_DISMISS_MS - 1);
    });
    expect(onDone).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onDone).toHaveBeenCalledWith();
  });

  test("unmount clears the pending dismiss timer", () => {
    const onDone = vi.fn();
    const { unmount } = render(<Toast message="保存成功" onDone={onDone} />);
    // 挂载后应恰好存在一个待触发的消失计时器
    expect(vi.getTimerCount()).toBe(1);

    unmount();
    expect(vi.getTimerCount()).toBe(0);

    act(() => {
      vi.advanceTimersByTime(AUTO_DISMISS_MS * 3);
    });
    expect(onDone).not.toHaveBeenCalled();
  });

  test("a new message restarts the countdown instead of stacking timers", () => {
    const onDone = vi.fn();
    const { rerender } = render(<Toast message="第一次保存" onDone={onDone} />);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    rerender(<Toast message="第二次保存" onDone={onDone} />);
    expect(screen.getByRole("status")).toHaveTextContent("第二次保存");
    expect(vi.getTimerCount()).toBe(1);

    // 旧计时器已被清理：从重新挂载起算，再走 4199ms 不应该触发
    act(() => {
      vi.advanceTimersByTime(AUTO_DISMISS_MS - 1);
    });
    expect(onDone).not.toHaveBeenCalled();

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(onDone).toHaveBeenCalledTimes(1);
  });
});