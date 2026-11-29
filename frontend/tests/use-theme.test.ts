import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { useTheme } from "../src/hooks/useTheme";

/** 与来源实现保持一致：localStorage 键名与跨实例广播事件名。 */
const STORAGE_KEY = "cv.theme";
const THEME_EVENT = "cv:theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

type ChangeListener = (event: MediaQueryListEvent) => void;

/**
 * 安装可控的 window.matchMedia 替身：
 * 记录暗色查询、已注册的 change 监听器，并允许测试手动触发系统偏好切换。
 */
function stubMatchMedia(matches: boolean) {
  const listeners = new Set<ChangeListener>();
  const mql = {
    matches,
    media: DARK_QUERY,
    onchange: null,
    addEventListener: vi.fn((type: string, listener: ChangeListener) => {
      if (type === "change") listeners.add(listener);
    }),
    removeEventListener: vi.fn((type: string, listener: ChangeListener) => {
      if (type === "change") listeners.delete(listener);
    }),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(() => true),
  };
  const matchMedia = vi.fn(() => mql);
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    writable: true,
    value: matchMedia,
  });
  return {
    mql,
    matchMedia,
    listenerCount: () => listeners.size,
    emitSystemChange(next: boolean) {
      mql.matches = next;
      for (const listener of [...listeners]) listener({ matches: next } as MediaQueryListEvent);
    },
  };
}

let themeColorMeta: HTMLMetaElement;

beforeEach(() => {
  themeColorMeta = document.createElement("meta");
  themeColorMeta.setAttribute("name", "theme-color");
  themeColorMeta.setAttribute("content", "#f4f1e9");
  document.head.appendChild(themeColorMeta);
});

afterEach(() => {
  themeColorMeta.remove();
  localStorage.clear();
  delete document.documentElement.dataset.theme;
  vi.restoreAllMocks();
});

describe("useTheme", () => {
  test("starts from the value stored in localStorage", () => {
    localStorage.setItem(STORAGE_KEY, "dark");
    const media = stubMatchMedia(false); // 系统是浅色，但已存储的选择优先

    const { result } = renderHook(() => useTheme());

    expect(result.current.theme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(themeColorMeta.getAttribute("content")).toBe("#131512");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("dark");
    // 已有存储值时不应再去询问系统偏好
    expect(media.matchMedia).not.toHaveBeenCalled();
  });

  test("falls back to the system preference when nothing is stored", () => {
    const dark = stubMatchMedia(true);
    const first = renderHook(() => useTheme());

    expect(first.result.current.theme).toBe("dark");
    expect(dark.matchMedia).toHaveBeenCalledWith(DARK_QUERY);
    expect(document.documentElement.dataset.theme).toBe("dark");

    localStorage.clear();
    const light = stubMatchMedia(false);
    const second = renderHook(() => useTheme());

    expect(second.result.current.theme).toBe("light");
    expect(light.matchMedia).toHaveBeenCalledWith(DARK_QUERY);
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  test("toggle flips the DOM attribute, theme-color meta and stored value", () => {
    stubMatchMedia(false);
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");

    act(() => result.current.toggle());

    expect(result.current.theme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(themeColorMeta.getAttribute("content")).toBe("#131512");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("dark");

    act(() => result.current.toggle());

    expect(result.current.theme).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(themeColorMeta.getAttribute("content")).toBe("#f4f1e9");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("light");
  });

  test("survives a blocked localStorage read and still applies the system theme", () => {
    stubMatchMedia(true);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("storage disabled");
    });

    const { result } = renderHook(() => useTheme());

    expect(result.current.theme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(themeColorMeta.getAttribute("content")).toBe("#131512");
  });

  test("applies the theme even when persistence is denied", () => {
    stubMatchMedia(false);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("quota exceeded");
    });

    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");

    act(() => result.current.toggle());

    // 写盘失败不应影响界面：属性与 DOM 必须已经切到暗色
    expect(result.current.theme).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(themeColorMeta.getAttribute("content")).toBe("#131512");
  });

  test("broadcasts the change so other hook instances stay in sync", () => {
    stubMatchMedia(false);
    const first = renderHook(() => useTheme());
    const second = renderHook(() => useTheme());
    expect(second.result.current.theme).toBe("light");

    act(() => first.result.current.toggle());

    expect(second.result.current.theme).toBe("dark");
    expect(first.result.current.theme).toBe("dark");
    // 广播链不能来回乒乓：一次切换只落一次最终状态
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  test("ignores broadcast payloads that are not a known theme", () => {
    stubMatchMedia(false);
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");

    act(() => {
      window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: "neon" }));
    });

    expect(result.current.theme).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("light");
  });

  test("removes the broadcast listener on unmount", () => {
    stubMatchMedia(false);
    const addSpy = vi.spyOn(window, "addEventListener");
    const removeSpy = vi.spyOn(window, "removeEventListener");

    const { unmount } = renderHook(() => useTheme());
    expect(addSpy).toHaveBeenCalledWith(THEME_EVENT, expect.any(Function));
    const registered = addSpy.mock.calls.find(([type]) => type === THEME_EVENT);
    const listener = registered?.[1];
    expect(listener).toEqual(expect.any(Function));

    unmount();

    expect(removeSpy).toHaveBeenCalledWith(THEME_EVENT, listener);
  });

  test("system scheme changes do not override an explicit user choice", () => {
    localStorage.setItem(STORAGE_KEY, "light");
    const media = stubMatchMedia(false);
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("light");

    act(() => {
      media.emitSystemChange(true);
    });

    expect(result.current.theme).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(localStorage.getItem(STORAGE_KEY)).toBe("light");
    // 当前实现只在初始化时读取系统偏好，不注册 change 监听（记录为待补齐项）
    expect(media.listenerCount()).toBe(0);
  });
});