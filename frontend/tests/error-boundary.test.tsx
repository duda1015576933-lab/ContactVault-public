import { fireEvent, render, screen } from "@testing-library/react";
import { useReducer } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { ErrorBoundary } from "../src/components/ErrorBoundary";

/** 模拟「某条数据异常导致下一次渲染抛错」，置回 false 后重试即可恢复。 */
let broken = false;

/** 挂载时一定抛错的组件：用于验证首屏崩溃的兜底。 */
function AlwaysBomb({ error }: { error: Error }) {
  throw error;
}

/**
 * 初始正常渲染；点击「模拟渲染异常」后在下一次渲染中抛错。
 * 这样异常发生在 update 阶段，能被 ErrorBoundary 拦下，
 * 也能在 broken 复位后通过「重试」按钮真正恢复。
 */
function RuntimeBomb() {
  const [version, forceRender] = useReducer((n: number) => n + 1, 0);

  if (broken) throw new Error("联系人卡片渲染失败");

  return (
    <div>
      <p>恢复后的联系人列表</p>
      <button
        type="button"
        onClick={() => {
          broken = true;
          forceRender();
        }}
      >
        模拟渲染异常 {version}
      </button>
    </div>
  );
}

beforeEach(() => {
  broken = false;
  // 错误边界本身会把异常写到 console.error，测试里静音以免污染输出
  vi.spyOn(console, "error").mockImplementation(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
  window.location.hash = "";
});

describe("ErrorBoundary", () => {
  test("swaps the crashed subtree for an alert fallback", () => {
    const error = new Error("联系人卡片渲染失败");

    render(
      <ErrorBoundary>
        <AlwaysBomb error={error} />
      </ErrorBoundary>,
    );

    const fallback = screen.getByRole("alert");
    expect(fallback).toHaveClass("notice", "notice--seal");
    expect(screen.getByText("这一页出了点问题")).toBeTruthy();
    // 兜底要带上真实错误信息，便于用户反馈
    expect(fallback).toHaveTextContent("联系人卡片渲染失败");
    expect(screen.getByRole("button", { name: "刷新页面" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "回到今日" })).toBeTruthy();
    // 崩溃的子组件不应再出现在 DOM 中
    expect(screen.queryByText("恢复后的联系人列表")).toBeNull();
  });

  test("renders children untouched when nothing throws", () => {
    render(
      <ErrorBoundary>
        <p>正常内容</p>
      </ErrorBoundary>,
    );

    expect(screen.getByText("正常内容")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByRole("button", { name: "刷新页面" })).toBeNull();
  });

  test("retry navigates home and restores children once the bad render is gone", () => {
    window.location.hash = "#/contacts";

    render(
      <ErrorBoundary>
        <RuntimeBomb />
      </ErrorBoundary>,
    );
    expect(screen.getByText("恢复后的联系人列表")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /模拟渲染异常/ }));
    expect(screen.getByRole("alert")).toHaveTextContent("联系人卡片渲染失败");

    // 数据已修正，点「回到今日」应清空错误态并真正渲染出子组件
    broken = false;
    fireEvent.click(screen.getByRole("button", { name: "回到今日" }));

    expect(window.location.hash).toBe("#/");
    expect(screen.getByText("恢复后的联系人列表")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  test("refresh button clears the error state without changing the route", () => {
    window.location.hash = "#/contacts";

    render(
      <ErrorBoundary>
        <RuntimeBomb />
      </ErrorBoundary>,
    );

    fireEvent.click(screen.getByRole("button", { name: /模拟渲染异常/ }));
    expect(screen.getByRole("alert")).toBeTruthy();

    broken = false;
    fireEvent.click(screen.getByRole("button", { name: "刷新页面" }));

    // jsdom 不会真的导航（reload 是空实现），但错误态必须先被清掉并恢复渲染
    expect(screen.getByText("恢复后的联系人列表")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(window.location.hash).toBe("#/contacts");
  });

  test("getDerivedStateFromError stores the very error instance", () => {
    const error = new Error("派生错误");
    const state = ErrorBoundary.getDerivedStateFromError(error);

    expect(state).toEqual({ error });
    expect(state.error).toBe(error);
    expect(ErrorBoundary.getDerivedStateFromError(new Error("另一个")).error).not.toBe(error);
  });
});