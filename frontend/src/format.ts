export interface FollowInput {
  last_contact_at?: string | null;
  follow_cycle_days?: number | null;
}

export type FollowTone = "ok" | "due" | "overdue" | "none";

export interface FollowInfo {
  tone: FollowTone;
  label: string;
  daysSince: number | null;
  dueInDays: number | null;
}

const INVISIBLE_CHARS = /[\u200B-\u200F\u202A-\u202E\u2060-\u206F\uFEFF\u2800\p{Cc}\p{Cf}]/gu;

export function initials(name: string): string {
  const trimmed = (name || "").replace(INVISIBLE_CHARS, "").trim();
  const first = trimmed ? Array.from(trimmed)[0] : "";
  return first ? first.toUpperCase() : "?";
}

export function parseDay(value?: string | null): Date | null {
  if (!value) return null;
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return null;
  return new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
}

export function formatDate(value?: string | null): string | null {
  const match = value?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  return match ? `${match[1]}.${match[2]}.${match[3]}` : null;
}

export function timeOf(value: string): string {
  return value.match(/[T ](\d{2}:\d{2})/)?.[1] ?? "";
}

export function dateKey(value: string): string {
  return value.match(/^(\d{4}-\d{2}-\d{2})/)?.[1] ?? value;
}

export function dayLabel(key: string): string {
  const [year, month, day] = key.split("-");
  return year && month && day ? `${year}.${month}.${day}` : key;
}

export function daysSince(value: string | null | undefined, now = new Date()): number | null {
  const day = parseDay(value);
  if (!day) return null;
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((today.getTime() - day.getTime()) / 86_400_000);
}

export function followInfo(contact: FollowInput, now = new Date()): FollowInfo {
  const elapsed = daysSince(contact.last_contact_at, now);
  if (elapsed === null) {
    return { tone: "none", label: "未记录接触", daysSince: null, dueInDays: null };
  }
  if (elapsed < 0) {
    return { tone: "ok", label: "日期在未来", daysSince: elapsed, dueInDays: null };
  }
  const cycle = contact.follow_cycle_days;
  if (!cycle || cycle <= 0) {
    return { tone: "ok", label: `${elapsed} 天前`, daysSince: elapsed, dueInDays: null };
  }
  const remaining = cycle - elapsed;
  if (remaining < 0) {
    return {
      tone: "overdue",
      label: `逾期 ${Math.abs(remaining)} 天`,
      daysSince: elapsed,
      dueInDays: remaining,
    };
  }
  if (remaining === 0) {
    return { tone: "due", label: "今天到期", daysSince: elapsed, dueInDays: 0 };
  }
  return { tone: "ok", label: `${elapsed} 天前`, daysSince: elapsed, dueInDays: remaining };
}

export function splitByKeywords(text: string, query: string): string[] {
  const keywords = query
    .split(/\s+/)
    .map((word) => word.trim())
    .filter(Boolean);
  if (keywords.length === 0) return [text];

  const lower = text.toLocaleLowerCase();
  const ranges: Array<[number, number]> = [];

  for (const keyword of keywords) {
    const needle = keyword.toLocaleLowerCase();
    let from = 0;
    while (ranges.length < 200) {
      const at = lower.indexOf(needle, from);
      if (at === -1) break;
      ranges.push([at, at + needle.length]);
      from = at + needle.length;
    }
  }

  if (ranges.length === 0) return [text];

  ranges.sort((a, b) => a[0] - b[0]);
  const merged: Array<[number, number]> = [];
  for (const range of ranges) {
    const last = merged[merged.length - 1];
    if (last && range[0] <= last[1]) {
      last[1] = Math.max(last[1], range[1]);
    } else {
      merged.push([range[0], range[1]]);
    }
  }

  const parts: string[] = [];
  let cursor = 0;
  for (const [start, end] of merged) {
    if (start > cursor) parts.push(text.slice(cursor, start));
    parts.push(text.slice(start, end));
    cursor = end;
  }
  if (cursor < text.length) parts.push(text.slice(cursor));
  return parts;
}

export function formatCount(n: number | null | undefined): string {
  return Number(n ?? 0).toLocaleString("zh-CN");
}

export function calendarDaysBetween(target: string | Date, now = new Date()): number {
  const day =
    typeof target === "string"
      ? new Date(`${target.slice(0, 10)}T00:00:00`)
      : new Date(target.getFullYear(), target.getMonth(), target.getDate());
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return Math.round((day.getTime() - today.getTime()) / 86_400_000);
}

export function humanDays(days: number): string {
  const value = Math.abs(Math.round(days));
  if (value >= 365) return `约 ${Math.round(value / 365)} 年`;
  if (value >= 60) return `约 ${Math.round(value / 30)} 个月`;
  return `${value} 天`;
}


export function formatMessages(n: number | null | undefined): string {
  return `${Number(n ?? 0).toLocaleString("zh-CN")} 条消息`;
}

export function formatFacts(n: number | null | undefined): string {
  return `${Number(n ?? 0).toLocaleString("zh-CN")} 条画像`;
}
