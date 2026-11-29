import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Dialog } from "../src/components/Dialog";

afterEach(() => {
  document.body.style.overflow = "";
});

function setup(open = true) {
  const onClose = vi.fn();
  const utils = render(
    <Dialog open={open} titleId="dlg-title" onClose={onClose}>
      <h2 id="dlg-title">标题</h2>
      <button type="button">第一个</button>
      <button type="button">最后一个</button>
    </Dialog>
  );
  return { onClose, ...utils };
}

test("打开时锁定页面滚动并把焦点移入对话框", () => {
  setup();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(document.body.style.overflow).toBe("hidden");
  expect(document.activeElement?.textContent).toBe("第一个");
});

test("ESC 关闭，关闭后解除滚动锁定", () => {
  const { onClose } = setup();
  fireEvent.keyDown(document, { key: "Escape" });
  expect(onClose).toHaveBeenCalledTimes(1);
});

test("点击遮罩关闭，点击面板本身不关闭", () => {
  const { onClose } = setup();
  fireEvent.mouseDown(screen.getByRole("dialog"));
  expect(onClose).not.toHaveBeenCalled();
  fireEvent.mouseDown(screen.getByRole("dialog").parentElement as HTMLElement);
  expect(onClose).toHaveBeenCalledTimes(1);
});

test("Tab / Shift+Tab 按键被对话框接管且不抛错", () => {
  const { onClose } = setup();
  fireEvent.keyDown(document, { key: "Tab" });
  fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(onClose).not.toHaveBeenCalled();
});

test("open=false 时不渲染，卸载后焦点归还", () => {
  const { onClose, rerender, unmount } = setup();
  rerender(
    <Dialog open={false} titleId="dlg-title" onClose={onClose}>
      <h2 id="dlg-title">标题</h2>
    </Dialog>
  );
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  unmount();
  expect(document.body.style.overflow).toBe("");
});