import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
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
    getToday()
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
  }, [attempt]);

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
  const empty =
    status === "ready" &&
    overdue.length === 0 &&
    dueSoon.length === 0 &&
    birthdays.length === 0 &&
    quiet.length === 0;
  const noContacts =
    stats !== null && stats.contacts === 0 && (stats.archived ?? 0) === 0;

  return (
    <section>
      <PageHeader
        eyebrow="今天"
        title="今日"
        lede="谁该联系、谁快过生日、谁很久没聊。都在这一页，不用翻档案。"
      />

      {status === "loading" && (
        <div className="skeleton-stack" aria-busy="true" aria-label="正在读取今日提醒">
          <div className="skeleton skeleton--card" />
          <div className="skeleton skeleton--card" />
        </div>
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
          <p className="start-guide__lede">
            不用一次导完所有历史。先放一小段最常聊的，看看画像是否准确，再加量。
          </p>
          <ol className="start-steps">
            <li className="start-step">
              <span className="start-step__no" aria-hidden="true">
                1
              </span>
              <div>
                <strong>导入聊天</strong>
                <p>官方导出的文件最稳；微信目录直读属于高级功能，需要管理员权限。</p>
                <Link className="btn btn-primary" to="/import">
                  <Icon name="import" size={16} />
                  去导入
                </Link>
              </div>
            </li>
            <li className="start-step">
              <span className="start-step__no" aria-hidden="true">
                2
              </span>
              <div>
                <strong>选模型</strong>
                <p>本地 Ollama 免费、离线；云端更快更准，按量计费。先确认一个可用。</p>
                <Link className="btn" to="/settings">
                  <Icon name="key" size={16} />
                  检查模型
                </Link>
              </div>
            </li>
            <li className="start-step">
              <span className="start-step__no" aria-hidden="true">
                3
              </span>
              <div>
                <strong>抽 20–30 位重要的人</strong>
                <p>导入完成后，队列页会按星标、家人、最近联系优先挑人。</p>
                <Link className="btn" to="/contacts/extract">
                  <Icon name="message" size={16} />
                  打开抽取队列
                </Link>
              </div>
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

      {status === "ready" && !noContacts && overdue.length === 0 && dueSoon.length === 0 && (
        <section className="today-hint" aria-label="设置跟进周期">
          <div>
            <strong>还没有人设跟进周期</strong>
            <p className="meta">
              周期是「多久没联系就提醒你」的天数。可以先去设置里定一个默认值，
              再在联系人页批量套用；只靠「很久没聊」也能用。
            </p>
          </div>
          <Link className="btn btn-quiet" to="/settings#preferences">
            去设默认周期
          </Link>
        </section>
      )}

      {(overdue.length > 0 || dueSoon.length > 0) && (
        <section className="today-block" aria-labelledby="today-due">
          <h2 className="today-block__title" id="today-due">
            待联系
            <span className="today-block__count">{overdue.length + dueSoon.length}</span>
          </h2>
          <p className="today-block__desc">
            已逾期或未来 7 天内到期的人。点「已联系」会记一次接触，并按 {cycleDays} 天周期重算下次提醒。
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
          <p className="today-block__desc">30 天内过生日的人，从档案里的「生日」字段算出。</p>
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

      {quiet.length > 0 && (
        <section className="today-block" aria-labelledby="today-quiet">
          <h2 className="today-block__title" id="today-quiet">
            很久没聊
            <span className="today-block__count">
              {quiet.length}
              <small> / 共 {quietTotal}</small>
            </span>
          </h2>
          <p className="today-block__desc">
            超过 {quietDays} 天没消息的人，按最久未联系排序。这里只显示最久的 {quiet.length} 位
            {quietTotal > quiet.length && (
              <>
                ，其余 {quietTotal - quiet.length} 位在{" "}
                <Link className="link-arrow" to="/contacts?sort=stale">
                  联系人页
                  <Icon name="arrow-right" size={13} />
                </Link>
              </>
            )}
            。
          </p>
          <ul className="today-list">
            {quiet.map((item) => (
              <Row
                key={`quiet-${item.id}`}
                id={item.id}
                name={item.primary_name}
                meta={
                  item.last_text
                    ? `${humanDays(item.days)}未联系 · 「${item.last_text}」`
                    : `${humanDays(item.days)}未联系`
                }
                tone="quiet"
                cycleDays={item.has_cycle ? undefined : cycleDays}
                snoozeDays={snoozeDays}
                onContact={() => markContacted(item.id, item.primary_name)}
                onSnooze={(d) => snooze(item.id, d, item.primary_name)}
              />
            ))}
          </ul>
        </section>
      )}
    </section>
  );
}