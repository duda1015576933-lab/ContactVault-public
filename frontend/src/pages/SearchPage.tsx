import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getContacts, searchFacts, searchMessages, type FactHit, type SearchHit } from "../api";
import { Icon } from "../components/Icon";
import { MarkedText } from "../components/MarkedText";
import { EmptyState, PageHeader } from "../components/PageHeader";
import { formatDate, timeOf } from "../format";

type Status = "idle" | "loading" | "ready" | "error";
type Mode = "messages" | "facts";

const SUGGESTIONS = ["爬山", "孩子", "换工作", "忌口"];
const PAGE = 50;

interface HitGroup {
  id: number;
  name: string;
  hits: SearchHit[];
}

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const initial = params.get("q") ?? "";
  const [q, setQ] = useState(initial);
  const [submitted, setSubmitted] = useState(initial);
  const [mode, setMode] = useState<Mode>("messages");
  const [sort, setSort] = useState<"recent" | "relevance">("recent");
  const [range, setRange] = useState("all");
  const [contactId, setContactId] = useState(0);
  const [contactOptions, setContactOptions] = useState<{ id: number; primary_name: string }[]>([]);
  const [field, setField] = useState("");
  const [fields, setFields] = useState<{ field: string; module: string }[]>([]);
  const [items, setItems] = useState<SearchHit[]>([]);
  const [factItems, setFactItems] = useState<FactHit[]>([]);
  const [total, setTotal] = useState(0);
  const [contactCount, setContactCount] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [status, setStatus] = useState<Status>("idle");
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState("");
  const [expandedGroups, setExpandedGroups] = useState<Record<number, boolean>>({});
  const bootstrapped = useRef(false);

  useEffect(() => {
    let alive = true;
    fetch("/api/fields")
      .then((res) => res.json())
      .then((data: { items: { field: string; module: string }[] }) => {
        if (alive) setFields(data.items);
      })
      .catch(() => {
        /* 字段清单拉不到就不显示下拉 */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    let alive = true;
    Promise.all([
      getContacts(undefined, "people", 0, 200, "name"),
      getContacts(undefined, "archived", 0, 200, "name"),
    ])
      .then(([people, archived]) => {
        if (!alive) return;
        const merged = [...people.items, ...archived.items].sort((a, b) =>
          a.primary_name.localeCompare(b.primary_name, "zh-CN")
        );
        setContactOptions(merged);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const groups = useMemo(() => {
    const map = new Map<number, HitGroup>();
    for (const hit of items) {
      const existing = map.get(hit.contact_id);
      if (existing) existing.hits.push(hit);
      else map.set(hit.contact_id, { id: hit.contact_id, name: hit.contact_name, hits: [hit] });
    }
    return Array.from(map.values());
  }, [items]);

  const fieldsByModule = useMemo(() => {
    const map = new Map<string, { field: string }[]>();
    for (const item of fields) {
      const list = map.get(item.module) ?? [];
      list.push({ field: item.field });
      map.set(item.module, list);
    }
    return Array.from(map.entries());
  }, [fields]);

  function rangeFrom(): string | undefined {
    if (range === "all") return undefined;
    const years = range === "1y" ? 1 : 3;
    const date = new Date();
    date.setFullYear(date.getFullYear() - years);
    return date.toISOString().slice(0, 10);
  }

  function loadPage(offset: number, value = submitted) {
    if (mode === "facts") {
      return searchFacts(value, { field: field || undefined, offset, limit: 20 }).then((data) => {
        setFactItems((prev) => (offset === 0 ? data.items : [...prev, ...data.items]));
        setTotal(data.total);
        setHasMore(data.has_more);
      });
    }
    return searchMessages(value, {
      offset,
      limit: PAGE,
      from: rangeFrom(),
      sort,
      contact_id: contactId || undefined,
    }).then((data) => {
      setItems((prev) => (offset === 0 ? data.items : [...prev, ...data.items]));
      setTotal(data.total);
      setContactCount(data.contact_count ?? 0);
      setHasMore(data.has_more);
    });
  }

  function run(raw = q) {
    const value = raw.trim();
    if (!value && !(mode === "facts" && field)) {
      setError(
        mode === "facts" ? "输入关键词，或先选一个字段再浏览" : "请输入要查找的关键词"
      );
      setItems([]);
      setFactItems([]);
      setTotal(0);
      setHasMore(false);
      setStatus("idle");
      setExpandedGroups({});
      return;
    }
    setQ(raw);
    setSubmitted(value);
    if (value) setParams({ q: value }, { replace: true });
    setError("");
    setStatus("loading");
    setItems([]);
    setFactItems([]);
    loadPage(0, value)
      .then(() => setStatus("ready"))
      .catch((err: Error) => {
        setError(err.message || "检索失败");
        setStatus("error");
      });
  }

  function loadMore() {
    setLoadingMore(true);
    loadPage(mode === "facts" ? factItems.length : items.length)
      .catch((err: Error) => setError(err.message || "加载失败"))
      .finally(() => setLoadingMore(false));
  }

  function switchMode(next: Mode) {
    if (next === mode) return;
    setMode(next);
    setError("");
    setItems([]);
    setFactItems([]);
    if (!submitted) {
      setStatus("idle");
      return;
    }
    setStatus("loading");
    const task =
      next === "facts"
        ? searchFacts(submitted, { field: field || undefined, limit: 20 }).then((data) => {
            setFactItems(data.items);
            setTotal(data.total);
            setHasMore(data.has_more);
          })
        : searchMessages(submitted, { limit: PAGE, from: rangeFrom(), sort, contact_id: contactId || undefined }).then((data) => {
            setItems(data.items);
            setTotal(data.total);
            setContactCount(data.contact_count ?? 0);
            setHasMore(data.has_more);
          });
    task
      .then(() => setStatus("ready"))
      .catch((err: Error) => {
        setError(err.message || "检索失败");
        setStatus("error");
      });
  }

  useEffect(() => {
    if (bootstrapped.current || !initial) return;
    bootstrapped.current = true;
    run(initial);
    // 仅首次按地址栏里的 q 自动检索
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  const filtersMounted = useRef(false);
  useEffect(() => {
    if (!filtersMounted.current) {
      filtersMounted.current = true;
      return;
    }
    if (!submitted || mode !== "messages") return;
    let alive = true;
    setStatus("loading");
    setItems([]);
    setContactCount(0);
    searchMessages(submitted, { limit: PAGE, from: rangeFrom(), sort, contact_id: contactId || undefined })
      .then((data) => {
        if (!alive) return;
        setItems(data.items);
        setTotal(data.total);
        setContactCount(data.contact_count ?? 0);
        setHasMore(data.has_more);
        setStatus("ready");
      })
      .catch((err: Error) => {
        if (!alive) return;
        setError(err.message || "检索失败");
        setStatus("error");
      });
    return () => {
      alive = false;
    };
    // 只在排序/时间范围/联系人变化时重查
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sort, range, contactId]);

  return (
    <section>
      <PageHeader
        title="搜索"
        lede="按关键词找聊过的细节，也能按画像字段找人。"
      />

      <form
        className="search-hero"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          run();
        }}
      >
        <div className="search-box">
          <Icon name="search" size={19} />
          <label className="visually-hidden" htmlFor="search-q">
            搜索
          </label>
          <input
            id="search-q"
            type="search"
            placeholder="例如：爬山、换工作、孩子"
            value={q}
            onChange={(event) => setQ(event.target.value)}
            autoComplete="off"
          />
          {q ? (
            <button
              type="button"
              className="search-clear"
              aria-label="清空搜索词"
              onClick={() => setQ("")}
            >
              ×
            </button>
          ) : (
            <kbd className="kbd" aria-hidden="true">
              Enter
            </kbd>
          )}
        </div>
        <button type="submit" className="btn btn-primary" disabled={status === "loading"}>
          {status === "loading" ? "搜索中…" : "搜索"}
        </button>
      </form>

      <div className="filter-bar search-filters" role="group" aria-label="搜索范围">
        <button
          type="button"
          className="filter-chip"
          aria-pressed={mode === "messages"}
          onClick={() => switchMode("messages")}
        >
          聊天原文
        </button>
        <button
          type="button"
          className="filter-chip"
          aria-pressed={mode === "facts"}
          onClick={() => switchMode("facts")}
        >
          画像要点
        </button>
        {mode === "messages" && (
          <>
            <span className="chip-select">
              <span className="chip-select__value" aria-hidden="true">
                {sort === "recent" ? "最近优先" : "相关度优先"}
              </span>
              <select
                className="chip-select__native"
                aria-label="排序方式"
                value={sort}
                onChange={(event) => setSort(event.target.value as "recent" | "relevance")}
              >
                <option value="recent">最近优先</option>
                <option value="relevance">相关度优先</option>
              </select>
            </span>
            <span className="chip-select">
              <span className="chip-select__value" aria-hidden="true">
                {range === "all" ? "全部时间" : range === "1y" ? "近一年" : "近三年"}
              </span>
              <select
                className="chip-select__native"
                aria-label="时间范围"
                value={range}
                onChange={(event) => setRange(event.target.value)}
              >
                <option value="all">全部时间</option>
                <option value="1y">近一年</option>
                <option value="3y">近三年</option>
              </select>
            </span>
            {contactOptions.length > 0 && (
              <span className="chip-select">
                <span className="chip-select__value" aria-hidden="true">
                  {contactId
                    ? contactOptions.find((item) => item.id === contactId)?.primary_name ??
                      "某位联系人"
                    : "全部联系人"}
                </span>
                <select
                  className="chip-select__native"
                  aria-label="按联系人筛选"
                  value={contactId}
                  onChange={(event) => setContactId(Number(event.target.value))}
                >
                  <option value={0}>全部联系人</option>
                  {contactOptions.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.primary_name}
                    </option>
                  ))}
                </select>
              </span>
            )}
          </>
        )}
        {mode === "facts" && fields.length > 0 && (
          <select
            className="filter-select"
            aria-label="按字段筛选"
            value={field}
            onChange={(event) => {
              setField(event.target.value);
              if (submitted || event.target.value) {
                setStatus("loading");
                searchFacts(submitted, { field: event.target.value || undefined, limit: 20 })
                  .then((data) => {
                    setFactItems(data.items);
                    setTotal(data.total);
                    setHasMore(data.has_more);
                    setStatus("ready");
                  })
                  .catch((err: Error) => {
                    setError(err.message || "检索失败");
                    setStatus("error");
                  });
              }
            }}
          >
            <option value="">全部字段</option>
            {fieldsByModule.map(([module, list]) => (
              <optgroup key={module} label={module}>
                {list.map((item) => (
                  <option key={item.field} value={item.field}>
                    {item.field === module ? item.field : `${module} · ${item.field}`}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        )}
      </div>

      {status === "idle" && (
        <div className="suggestions">
          <span className="suggestions__label">试一个</span>
          {SUGGESTIONS.map((word) => (
            <button
              type="button"
              className="suggestion"
              key={word}
              onClick={() => run(word)}
            >
              {word}
            </button>
          ))}
        </div>
      )}

      {error && (
        <p className="alert alert--spaced" role="alert">
          <Icon name="alert" size={16} />
          {error}
        </p>
      )}

      {status === "loading" && (
        <div className="hit-group stack--spaced" aria-busy="true" aria-label="正在检索">
          <div className="hit-group__head">
            <div className="skeleton skeleton-line skeleton-line--title" />
          </div>
          <div className="search-skeleton__body">
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
          </div>
        </div>
      )}

      {status === "idle" && (
        <EmptyState
          no=""
          title="按一句话里的细节，找回一个人"
          actions={
            <Link className="link-arrow" to="/contacts">
              或者直接翻联系人
              <Icon name="arrow-right" size={15} />
            </Link>
          }
        />
      )}

      {status === "ready" && (
        <>
          <div className="search-status" role="status">
            <span>
              关键词 “<strong>{submitted}</strong>”
            </span>
            <span>
              共 <strong>{total}</strong> 条命中
            </span>
            {mode === "messages" && (
              <span>
                涉及 <strong>{contactCount || groups.length}</strong> 位联系人
              </span>
            )}
            {mode === "facts" && field && <span>字段：{field}</span>}
            {hasMore && (
              <span>
                已加载 {mode === "facts" ? factItems.length : items.length} / {total}
              </span>
            )}
          </div>

          {mode === "messages" &&
            (items.length === 0 ? (
              <EmptyState
                no="没有命中"
                title="没有找到相关记录"
                actions={
                  <button type="button" className="btn" onClick={() => setQ("")}>
                    换一个关键词
                  </button>
                }
              >
                换个更短的关键词，或者到联系人页按姓名翻。
              </EmptyState>
            ) : (
              <div className="hit-groups">
                {groups.map((group) => (
                  <article className="hit-group" key={group.id}>
                    <header className="hit-group__head">
                      <h3 className="hit-group__name">{group.name}</h3>
                      <span className="hit-group__count">{group.hits.length} 条</span>
                      <Link className="hit-group__link" to={`/contacts/${group.id}`}>
                        查看档案
                        <Icon name="arrow-right" size={13} />
                      </Link>
                    </header>
                    <ul>
                      {(expandedGroups[group.id] ? group.hits : group.hits.slice(0, 5)).map((hit) => (
                        <li className="hit-row" key={hit.message_id}>
                          <Link
                            className="hit--row-link"
                            to={`/contacts/${group.id}?m=${hit.message_id}`}
                          >
                            <time dateTime={hit.ts}>
                              {formatDate(hit.ts) ?? hit.ts} · {timeOf(hit.ts)}
                            </time>
                            <p>
                              <MarkedText text={hit.text} query={submitted} />
                            </p>
                            <span className="hit__jump">
                              跳到原文
                              <Icon name="arrow-right" size={12} />
                            </span>
                          </Link>
                        </li>
                      ))}
                    </ul>
                    {group.hits.length > 5 && (
                      <button
                        type="button"
                        className="hit-group__more"
                        aria-expanded={Boolean(expandedGroups[group.id])}
                        onClick={() =>
                          setExpandedGroups((prev) => ({
                            ...prev,
                            [group.id]: !prev[group.id],
                          }))
                        }
                      >
                        {expandedGroups[group.id]
                          ? "收起"
                          : `展开本组 ${group.hits.length} 条`}
                      </button>
                    )}
                  </article>
                ))}
              </div>
            ))}

          {mode === "facts" &&
            (factItems.length === 0 ? (
              <EmptyState
                no="没有画像"
                title="画像里没有匹配的要点"
                actions={
                  <button type="button" className="btn" onClick={() => setQ("")}>
                    换一个关键词
                  </button>
                }
              >
                先给联系人跑一次抽取，画像里才会有点可搜。
              </EmptyState>
            ) : (
              <ul className="fact-hits">
                {factItems.map((hit) => (
                  <li key={hit.id}>
                    <Link
                      className="fact-hit fact-hit--row-link"
                      to={`/contacts/${hit.contact_id}`}
                    >
                      <div className="fact-hit__top">
                        <span className="fact-hit__name">{hit.contact_name}</span>
                        <span className="chip">{hit.field}</span>
                        {hit.observed_at && (
                          <time className="fact-hit__date" dateTime={hit.observed_at}>
                            {formatDate(hit.observed_at)}
                          </time>
                        )}
                      </div>
                      <p className="fact-hit__value">
                        <MarkedText text={hit.value} query={submitted} />
                      </p>
                      {hit.quote && (
                        <p className="fact-hit__quote" title={hit.quote}>
                          「<MarkedText text={hit.quote} query={submitted} />」
                        </p>
                      )}
                    </Link>
                  </li>
                ))}
              </ul>
            ))}

          {hasMore && (
            <div className="btn-row">
              <button type="button" className="btn" onClick={loadMore} disabled={loadingMore}>
                {loadingMore ? "加载中…" : "加载更多"}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}