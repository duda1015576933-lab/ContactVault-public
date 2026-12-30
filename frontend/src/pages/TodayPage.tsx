import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  applyRelationCycles,
  getDataStats,
  getToday,
  snoozeContact,
  touchContact,
  undoTouch,
  type DataStats,
  type Today,
} from "../api";
import { calendarDaysBetween, humanDays } from "../format";
import { Icon } from "../components/Icon";
import { EmptyState, PageHeader } from "../components/PageHeader";

type Status = "loading" | "ready" | "error";

type UndoState =
  | { kind: "touch"; id: number; name: string; result: Awaited<ReturnType<typeof touchContact>> }
  | { kind: "snooze"; id: number; name: string };

function dueLabel(dueAt: string | null): string {
  if (!dueAt) return "未设周期";
  const days = calendarDaysBetween(dueAt);
  if (days < 0) return `逾期 ${humanDays(days)}`;
  if (days === 0) return "今天到期";
  return `${days} 天后到期`;
}

interface RowProps {
  id: number;
  name: string;
  meta: string;
  tone: "seal" | "accent" | "quiet";
  cycleDays?: number;
  snoozeDays: number;
  onContact: () => void;
  onSnooze: (days: number) => void;
}

function Row({
  id,
  name,
  meta,
  tone,
  cycleDays,
  snoozeDays,
  onContact,
  onSnooze,
}: RowProps) {
  return (
    <li className="today-item">
      <Link className="today-row" to={`/contacts/${id}`}>
        <span className={`today-row__dot today-row__dot--${tone}`} aria-hidden="true" />
        <span className="today-row__name">{name}</span>
        <span className="today-row__meta">{meta}</span>
      </Link>
      <div className="today-row__actions">
        <button
          type="button"
          className="btn btn-quiet today-action"
          title={cycleDays ? `记录一次联系，并把下次提醒推到 ${cycleDays} 天后` : "记录一次联系"}
          onClick={onContact}
        >
          已联系
        </button>
        <button
          type="button"
          className="btn btn-quiet today-action"
          onClick={() => onSnooze(snoozeDays)}
        >
          稍后 {snoozeDays} 天
        </button>
        <button
          type="button"
          className="btn btn-quiet today-action"
          onClick={() => onSnooze(90)}
        >
          90 天内不提醒
        </button>
      </div>
    </li>
  );
}

export default function TodayPage() {
  const [data, setData] = useState<Today | null>(null);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [undo, setUndo] = useState<UndoState | null>(null);
  const [stats, setStats] = useState<DataStats | null>(null);
  const [importantOnly, setImportantOnly] = useState(false);
  const [applyingCycles, setApplyingCycles] = useState(false);
  const [cycleNotice, setCycleNotice] = useState("");

  function markContacted(id: number, name: string) {
    touchContact(id, { channel: "微信" })
      .then((result) => {
        setUndo({ kind: "touch", id, name, result });
        setAttempt((value) => value + 1);
        window.setTimeout(() => setUndo(null), 10000);
      })
      .catch(() => undefined);
  }

  function snooze(id: number, days: number, name = "") {
    snoozeContact(id, days)
      .then(() => {
        if (days > 0) {
          setUndo({ kind: "snooze", id, name });
          window.setTimeout(() => setUndo(null), 8000);
        } else {
          setUndo(null);
        }
        setAttempt((value) => value + 1);
      })
      .catch(() => undefined);
  }

  function runUndo() {
    if (!undo) return;
    if (undo.kind === "touch") {
      undoTouch(undo.id, {
        previous: undo.result.previous,
        followup_id: undo.result.followup_id,
        event_id: undo.result.event_id,
      })
        .then(() => {
          setUndo(null);
          setAttempt((value) => value + 1);
        })
        .catch(() => undefined);
    } else {
      snooze(undo.id, 0, undo.name);
    }
  }

  useEffect(() => {
    let alive = true;
    setStatus("loading");
    setError("");
    getToday(importantOnly)
      .then((body) => {
        if (!alive) return;
        setData(body);
        setStatus("ready");
      })
      .catch((err: Error) => {
        if (!alive) return;
        setError(err.message || "读取失败");
        setStatus("error");
      });
    return () => {
      alive = false;
    };
  }, [attempt, importantOnly]);

  useEffect(() => {
    let alive = true;
    getDataStats()
      .then((body) => {
        if (alive) setStats(body);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const overdue = data?.overdue ?? [];
  const dueSoon = data?.due_soon ?? [];
  const birthdays = data?.birthdays ?? [];
  const quiet = data?.quiet ?? [];
  const quietTotal = data?.quiet_total ?? quiet.length;
  const quietDays = data?.quiet_days ?? 90;
  const cycleDays = data?.default_cycle_days ?? 30;
  const snoozeDays = data?.snooze_days ?? 7;
  function runApplyRelationCycles() {
    setApplyingCycles(true);
    setCycleNotice("");
    applyRelationCycles()
      .then((res) => {
        setCycleNotice(`已为 ${res.updated} 位联系人套用默认周期。`);
        setAttempt((value) => value + 1);
      })
      .catch((err: Error) => setCycleNotice(err.message || "套用默认周期失败"))
      .finally(() => setApplyingCycles(false));
  }

  const relationCycleCandidates = data?.relation_cycle_candidates ?? 0;
  const empty =
    status === "ready" &&
    !importantOnly &&
    overdue.length === 0 &&
    dueSoon.length === 0 &&
    birthdays.length === 0 &&
    quiet.length === 0;
  const noContacts =
    stats !== null && stats.contacts === 0 && (stats.archived ?? 0) === 0;

  return (
    <section>
      <PageHeader
        title="今日"
        lede="谁该联系、谁快过生日、谁很久没聊。都在这一页，不用翻档案。"
      />

      {status === "loading" && (
        <section className="today-block today-skeleton" aria-busy="true" aria-label="正在读取今日提醒">
          <div className="skeleton skeleton-line skeleton-line--title" />
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
          <div className="skeleton skeleton-row" />
        </section>
      )}

      {status === "error" && (
        <div className="notice notice--seal" role="alert">
          <Icon name="alert" size={18} />
          <div>
            <span className="notice__title">今日提醒暂时读不出来</span>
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

      {empty && !noContacts && (
        <EmptyState
          no="今日"
          title="今天没有要处理的事"
          actions={
            <>
              <Link className="btn btn-primary" to="/contacts">
                <Icon name="users" size={16} />
                翻联系人
              </Link>
              <Link className="btn" to="/import">
                <Icon name="import" size={16} />
                导入聊天
              </Link>
            </>
          }
        >
          导入聊天记录后，这里会自动出现该联系、快过生日、久未联系的人。
        </EmptyState>
      )}

      {empty && noContacts && (
        <section className="start-guide" aria-labelledby="start-guide-title">
          <p className="page-header__eyebrow">开始使用</p>
          <h2 className="start-guide__title" id="start-guide-title">
            三步，把聊天变成能用的档案
          </h2>
          <ol className="start-steps">
            <li>
              <Link className="start-step start-step--link" to="/import">
                <span className="start-step__no" aria-hidden="true">
                  1
                </span>
                <div>
                  <strong>导入聊天</strong>
                  <p>支持导出的 csv / txt / md 文件或微信目录。</p>
                </div>
                <span className="start-step__action">
                  <Icon name="import" size={16} />
                  去导入
                </span>
              </Link>
            </li>
            <li>
              <Link className="start-step start-step--link" to="/settings">
                <span className="start-step__no" aria-hidden="true">
                  2
                </span>
                <div>
                  <strong>选模型</strong>
                  <p>本地 Ollama 离线免费，或配置云端 API Key。</p>
                </div>
                <span className="start-step__action">
                  <Icon name="key" size={16} />
                  检查模型
                </span>
              </Link>
            </li>
            <li>
              <Link className="start-step start-step--link" to="/contacts/extract">
                <span className="start-step__no" aria-hidden="true">
                  3
                </span>
                <div>
                  <strong>抽 20–30 位重要的人</strong>
                  <p>队列页会按星标、家人、最近联系优先挑人。</p>
                </div>
                <span className="start-step__action">
                  <Icon name="message" size={16} />
                  打开抽取队列
                </span>
              </Link>
            </li>
          </ol>
        </section>
      )}

      {undo && (
        <p className="meta meta--undo" role="status">
          {undo.kind === "touch"
            ? `已记录联系「${undo.name}」，${undo.result.cycle_days} 天后再提醒。`
            : `已把「${undo.name}」稍后再提醒。`}
          <button type="button" className="link-btn" onClick={runUndo}>
            撤销
          </button>
        </p>
      )}

      {cycleNotice && (
        <p className="meta" role="status">
          {cycleNotice}
        </p>
      )}

      {status === "ready" && !noContacts && overdue.length === 0 && dueSoon.length === 0 && (
        <section className="today-hint" aria-label="设置跟进周期">
          <div>
            <strong>还没有人设跟进周期</strong>
            <p className="meta">
              周期是「多久没联系就提醒你」的天数。可以先去设置里定一个默认值，
              再在联系人页批量套用；只靠「很久没聊」也能用。
            </p>
          </div>
          <div className="btn-row" style={{ margin: 0 }}>
            {relationCycleCandidates > 0 && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={applyingCycles}
                onClick={runApplyRelationCycles}
              >
                {applyingCycles
                  ? "套用中…"
                  : `按关系套用默认周期（${relationCycleCandidates} 人）`}
              </button>
            )}
            <Link className="btn btn-quiet" to="/settings#preferences">
              去设默认周期
            </Link>
          </div>
        </section>
      )}

      {(overdue.length > 0 || dueSoon.length > 0) && (
        <section className="today-block" aria-labelledby="today-due">
          <h2 className="today-block__title" id="today-due">
            待联系
            <span className="today-block__count">{overdue.length + dueSoon.length}</span>
          </h2>
          <p className="today-block__desc">
            已逾期或未来 7 天内到期的人。
          </p>
          <ul className="today-list">
            {overdue.map((item) => (
              <Row
                key={`overdue-${item.id}`}
                id={item.id}
                name={item.primary_name}
                meta={dueLabel(item.next_due_at)}
                tone="seal"
                cycleDays={item.follow_cycle_days ?? cycleDays}
                snoozeDays={snoozeDays}
                onContact={() => markContacted(item.id, item.primary_name)}
                onSnooze={(d) => snooze(item.id, d, item.primary_name)}
              />
            ))}
            {dueSoon.map((item) => (
              <Row
                key={`due-${item.id}`}
                id={item.id}
                name={item.primary_name}
                meta={dueLabel(item.next_due_at)}
                tone="accent"
                cycleDays={item.follow_cycle_days ?? cycleDays}
                snoozeDays={snoozeDays}
                onContact={() => markContacted(item.id, item.primary_name)}
                onSnooze={(d) => snooze(item.id, d, item.primary_name)}
              />
            ))}
          </ul>
        </section>
      )}

      {birthdays.length > 0 && (
        <section className="today-block" aria-labelledby="today-birthday">
          <h2 className="today-block__title" id="today-birthday">
            最近生日
            <span className="today-block__count">{birthdays.length}</span>
          </h2>
          <p className="today-block__desc">未来 30 天内过生日的人。</p>
          <ul className="today-list">
            {birthdays.map((item) => (
              <Row
                key={`bday-${item.id}`}
                id={item.id}
                name={item.primary_name}
                meta={
                  item.days === 0
                    ? `今天生日 · ${item.value}`
                    : `${item.days} 天后 · ${item.value}`
                }
                tone="accent"
                snoozeDays={snoozeDays}
                onContact={() => markContacted(item.id, item.primary_name)}
                onSnooze={(d) => snooze(item.id, d, item.primary_name)}
              />
            ))}
          </ul>
        </section>
      )}

      {(quiet.length > 0 || (status === "ready" && importantOnly)) && (
        <section className="today-block" aria-labelledby="today-quiet">
          <div className="today-block__head">
            <h2 className="today-block__title" id="today-quiet">
              很久没聊
              <span className="today-block__count">
                {quiet.length}
                <small> / 共 {quietTotal}</small>
              </span>
            </h2>
            <label className="quiet-filter">
              <input
                type="checkbox"
                checked={importantOnly}
                onChange={(event) => setImportantOnly(event.target.checked)}
              />
              <span>只看星标与已设关系</span>
            </label>
          </div>
          <p className="today-block__desc">
            超过 {quietDays} 天没消息的人，优先显示星标、已设关系与近一年内活跃对象。
          </p>
          {quiet.length === 0 ? (
            <p className="meta">没有符合筛选的久未联系对象。</p>
          ) : (
            <ul className="today-list">
              {quiet.map((item) => (
                <Row
                  key={`quiet-${item.id}`}
                  id={item.id}
                  name={item.primary_name}
                  meta={`${humanDays(item.days)}未联系`}
                  tone="quiet"
                  cycleDays={item.has_cycle ? undefined : cycleDays}
                  snoozeDays={snoozeDays}
                  onContact={() => markContacted(item.id, item.primary_name)}
                  onSnooze={(d) => snooze(item.id, d, item.primary_name)}
                />
              ))}
            </ul>
          )}
        </section>
      )}
    </section>
  );
}
