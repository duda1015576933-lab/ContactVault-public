import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  getContacts,
  RELATION_OPTIONS,
  saveContactTags,
  setRelationBulk,
  starBulk,
  type Contact,
  type Relation,
} from "../api";
import { Icon } from "../components/Icon";
import { PageHeader } from "../components/PageHeader";
import { formatCount, formatMessages } from "../format";

type Status = "loading" | "ready" | "error";

const PAGE = 100;

export default function PickPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<Contact[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [shown, setShown] = useState(40);
  const [bulkRelation, setBulkRelation] = useState<Relation | "">("");
  const [relationBusy, setRelationBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    async function loadAll() {
      const all: Contact[] = [];
      let offset = 0;
      try {
        for (;;) {
          const data = await getContacts(undefined, "people", offset, PAGE, "messages");
          if (!alive) return;
          all.push(...data.items);
          offset += data.items.length;
          if (offset >= data.total || data.items.length === 0) break;
        }
        setItems(all);
        setStatus("ready");
      } catch (err) {
        if (!alive) return;
        setError(err instanceof Error ? err.message : "读取联系人失败");
        setStatus("error");
      }
    }
    loadAll();
    return () => {
      alive = false;
    };
  }, []);

  const visible = useMemo(() => {
    const keyword = q.trim().toLowerCase();
    if (!keyword) return items;
    return items.filter(
      (contact) =>
        contact.primary_name.toLowerCase().includes(keyword) ||
        contact.aliases.some((alias) => alias.toLowerCase().includes(keyword))
    );
  }, [items, q]);

  function toggle(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function recommend() {
    setSelected(new Set(visible.slice(0, 30).map((contact) => contact.id)));
  }

  function setOne(contact: Contact, relation: Relation) {
    saveContactTags(contact.id, { relation })
      .then(() => {
        setItems((prev) =>
          prev.map((item) => (item.id === contact.id ? { ...item, relation } : item))
        );
      })
      .catch((err: Error) => setError(err.message || "保存关系失败"));
  }

  function applyBulkRelation() {
    if (!bulkRelation || selected.size === 0) return;
    setRelationBusy(true);
    setError("");
    setRelationBulk([...selected], bulkRelation)
      .then(() => {
        setItems((prev) =>
          prev.map((item) =>
            selected.has(item.id) ? { ...item, relation: bulkRelation } : item
          )
        );
      })
      .catch((err: Error) => setError(err.message || "批量设置关系失败"))
      .finally(() => setRelationBusy(false));
  }

  function save() {
    if (selected.size === 0) return;
    setSaving(true);
    starBulk([...selected], true)
      .then(() => navigate("/contacts?view=starred"))
      .catch((err: Error) => {
        setError(err.message || "保存失败");
        setSaving(false);
      });
  }

  return (
    <section>
      <PageHeader
        eyebrow="导入 · 挑人"
        title="挑出要维护的人"
        lede="建议 20–30 个。勾上的进「星标」，其余留在通讯录里，之后还能再加。"
      />

      <div className="pick-toolbar">
        <div className="search-box search-box--small">
          <Icon name="search" size={16} />
          <label className="visually-hidden" htmlFor="pick-search">
            在全部联系人里搜索
          </label>
          <input
            id="pick-search"
            type="search"
            placeholder={`在全部 ${items.length || ""} 位联系人里搜索`}
            value={q}
            onChange={(event) => {
              setQ(event.target.value);
              setShown(40);
            }}
            autoComplete="off"
          />
          {q && (
            <button
              type="button"
              className="search-clear"
              aria-label="清空搜索词"
              onClick={() => {
                setQ("");
                setShown(40);
              }}
            >
              ×
            </button>
          )}
        </div>
        <button type="button" className="btn btn-quiet" onClick={recommend}>
          按消息数推荐 30 位
        </button>
        <Link className="btn btn-quiet" to="/contacts">
          返回联系人
        </Link>
      </div>

      {status === "loading" && (
        <div className="pick-list pick-skeleton" aria-busy="true" aria-label="正在读取联系人">
          {Array.from({ length: 6 }, (_, index) => (
            <div className="skeleton skeleton-row" key={index} />
          ))}
        </div>
      )}

      {status === "error" && (
        <p className="alert" role="alert">
          <Icon name="alert" size={16} />
          {error}
        </p>
      )}

      {status === "ready" && (
        <>
          <div className="pick-head">
            <span className="meta">
              已选 <strong>{selected.size}</strong> / {visible.length}
              {q ? `（筛选自 ${items.length} 位）` : ""}
            </span>
            {selected.size > 30 && (
              <span className="meta meta--warn">超过 30 位也可以，但维护成本会明显变高。</span>
            )}
            {selected.size > 0 && (
              <button type="button" className="btn btn-quiet" onClick={() => setSelected(new Set())}>
                清空选择
              </button>
            )}
          </div>

          <div className="pick-head pick-head--relation">
            <span className="meta">批量设置关系（只作用于已勾选的人）</span>
            <select
              aria-label="批量关系"
              value={bulkRelation}
              onChange={(event) => setBulkRelation(event.target.value as Relation | "")}
            >
              <option value="">选择关系…</option>
              {RELATION_OPTIONS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-quiet"
              onClick={applyBulkRelation}
              disabled={!bulkRelation || selected.size === 0 || relationBusy}
            >
              {relationBusy ? "设置中…" : "应用到已选"}
            </button>
          </div>

          {visible.length === 0 ? (
            <p className="meta">没有匹配的联系人，换个词试试。</p>
          ) : (
            <ul className="pick-list">
              {visible.slice(0, shown).map((contact) => (
                <li key={contact.id} className="pick-row">
                  <label className="pick-item">
                    <input
                      type="checkbox"
                      checked={selected.has(contact.id)}
                      onChange={() => toggle(contact.id)}
                    />
                    <span className="pick-item__name">{contact.primary_name}</span>
                    <span className="pick-item__meta">
                      {formatMessages(contact.message_count)}
                      {(contact.fact_count ?? 0) > 0 &&
                        ` · ${formatCount(contact.fact_count)} 条画像`}
                      {contact.is_starred ? " · 已星标" : ""}
                    </span>
                  </label>
                  <select
                    className="pick-row__relation"
                    aria-label={`${contact.primary_name}的关系`}
                    value={contact.relation ?? "other"}
                    onChange={(event) => setOne(contact, event.target.value as Relation)}
                  >
                    {RELATION_OPTIONS.map((item) => (
                      <option key={item.value} value={item.value}>
                        {item.label}
                      </option>
                    ))}
                  </select>
                </li>
              ))}
            </ul>
          )}

          {visible.length > shown && (
              <div className="btn-row">
                <button type="button" className="btn" onClick={() => setShown((value) => value + 40)}>
                  再显示 40 位（还剩 {visible.length - shown} 位）
                </button>
              </div>
            )}

          {error && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {error}
            </p>
          )}

          <div className="pick-foot">
            <button type="button" className="btn" onClick={() => navigate("/contacts")}>
              稍后再选（跳过）
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={selected.size === 0 || saving}
              onClick={save}
            >
              {saving ? "保存中…" : `星标这 ${selected.size} 个人`}
            </button>
          </div>
        </>
      )}
    </section>
  );
}