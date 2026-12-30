import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import * as api from "../src/api";
import BatchPage from "../src/pages/BatchPage";

function task(overrides: Partial<api.ExtractTask> = {}): api.ExtractTask {
  return {
    id: "t1",
    contact_id: 1,
    contact_name: "甲",
    status: "running",
    total: 10,
    done: 5,
    inserted: 0,
    pending: 0,
    dropped: 0,
    messages: 100,
    error: "",
    ...overrides,
  };
}

let spies: {
  getExtractTasks: ReturnType<typeof vi.spyOn>;
  getPendingExtractCount: ReturnType<typeof vi.spyOn>;
  batchExtract: ReturnType<typeof vi.spyOn>;
  setQueuePaused: ReturnType<typeof vi.spyOn>;
  retryExtractTask: ReturnType<typeof vi.spyOn>;
  clearExtractTasks: ReturnType<typeof vi.spyOn>;
  cancelExtractTask: ReturnType<typeof vi.spyOn>;
};

function mockApi(tasks: api.ExtractTask[] = [], pending = 4) {
  spies = {
    getExtractTasks: vi.spyOn(api, "getExtractTasks").mockResolvedValue({
      items: tasks,
      queued: 2,
      worker: true,
      paused: false,
    }),
    getPendingExtractCount: vi
      .spyOn(api, "getPendingExtractCount")
      .mockResolvedValue({ pending, queued: 2 }),
    batchExtract: vi.spyOn(api, "batchExtract").mockResolvedValue({
      started: 3,
      skipped: 1,
      empty: 0,
      total: 4,
      queued: 2,
      worker: true,
    }),
    setQueuePaused: vi
      .spyOn(api, "setQueuePaused")
      .mockResolvedValue({ queued: 5, worker: true, paused: true }),
    retryExtractTask: vi
      .spyOn(api, "retryExtractTask")
      .mockResolvedValue(task({ id: "t9", status: "queued", duplicate: false })),
    clearExtractTasks: vi.spyOn(api, "clearExtractTasks").mockResolvedValue({ deleted: 2 }),
    cancelExtractTask: vi.spyOn(api, "cancelExtractTask").mockResolvedValue({ ok: true }),
  };
  return spies;
}

function renderPage() {
  return render(
    <MemoryRouter>
      <BatchPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.spyOn(window, "setInterval").mockImplementation((() => 1) as unknown as typeof window.setInterval);
  vi.spyOn(window, "clearInterval").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("task list rendering", () => {
  test("renders every status, dedupes repeats and shows progress", async () => {
    mockApi([
      task(),
      task(), // 同一联系人 + 同状态 + 同错误 → 只保留一条
      task({
        id: "t2",
        contact_id: 2,
        contact_name: "乙",
        status: "done",
        total: 0,
        done: 0,
        messages: 20,
        inserted: 3,
        pending: 1,
      }),
      task({ id: "t3", contact_id: 3, contact_name: "丙", status: "error", error: "模型挂了" }),
      task({ id: "t4", contact_id: 4, contact_name: "丁", status: "cancelled" }),
      task({ id: "t5", contact_id: 5, contact_name: "戊", status: "interrupted" }),
      task({ id: "t6", contact_id: 6, contact_name: "己", status: "queued", total: 0, done: 0 }),
    ]);
    renderPage();

    expect(await screen.findByText("甲")).toBeInTheDocument();
    expect(screen.getAllByText("甲")).toHaveLength(1);
    expect(screen.getByText("抽取中")).toBeInTheDocument();
    expect(screen.getByText("已完成")).toBeInTheDocument();
    expect(screen.getByText("失败")).toBeInTheDocument();
    // 取消/中断只出现在 pill 里，行内说明改为可续抽文案
    expect(screen.getAllByText("已取消")).toHaveLength(1);
    expect(screen.getAllByText("已中断")).toHaveLength(1);
    expect(
      screen.getByText(/已停止：已处理 100 条消息并保存，剩余未处理的部分可点「重试」续抽/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/应用重启时中断：已处理 100 条消息，可点「重试」续抽/)
    ).toBeInTheDocument();
    expect(screen.getByText("排队中")).toBeInTheDocument();

    const progress = screen.getByRole("progressbar", { name: "甲抽取进度" });
    expect(progress).toHaveAttribute("aria-valuenow", "5");
    expect(progress).toHaveAttribute("aria-valuemax", "10");

    expect(screen.getByText("处理 20 条消息 · 新增 3 条 · 待确认 1 条")).toBeInTheDocument();
    expect(screen.getByText("模型挂了")).toBeInTheDocument();
    expect(screen.getByText("5/10 段 · 已处理 100 条")).toBeInTheDocument();
    expect(screen.getByText("0/? 段 · 已处理 100 条")).toBeInTheDocument();

    const summary = document.querySelector(".btn-row > .meta") as HTMLElement;
    await waitFor(() => expect(summary.textContent).toContain("待抽取 4 位"));
    expect(summary.textContent).toContain("队列中 2 个");
    // 两条 running 属于同一联系人，按联系人去重后只算 1 个
    expect(summary.textContent).toContain("运行中 1 个");
    expect(summary.textContent).toContain("最近失败 1 条");
  });

  test("counts running contacts once even with distinct task ids", async () => {
    mockApi([
      task({ id: "a", contact_id: 1, status: "running" }),
      task({ id: "b", contact_id: 2, contact_name: "乙", status: "running" }),
    ]);
    renderPage();
    await screen.findByText("甲");

    const summary = document.querySelector(".btn-row > .meta") as HTMLElement;
    await waitFor(() => expect(summary.textContent).toContain("运行中 2 个"));
  });

  test("explains that cancelled keeps processed messages", async () => {
    mockApi([
      task({ id: "c", contact_id: 9, contact_name: "取消对象", status: "cancelled", messages: 120 }),
    ]);
    renderPage();
    const item = (await screen.findByText("取消对象")).closest("li") as HTMLElement;
    expect(
      within(item).getByText(/已处理 120 条消息并保存/)
    ).toBeInTheDocument();
    expect(within(item).getByText(/可点「重试」续抽/)).toBeInTheDocument();
  });

  test("offers cancel for active tasks and retry only for finished failures", async () => {
    mockApi([
      task({ id: "run", contact_id: 1, contact_name: "甲", status: "running" }),
      task({ id: "queue", contact_id: 2, contact_name: "乙", status: "queued" }),
      task({ id: "err", contact_id: 3, contact_name: "丙", status: "error", error: "超时" }),
      task({ id: "done", contact_id: 4, contact_name: "丁", status: "done" }),
    ]);
    renderPage();
    await screen.findByText("甲");

    const runItem = screen.getByText("甲").closest("li") as HTMLElement;
    const queueItem = screen.getByText("乙").closest("li") as HTMLElement;
    const errItem = screen.getByText("丙").closest("li") as HTMLElement;
    const doneItem = screen.getByText("丁").closest("li") as HTMLElement;

    expect(within(runItem).getByRole("button", { name: "停止抽取" })).toBeInTheDocument();
    expect(within(queueItem).getByRole("button", { name: "停止抽取" })).toBeInTheDocument();
    expect(within(errItem).getByRole("button", { name: "重新排队" })).toBeInTheDocument();
    expect(within(doneItem).queryByRole("button")).toBeNull();

    fireEvent.click(within(runItem).getByRole("button", { name: "停止抽取" }));
    expect(spies.cancelExtractTask).toHaveBeenCalledWith("run");
  });

  test("shows the empty state when the queue has no tasks", async () => {
    mockApi([]);
    renderPage();
    expect(await screen.findByText("队列是空的")).toBeInTheDocument();
    expect(screen.getByText("还没有任务")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "回联系人页挑人" })).toHaveAttribute("href", "/contacts");
  });
});

describe("starting a batch", () => {
  test("uses provider, limit and sort chosen in the form", async () => {
    mockApi([]);
    renderPage();
    await screen.findByText("队列是空的");

    fireEvent.click(screen.getByRole("button", { name: "云端" }));
    expect(screen.getByText(/当前：云端 API（按量计费）/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("这次排多少位"), { target: { value: "50" } });
    fireEvent.click(screen.getByRole("button", { name: "把最多 50 位待抽取的人排进队列" }));

    expect(spies.batchExtract).toHaveBeenCalledWith({
      provider: "cloud",
      only_pending: true,
      limit: 50,
      max_messages: 500,
      sort: "pending",
      mode: "facts_only",
    });
    expect(
      await screen.findByText("已排队 3 位（队列里现有 2 个）。跳过 1 位已在跑或已排队的。")
    ).toBeInTheDocument();
  });

  test("important-people shortcut always queues 30", async () => {
    mockApi([]);
    renderPage();
    await screen.findByText("队列是空的");
    fireEvent.click(screen.getByRole("button", { name: "先抽 30 位重要的人" }));
    expect(spies.batchExtract).toHaveBeenCalledWith({
      provider: null,
      only_pending: true,
      limit: 30,
      max_messages: 500,
      sort: "important",
      mode: "facts_only",
    });
  });

  test("checking soft preferences switches batch mode to full", async () => {
    mockApi([]);
    renderPage();
    await screen.findByText("队列是空的");
    fireEvent.click(screen.getByRole("checkbox", { name: /同时抽取喜好与生活偏好/ }));
    fireEvent.click(screen.getByRole("button", { name: "先抽 30 位重要的人" }));
    expect(spies.batchExtract).toHaveBeenCalledWith({
      provider: null,
      only_pending: true,
      limit: 30,
      max_messages: 500,
      sort: "important",
      mode: "full",
    });
  });

  test("reports a generic message when queuing fails without detail", async () => {
    mockApi([]);
    spies.batchExtract.mockRejectedValue(new Error(""));
    renderPage();
    await screen.findByText("队列是空的");
    fireEvent.click(screen.getByRole("button", { name: /待抽取的人排进队列/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("排队失败");
  });

  test("reports the server error message when provided", async () => {
    mockApi([]);
    spies.batchExtract.mockRejectedValue(new Error("模型未配置"));
    renderPage();
    await screen.findByText("队列是空的");
    fireEvent.click(screen.getByRole("button", { name: /待抽取的人排进队列/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("模型未配置");
  });
});

describe("queue controls", () => {
  test("pausing flips the label and shows the paused suffix", async () => {
    mockApi([]);
    renderPage();
    await screen.findByText("队列是空的");

    fireEvent.click(screen.getByRole("button", { name: "暂停队列" }));
    expect(spies.setQueuePaused).toHaveBeenCalledWith(true);
    expect(
      await screen.findByText("队列已暂停：当前任务跑完后不再启动下一位。")
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "继续队列" })).toBeInTheDocument();
    const summary = document.querySelector(".btn-row > .meta") as HTMLElement;
    expect(summary.textContent).toContain("已暂停");
  });

  test("paused flag from the server is reflected in the header", async () => {
    mockApi([]);
    spies.getExtractTasks.mockResolvedValue({
      items: [],
      queued: 1,
      worker: false,
      paused: true,
    });
    renderPage();
    await screen.findByText("队列是空的");
    const summary = document.querySelector(".btn-row > .meta") as HTMLElement;
    expect(summary.textContent).toContain("已暂停");
  });

  test("clearing history asks for inline confirmation first", async () => {
    mockApi([]);
    renderPage();
    await screen.findByText("队列是空的");

    fireEvent.click(screen.getByRole("button", { name: "清空已完成记录" }));
    expect(spies.clearExtractTasks).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    expect(spies.clearExtractTasks).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "清空已完成记录" }));
    fireEvent.click(screen.getByRole("button", { name: "确认清空记录" }));
    expect(spies.clearExtractTasks).toHaveBeenCalledTimes(1);
    expect(await screen.findByText("已清理 2 条任务记录。")).toBeInTheDocument();
  });

  test("retry explains duplicates and reports fresh queues differently", async () => {
    mockApi([task({ id: "err", status: "error", error: "超时" })]);
    spies.retryExtractTask
      .mockResolvedValueOnce(task({ id: "err", status: "queued", duplicate: true }))
      .mockResolvedValueOnce(task({ id: "err", status: "queued", duplicate: false }));
    renderPage();
    const retry = await screen.findByRole("button", { name: "重新排队" });

    fireEvent.click(retry);
    expect(await screen.findByText("这个联系人已有任务在队列里。")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "重新排队" }));
    expect(await screen.findByText("已重新排队，稍后开始。")).toBeInTheDocument();
    expect(spies.retryExtractTask).toHaveBeenCalledWith("err");
  });

  test("shows retry errors", async () => {
    mockApi([task({ id: "err", status: "error", error: "超时" })]);
    spies.retryExtractTask.mockRejectedValue(new Error("任务不存在"));
    renderPage();
    fireEvent.click(await screen.findByRole("button", { name: "重新排队" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("任务不存在");
  });
});

describe("loading state", () => {
  test("surfaces task loading failures and keeps the queue usable", async () => {
    mockApi([]);
    spies.getExtractTasks.mockRejectedValue(new Error("服务不可用"));
    spies.getPendingExtractCount.mockRejectedValue(new Error("ignored"));
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("服务不可用");
    expect(screen.getByRole("button", { name: /待抽取的人排进队列/ })).toBeInTheDocument();
  });

  test("falls back to a generic load error when message is empty", async () => {
    mockApi([]);
    spies.getExtractTasks.mockRejectedValue(new Error(""));
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("读取任务失败");
  });
});