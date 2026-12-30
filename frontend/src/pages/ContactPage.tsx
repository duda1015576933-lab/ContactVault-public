import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  cancelExtractTask,
  createManualFact,
  estimateExtract,
  exportContactMarkdown,
  getContact,
  getExtractTask,
  getFieldDefs,
  startExtractTask,
  getFacts,
  getEvents,
  getMessages,
  bulkDecide,
  deleteFact,
  archiveContact,
  deleteContact,
  getBrief,
  getCoverage,
  getPendingGroups,
  getProfile,
  getSuggest,
  patchFact,
  rejectLegacyFacts,
  removeDemo,
  restoreFact,
  RELATION_OPTIONS,
  setCycle,
  saveContactTags,
  setTier,
  touchContact,
  type Contact,
  type ContactBrief,
  type Coverage,
  type PendingGroup,
  type Relation,
  type SuggestItem,
  type ContactEvent,
  type ExtractEstimate,
  type ExtractMode,
  type ExtractTask,
  type FieldDef,
  type Message,
  type Profile,
} from "../api";
import { Dialog } from "../components/Dialog";
import { Icon } from "../components/Icon";
import { EmptyState } from "../components/PageHeader";
import {
  dateKey,
  dayLabel,
  followInfo,
  formatDate,
  initials,
  timeOf,
  type FollowInfo,
} from "../format";
import { SOFT_PREFERENCE_FIELDS, isSoftPreferenceField } from "../constants";

type Status = "loading" | "ready" | "error";

type TimelineItem =
  | { kind: "msg"; ts: string; message: Message }
  | { kind: "event"; ts: string; event: ContactEvent };

function statusText(follow: FollowInfo, cycle: number | null | undefined): string {
  if (follow.tone === "none") return "未记录";
  if (follow.tone === "overdue") return follow.label;
  if (follow.tone === "due") return "今天到期";
  if (!cycle) return "未设周期";
  return follow.dueInDays === null ? "正常" : `${follow.dueInDays} 天后到期`;
}

function sortMessages(items: Message[]): Message[] {
  return [...items].sort((a, b) => {
    if (a.ts === b.ts) return b.id - a.id;
    return a.ts < b.ts ? 1 : -1;
  });
}

function relationFromTags(tags: string[]): Relation | null {
  const text = tags.join(" ");
  if (/(家人|爸|妈|父母|亲戚|老婆|老公|爷爷|奶奶)/.test(text)) return "family";
  if (/(客户|合作|供应商|渠道|甲方|乙方)/.test(text)) return "client";
  return null;
}

export default function ContactPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const focusMessageId = Number(searchParams.get("m")) || null;
  const contactId = Number(id);
  const [contact, setContact] = useState<Contact | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [highlightId, setHighlightId] = useState<number | null>(focusMessageId);
  const [activeAnchor, setActiveAnchor] = useState("detail-overview");
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [messagesStatus, setMessagesStatus] = useState<"idle" | "loading" | "ready" | "error">(
    "idle"
  );
  const [messagesError, setMessagesError] = useState("");
  const [messagesAttempt, setMessagesAttempt] = useState(0);
  const [loadingEarlier, setLoadingEarlier] = useState(false);
  const [earlierError, setEarlierError] = useState("");
  const [touchOpen, setTouchOpen] = useState(false);
  const [channel, setChannel] = useState("微信");
  const [note, setNote] = useState("");
  const [savingTouch, setSavingTouch] = useState(false);
  const [touchError, setTouchError] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [events, setEvents] = useState<ContactEvent[]>([]);
  const [brief, setBrief] = useState<ContactBrief | null>(null);
  const [expandedField, setExpandedField] = useState<Record<string, boolean>>({});
  const [pendingGroups, setPendingGroups] = useState<PendingGroup[]>([]);
  const [legacyCount, setLegacyCount] = useState(0);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [draft, setDraft] = useState("");
  const [expandedModules, setExpandedModules] = useState<Record<string, boolean>>({});
  const [undoFact, setUndoFact] = useState<{ id: number } | null>(null);
  const [addingFact, setAddingFact] = useState(false);
  const [fieldDefs, setFieldDefs] = useState<FieldDef[]>([]);
  const [newFactField, setNewFactField] = useState("职业");
  const [newFactValue, setNewFactValue] = useState("");
  const [newFactQuote, setNewFactQuote] = useState("");
  const [savingFact, setSavingFact] = useState(false);
  const [pendingOpen, setPendingOpen] = useState(false);
  const [pendingBusy, setPendingBusy] = useState(false);
  const [tagsOpen, setTagsOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [suggest, setSuggest] = useState<SuggestItem[]>([]);
  const [confirmFull, setConfirmFull] = useState(false);
  const [duplicateNote, setDuplicateNote] = useState(false);
  const [factBusy, setFactBusy] = useState(false);
  const [factError, setFactError] = useState("");
  const [estimate, setEstimate] = useState<ExtractEstimate | null>(null);
  const [providerChoice, setProviderChoice] = useState<"ollama" | "cloud" | null>(null);
  const [includeSoft, setIncludeSoft] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [confirmEstimate, setConfirmEstimate] = useState<ExtractEstimate | null>(null);
  const [fullEstimate, setFullEstimate] = useState<ExtractEstimate | null>(null);
  const [cloudAcked, setCloudAcked] = useState(false);
  const pendingScope = useRef<{
    full?: boolean;
    since?: string | null;
    max_messages?: number | null;
    months?: number | null;
  }>({});
  const [task, setTask] = useState<ExtractTask | null>(null);
  const pollRef = useRef<number | null>(null);

  const extractMode: ExtractMode = includeSoft ? "full" : "facts_only";

  function loadFacts() {
    getProfile(contactId)
      .then(setProfile)
      .catch(() => setProfile(null));
    getPendingGroups(contactId)
      .then((data) => setPendingGroups(data.groups.filter((group) => group.known)))
      .catch(() => setPendingGroups([]));
    getFacts(contactId, "pending")
      .then((data) => setLegacyCount(data.items.filter((item) => item.legacy).length))
      .catch(() => setLegacyCount(0));
    getEvents(contactId)
      .then((data) => setEvents(data.items))
      .catch(() => setEvents([]));
    estimateExtract(contactId, providerChoice ? { provider: providerChoice } : undefined)
      .then(setEstimate)
      .catch(() => setEstimate(null));
    getBrief(contactId)
      .then(setBrief)
      .catch(() => setBrief(null));
    getCoverage(contactId)
      .then(setCoverage)
      .catch(() => setCoverage(null));
    getSuggest(contactId)
      .then((data) => setSuggest(data.items))
      .catch(() => setSuggest([]));
  }

  useEffect(() => () => stopPoll(), []);

  useEffect(() => {
    if (!Number.isFinite(contactId)) return;
    loadFacts();
  }, [contactId, attempt]);

  function stopPoll() {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  function pollTask(taskId: string) {
    stopPoll();
    pollRef.current = window.setInterval(() => {
      getExtractTask(taskId)
        .then((next) => {
          setTask(next);
          if (
            next.status === "done" ||
            next.status === "error" ||
            next.status === "cancelled" ||
            next.status === "interrupted"
          ) {
            stopPoll();
            setFactBusy(false);
            if (next.status === "done") {
              setFactError(
                `抽取完成：处理 ${next.messages} 条消息，新增 ${next.inserted} 条，待确认 ${next.pending} 条，重复跳过 ${next.dropped} 条`
              );
            } else if (next.status === "error") {
              setFactError(next.error || "抽取失败");
            } else {
              setFactError("已取消抽取");
            }
            loadFacts();
            estimateExtract(
              contactId,
              providerChoice ? { provider: providerChoice } : undefined
            )
              .then(setEstimate)
              .catch(() => setEstimate(null));
          }
        })
        .catch(() => {
          stopPoll();
          setFactBusy(false);
        });
    }, 900);
  }

  function runExtractScope(scope: {
    full?: boolean;
    since?: string | null;
    max_messages?: number | null;
    months?: number | null;
  }) {
    setFactError("");
    setFactBusy(true);
    const payload = scope.full
      ? {
          full: true,
          months: null,
          max_messages: null,
          provider: providerChoice,
          mode: extractMode,
        }
      : {
          provider: providerChoice,
          max_messages: scope.max_messages ?? 500,
          months: scope.since ? null : (scope.months ?? 12),
          since: scope.since ?? null,
          mode: extractMode,
        };
    startExtractTask(contactId, payload)
      .then((started) => {
        setDuplicateNote(Boolean(started.duplicate));
        setTask(started);
        pollTask(started.id);
      })
      .catch((err: Error) => {
        setFactError(err.message || "抽取启动失败");
        setFactBusy(false);
      });
  }

  function chooseProvider(kind: "ollama" | "cloud") {
    setProviderChoice(kind);
    estimateExtract(contactId, { provider: kind, mode: extractMode })
      .then(setEstimate)
      .catch(() => undefined);
  }

  function requestExtract(scope: {
    full?: boolean;
    since?: string | null;
    max_messages?: number | null;
    months?: number | null;
  } = {}) {
    const activeKind = providerChoice ?? estimate?.provider?.kind;
    if (activeKind === "cloud" && !cloudAcked) {
      pendingScope.current = scope;
      const estPromise = scope.full
        ? Promise.resolve(fullEstimate).then((cached) =>
            cached
              ? cached
              : estimateExtract(contactId, {
                  full: true,
                  months: null,
                  max_messages: null,
                  provider: providerChoice ?? "cloud",
                  mode: extractMode,
                })
          )
        : scope.since || scope.max_messages
          ? estimateExtract(contactId, {
              since: scope.since ?? null,
              months: scope.since ? null : (scope.months ?? 12),
              max_messages: scope.max_messages ?? 500,
              provider: providerChoice ?? "cloud",
              mode: extractMode,
            })
          : Promise.resolve(estimate);
      setConfirmEstimate(scope.full ? (fullEstimate ?? estimate) : estimate);
      setConfirmOpen(true);
      estPromise
        .then((next) => {
          if (next) setConfirmEstimate(next);
        })
        .catch(() => undefined);
      return;
    }
    runExtractScope(scope);
  }

  function openFullConfirm() {
    setConfirmFull(true);
    estimateExtract(contactId, {
      full: true,
      months: null,
      max_messages: null,
      provider: providerChoice,
      mode: extractMode,
    })
      .then(setFullEstimate)
      .catch(() => setFullEstimate(null));
  }

  function confirmCloud() {
    setCloudAcked(true);
    setConfirmOpen(false);
    setConfirmEstimate(null);
    runExtractScope(pendingScope.current);
  }

  function cancelTask() {
    if (!task) return;
    cancelExtractTask(task.id).catch(() => {
      /* 任务可能刚好结束 */
    });
  }

  function clearLegacy() {
    rejectLegacyFacts(contactId)
      .then(() => loadFacts())
      .catch((err: Error) => setFactError(err.message || "操作失败"));
  }

  function acceptOne(_group: PendingGroup, id: number) {
    bulkDecide([id], "accept")
      .then(() => loadFacts())
      .catch((err: Error) => setFactError(err.message || "操作失败"));
  }

  function exportMarkdown() {
    if (!contact) return;
    exportContactMarkdown(contact.id, contact.primary_name)
      .then(() => setFactError(""))
      .catch((err: Error) => setFactError(err.message || "导出失败"));
  }

  function decideAll(action: "accept" | "reject") {
    const ids = pendingGroups
      .filter((group) => (action === "accept" ? !isSoftPreferenceField(group.field) : true))
      .flatMap((group) => group.candidates.map((item) => item.id));
    if (!ids.length) {
      setFactError(action === "accept" ? "没有可批量采纳的硬事实候选" : "没有可批量忽略的候选");
      return;
    }
    setPendingBusy(true);
    bulkDecide(ids, action)
      .then(() => loadFacts())
      .catch((err: Error) => setFactError(err.message || "操作失败"))
      .finally(() => setPendingBusy(false));
  }

  function rejectGroup(group: PendingGroup) {
    bulkDecide(
      group.candidates.map((item) => item.id),
      "reject"
    )
      .then(loadFacts)
      .catch((err: Error) => setFactError(err.message || "操作失败"));
  }

  function applyTagRelation(relation: Relation) {
    saveContactTags(contactId, { relation, relation_source: "tag" })
      .then(() => setAttempt((value) => value + 1))
      .catch((err: Error) => setFactError(err.message || "设置关系失败"));
  }

  function saveEdit(id: number) {
    const value = draft.trim();
    if (!value) return;
    patchFact(id, { value })
      .then(() => {
        setEditingId(null);
        setDraft("");
        loadFacts();
      })
      .catch((err: Error) => setFactError(err.message || "保存失败"));
  }

  function openAddFact() {
    setAddingFact((prev) => {
      const next = !prev;
      if (next && fieldDefs.length === 0) {
        getFieldDefs()
          .then((res) => {
            setFieldDefs(res.items);
            if (res.items.length > 0 && !res.items.some((f) => f.field === newFactField)) {
              setNewFactField(res.items[0].field);
            }
          })
          .catch(() => undefined);
      }
      return next;
    });
  }

  function submitManualFact() {
    const val = newFactValue.trim();
    if (!val) {
      setFactError("要点内容不能为空");
      return;
    }
    setFactError("");
    setSavingFact(true);
    createManualFact(contactId, {
      field: newFactField,
      value: val,
      quote: newFactQuote.trim(),
    })
      .then((res) => {
        setAddingFact(false);
        setNewFactValue("");
        setNewFactQuote("");
        if (res.duplicate) {
          setFactError("已存在相同要点，已为你恢复/保留为当前有效。");
        }
        loadFacts();
      })
      .catch((err: Error) => setFactError(err.message || "添加要点失败"))
      .finally(() => setSavingFact(false));
  }

  function jumpToMessage(messageId: number) {
    const scrollToMsg = () => {
      setHighlightId(messageId);
      window.requestAnimationFrame(() => {
        document.getElementById(`msg-${messageId}`)?.scrollIntoView({
          behavior: "smooth",
          block: "center",
        });
      });
    };
    if (messages.some((m) => m.id === messageId)) {
      scrollToMsg();
      return;
    }
    getMessages(contactId, 0, messageId, 200)
      .then((page) => {
        setMessages(sortMessages(page.items));
        setNextOffset(page.next_offset);
        setMessagesStatus("ready");
        scrollToMsg();
      })
      .catch((err: Error) => setFactError(err.message || "定位原消息失败"));
  }

  function removeFact(id: number) {
    deleteFact(id)
      .then(() => {
        setUndoFact({ id });
        loadFacts();
        window.setTimeout(() => setUndoFact(null), 8000);
      })
      .catch((err: Error) => setFactError(err.message || "删除失败"));
  }

  function toggleTier() {
    if (!contact) return;
    setTier(contact.id, contact.tier === "service" ? "unknown" : "service")
      .then(setContact)
      .catch((err: Error) => setFactError(err.message || "操作失败"));
  }

  function toggleArchive() {
    if (!contact) return;
    archiveContact(contact.id, !contact.archived)
      .then((next) => {
        if (next.archived) navigate("/contacts");
        else setContact(next);
      })
      .catch((err: Error) => setFactError(err.message || "操作失败"));
  }

  function removeContact() {
    if (!contact) return;
    setConfirmDelete(false);
    deleteContact(contact.id, true)
      .then(() => navigate("/contacts"))
      .catch((err: Error) => setFactError(err.message || "删除失败"));
  }

  function saveTouch() {
    setTouchError("");
    setSavingTouch(true);
    touchContact(contactId, { channel, note: note.trim() || null })
      .then(() => {
        setTouchOpen(false);
        setNote("");
        setAttempt((value) => value + 1);
      })
      .catch((err: Error) => setTouchError(err.message || "保存失败"))
      .finally(() => setSavingTouch(false));
  }

  function changeCycle(days: number | null) {
    setCycle(contactId, days)
      .then(() => setAttempt((value) => value + 1))
      .catch((err: Error) => setTouchError(err.message || "周期保存失败"));
  }

  useEffect(() => {
    if (!Number.isFinite(contactId)) {
      setError("档案编号无效");
      setStatus("error");
      return;
    }
    let alive = true;
    setStatus("loading");
    setError("");
    setContact(null);
    setMessages([]);
    setNextOffset(null);
    setMessagesStatus("idle");

    getContact(contactId)
      .then((profile) => {
        if (!alive) return;
        setContact(profile);
        setStatus("ready");
      })
      .catch((err: Error) => {
        if (!alive) return;
        setError(err.message || "读取档案失败");
        setStatus("error");
      });

    return () => {
      alive = false;
    };
  }, [contactId, attempt]);

  useEffect(() => {
    if (!Number.isFinite(contactId)) return;
    let alive = true;
    setMessagesStatus("loading");
    setMessagesError("");

    getMessages(contactId, 0, focusMessageId ?? undefined, 200)
      .then((page) => {
        if (!alive) return;
        setMessages(sortMessages(page.items));
        setNextOffset(page.next_offset);
        setMessagesStatus("ready");
      })
      .catch((err: Error) => {
        if (!alive) return;
        setMessagesError(err.message || "读取聊天记录失败");
        setMessagesStatus("error");
      });

    return () => {
      alive = false;
    };
  }, [contactId, attempt, messagesAttempt, focusMessageId]);

  useEffect(() => {
    setHighlightId(focusMessageId);
  }, [focusMessageId]);

  const timeline = useMemo(() => {
    const items: TimelineItem[] = [
      ...messages.map((message) => ({ kind: "msg" as const, ts: message.ts, message })),
      ...events.map((event) => ({ kind: "event" as const, ts: event.ts, event })),
    ];
    items.sort((a, b) => (a.ts < b.ts ? 1 : a.ts > b.ts ? -1 : 0));
    const map = new Map<string, TimelineItem[]>();
    for (const item of items) {
      const key = dateKey(item.ts);
      const bucket = map.get(key);
      if (bucket) bucket.push(item);
      else map.set(key, [item]);
    }
    return Array.from(map.entries());
  }, [events, messages]);

  function loadEarlier() {
    if (!nextOffset || loadingEarlier || messagesStatus !== "ready") return;
    setLoadingEarlier(true);
    setEarlierError("");
    getMessages(contactId, nextOffset, undefined, 200)
      .then((page) => {
        setMessages((previous) => sortMessages([...previous, ...page.items]));
        setNextOffset(page.next_offset);
      })
      .catch((err: Error) => setEarlierError(err.message || "读取更早记录失败"))
      .finally(() => setLoadingEarlier(false));
  }

  useEffect(() => {
    if (!highlightId || messagesStatus !== "ready") return;
    const timer = window.setTimeout(() => {
      const target = document.getElementById(`msg-${highlightId}`);
      if (target) {
        target.scrollIntoView({ behavior: "smooth", block: "center" });
        (target as HTMLElement).focus?.();
      }
    }, 120);
    const clear = window.setTimeout(() => setHighlightId(null), 6000);
    return () => {
      window.clearTimeout(timer);
      window.clearTimeout(clear);
    };
  }, [highlightId, messages.length, messagesStatus]);

  // EX-17：软偏好候选只加标注，不改可用性——这些分组仍可「用这条」/「都不要」。
  const softPendingFields = SOFT_PREFERENCE_FIELDS.filter((field) =>
    pendingGroups.some((group) => group.field === field)
  );

  if (status === "loading") {
    return (
      <div className="stack" aria-busy="true" aria-label="正在读取档案">
        <div className="profile-card">
          <div className="profile">
            <div className="skeleton skeleton-avatar" />
            <div className="stack stack--tight">
              <div className="skeleton skeleton-line skeleton-line--name" />
              <div className="skeleton skeleton-line" style={{ width: "60%" }} />
            </div>
          </div>
          <div className="profile__stats">
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
            <div className="skeleton skeleton-row" />
          </div>
        </div>
        <div className="skeleton skeleton-nav" />
        <div className="skeleton skeleton-brief" />
        <div className="skeleton-stack">
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
        </div>
      </div>
    );
  }

  if (status === "error" || !contact) {
    return (
      <EmptyState
        no="读取失败"
        title="读不到这份档案"
        actions={
          <>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => setAttempt((value) => value + 1)}
            >
              重试
            </button>
            <Link className="btn btn-ghost" to="/contacts">
              <Icon name="arrow-left" size={16} />
              回到联系人
            </Link>
          </>
        }
      >
        {error || "它可能已被删除，或者编号不正确。"}
      </EmptyState>
    );
  }

  const follow = followInfo(contact);
  const last = formatDate(contact.last_contact_at);
  const followStatus = statusText(follow, contact.follow_cycle_days);
  const suggestedRelation = relationFromTags(contact.tags);

  return (
    <section>
      <nav className="breadcrumb" aria-label="面包屑">
        <Link to="/contacts">
          <Icon name="arrow-left" size={13} />
          联系人
        </Link>
        <span className="breadcrumb__sep" aria-hidden="true">
          /
        </span>
        <span aria-current="page">档案</span>
      </nav>

      <section className="profile-card" id="detail-overview">
        <header className="profile">
          <div className="avatar avatar--lg" aria-hidden="true">
            {initials(contact.primary_name)}
          </div>
          <div>
            <h1 className="profile__name">
                  {contact.primary_name}
                  {contact.is_demo === 1 && <span className="chip chip--demo">示例</span>}
                </h1>
            <div className="profile__sub">
              {contact.aliases.length > 0 && <span>别名：{contact.aliases.join("、")}</span>}
              {contact.tags.map((tag) => (
                <span className="chip" key={tag}>
                  {tag}
                </span>
              ))}
            </div>
            {contact.relation === "other" && suggestedRelation && (
              <button
                type="button"
                className="link-btn relation-suggestion"
                onClick={() => applyTagRelation(suggestedRelation)}
              >
                标签看起来像
                {RELATION_OPTIONS.find((item) => item.value === suggestedRelation)?.label}
                ，设为
                {RELATION_OPTIONS.find((item) => item.value === suggestedRelation)?.label}
                关系？
              </button>
            )}
          </div>
          <div className="profile__actions">
            <button
              type="button"
              className="btn btn-primary"
              aria-expanded={touchOpen}
              onClick={() => setTouchOpen((value) => !value)}
            >
              <Icon name="note" size={16} />
              记一笔
            </button>
            <button type="button" className="btn btn-quiet" onClick={toggleTier}>
              {contact.tier === "service" ? "标为个人" : "标为服务号/机构"}
            </button>
            <button type="button" className="btn btn-quiet" onClick={() => setTagsOpen(true)}>
              编辑姓名/标签/关系
            </button>
            <button type="button" className="btn btn-quiet" onClick={exportMarkdown}>
              导出 Markdown
            </button>
            {contact.is_demo === 1 && (
              <button
                type="button"
                className="btn btn-quiet is-danger"
                onClick={() => {
                  removeDemo()
                    .then(() => navigate("/contacts"))
                    .catch((err: Error) => setFactError(err.message || "删除示例失败"));
                }}
              >
                删除示例档案
              </button>
            )}
            <button type="button" className="btn btn-quiet" onClick={toggleArchive}>
              {contact.archived ? "取消归档" : "归档"}
            </button>
            <button
              type="button"
              className="btn btn-quiet is-danger"
              onClick={() => setConfirmDelete((value) => !value)}
            >
              删除联系人
            </button>
          </div>
        </header>

        {confirmDelete && (
          <div className="notice notice--seal" role="region" aria-label="删除联系人确认">
            <Icon name="alert" size={16} />
            <div>
              <span className="notice__title">确定永久删除「{contact.primary_name}」？</span>
              将同时删除该联系人的全部聊天原文与画像要点，不可恢复。
              <div className="notice__actions">
                <button type="button" className="btn is-danger" onClick={removeContact}>
                  确认删除联系人
                </button>
                <button
                  type="button"
                  className="btn btn-quiet"
                  onClick={() => setConfirmDelete(false)}
                >
                  取消
                </button>
              </div>
            </div>
          </div>
        )}


        {touchOpen && (
          <div className="notice" role="group" aria-label="记录一次接触">
            <div className="touch-form">
              <select
                aria-label="接触渠道"
                value={channel}
                onChange={(event) => setChannel(event.target.value)}
              >
                <option value="微信">微信</option>
                <option value="电话">电话</option>
                <option value="见面">见面</option>
                <option value="其他">其他</option>
              </select>
              <input
                aria-label="这次聊了什么"
                placeholder="这次聊了什么（可选）"
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
              <button className="btn btn-primary" onClick={saveTouch} disabled={savingTouch}>
                {savingTouch ? "保存中…" : "保存记录"}
              </button>
            </div>
          </div>
        )}

        {touchError && (
          <p className="error" role="alert">
            {touchError}
          </p>
        )}

        <div className="profile__stats">
          <div className="stat">
            <span className="stat__label">
              上次接触
              {contact.last_contact_at && (
                <small className="stat__source">
                  {contact.last_contact_at && brief?.summary.contact_source === "manual"
                    ? "手动记录"
                    : "来自聊天"}
                </small>
              )}
            </span>
            <span className="stat__value">{last ?? "—"}</span>
          </div>
          <div className="stat">
            <span className="stat__label">跟进周期</span>
            <span className="stat__value">
              <select
                aria-label="跟进周期（天）"
                value={contact.follow_cycle_days ?? 0}
                onChange={(event) => {
                  const days = Number(event.target.value);
                  changeCycle(days > 0 ? days : null);
                }}
              >
                <option value={0}>
                  未设置
                </option>
                {[7, 14, 30, 60, 90].map((days) => (
                  <option key={days} value={days}>
                    {days} 天
                  </option>
                ))}
              </select>
            </span>
          </div>
          <div className="stat">
            <span className="stat__label">距上次</span>
            <span className="stat__value">
              {follow.daysSince === null ? (
                "—"
              ) : (
                <>
                  {follow.daysSince}
                  <small>天</small>
                </>
              )}
            </span>
          </div>
          <div className="stat">
            <span className="stat__label">跟进状态</span>
            <span className="stat__value">
              {follow.tone === "overdue" || follow.tone === "due" ? (
                <span
                  className={
                    follow.tone === "overdue" ? "chip chip--seal" : "chip chip--accent"
                  }
                >
                  {followStatus}
                </span>
              ) : (
                <span className="chip">{followStatus}</span>
              )}
            </span>
          </div>
        </div>
      </section>

      <nav className="detail-nav" aria-label="档案内跳转">
        {[
          ["detail-overview", "概览"],
          ["detail-brief", "简报"],
          ["detail-facts", "要点"],
          ["detail-pending", `待确认${pendingGroups.length ? ` ${pendingGroups.reduce((sum, g) => sum + g.count, 0)}` : ""}`],
          ["detail-timeline", "时间线"],
        ].map(([anchor, label]) => (
          <button
            key={anchor}
            type="button"
            className="detail-nav__item"
            aria-current={activeAnchor === anchor ? "location" : undefined}
            onClick={() => {
              setActiveAnchor(anchor);
              if (anchor === "detail-pending") setPendingOpen(true);
              const scroll = (attempt: number) => {
                const target = document.getElementById(anchor);
                if (target) {
                  target.scrollIntoView({ behavior: "smooth", block: "start" });
                  return;
                }
                if (attempt < 20) requestAnimationFrame(() => scroll(attempt + 1));
              };
              requestAnimationFrame(() => scroll(0));
            }}
          >
            {label}
          </button>
        ))}
      </nav>

      {brief && (
        <section
          id="detail-brief"
          className={`brief brief--${brief.summary.tone}`}
          aria-label="关系简报"
        >
          <div className="brief__head">
            <div className="brief__chips">
              <span className="chip chip--relation">
                {brief.relation === "other" ? "未设置关系" : brief.relation_label}
              </span>
              {brief.quality.level && (
                <span className={`chip chip--quality chip--quality-${brief.quality.level}`}>
                  {brief.quality.label}
                  {brief.quality.latest_fact_at
                    ? ` · 更新于 ${formatDate(brief.quality.latest_fact_at) ?? brief.quality.latest_fact_at}`
                    : ""}
                </span>
              )}
              {brief.quality.suggest_retry && (
                <span className="chip chip--quality-stale">建议重抽或补充</span>
              )}
              {brief.has_facts && (
                <span className="chip">
                  关注项 {Math.round(brief.quality.field_completeness * 100)}%
                  {brief.quality.missing_fields.length > 0 &&
                    ` · 缺 ${brief.quality.missing_fields.slice(0, 2).join("、")}`}
                </span>
              )}
            </div>
            <p className="brief__eyebrow">关系简报</p>
            <p className="brief__line">{brief.summary.line}</p>
            <div className="brief__stats">
              <span className="chip">{brief.summary.messages} 条消息</span>
              <span className="chip">近 90 天 {brief.summary.recent_90} 条</span>
              {brief.summary.years >= 0.9 && (
                <span className="chip">认识约 {brief.summary.years} 年</span>
              )}
              {brief.summary.message_at && (
                <span className="chip">聊天最近 {formatDate(brief.summary.message_at)}</span>
              )}
              {brief.summary.contact_source === "manual" && brief.summary.contact_at && (
                <span className="chip">
                  手动记录 {formatDate(brief.summary.contact_at)}
                </span>
              )}
            </div>
            <p className="meta">
              按「{brief.relation_label}」只看最近 {brief.max_age_days} 天内的信息；
              {brief.relation === "other"
                ? "设置关系后，简报重点和话术会更贴合。"
                : "更早的事只留在档案要点，不拿来凑近况。"}
            </p>
            {brief.relation === "other" && (
              <button type="button" className="link-btn" onClick={() => setTagsOpen(true)}>
                设置关系，让简报按家人/朋友/客户切换重点
              </button>
            )}
          </div>

          {brief.recent_talk.length > 0 && (
            <div className="brief__talk">
              <h3 className="brief__title">最近聊到</h3>
              <ul>
                {brief.recent_talk.map((talk) => (
                  <li key={`${talk.date}-${talk.text}`}>
                    <span className="brief__date">{formatDate(talk.date) ?? talk.date}</span>
                    <span>「{talk.text}」</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {(suggest.length > 0 ||
            (brief.summary.days_since_last !== null &&
              brief.summary.days_since_last > brief.max_age_days)) && (
            <div className="brief__talk">
              <h3 className="brief__title">这次可以聊</h3>
              {suggest.length > 0 ? (
                <ul>
                  {suggest.map((item) => (
                    <li key={item.text}>
                      <span>·</span>
                      <span>{item.text}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="brief__empty">
                  很久没聊，可以问一句近况；这次没有能追溯到近期对话的具体话题。
                </p>
              )}
            </div>
          )}

          <div className="brief__grid">
            <div className="brief__col">
              <h3 className="brief__title">值得提的事</h3>
              {brief.moments.length > 0 ? (
                <>
                  <ol className="brief__list">
                    {brief.moments.map((moment) => (
                      <li key={`${moment.date}-${moment.text}`}>
                        <span className="brief__date">{moment.date ? formatDate(moment.date) ?? moment.date : "—"}</span>
                        <span>{moment.text}</span>
                        {moment.age_days > 30 && (
                          <span className="brief__age">
                            {moment.age_days >= 365
                              ? `${Math.floor(moment.age_days / 365)} 年前`
                              : `${Math.floor(moment.age_days / 30)} 个月前`}
                          </span>
                        )}
                      </li>
                    ))}
                  </ol>
                  {brief.omitted_old_count > 0 && (
                    <p className="meta">
                      另有 {brief.omitted_old_count} 条更早的信息，未列入简报。
                    </p>
                  )}
                </>
              ) : (
                <p className="brief__empty">
                  {brief.empty_reason === "no_messages"
                    ? "还没有聊天消息，先导入或记一笔。"
                    : brief.empty_reason === "no_facts"
                      ? "还没有画像；先抽一次，或手动记一笔。"
                      : `${brief.empty_text}${
                          brief.summary.days_since_last !== null
                            ? ` · 上次联系 ${brief.summary.days_since_last} 天前`
                            : ""
                        }`}
                </p>
              )}
            </div>

            <div className="brief__col">
              <h3 className="brief__title">注意事项</h3>
              {brief.cautions.length > 0 ? (
                <ul className="brief__list brief__list--marks">
                  {brief.cautions.map((caution) => (
                    <li key={caution.field}>
                      <span className="brief__field">{caution.field}</span>
                      <span>{caution.value}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="brief__empty">
                  还没有忌口、忌讳这类信息，聊到相关话题后会出现。
                </p>
              )}
            </div>
          </div>
        </section>
      )}

      <div className="facts" id="detail-facts">
        <div className="timeline-head">
          <h2 className="section-title">档案要点</h2>
          <div className="btn-row">
            <div className="provider-pick" role="group" aria-label="这次用哪个模型">
              <button
                type="button"
                className="filter-chip"
                aria-pressed={(providerChoice ?? estimate?.provider?.kind) === "ollama"}
                onClick={() => chooseProvider("ollama")}
              >
                本地
              </button>
              <button
                type="button"
                className="filter-chip"
                aria-pressed={(providerChoice ?? estimate?.provider?.kind) === "cloud"}
                onClick={() => chooseProvider("cloud")}
              >
                云端
              </button>
              <span className="meta provider-current">
                本次：
                {(providerChoice ?? estimate?.provider?.kind) === "cloud"
                  ? `云端 ${
                      estimate?.provider?.kind === "cloud" ? estimate.provider.host : "加载中…"
                    }`
                  : `本地 ${
                      estimate?.provider?.kind === "ollama" ? estimate.provider.model : "加载中…"
                    }`}
              </span>
            </div>
            <button
              type="button"
              className="btn btn-quiet"
              onClick={openAddFact}
            >
              + 添加要点
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => requestExtract()}
              disabled={factBusy}
            >
              {factBusy ? "抽取中…" : "抽取新内容"}
            </button>
            <button
              type="button"
              className="btn btn-quiet"
              onClick={openFullConfirm}
              disabled={factBusy}
            >
              全量重抽
            </button>
          </div>
        </div>

        {addingFact && (
          <div className="notice manual-fact-form" role="group" aria-label="手动添加画像要点">
            <div className="touch-form">
              <select
                aria-label="画像字段"
                value={newFactField}
                onChange={(event) => setNewFactField(event.target.value)}
              >
                {fieldDefs.length > 0 ? (
                  Array.from(
                    fieldDefs.reduce((map, def) => {
                      const list = map.get(def.module) ?? [];
                      list.push(def);
                      map.set(def.module, list);
                      return map;
                    }, new Map<string, FieldDef[]>())
                  ).map(([mod, defs]) => (
                    <optgroup key={mod} label={mod}>
                      {defs.map((def) => (
                        <option key={def.field} value={def.field}>
                          {def.field}
                        </option>
                      ))}
                    </optgroup>
                  ))
                ) : (
                  <>
                    <option value="职业">职业</option>
                    <option value="所在城市">所在城市</option>
                    <option value="公司">公司</option>
                    <option value="生日">生日</option>
                    <option value="饮食忌口">饮食忌口</option>
                    <option value="过敏">过敏</option>
                    <option value="近期计划">近期计划</option>
                  </>
                )}
              </select>
              <input
                aria-label="要点内容"
                placeholder="例如：对花生过敏 / 刚搬到杭州"
                value={newFactValue}
                onChange={(event) => setNewFactValue(event.target.value)}
              />
              <input
                aria-label="备注或出处"
                placeholder="备注或原话（可选）"
                value={newFactQuote}
                onChange={(event) => setNewFactQuote(event.target.value)}
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={savingFact || !newFactValue.trim()}
                onClick={submitManualFact}
              >
                {savingFact ? "保存中…" : "保存要点"}
              </button>
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => setAddingFact(false)}
              >
                取消
              </button>
            </div>
          </div>
        )}

        <label className="extract-mode-toggle">
          <input
            type="checkbox"
            checked={includeSoft}
            onChange={(event) => setIncludeSoft(event.target.checked)}
          />
          <span>
            同时抽取喜好与生活偏好
            <small className="meta">
              （默认稳健档只抽基本档案、家庭、身体与近况，减少误判）
            </small>
          </span>
        </label>

        {coverage?.needs_extract && (
          <p className="meta meta--warn">
            {coverage.latest_fact_at
              ? `画像更新到 ${formatDate(coverage.latest_fact_at)} · 之后有 ${coverage.messages_since_fact} 条消息未抽取`
              : `还没有提炼过画像，共 ${coverage.total_messages.toLocaleString("zh-CN")} 条消息（默认只抽最近 12 个月）`}
            <button
              type="button"
              className="btn btn-quiet"
              disabled={factBusy}
              onClick={() =>
                requestExtract({
                  since: coverage.latest_fact_at ?? undefined,
                  max_messages: coverage.suggested_limit || 500,
                })
              }
            >
              补抽最近 {coverage.suggested_limit || 500} 条
            </button>
          </p>
        )}

        {duplicateNote && (
          <p className="meta">
            这个联系人已有一个抽取任务在跑，已切到那个任务上，不会重复调用模型。
          </p>
        )}

        {confirmFull && (fullEstimate ?? estimate) && (() => {
          const shownEst = fullEstimate ?? estimate!;
          return (
            <div className="notice" role="alertdialog" aria-label="全量重抽确认">
              <Icon name="alert" size={17} />
              <div>
                <span className="notice__title">
                  将处理 {shownEst.total_messages} 条消息 · {shownEst.chunks} 段
                </span>
                预计 {Math.max(1, Math.round(shownEst.est_seconds_min / 60))}–
                {Math.max(1, Math.round(shownEst.est_seconds_max / 60))} 分钟
                {shownEst.cold_start ? "（本地首次装载模型更慢）" : ""}。全量重抽会重新过一遍历史，
                已存在的同值事实会被去重。
                <div className="notice__actions">
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setConfirmFull(false);
                      requestExtract({ max_messages: 500 });
                    }}
                  >
                    先抽最近 500 条
                  </button>
                  <button
                    type="button"
                    className="btn"
                    onClick={() => {
                      setConfirmFull(false);
                      requestExtract({ full: true });
                    }}
                  >
                    仍然全量重抽
                  </button>
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={() => setConfirmFull(false)}
                  >
                    取消
                  </button>
                </div>
              </div>
            </div>
          );
        })()}

        <div className="estimate-slot">
          {estimate && (
            <p className="meta">
              {estimate.chunks > 0
                ? [
                    `本次 ${estimate.covered_messages} 条`,
                    estimate.since === null
                      ? estimate.all_messages
                        ? `全部共 ${estimate.all_messages} 条`
                        : ""
                      : `近 12 个月共 ${estimate.window_total ?? estimate.total_messages} 条`,
                    estimate.since === null
                      ? ""
                      : `占全部 ${estimate.all_messages ?? estimate.total_messages} 条的 ${Math.round(
                          ((estimate.window_total ?? estimate.total_messages) /
                            (estimate.all_messages || estimate.total_messages)) *
                            100
                        )}%`,
                    `${estimate.chunks} 段`,
                    `预计 ${Math.max(1, Math.round(estimate.est_seconds_min / 60))}` +
                      `–${Math.max(1, Math.round(estimate.est_seconds_max / 60))} 分钟` +
                      (estimate.cold_start ? "（本地首次装载模型更慢）" : ""),
                    estimate.est_tokens
                      ? `约 ${Math.round(estimate.est_tokens / 1000)} 千 tokens（云端按服务商单价计费）`
                      : "",
                    estimate.has_more
                      ? `本窗口还有 ${estimate.remaining} 条未抽；要覆盖更早历史用「全量重抽」`
                      : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")
                : "没有新的可抽取内容（要重跑历史可点「全量重抽」）"}
            </p>
          )}
        </div>

        {task && task.status === "interrupted" && (
          <div className="notice" role="status">
            <Icon name="alert" size={16} />
            <div>
              上次抽取被中断（服务重启或崩溃）。已处理的片段已入库，点「抽取新内容」会从断点继续，不会重复。
            </div>
          </div>
        )}

        {undoFact && (
          <p className="meta">
            已删除一条画像要点。
            <button
              type="button"
              className="link-btn"
              onClick={() =>
                restoreFact(undoFact.id).then(() => {
                  setUndoFact(null);
                  loadFacts();
                })
              }
            >
              撤销
            </button>
          </p>
        )}

        {task && (task.status === "running" || task.status === "queued") && (
          <div className="extract-progress" role="status" aria-live="polite">
            <div
              className="extract-progress__bar"
              role="progressbar"
              aria-valuemin={0}
              aria-valuemax={task.total || 1}
              aria-valuenow={task.done}
            >
              <span
                style={{
                  width: `${task.total ? Math.round((task.done / task.total) * 100) : 0}%`,
                }}
              />
            </div>
            <span className="meta">
              {estimate?.total_messages
                ? `已处理 ${task.messages} / ${estimate.total_messages} 条`
                : `${task.done}/${task.total || "?"} 段`}
            </span>
            <button type="button" className="btn btn-quiet" onClick={cancelTask}>
              停止抽取
            </button>
          </div>
        )}

        {confirmOpen && (confirmEstimate ?? estimate)?.provider && (() => {
          const shown = confirmEstimate ?? estimate!;
          return (
            <div className="notice" role="alertdialog" aria-label="抽取前的发送确认">
              <Icon name="alert" size={17} />
              <div>
                <span className="notice__title">
                  本次会把 {shown.messages} 条聊天消息发送到 {shown.provider!.host}
                </span>
                用 {shown.provider!.model} 抽取要点，原始 JSON 与本机数据库都不会离开这台电脑。
                只发送待抽取的聊天片段，不发送通讯录或录音。
                <div className="notice__actions">
                  <button type="button" className="btn btn-primary" onClick={confirmCloud}>
                    确认并开始
                  </button>
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={() => {
                      setConfirmOpen(false);
                      setConfirmEstimate(null);
                    }}
                  >
                    取消
                  </button>
                </div>
              </div>
            </div>
          );
        })()}

        {factError && (<p className="meta" role="alert">{factError}</p>)}

        {(profile?.total ?? 0) === 0 && pendingGroups.length === 0 && (
          <p className="meta">
            {coverage && coverage.total_messages > 0
              ? `已导入 ${coverage.total_messages} 条消息，还没有提炼出画像。`
              : "这份档案还没有可抽取的消息。"}
            点右上角按钮，用模型从聊天里提炼基本档案、七类喜好、家庭、忌口这些要点，每条都能点回原句。
          </p>
        )}

        {profile?.modules.map((mod) => (
          <section className="profile-block" key={mod.module} aria-label={mod.module}>
            <h3 className="profile-block__title">{mod.module}</h3>
            <dl className="profile-list">
              {(expandedModules[mod.module] ? mod.fields : mod.fields.slice(0, 3)).map((item) => (
                <div className="profile-item" key={item.id}>
                  <dt className="profile-item__label">{item.field}</dt>
                  <dd className="profile-item__body">
                    {editingId === item.id ? (
                      <span className="profile-item__edit">
                        <input
                          aria-label={`修改${item.field}`}
                          value={draft}
                          onChange={(event) => setDraft(event.target.value)}
                          autoFocus
                        />
                        <button type="button" className="btn" onClick={() => saveEdit(item.id)}>
                          保存修改
                        </button>
                        <button
                          type="button"
                          className="btn btn-quiet"
                          onClick={() => {
                            setEditingId(null);
                            setDraft("");
                          }}
                        >
                          取消
                        </button>
                      </span>
                    ) : (
                      <span className="profile-item__value">{item.value}</span>
                    )}
                    {item.observed_at && (
                      <time className="profile-item__date" dateTime={item.observed_at}>
                        {formatDate(item.observed_at)}
                      </time>
                    )}
                    {item.quote &&
                      (item.source_type === "chat" && item.source_id ? (
                        <button
                          type="button"
                          className="profile-item__quote profile-item__quote--jump"
                          title="定位到原聊天消息"
                          onClick={() => jumpToMessage(item.source_id!)}
                        >
                          「{item.quote}」
                        </button>
                      ) : (
                        <span className="profile-item__quote">「{item.quote}」</span>
                      ))}
                    {item.history_count > 0 && (
                      <button
                        type="button"
                        className="profile-more"
                        aria-expanded={Boolean(expandedField[item.field])}
                        onClick={() =>
                          setExpandedField((prev) => ({
                            ...prev,
                            [item.field]: !prev[item.field],
                          }))
                        }
                      >
                        历史 {item.history_count} 条
                      </button>
                    )}
                    <span className="profile-item__actions">
                      <button
                        type="button"
                        className="link-btn"
                        aria-label={`修改${item.field}`}
                        onClick={() => {
                          setEditingId(item.id);
                          setDraft(item.value);
                        }}
                      >
                        编辑
                      </button>
                      <button
                        type="button"
                        className="link-btn link-btn--danger"
                        aria-label={`删除${item.field}`}
                        onClick={() => removeFact(item.id)}
                      >
                        删除
                      </button>
                    </span>
                    {expandedField[item.field] && item.history.length > 0 && (
                      <ul className="profile-history">
                        {item.history.map((old) => (
                          <li key={old.id}>
                            <span className="profile-history__date">
                              {old.observed_at ? formatDate(old.observed_at) : "时间未知"}
                            </span>
                            <span>{old.value}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </dd>
                </div>
              ))}
            </dl>
            {mod.fields.length > 3 && (
              <button
                type="button"
                className="link-btn"
                aria-expanded={Boolean(expandedModules[mod.module])}
                onClick={() =>
                  setExpandedModules((prev) => ({
                    ...prev,
                    [mod.module]: !prev[mod.module],
                  }))
                }
              >
                {expandedModules[mod.module]
                  ? "收起"
                  : `展开全部 ${mod.fields.length} 项`}
              </button>
            )}
          </section>
        ))}

        {profile && profile.expired_total > 0 && (
          <p className="meta">
            另有 {profile.expired_total} 条短期状态已过期（正在忙、健康、计划类）。过期表示观察时间超过该类信息的有效期，
            不再计入当前画像；旧值仍保留在字段历史里，不会删除。
          </p>
        )}

        {legacyCount > 0 && (
          <p className="meta">
            另有 {legacyCount} 条旧版字段（爱好、其他备注）的待确认记录，已不再抽取，建议一次清掉。
            <button type="button" className="btn btn-quiet" onClick={clearLegacy}>
              驳回旧字段
            </button>
          </p>
        )}

        {pendingGroups.length > 0 && (
          <section id="detail-pending" className="pending-block" aria-label="待确认要点">
            <div className="pending-head">
              <p className="meta">
                待确认 {pendingGroups.reduce((sum, group) => sum + group.count, 0)} 条 ·{' '}
                {pendingGroups.length} 组
              </p>
              <button
                type="button"
                className="btn btn-quiet"
                aria-expanded={pendingOpen}
                onClick={() => setPendingOpen((value) => !value)}
              >
                {pendingOpen ? "收起" : "展开待确认"}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                disabled={pendingBusy}
                title="只采纳硬事实候选；软偏好候选保持待确认"
                onClick={() => decideAll("accept")}
              >
                {pendingBusy ? "处理中…" : "全部采纳（硬事实）"}
              </button>
              <button
                type="button"
                className="btn btn-quiet"
                disabled={pendingBusy}
                onClick={() => decideAll("reject")}
              >
                全部忽略
              </button>
            </div>
            {softPendingFields.length > 0 && (
              <div className="notice" role="note" aria-label="软偏好候选说明">
                <div>
                  <span className="notice__title">
                    以下软偏好类候选为旧单句结果、未复核、不可用于简报
                  </span>
                  涉及 {softPendingFields.join("、")}。这些候选保持待确认，等 v0.3.0
                  重抽或手动逐条采用；硬事实候选不受此说明影响。
                </div>
              </div>
            )}
            {!pendingOpen && (
              <p className="meta">
                默认折叠，点「展开待确认」按字段逐组处理；每条都可以单独采用，采用后其余候选会保留，方便同一要点补充多条。
              </p>
            )}
            {pendingOpen && (
              <>
                {pendingGroups.map((group) => (
              <div className="pending-group" key={group.field}>
                <div className="pending-group__head">
                  <span className="chip">{group.field}</span>
                  {isSoftPreferenceField(group.field) && (
                    <span className="chip chip--quality-stale">旧单句·未复核</span>
                  )}
                  <span className="meta">{group.count} 个候选</span>
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={() => rejectGroup(group)}
                  >
                    都不要
                  </button>
                </div>
                <ul className="pending-list">
                  {group.candidates.map((candidate) => (
                    <li
                      key={candidate.id}
                      className="pending-item pending-item--clickable"
                      onClick={() => acceptOne(group, candidate.id)}
                    >
                      <div className="pending-item__body">
                        <span className="pending-item__value">{candidate.value}</span>
                        <span className="pending-item__conf">
                          {Math.round(candidate.confidence * 100)}%
                        </span>
                        {candidate.quote && (
                          <span className="pending-item__quote">「{candidate.quote}」</span>
                        )}
                      </div>
                      <button
                        type="button"
                        className="btn"
                        onClick={(event) => {
                          event.stopPropagation();
                          acceptOne(group, candidate.id);
                        }}
                      >
                        用这条
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
                ))}
              </>
            )}
          </section>
        )}
      </div>

      {pendingGroups.length === 0 && (
        <span id="detail-pending" className="anchor-dummy" aria-hidden="true" />
      )}

      <div className="timeline-head" id="detail-timeline">
        <h2 className="section-title">对话时间线</h2>
        <span className="timeline-head__meta">
          {messagesStatus === "loading"
            ? "读取中…"
            : messagesStatus === "error"
              ? "读取失败"
              : messages.length > 0
                ? `${messages.length} 条聊天${
                    focusMessageId ? "（定位到搜索命中的上下文）" : ""
                  }${events.length > 0 ? ` · ${events.length} 条记录` : ""} · 最近在前`
                : "暂无记录"}
        </span>
      </div>

      {messagesStatus === "error" && (
        <div className="notice notice--seal" role="alert">
          <Icon name="alert" size={18} />
          <div>
            <span className="notice__title">聊天记录暂时读不出来</span>
            {messagesError}
            <div className="notice__actions">
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => setMessagesAttempt((value) => value + 1)}
              >
                重新读取
              </button>
            </div>
          </div>
        </div>
      )}

      {messagesStatus === "ready" && messages.length === 0 && events.length === 0 && (
        <EmptyState
          no="没有消息"
          title="这份档案还没有聊天记录"
          actions={
            <Link className="btn" to="/import">
              <Icon name="import" size={16} />
              前往导入
            </Link>
          }
        >
          导入一段 csv / txt 聊天记录，或手动记一笔，时间线就会从这里开始。
        </EmptyState>
      )}

      {messagesStatus === "ready" && (messages.length > 0 || events.length > 0) && (
        <>
          <div className="timeline">
            {timeline.map(([day, dayItems]) => (
              <section key={day} className="timeline-group">
                <div className="timeline-day">
                  <time dateTime={day}>{dayLabel(day)}</time>
                </div>
                <ul>
                  {dayItems.map((item) => {
                    if (item.kind === "event") {
                      return (
                        <li
                          key={`event-${item.event.id}`}
                          className={"timeline-event" + (item.event.detail ? "" : " timeline-event--bare")}
                        >
                          <time className="message__time" dateTime={item.event.ts}>
                            {timeOf(item.event.ts) || "—"}
                          </time>
                          <span className="message__node" aria-hidden="true" />
                          <div className="message__body">
                            <div className="message__who">{item.event.title || "记录"}</div>
                            <p className="message__text">
                              {item.event.detail || "（只记了渠道，没有正文）"}
                            </p>
                          </div>
                        </li>
                      );
                    }
                    const message = item.message;
                    const isMe =
                      message.sender === "me" ||
                      message.sender === "self" ||
                      message.sender === "我";
                    const who = isMe
                      ? "我"
                      : message.sender === "them" || message.sender === "对方"
                        ? contact.primary_name
                        : message.sender || "未知发言人";
                    return (
                      <li
                        key={message.id}
                        id={`msg-${message.id}`}
                        tabIndex={-1}
                        className={
                          `message${isMe ? " is-me" : ""}` +
                          (highlightId === message.id ? " is-highlight" : "")
                        }
                      >
                        <time className="message__time" dateTime={message.ts}>
                          {timeOf(message.ts) || "—"}
                        </time>
                        <span className="message__node" aria-hidden="true" />
                        <div className="message__body">
                          <div className="message__who">{who}</div>
                          <p className="message__text">{message.text}</p>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
          </div>

          {earlierError && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {earlierError}
            </p>
          )}

          <div className="timeline-foot">
            {nextOffset ? (
              <button
                type="button"
                className="btn"
                onClick={loadEarlier}
                disabled={loadingEarlier}
              >
                {loadingEarlier ? "读取中…" : "加载更早记录（每次 200 条）"}
              </button>
            ) : (
              <span className="timeline-end">已到最早一条</span>
            )}
          </div>
        </>
      )}

      <button
        type="button"
        className="backtop"
        aria-label="回到档案顶部"
        onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
      >
        <Icon name="arrow-up" size={16} />
        顶部
      </button>

      <Dialog open={tagsOpen} titleId="tags-dialog-title" onClose={() => setTagsOpen(false)}>
        <div className="dialog__body dialog__body--form">
        <h2 id="tags-dialog-title" className="dialog__title">
          编辑姓名、标签与关系
        </h2>
        <form
          className="stack"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            const name = String(form.get("name") ?? "").trim();
            if (!name) {
              setFactError("姓名不能为空");
              return;
            }
            const tags = String(form.get("tags") ?? "")
              .split(/[,，]/)
              .map((item) => item.trim())
              .filter(Boolean);
            const aliases = String(form.get("aliases") ?? "")
              .split("\n")
              .map((item) => item.trim())
              .filter(Boolean);
            const relation = String(form.get("relation") ?? "other") as Relation;
            setFactError("");
            saveContactTags(contactId, { primary_name: name, tags, aliases, relation })
              .then(() => {
                setTagsOpen(false);
                setAttempt((value) => value + 1);
              })
              .catch((err: Error) => setFactError(err.message || "保存失败"));
          }}
        >
          <div className="field">
            <label className="field__label" htmlFor="name-input">
              姓名
            </label>
            <input
              id="name-input"
              name="name"
              defaultValue={contact?.primary_name ?? ""}
              placeholder="例如：钟耀华"
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="relation-input">
              关系
            </label>
            <select
              id="relation-input"
              name="relation"
              defaultValue={contact?.relation ?? "other"}
            >
              {RELATION_OPTIONS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
            <span className="field__hint">
              家人按一年、朋友按半年、同事/客户按三个月判断“近况”，并切换建议开场。
            </span>
          </div>
          <div className="field">
            <label className="field__label" htmlFor="tags-input">
              标签
            </label>
            <input
              id="tags-input"
              name="tags"
              defaultValue={(contact?.tags ?? []).join("，")}
              placeholder="多个标签用逗号分隔，如：同事，大学同学"
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor="aliases-input">
              别名
            </label>
            <textarea
              id="aliases-input"
              name="aliases"
              rows={3}
              defaultValue={(contact?.aliases ?? []).join("\n")}
              placeholder="每行一个别名"
            />
          </div>
          <div className="dialog__foot dialog__foot--flush">
            <button type="submit" className="btn btn-primary">
              保存资料
            </button>
            <button type="button" className="btn btn-quiet" onClick={() => setTagsOpen(false)}>
              取消
            </button>
          </div>
        </form>
        </div>
      </Dialog>
    </section>
  );
}
