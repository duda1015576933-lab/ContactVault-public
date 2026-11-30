import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { Dialog } from "../src/components/Dialog";

test("按 Esc 关闭对话框", () => {
  const onClose = vi.fn();
  render(
    <Dialog open titleId="t" onClose={onClose}>
      <h2 id="t">标题</h2>
      <p>内容</p>
    </Dialog>
  );
  fireEvent.keyDown(document, { key: "Escape" });
  expect(onClose).toHaveBeenCalled();
});

test("点击遮罩关闭，点击面板不关闭", () => {
  const onClose = vi.fn();
  render(
    <Dialog open titleId="t2" onClose={onClose}>
      <h2 id="t2">标题</h2>
      <p>内容</p>
    </Dialog>
  );
  const panel = screen.getByRole("dialog");
  fireEvent.mouseDown(panel);
  expect(onClose).not.toHaveBeenCalled();

  const backdrop = document.querySelector(".dialog-backdrop") as HTMLElement;
  backdrop.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
  expect(onClose).toHaveBeenCalled();
});

test("关闭状态不渲染内容", () => {
  render(
    <Dialog open={false} titleId="t3" onClose={() => undefined}>
      <h2 id="t3">标题</h2>
    </Dialog>
  );
  expect(screen.queryByRole("dialog")).toBeNull();
});