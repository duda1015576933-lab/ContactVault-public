export type Relation = "family" | "friend" | "colleague" | "client" | "other";

export const RELATION_OPTIONS: { value: Relation; label: string }[] = [
  { value: "family", label: "家人" },
  { value: "friend", label: "朋友" },
  { value: "colleague", label: "同事" },
  { value: "client", label: "客户" },
  { value: "other", label: "其他" },
];

export interface Contact {
  id: number;
  primary_name: string;
  aliases: string[];
  tags: string[];
  follow_cycle_days: number | null;
  last_contact_at?: string | null;
  next_due_at?: string | null;
  wechat_id?: string | null;
  is_starred?: number;
  tier?: string;
  relation?: Relation;
  relation_source?: "default" | "manual" | "tag";
  archived?: number;
  is_demo?: number;
  message_count?: number;
  fact_count?: number;
  last_text?: string | null;
}

export interface Message {
  id: number;
  contact_id: number;

  ts: string;
  sender: string;
  text: string;
}

export interface SearchHit {
  message_id: number;
  contact_id: number;

  contact_name: string;
  ts: string;
  text: string;
}

export interface Meta {
  disclaimer_acked: boolean;
  /** 微信直读风险是否已同意（后端契约字段；老版本后端不返回时视为未同意） */
  wechat_read_risk_acked?: boolean;
}

export interface Fact {
  id: number;
  contact_id: number;

  field: string;
  value: string;
  confidence: number;
  quote: string | null;
  observed_at: string | null;
  status: "active" | "pending" | "rejected";
  legacy?: boolean;
}

export function getFacts(contactId: number, status?: string): Promise<{ items: Fact[] }> {
  const suffix = status ? `?status=${status}` : "";
  return request(`/api/contacts/${contactId}/facts${suffix}`);
}

export function extractFacts(
  contactId: number
): Promise<{ chunks: number; inserted: number; pending: number; dropped: number }> {
  return request(`/api/extract/contacts/${contactId}`, { method: "POST" });
}

export function rejectLegacyFacts(contactId: number): Promise<{ rejected: number }> {
  return request<{ rejected: number }>("/api/facts/reject-legacy", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ contact_id: contactId }),
  });
}

export function decideFact(factId: number, action: "accept" | "reject"): Promise<{ ok: boolean }> {
  return request(`/api/facts/${factId}/${action}`, { method: "POST" });
}

async function readError(res: Response): Promise<string> {
  const raw = await res.text();
  const text = raw.trim();
  if (/^internal server error$/i.test(text)) {
    return "服务暂时出了点问题，请稍后重试";
  }
  if (text.startsWith("<")) {
    return `请求失败（HTTP ${res.status}）`;
  }
  try {
    const data = JSON.parse(raw) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.trim()) return data.detail;
  } catch {
    /* 非 JSON 响应，直接使用原文 */
  }
  return text || `请求失败（HTTP ${res.status}）`;
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return (await res.json()) as T;
}

export type ContactView = "people" | "starred" | "pending" | "service" | "archived";

export function getContacts(
  q?: string,
  view: ContactView = "people",
  offset = 0,
  limit = 50,
  sort = "recent",
  tag?: string,
  relation?: Relation
): Promise<{ items: Contact[]; total: number }> {
  const params = new URLSearchParams({
    view,
    offset: String(offset),
    limit: String(limit),
    sort,
  });
  if (q) params.set("q", q);
  if (tag) params.set("tag", tag);
  if (relation) params.set("relation", relation);
  return request(`/api/contacts?${params.toString()}`);
}

export function getContactCounts(): Promise<Record<string, number>> {
  return request<Record<string, number>>("/api/contacts/counts");
}

export interface DataStats {
  contacts: number;
  all_contacts?: number;
  service?: number;
  archived?: number;
  messages: number;
  facts: number;
  db_bytes: number;
}

export function getDataPath(): Promise<{ path: string; display?: string; dir: string }> {
  return request<{ path: string; display?: string; dir: string }>("/api/data/path");
}

export interface Preferences {
  default_cycle_days: number;
  quiet_days: number;
  snooze_days: number;
}

export function getPreferences(): Promise<Preferences> {
  return request<Preferences>("/api/settings/preferences");
}

export function savePreferences(body: Partial<Preferences>): Promise<Preferences> {
  return request<Preferences>("/api/settings/preferences", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function resetArchive(confirm: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/api/data/reset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ confirm }),
  });
}

export function getDataStats(): Promise<DataStats> {
  return request<DataStats>("/api/data/stats");
}

export function openDataFolder(): Promise<{ ok: boolean; path: string }> {
  return request<{ ok: boolean; path: string }>("/api/data/open-folder", { method: "POST" });
}

export function uploadImport(file: File): Promise<{ path: string; name: string; stem: string; size: number }> {
  return fetch(`/api/import/upload?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  }).then(async (res) => {
    if (!res.ok) throw new Error(await readError(res));
    return res.json();
  });
}

export function setStarred(id: number, starred: boolean): Promise<Contact> {
  return request<Contact>(`/api/contacts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ is_starred: starred ? 1 : 0 }),
  });
}

export function getContact(id: number): Promise<Contact> {
  return request(`/api/contacts/${id}`);
}

export function lookupContact(name: string): Promise<{ exists: boolean; contact_id: number | null }> {
  return request(`/api/contacts/lookup?name=${encodeURIComponent(name)}`);
}

export function touchContact(
  id: number,
  body: { channel?: string | null; note?: string | null }
): Promise<{
  last_contact_at: string;
  next_due_at: string;
  cycle_days: number;
  followup_id: number;
  event_id: number;
  previous: {
    last_contact_at: string | null;
    next_due_at: string | null;
    last_contact_source?: string | null;
    follow_cycle_days?: number | null;
  };
}> {
  return request(`/api/contacts/${id}/touch`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function undoTouch(
  id: number,
  body: {
    previous: { last_contact_at: string | null; next_due_at: string | null };
    followup_id?: number;
    event_id?: number;
  }
): Promise<{ ok: boolean }> {
  return request(`/api/contacts/${id}/touch/undo`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function setCycle(id: number, days: number | null): Promise<{ ok: boolean }> {
  const suffix = days === null ? "" : `?days=${days}`;
  return request(`/api/contacts/${id}/cycle${suffix}`, { method: "PUT" });
}

export function setCycleBulk(ids: number[], days: number | null): Promise<{ updated: number }> {
  return request<{ updated: number }>("/api/contacts/cycle-bulk", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, days }),
  });
}

export interface DueContact {
  id: number;
  primary_name: string;
  aliases: string[];
  follow_cycle_days: number | null;
  last_contact_at: string | null;
  next_due_at: string | null;
}

export function uploadAudio(file: File): Promise<{ path: string; name: string; size: number }> {
  return fetch(`/api/audio/upload?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  }).then(async (res) => {
    if (!res.ok) throw new Error(await readError(res));
    return res.json();
  });
}

export function transcribeAudio(path: string): Promise<{ text: string; language: string }> {
  return request("/api/audio/transcribe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export interface BirthdayItem {
  id: number;
  primary_name: string;
  value: string;
  date: string;
  days: number;
  last_contact_at: string | null;
}

export interface QuietItem {
  id: number;
  primary_name: string;
  last_contact_at: string;
  days: number;
  has_cycle: boolean;
  is_starred?: boolean;
  relation?: string;
  last_text?: string;
}

export interface Today {
  overdue: DueContact[];
  due_soon: DueContact[];
  birthdays: BirthdayItem[];
  quiet: QuietItem[];
  quiet_total: number;
  quiet_days: number;
  quiet_limit: number;
  default_cycle_days: number;
  snooze_days: number;
  relation_cycle_candidates?: number;
}

export function getToday(importantOnly = false): Promise<Today> {
  return request<Today>(importantOnly ? "/api/today?important_only=1" : "/api/today");
}

export function getMessages(
  id: number,
  offset?: number,
  aroundId?: number,
  limit = 200
): Promise<{ items: Message[]; next_offset: number | null }> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (aroundId) params.set("around_id", String(aroundId));
  else if (offset) params.set("offset", String(offset));
  return request(`/api/contacts/${id}/messages?${params.toString()}`);
}

export function search(q: string): Promise<{ items: SearchHit[]; total: number }> {
  return request(`/api/search?q=${encodeURIComponent(q)}`);
}

export interface BatchResult {
  started: number;
  skipped: number;
  empty: number;
  total: number;
  queued: number;
  worker: boolean;
}

export function batchExtract(body: {
  ids?: number[];
  max_messages?: number;
  provider?: "ollama" | "cloud" | null;
  only_pending?: boolean;
  limit?: number;
  sort?: "pending" | "important";
  mode?: ExtractMode;
}): Promise<BatchResult> {
  return request<BatchResult>("/api/extract/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getExtractTasks(limit = 50): Promise<{
  items: ExtractTask[];
  queued: number;
  worker: boolean;
  paused: boolean;
}> {
  return request(`/api/extract/tasks?limit=${limit}`);
}

export interface PreviewContactHit {
  name: string;
  count: number;
  existing_id: number | null;
}

export interface PreviewResult {
  kind: string;
  total_rows: number;
  sample: { ts: string; sender: string; text: string; contact?: string }[];
  mapping: Record<string, string>;
  contact_guess: string | null;
  warnings: string[];
  columns: string[];
  senders?: string[];
  contacts_detected?: PreviewContactHit[];
}

export function previewImport(path: string): Promise<PreviewResult> {
  return request("/api/import/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
}

export function commitImport(body: {
  path: string;
  mapping: Record<string, string>;
  contact_id: number | null;
  contact_name: string | null;
  new_contact?: boolean;
  self_sender?: string | null;
  split_by_contact?: boolean;
}): Promise<{
  source_id: number;
  contact_id: number | null;
  contact_ids?: number[];

  created_contact: boolean;
  contacts_created?: number;
  contacts_updated?: number;
  multi_contact?: boolean;
  ambiguous_existing: boolean;
  inserted: number;
  skipped: number;
}> {
  return request("/api/import/commit", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function scanWechat(root: string) {
  return request<{ version: string; account_dir: string; display_root: string }[]>(
    `/api/wechat/scan?root=${encodeURIComponent(root)}`
  );
}

export function getWechatDirect() {
  return request<{ enabled: boolean }>("/api/wechat/direct");
}

export function setWechatDirect(enabled: boolean, confirm = false) {
  return request<{ enabled: boolean }>("/api/wechat/direct", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled, confirm }),
  });
}

export function importWechat(body: {
  account_dir: string;
  key_hex: string | null;
  repair_sender?: boolean;
}) {
  return request<{ contacts: number; messages: number; skipped: number; last_rowid: number }>(
    "/api/wechat/import",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
}

export function addNote(body: { contact_id: number | null; contact_name: string | null; text: string }) {
  return request<{ event_id: number; contact_id?: number }>("/api/notes", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function extractNote(
  eventId: number,
  body?: { provider?: "ollama" | "cloud" | null; mode?: ExtractMode }
): Promise<{ contact_id: number; event_id: number; inserted: number; pending: number; dropped: number }> {
  return request(`/api/notes/${eventId}/extract`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
}

export function cleanupMeFacts(): Promise<{ deleted: number }> {
  return request<{ deleted: number }>("/api/wechat/cleanup-me-facts", { method: "POST" });
}

export function getMeta(): Promise<Meta> {
  return request<Meta>("/api/meta");
}

export type DisclaimerKind = "disclaimer" | "wechat_risk";

/** 两种同意互相独立：缺省仍是通用隐私/使用须知，微信直读风险单独上报。 */
export function ackDisclaimer(kind: DisclaimerKind = "disclaimer"): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/api/disclaimer/ack", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind }),
  });
}

export interface RevokeAckResult {
  ok: boolean;
  kind: DisclaimerKind;
  value: boolean;
}

/** 撤销微信直读风险同意（改选「仅使用文件导入」时调用），后端将其置回未同意。 */
export function revokeWechatRiskAck(): Promise<RevokeAckResult> {
  return request<RevokeAckResult>("/api/disclaimer/ack?kind=wechat_risk", {
    method: "DELETE",
  });
}

export async function exportArchive(): Promise<string> {
  const res = await fetch("/api/export");
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const matched = disposition.match(/filename="?([^";]+)"?/i);
  const filename = matched?.[1] ?? "contactvault.zip";
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  return filename;
}

export async function restoreArchive(
  file: File
): Promise<{ ok: boolean; backup: string }> {
  const res = await fetch("/api/restore", {
    method: "POST",
    headers: { "Content-Type": "application/zip" },
    body: file,
  });
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return res.json();
}

export interface LockStatus {
  enabled: boolean;
  locked: boolean;
  timeout_minutes: number;
}

export function getLockStatus(): Promise<LockStatus> {
  return request<LockStatus>("/api/lock/status");
}

export function unlockApp(pin: string): Promise<{ ok: boolean; locked: boolean }> {
  return request("/api/lock/unlock", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin }),
  });
}

export function lockApp(): Promise<LockStatus> {
  return request<LockStatus>("/api/lock/lock", { method: "POST" });
}

export function setupLock(
  pin: string,
  timeoutMinutes: number
): Promise<LockStatus> {
  return request<LockStatus>("/api/lock/setup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin, timeout_minutes: timeoutMinutes }),
  });
}

export function disableLock(pin: string): Promise<LockStatus> {
  return request<LockStatus>("/api/lock/disable", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ pin }),
  });
}
export interface ModelPreset {
  label: string;
  base_url: string;
  model: string;
}

export interface ModelConfig {
  kind: "ollama" | "cloud";
  base_url: string;
  model: string;
  ollama_model: string;
  has_key: boolean;
  ollama_ready: boolean;
  ollama_models?: string[];
  presets: ModelPreset[];
}

export function getModelConfig(): Promise<ModelConfig> {
  return request<ModelConfig>("/api/settings/model");
}

export function saveModelConfig(body: {
  kind: "ollama" | "cloud";
  base_url?: string;
  model?: string;
  ollama_model?: string;
  api_key?: string;
}): Promise<ModelConfig> {
  return request<ModelConfig>("/api/settings/model", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function testModel(): Promise<{ ok: boolean; provider: string; model: string }> {
  return request<{ ok: boolean; provider: string; model: string }>("/api/settings/model/test", {
    method: "POST",
  });
}

export interface ProfileHistoryItem {
  id: number;
  value: string;
  observed_at: string | null;
  quote: string | null;
}

export interface ProfileField {
  id: number;
  field: string;
  value: string;
  confidence: number;
  quote: string | null;
  observed_at: string | null;
  module: string;
  volatility: string;
  history_count: number;
  expired_count: number;
  source_id?: number | null;
  source_type?: string;
  history: ProfileHistoryItem[];
}

export interface ProfileModule {
  module: string;
  fields: ProfileField[];
}

export interface Profile {
  modules: ProfileModule[];
  total: number;
  expired_total: number;
}

export function getProfile(contactId: number): Promise<Profile> {
  return request<Profile>(`/api/contacts/${contactId}/profile`);
}

export interface ContactEvent {
  id: number;
  ts: string;
  kind: string;
  title: string;
  detail: string;
}

export function getEvents(contactId: number): Promise<{ items: ContactEvent[] }> {
  return request<{ items: ContactEvent[] }>(`/api/contacts/${contactId}/events`);
}

export interface ExtractEstimate {
  messages: number;
  total_messages: number;
  all_messages?: number;
  window_total?: number;
  covered_messages: number;
  coverage: number;
  est_seconds_min: number;
  est_seconds_max: number;
  cold_start: boolean;
  has_more: boolean;
  remaining: number;
  provider?: { kind: "ollama" | "cloud"; host: string; model: string };
  chunks: number;
  chars: number;
  est_tokens: number;
  est_seconds: number;
  since: string | null;
  limit: number | null;
  watermark: string | null;
}

export type ExtractMode = "facts_only" | "full";

export interface ExtractScope {
  mode?: ExtractMode;
  months?: number | null;
  max_messages?: number | null;
  full?: boolean;
  provider?: "ollama" | "cloud" | null;
  since?: string | null;
}

function scopeQuery(scope?: ExtractScope): string {
  const params = new URLSearchParams();
  if (scope?.months !== undefined && scope.months !== null) params.set("months", String(scope.months));
  if (scope?.max_messages !== undefined && scope.max_messages !== null)
    params.set("max_messages", String(scope.max_messages));
  if (scope?.full) params.set("full", "true");
  if (scope?.provider) params.set("provider", scope.provider);
  if (scope?.since) params.set("since", scope.since);
  if (scope?.mode) params.set("mode", scope.mode);
  const suffix = params.toString();
  return suffix ? `?${suffix}` : "";
}

export function estimateExtract(contactId: number, scope?: ExtractScope): Promise<ExtractEstimate> {
  return request<ExtractEstimate>(`/api/extract/contacts/${contactId}/estimate${scopeQuery(scope)}`);
}

export interface ExtractTask {
  id: string;
  contact_id: number;

  contact_name?: string;
  status: "queued" | "running" | "done" | "error" | "cancelled" | "interrupted";
  total: number;
  done: number;
  inserted: number;
  pending: number;
  dropped: number;
  messages: number;
  error: string;
  duplicate?: boolean;
}

export function startExtractTask(contactId: number, scope?: ExtractScope): Promise<ExtractTask> {
  return request<ExtractTask>(`/api/extract/tasks/contacts/${contactId}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
months: scope?.months ?? 12,
      max_messages: scope?.max_messages ?? 500,
      full: Boolean(scope?.full),
      provider: scope?.provider ?? null,
      since: scope?.since ?? null,
      mode: scope?.mode ?? "facts_only",
    }),
  });
}

export function getExtractTask(taskId: string): Promise<ExtractTask> {
  return request<ExtractTask>(`/api/extract/tasks/${taskId}`);
}

export function cancelExtractTask(taskId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/extract/tasks/${taskId}/cancel`, { method: "POST" });
}

export function retryExtractTask(taskId: string): Promise<ExtractTask> {
  return request<ExtractTask>(`/api/extract/tasks/${taskId}/retry`, { method: "POST" });
}

export function clearExtractTasks(): Promise<{ deleted: number }> {
  return request<{ deleted: number }>("/api/extract/tasks/finished", { method: "DELETE" });
}

export function setQueuePaused(paused: boolean): Promise<{
  queued: number;
  worker: boolean;
  paused: boolean;
}> {
  return request("/api/extract/queue/pause", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paused }),
  });
}

export function getPendingExtractCount(): Promise<{ pending: number; queued: number }> {
  return request<{ pending: number; queued: number }>("/api/extract/pending-count");
}


export interface BriefMoment {
  text: string;
  date: string;
  source: string;
  age_days: number;
}

export interface BriefCaution {
  field: string;
  value: string;
  date: string;
}

export interface BriefQuality {
  level: "fresh" | "recent" | "stale" | "old" | null;
  label: string;
  max_age_days: number;
  latest_fact_at: string | null;
  field_completeness: number;
  missing_fields: string[];
  pending_ratio: number;
  suggest_retry: boolean;
}

export interface ContactBrief {
  relation: Relation;
  relation_label: string;
  max_age_days: number;
  empty_text: string;
  empty_reason: "no_facts" | "no_recent_moments" | "no_messages" | null;
  quality: BriefQuality;
  summary: {
    line: string;
    tone: "recent" | "normal" | "cooling" | "cold";
    messages: number;
    years: number;
    days_since_last: number | null;
    recent_90: number;
    contact_at?: string | null;
    contact_source?: string | null;
    message_at?: string | null;
  };
  moments: BriefMoment[];
  omitted_old_count: number;
  cautions: BriefCaution[];
  has_facts: boolean;
  recent_talk: BriefTalk[];
}

export function getBrief(contactId: number): Promise<ContactBrief> {
  return request<ContactBrief>(`/api/contacts/${contactId}/brief`);
}


export interface FactHit {
  id: number;
  contact_id: number;

  contact_name: string;
  field: string;
  value: string;
  quote: string | null;
  observed_at: string | null;
  confidence: number;
}

export function searchMessages(
  q: string,
  opts: {
    limit?: number;
    offset?: number;
    from?: string;
    to?: string;
    sort?: "recent" | "relevance";
    contact_id?: number;
  } = {}
): Promise<{ items: SearchHit[]; total: number; contact_count: number; has_more: boolean }> {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 50), offset: String(opts.offset ?? 0) });
  if (opts.from) params.set("from_ts", opts.from);
  if (opts.to) params.set("to_ts", opts.to);
  if (opts.sort) params.set("sort", opts.sort);
  if (opts.contact_id) params.set("contact_id", String(opts.contact_id));
  return request(`/api/search?${params.toString()}`);
}

export function searchFacts(
  q: string,
  opts: { field?: string; limit?: number; offset?: number } = {}
): Promise<{ items: FactHit[]; total: number; has_more: boolean }> {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 20), offset: String(opts.offset ?? 0) });
  if (opts.field) params.set("field", opts.field);
  return request(`/api/search/facts?${params.toString()}`);
}

export interface PendingCandidate {
  id: number;
  value: string;
  confidence: number;
  quote: string | null;
  observed_at: string | null;
}

export interface PendingGroup {
  field: string;
  module: string;
  known: boolean;
  count: number;
  candidates: PendingCandidate[];
}

export function getPendingGroups(contactId: number): Promise<{ groups: PendingGroup[] }> {
  return request<{ groups: PendingGroup[] }>(`/api/contacts/${contactId}/pending`);
}

export function bulkDecide(ids: number[], action: "accept" | "reject"): Promise<{ updated: number }> {
  return request<{ updated: number }>("/api/facts/bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, action }),
  });
}

export function patchFact(
  id: number,
  body: { value?: string; status?: "active" | "pending" | "rejected" | "deleted" }
): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/facts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function deleteFact(id: number): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/facts/${id}`, { method: "DELETE" });
}

export function seedDemo(): Promise<{ contact_id: number; created: boolean }> {
  return request<{ contact_id: number; created: boolean }>("/api/demo/seed", { method: "POST" });
}

export function removeDemo(): Promise<{ deleted: boolean }> {
  return request<{ deleted: boolean }>("/api/demo/seed", { method: "DELETE" });
}

export interface BriefTalk {
  date: string;
  text: string;
}


export function archiveContact(id: number, archived: boolean): Promise<Contact> {
  return request<Contact>(`/api/contacts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ archived: archived ? 1 : 0 }),
  });
}

export function setTier(id: number, tier: "unknown" | "service"): Promise<Contact> {
  return request<Contact>(`/api/contacts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tier }),
  });
}

export function deleteContact(id: number, purge = true): Promise<{ ok?: boolean }> {
  return request<{ ok?: boolean }>(`/api/contacts/${id}?purge=${purge ? "true" : "false"}`, {
    method: "DELETE",
  });
}

export function restoreFact(id: number): Promise<{ ok: boolean }> {
  return patchFact(id, { status: "active" });
}


export function saveContactTags(
  id: number,
  body: {
    primary_name?: string;
    tags?: string[];
    aliases?: string[];
    relation?: Relation;
    relation_source?: "manual" | "tag";
  }
): Promise<Contact> {
  return request<Contact>(`/api/contacts/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}


export interface Coverage {
  latest_fact_at: string | null;
  latest_fact_days_ago: number | null;
  newest_message_at: string | null;
  total_messages: number;
  messages_since_fact: number;
  needs_extract: boolean;
  suggested_limit: number;
}

export function getCoverage(contactId: number): Promise<Coverage> {
  return request<Coverage>(`/api/contacts/${contactId}/coverage`);
}

export interface SuggestItem {
  text: string;
  kind: string;
  source_fact?: number | null;
}

export function getSuggest(
  contactId: number
): Promise<{ items: SuggestItem[]; reason: string }> {
  return request<{ items: SuggestItem[]; reason: string }>(
    `/api/contacts/${contactId}/suggest`
  );
}

export function snoozeContact(contactId: number, days: number): Promise<{ snoozed_until: string }> {
  return request<{ snoozed_until: string }>(`/api/contacts/${contactId}/snooze`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ days }),
  });
}

export function setRelationBulk(
  ids: number[],
  relation: Relation
): Promise<{ ok: boolean; count: number }> {
  return request<{ ok: boolean; count: number }>("/api/contacts/relation-bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, relation }),
  });
}

export function starBulk(ids: number[], starred = true): Promise<{ ok: boolean; count: number }> {
  return request<{ ok: boolean; count: number }>("/api/contacts/star-bulk", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, starred }),
  });
}

/** 崩溃/前端异常上报：只写本机 crash.log，不含聊天内容，失败静默。 */
export function reportClientError(payload: {
  message: string;
  stack?: string;
  url?: string;
}): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/api/diagnostics/client-error", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

/** 导出单个联系人为 Markdown（本机生成）。 */
export async function exportContactMarkdown(contactId: number, name: string): Promise<string> {
  const res = await fetch(`/api/contacts/${contactId}/export.md`);
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const filename = encoded ? decodeURIComponent(encoded) : `${name}.md`;
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  return filename;
}


export interface WechatImportTask {
  id: string;
  status: "running" | "done" | "cancelled" | "error";
  stage: string;
  stage_label: string;
  done: number;
  total: number;
  contacts: number;
  messages: number;
  skipped: number;
  last_rowid?: number;
  repaired?: boolean;
  error: string;
  duplicate?: boolean;
}

export function startWechatImportTask(body: {
  account_dir: string;
  key_hex: string | null;
  repair_sender?: boolean;
}): Promise<WechatImportTask> {
  return request<WechatImportTask>("/api/wechat/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export function getWechatImportTask(taskId: string): Promise<WechatImportTask> {
  return request<WechatImportTask>(`/api/wechat/tasks/${encodeURIComponent(taskId)}`);
}

export function cancelWechatImportTask(taskId: string): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>(`/api/wechat/tasks/${encodeURIComponent(taskId)}/cancel`, {
    method: "POST",
  });
}

export function applyRelationCycles(): Promise<{ updated: number }> {
  return request<{ updated: number }>("/api/contacts/cycle-by-relation", {
    method: "POST",
  });
}

export function createManualFact(
  contactId: number,
  body: { field: string; value: string; quote?: string; observed_at?: string }
): Promise<{ id: number; status: string; duplicate: boolean }> {
  return request<{ id: number; status: string; duplicate: boolean }>(
    `/api/contacts/${contactId}/facts`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
}

export interface FieldDef {
  field: string;
  module: string;
  volatility: string;
  hint: string;
}

export function getFieldDefs(): Promise<{ items: FieldDef[]; modules: string[] }> {
  return request<{ items: FieldDef[]; modules: string[] }>("/api/fields");
}
