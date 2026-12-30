import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  batchExtract,
  cancelExtractTask,
  clearExtractTasks,
  getExtractTasks,
  getPendingExtractCount,
  retryExtractTask,
  setQueuePaused,
  type ExtractTask,
} from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, PageHeader } from "../components/PageHeader";

const STATUS_LABEL: Record<string, string> = {
  queued: "排队中",
  running: "抽取中",
  done: "已完成",
  error: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
};

export default function BatchPage() {
  const [tasks, setTasks] = useState<ExtractTask[]>([]);
  const [queued, setQueued] = useState(0);
  const [paused, setPaused] = useState(false);
  const [pending, setPending] = useState(0);
  const [busyId, setBusyId] = useState("");
  const [provider, setProvider] = useState<"ollama" | "cloud" | null>(null);
  const [includeSoft, setIncludeSoft] = useState(false);
  const [limit, setLimit] = useState(20);
  const [starting, setStarting] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    let alive = true;
    function load() {
      getExtractTasks(50)
        .then((data) => {
          if (!alive) return;
          setTasks(data.items);
          setQueued(data.queued);
          setPaused(Boolean(data.paused));
          setError("");
        })
        .catch((err: Error) => {
          if (alive) setError(err.message || "读取任务失败");
        });
      getPendingExtractCount()
        .then((data) => {
          if (alive) setPending(data.pending);
        })
        .catch(() => undefined);
    }
    load();
    const timer = window.setInterval(load, 3000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  function startQueue(sort: "pending" | "important" = "pending") {
    setStarting(true);
    setError("");
    setMessage("");
    const size = sort === "important" ? 30 : limit;
    batchExtract({
      provider,
      only_pending: true,
      limit: size,
      max_messages: 500,
      sort,
      mode: includeSoft ? "full" : "facts_only",
    })
      .then((data) => {
        setMessage(
          `已排队 ${data.started} 位（队列里现有 ${data.queued} 个）。${
            data.skipped ? `跳过 ${data.skipped} 位已在跑或已排队的。` : ""
          }`
        );
      })
      .catch((err: Error) => setError(err.message || "排队失败"))
      .finally(() => setStarting(false));
  }

  function togglePause() {
    setQueuePaused(!paused)
      .then((data) => {
        setPaused(Boolean(data.paused));
        setQueued(data.queued);
        setMessage(data.paused ? "队列已暂停：当前任务跑完后不再启动下一位。" : "队列已继续。");
      })
      .catch((err: Error) => setError(err.message || "暂停/继续失败"));
  }

  function retryTask(taskId: string) {
    setBusyId(taskId);
    setError("");
    retryExtractTask(taskId)
      .then((task) => {
        setMessage(task.duplicate ? "这个联系人已有任务在队列里。" : "已重新排队，稍后开始。");
      })
      .catch((err: Error) => setError(err.message || "重试失败"))
      .finally(() => setBusyId(""));
  }

  function confirmClearHistory() {
    setConfirmClear(false);
    clearExtractTasks()
      .then((data) => setMessage(`已清理 ${data.deleted} 条任务记录。`))
      .catch((err: Error) => setError(err.message || "清空失败"));
  }

  // 一个联系人可能因重试留下多条 running 记录；「运行中」按联系人去重，
  // 与列表（visibleTasks）口径一致，避免出现「运行中 2 个但只有 1 行」。
  const running = new Set(
    tasks.filter((task) => task.status === "running").map((task) => task.contact_id)
  ).size;
  const failed = new Set(
    tasks
      .filter((task) => task.status === "error")
      .map((task) => `${task.contact_id}|${task.error}`)
  ).size;
  // 同一联系人、同一状态、同一错误的重复记录只保留最近一条，避免失败重试刷屏
  const seen = new Set<string>();
  const visibleTasks = tasks.filter((task) => {
    const key = `${task.contact_id}|${task.status}|${task.error}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });

  return (
    <section>
      <PageHeader
        eyebrow="联系人 · 抽取队列"
        title="批量抽取"
        lede="导入之后不用逐个人点。这里会把「还没有画像」的人排成一条队列，一位一位跑，随时可取消。"
      />

      <div className="notice">
        <Icon name="info" size={17} />
        <div>
          <span className="notice__title">每位默认抽最近 500 条</span>
          抽取量、总消息历史与已抽范围在联系人详情里能看到。队列一次只跑一位，
          是为了不让本地模型和磁盘同时过载；后面的任务会显示「排队中」。
          选云端会按实际发送的聊天片段计费，建议先抽 20 位看看效果。
        </div>
      </div>

      <div className="panel batch-start">
        <div className="panel-row">
          <div className="field">
            <span className="field__label">用哪个模型</span>
            <div className="provider-pick" role="group" aria-label="抽取模型">
              <button
                type="button"
                className="filter-chip"
                aria-pressed={provider === null}
                onClick={() => setProvider(null)}
              >
                按设置
              </button>
              <button
                type="button"
                className="filter-chip"
                aria-pressed={provider === "ollama"}
                onClick={() => setProvider("ollama")}
              >
                本地
              </button>
              <button
                type="button"
                className="filter-chip"
                aria-pressed={provider === "cloud"}
                onClick={() => setProvider("cloud")}
              >
                云端
              </button>
            </div>
            <span className="meta provider-current">
              当前：
              {provider === null
                ? "按设置里的模型来源"
                : provider === "ollama"
                  ? "本地 Ollama"
                  : "云端 API（按量计费）"}
            </span>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="batch-limit">
              这次排多少位
            </label>
            <select
              id="batch-limit"
              value={limit}
              onChange={(event) => setLimit(Number(event.target.value))}
            >
              {[10, 20, 50, 100].map((value) => (
                <option key={value} value={value}>
                  最多 {value} 位
                </option>
              ))}
            </select>
          </div>
        </div>
        <label className="extract-mode-toggle">
          <input
            type="checkbox"
            checked={includeSoft}
            onChange={(event) => setIncludeSoft(event.target.checked)}
          />
          <span>同时抽取喜好与生活偏好（默认稳健档仅抽硬事实与近况）</span>
        </label>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={() => startQueue("pending")} disabled={starting}>
            {starting ? "排队中…" : `把最多 ${limit} 位待抽取的人排进队列`}
          </button>
          <button
            type="button"
            className="btn"
            onClick={() => startQueue("important")}
            disabled={starting}
          >
            先抽 30 位重要的人
          </button>
          <button type="button" className="btn btn-quiet" onClick={togglePause}>
            {paused ? "继续队列" : "暂停队列"}
          </button>
          <button
            type="button"
            className="btn btn-quiet"
            onClick={() => setConfirmClear((value) => !value)}
          >
            清空已完成记录
          </button>
          <span className="meta">
            待抽取 {pending} 位 · 队列中 {queued} 个 · 运行中 {running} 个
            {paused ? " · 已暂停" : ""} · 最近失败 {failed} 条
          </span>
        </div>
        {confirmClear && (
          <div className="notice notice--seal" role="region" aria-label="清空记录确认">
            <Icon name="alert" size={16} />
            <div>
              清空已完成、失败和已取消的任务记录？（不会删除任何联系人数据）
              <div className="notice__actions">
                <button
                  type="button"
                  className="btn is-danger"
                  onClick={confirmClearHistory}
                >
                  确认清空记录
                </button>
                <button
                  type="button"
                  className="btn btn-quiet"
                  onClick={() => setConfirmClear(false)}
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        )}
        {message && <p className="meta" role="status">{message}</p>}
        {error && (
          <p className="alert" role="alert">
            <Icon name="alert" size={16} />
            {error}
          </p>
        )}
      </div>

      {visibleTasks.length === 0 ? (
        <EmptyState
          no="还没有任务"
          title="队列是空的"
          actions={
            <Link className="btn" to="/contacts">
              回联系人页挑人
            </Link>
          }
        >
          从联系人页勾选，或直接在上面把「待抽取出画像」的人排进来。
        </EmptyState>
      ) : (
        <ul className="task-list">
          {visibleTasks.map((task) => {
            const percent = task.total ? Math.round((task.done / task.total) * 100) : 0;
            const active = task.status === "running" || task.status === "queued";
            return (
              <li className="task" key={task.id}>
                <div className="task__top">
                  <Link className="task__name" to={`/contacts/${task.contact_id}`}>
                    {task.contact_name || `联系人 #${task.contact_id}`}
                  </Link>
                  <span className={`pill task__status task__status--${task.status}`}>
                    {STATUS_LABEL[task.status] ?? task.status}
                  </span>
                  {active && (
                    <button
                      type="button"
                      className="btn btn-quiet"
                      onClick={() =>
                        cancelExtractTask(task.id).catch((err: Error) =>
                          setError(err.message || "取消失败")
                        )
                      }
                    >
                      停止抽取
                    </button>
                  )}
                  {!active && task.status !== "done" && (
                    <button
                      type="button"
                      className="btn btn-quiet"
                      disabled={busyId === task.id}
                      onClick={() => retryTask(task.id)}
                    >
                      {busyId === task.id ? "排队中…" : "重新排队"}
                    </button>
                  )}
                </div>
                {active && (
                  <div
                    className="extract-progress__bar"
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={task.total || 1}
                    aria-valuenow={task.done}
                    aria-label={`${task.contact_name || "联系人"}抽取进度`}
                  >
                    <span style={{ width: `${percent}%` }} />
                  </div>
                )}
                <p className="meta">
                  {task.status === "done"
                    ? `处理 ${task.messages} 条消息 · 新增 ${task.inserted} 条 · 待确认 ${task.pending} 条`
                    : task.status === "error"
                      ? task.error || "抽取失败"
                      : task.status === "cancelled"
                        ? `已停止：已处理 ${task.messages} 条消息并保存，剩余未处理的部分可点「重试」续抽`
                        : task.status === "interrupted"
                          ? `应用重启时中断：已处理 ${task.messages} 条消息，可点「重试」续抽`
                          : active
                            ? `${task.done}/${task.total || "?"} 段 · 已处理 ${task.messages} 条`
                            : STATUS_LABEL[task.status] ?? task.status}
                </p>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}