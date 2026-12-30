import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  archiveContact,
  batchExtract,
  getContactCounts,
  getContacts,
  RELATION_OPTIONS,
  seedDemo,
  setCycleBulk,
  setStarred,
  type Contact,
  type ContactView,
  type Relation,
} from "../api";
import { Icon } from "../components/Icon";
import { EmptyState, PageHeader } from "../components/PageHeader";
import { followInfo, formatDate, formatFacts, formatMessages, initials } from "../format";

type Status = "loading" | "ready" | "error";

const VIEWS: { id: ContactView; label: string }[] = [
  { id: "people", label: "我的人脉" },
  { id: "starred", label: "星标" },
  { id: "pending", label: "待确认" },
  { id: "service", label: "服务号" },
  { id: "archived", label: "已归档" },
];

const SORTS = [
  { id: "recent", label: "星标 + 最近联系" },
  { id: "starred", label: "星标优先" },
  { id: "stale", label: "最久没联系" },
  { id: "name", label: "按姓名" },
  { id: "messages", label: "消息最多" },
  { id: "due", label: "到期优先" },
];

const PAGE = 50;
const DENSITY_KEY = "cv.density";

function readDensity(): "card" | "compact" {
  try {
    return localStorage.getItem(DENSITY_KEY) === "compact" ? "compact" : "card";
  } catch {
    return "card";
  }
}

export default function ContactsPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const initialView = (params.get("view") as ContactView | null) ?? "people";
  const [items, setItems] = useState<Contact[]>([]);
  const [total, setTotal] = useState(0);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [q, setQ] = useState("");
  const [view, setView] = useState<ContactView>(
    VIEWS.some((item) => item.id === initialView) ? initialView : "people"
  );
  const [sort, setSort] = useState(params.get("sort") ?? "recent");
  const [relationFilter, setRelationFilter] = useState(params.get("relation") ?? "");
  const [density, setDensity] = useState<"card" | "compact">(readDensity);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState("");
  const [demoBusy, setDemoBusy] = useState(false);
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [batchBusy, setBatchBusy] = useState(false);
  const [batchMsg, setBatchMsg] = useState("");
  const [batchCycle, setBatchCycle] = useState("30");

  useEffect(() => {
    getContactCounts()
      .then(setCounts)
      .catch(() => setCounts({}));
  }, [attempt]);

  useEffect(() => {
    let alive = true;
    setStatus("loading");
    setLoadMoreError("");
    const timer = window.setTimeout(() => {
      getContacts(q, view, 0, PAGE, sort, undefined, relationFilter ? (relationFilter as Relation) : undefined)
        .then((data) => {
          if (!alive) return;
          setItems(data.items);
          setTotal(data.total);
          setStatus("ready");
        })
        .catch((err: Error) => {
          if (!alive) return;
          setError(err.message || "读取档案失败");
          setStatus("error");
        });
    }, 300);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [q, view, sort, relationFilter, attempt]);

  useEffect(() => {
    const next: Record<string, string> = { view };
    if (sort !== "recent") next.sort = sort;
    if (relationFilter) next.relation = relationFilter;
    setParams(next, { replace: true });
  }, [relationFilter, setParams, sort, view]);

  function loadMore() {
    if (loadingMore) return;
    setLoadingMore(true);
    setLoadMoreError("");
    getContacts(q, view, items.length, PAGE, sort, undefined, relationFilter ? (relationFilter as Relation) : undefined)
      .then((data) => {
        setItems((prev) => {
          const seen = new Set(prev.map((item) => item.id));
          return [...prev, ...data.items.filter((item) => !seen.has(item.id))];
        });
        setTotal(data.total);
      })
      .catch((err: Error) => setLoadMoreError(err.message || "加载更多失败"))
      .finally(() => setLoadingMore(false));
  }

  function toggleDensity() {
    const next = density === "card" ? "compact" : "card";
    setDensity(next);
    try {
      localStorage.setItem(DENSITY_KEY, next);
    } catch {
      /* 忽略存储失败 */
    }
  }

  function reloadFirstPage() {
    getContacts(q, view, 0, PAGE, sort, undefined, relationFilter ? (relationFilter as Relation) : undefined).then((data) => {
      setItems(data.items);
      setTotal(data.total);
    });
  }

  function unarchive(contact: Contact) {
    archiveContact(contact.id, false)
      .then(() => {
        setItems((prev) => prev.filter((item) => item.id !== contact.id));
        setTotal((value) => Math.max(0, value - 1));
        getContactCounts().then(setCounts).catch(() => undefined);
      })
      .catch(() => undefined);
  }

  function toggleStar(contact: Contact) {
    setStarred(contact.id, !contact.is_starred)
      .then((next) => {
        setItems((prev) =>
          prev.map((item) => (item.id === next.id ? { ...item, ...next } : item))
        );
        getContactCounts().then(setCounts).catch(() => undefined);
        // 星标置顶：按当前排序重新取首页，避免「图标变了但位置不动」
        reloadFirstPage();
      })
      .catch(() => undefined);
  }

  function toggleSelected(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function exitBatch() {
    setSelectMode(false);
    setSelected(new Set());
    setBatchMsg("");
    setBatchBusy(false);
  }

  function runBatch() {
    const ids = [...selected];
    if (ids.length === 0) return;
    setBatchBusy(true);
    setBatchMsg("");
    batchExtract({ ids, max_messages: 500 })
      .then((data) => {
        setBatchMsg(
          `已排队 ${data.started} 位${data.skipped ? `，跳过 ${data.skipped} 位（已在队列）` : ""}。抽取会一位一位跑。`
        );
        setSelected(new Set());
      })
      .catch((err: Error) => setBatchMsg(err.message || "排队失败"))
      .finally(() => setBatchBusy(false));
  }

  function applyCycle(days: number | null) {
    const ids = [...selected];
    if (ids.length === 0) return;
    setBatchBusy(true);
    setCycleBulk(ids, days)
      .then((data) => {
        setBatchMsg(`已更新 ${data.updated} 位的跟进周期。`);
        setAttempt((value) => value + 1);
      })
      .catch((err: Error) => setBatchMsg(err.message || "设置失败"))
      .finally(() => setBatchBusy(false));
  }

  const showSkeleton = status === "loading" && items.length === 0;
  const hasMore = items.length < total;
  const viewLabel = VIEWS.find((item) => item.id === view)?.label ?? "全部联系人";

  return (
    <section>
      <PageHeader
        eyebrow={`档案 · ${viewLabel}`}
        title="联系人"
        lede="按人名归档的聊天记录、手动记录和后续跟进，都从这里进入。"
      />

      <div className="list-toolbar">
        <div className="filter-bar" role="group" aria-label="联系人范围">
          {VIEWS.map((item) => (
            <button
              key={item.id}
              type="button"
              aria-pressed={view === item.id}
              className="filter-chip"
              onClick={() => {
                if (item.id === view) return;
                setView(item.id);
                setStatus("loading");
                setItems([]);
              }}
            >
              {item.label}
              {counts[item.id] !== undefined && (
                <span className="filter-chip__count">{counts[item.id]}</span>
              )}
            </button>
          ))}
        </div>

        <div className="list-tools">
          <label className="sort-field">
            <span className="chip-select relation-chip">
              <span className="chip-select__value" aria-hidden="true">
                {relationFilter
                  ? RELATION_OPTIONS.find((item) => item.value === relationFilter)?.label
                  : "全部关系"}
              </span>
              <select
                className="chip-select__native"
                aria-label="按关系筛选"
                value={relationFilter}
                onChange={(event) => {
                  setRelationFilter(event.target.value);
                  setStatus("loading");
                  setItems([]);
                }}
              >
                <option value="">全部关系</option>
                {RELATION_OPTIONS.map((item) => (
                  <option key={item.value} value={item.value}>
                    {item.label}
                  </option>
                ))}
              </select>
            </span>
          </label>
          <label className="sort-field">
            <span className="chip-select sort-chip">
              <span className="chip-select__value" aria-hidden="true">
                {SORTS.find((item) => item.id === sort)?.label ?? "最近联系"}
              </span>
              <select
                className="chip-select__native"
                aria-label="排序方式"
                value={sort}
                onChange={(event) => {
                  setSort(event.target.value);
                  setStatus("loading");
                }}
              >
                {SORTS.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </span>
          </label>
          <Link className="btn btn-quiet" to="/contacts/extract">
            抽取队列
          </Link>
          <Link className="btn btn-quiet" to="/contacts/pick">
            挑出要维护的人
          </Link>
          <button
            type="button"
            className="btn btn-quiet density-btn"
            aria-pressed={density === "compact"}
            onClick={toggleDensity}
          >
            {density === "card" ? "紧凑视图" : "紧凑视图（已开）"}
          </button>
          <button
            type="button"
            className="btn btn-quiet"
            aria-pressed={selectMode}
            onClick={() => (selectMode ? exitBatch() : setSelectMode(true))}
          >
            {selectMode ? "退出批量" : "批量操作"}
          </button>
        </div>
      </div>

      <div className="search-row">
        <div className="search-box search-box--small">
          <Icon name="search" size={16} />
          <label className="visually-hidden" htmlFor="contact-search">
            搜索联系人
          </label>
          <input
            id="contact-search"
            type="search"
            placeholder="搜索姓名或别名"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            autoComplete="off"
          />
          {q && (
            <button
              type="button"
              className="search-clear"
              aria-label="清空搜索词"
              onClick={() => setQ("")}
            >
              ×
            </button>
          )}
        </div>

      </div>

      {selectMode && (
        <div className="batch-bar" role="region" aria-label="批量操作">
          <strong>已选 {selected.size} 位</strong>
          <button type="button" className="btn btn-quiet" onClick={runBatch} disabled={batchBusy}>
            {batchBusy ? "处理中…" : "排队抽取（每位最近 500 条）"}
          </button>
          <label className="sort-field">
            <span className="visually-hidden">批量跟进周期</span>
            <select value={batchCycle} onChange={(event) => setBatchCycle(event.target.value)}>
              {[7, 14, 30, 60, 90].map((days) => (
                <option key={days} value={days}>
                  {days} 天
                </option>
              ))}
            </select>
          </label>
          <button
            type="button"
            className="btn btn-quiet"
            onClick={() => applyCycle(Number(batchCycle))}
            disabled={batchBusy}
          >
            套用周期
          </button>
          <button
            type="button"
            className="btn btn-quiet"
            onClick={() => applyCycle(null)}
            disabled={batchBusy}
          >
            清空周期
          </button>
          <button type="button" className="btn btn-quiet" onClick={exitBatch}>
            退出批量
          </button>
          {batchMsg && <span className="meta">{batchMsg}</span>}
        </div>
      )}

      {status === "error" && (
        <div className="notice notice--seal" role="alert">
          <Icon name="alert" size={18} />
          <div>
            <span className="notice__title">联系人读不出来</span>
            {error}
            <div className="notice__actions">
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => setAttempt((value) => value + 1)}
              >
                重新读取
              </button>
            </div>
          </div>
        </div>
      )}

      {showSkeleton && (
        <div
          className={"contact-grid" + (density === "compact" ? " contact-grid--compact" : "")}
          aria-label="正在读取档案"
          aria-busy="true"
        >
          {Array.from({ length: 6 }, (_, index) => (
            <div className="skeleton skeleton--card" key={index} />
          ))}
        </div>
      )}

      {!showSkeleton && status !== "error" && items.length === 0 && (
        q ? (
          <EmptyState
            no="没有匹配"
            title="没有匹配的联系人"
            actions={
              <button type="button" className="btn" onClick={() => setQ("")}>
                清空搜索
              </button>
            }
          >
            换一个更短的字，或者按别名再找找。
          </EmptyState>
        ) : view !== "people" ? (
          <EmptyState
            no="这个分组是空的"
            title={
              view === "archived"
                ? "没有已归档的联系人"
                : view === "starred"
                  ? "还没有星标联系人"
                  : view === "pending"
                    ? "没有待确认的联系人"
                    : "没有服务号 / 机构"
            }
            actions={
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setStatus("loading");
                  setView("people");
                }}
              >
                回到我的人脉
              </button>
            }
          >
            {view === "archived"
              ? "在联系人详情里点「归档」，就会收进这里；随时可以取消归档。"
              : "换一个分组看看，或回到「我的人脉」继续整理。"}
          </EmptyState>
        ) : (
          <EmptyState
            no="空档案"
            title="还没有联系人，去导入聊天记录吧"
            actions={
              <>
                <Link className="btn btn-primary" to="/import">
                  <Icon name="import" size={16} />
                  去导入聊天记录
                </Link>
                <button
                  type="button"
                  className="btn"
                  disabled={demoBusy}
                  onClick={() => {
                    setDemoBusy(true);
                    seedDemo()
                      .then((data) => navigate(`/contacts/${data.contact_id}`))
                      .catch(() => setDemoBusy(false));
                  }}
                >
                  <Icon name="file" size={16} />
                  {demoBusy ? "准备中…" : "先看一份示例档案"}
                </button>
              </>
            }
          >
            导入 csv / txt 文件，或把微信数据目录交给它，就能按人名自动归档。
          </EmptyState>
        )
      )}

      {items.length > 0 && (
        <ul className={"contact-grid" + (density === "compact" ? " contact-grid--compact" : "")}>
          {items.map((contact) => {
            const last = formatDate(contact.last_contact_at);
            const follow = followInfo(contact);
            return (
              <li key={contact.id} className="contact-card-wrap">
                {selectMode && (
                  <label className="card-select">
                    <input
                      type="checkbox"
                      checked={selected.has(contact.id)}
                      onChange={() => toggleSelected(contact.id)}
                    />
                    <span className="visually-hidden">选择 {contact.primary_name}</span>
                  </label>
                )}
                <Link
                  className={"contact-card" + (view === "archived" ? " contact-card--archived" : "")}
                  to={`/contacts/${contact.id}`}
                >
                  <div className="contact-card__top">
                    <span className="avatar" aria-hidden="true">
                      {initials(contact.primary_name)}
                    </span>
                    <div className="contact-card__id">
                      <div className="contact-card__name">
                        {contact.primary_name}
                        {contact.is_demo === 1 && <span className="chip chip--demo">示例</span>}
                      </div>
                      {contact.aliases.length > 0 && (
                        <div className="contact-card__alias">
                          别名 · {contact.aliases.join("、")}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="contact-card__tags chip-row">
                    {contact.relation && contact.relation !== "other" && (
                      <span className="chip chip--relation">
                        {RELATION_OPTIONS.find((item) => item.value === contact.relation)?.label}
                      </span>
                    )}
                    {contact.tags.slice(0, 3).map((tag) => (
                      <span className="chip" key={tag}>
                        {tag}
                      </span>
                    ))}
                  </div>

                  <div className="contact-card__stats">
                    <span>{formatMessages(contact.message_count)}</span>
                    <span aria-hidden="true">·</span>
                    <span>
                      {(contact.fact_count ?? 0) > 0 ? formatFacts(contact.fact_count) : "待抽取"}
                    </span>
                  </div>

                  <p className="contact-card__last">
                    {contact.last_text ? `「${contact.last_text}」` : "（没有消息预览）"}
                  </p>

                  <div className="contact-card__foot">
                    <span className="contact-card__date">
                      {last ? (
                        <>
                          上次 <strong>{last}</strong>
                        </>
                      ) : (
                        "未记录接触"
                      )}
                    </span>
                    <span className={follow.tone === "overdue" ? "status status--seal" : "status"}>
                      {follow.tone === "none"
                        ? "未记录"
                        : follow.tone === "overdue"
                          ? follow.label
                          : follow.dueInDays === null
                            ? "正常"
                            : follow.dueInDays === 0
                              ? "今天到期"
                              : `${follow.dueInDays} 天后到期`}
                    </span>
                  </div>
                </Link>
                {view === "archived" && (
                  <button
                    type="button"
                    className="card-unarchive"
                    onClick={() => unarchive(contact)}
                  >
                    取消归档
                  </button>
                )}
                <button
                  type="button"
                  className={"card-star" + (contact.is_starred ? " is-on" : "")}
                  aria-pressed={Boolean(contact.is_starred)}
                  aria-label={
                    contact.is_starred
                      ? `取消星标 ${contact.primary_name}`
                      : `星标 ${contact.primary_name}`
                  }
                  onClick={() => toggleStar(contact)}
                >
                  {contact.is_starred ? "★" : "☆"}
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {items.length > 0 && (
        <div className="list-more">
          <span className="list-more__count">
            已显示 {items.length} / {total}
          </span>
          {loadMoreError && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {loadMoreError}
              <button type="button" className="btn btn-quiet" onClick={loadMore}>
                重新加载
              </button>
            </p>
          )}
          {hasMore ? (
            <button type="button" className="btn" onClick={loadMore} disabled={loadingMore}>
              {loadingMore ? "加载中…" : "加载更多"}
            </button>
          ) : (
            <span className="list-more__done">已到全部联系人</span>
          )}
        </div>
      )}
    </section>
  );
}
