import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import * as api from "../src/api";

interface Recorded {
  url: string;
  init?: RequestInit;
}

let recorded: Recorded[] = [];

function okJson(body: unknown = {}) {
  return {
    ok: true,
    status: 200,
    json: async () => body,
    text: async () => JSON.stringify(body),
    blob: async () => new Blob(["zip"]),
    headers: new Headers(),
  } as unknown as Response;
}

function failResponse(status: number, text: string) {
  return {
    ok: false,
    status,
    json: async () => ({}),
    text: async () => text,
    blob: async () => new Blob(),
    headers: new Headers(),
  } as unknown as Response;
}

function bodyOf(index = 0): unknown {
  const init = recorded[index].init;
  return init?.body ? JSON.parse(String(init.body)) : undefined;
}

beforeEach(() => {
  recorded = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: unknown, init?: RequestInit) => {
      recorded.push({ url: String(url), init });
      return okJson({ ok: true });
    })
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("simple GET wrappers", () => {
  const cases: Array<[string, () => Promise<unknown>, string]> = [
    ["getFacts", () => api.getFacts(7), "/api/contacts/7/facts"],
    ["getFacts with status", () => api.getFacts(7, "pending"), "/api/contacts/7/facts?status=pending"],
    ["getContactCounts", () => api.getContactCounts(), "/api/contacts/counts"],
    ["getDataPath", () => api.getDataPath(), "/api/data/path"],
    ["getPreferences", () => api.getPreferences(), "/api/settings/preferences"],
    ["getDataStats", () => api.getDataStats(), "/api/data/stats"],
    ["getContact", () => api.getContact(9), "/api/contacts/9"],
    ["lookupContact", () => api.lookupContact("张 三"), `/api/contacts/lookup?name=${encodeURIComponent("张 三")}`],
    ["getToday", () => api.getToday(), "/api/today"],
    ["search", () => api.search("你好"), `/api/search?q=${encodeURIComponent("你好")}`],
    ["getExtractTasks", () => api.getExtractTasks(), "/api/extract/tasks?limit=50"],
    ["getExtractTasks custom", () => api.getExtractTasks(5), "/api/extract/tasks?limit=5"],
    ["getExtractTask", () => api.getExtractTask("t1"), "/api/extract/tasks/t1"],
    ["getPendingExtractCount", () => api.getPendingExtractCount(), "/api/extract/pending-count"],
    ["getBrief", () => api.getBrief(2), "/api/contacts/2/brief"],
    ["getPendingGroups", () => api.getPendingGroups(2), "/api/contacts/2/pending"],
    ["getMeta", () => api.getMeta(), "/api/meta"],
    ["getLockStatus", () => api.getLockStatus(), "/api/lock/status"],
    ["getModelConfig", () => api.getModelConfig(), "/api/settings/model"],
    ["getProfile", () => api.getProfile(2), "/api/contacts/2/profile"],
    ["getEvents", () => api.getEvents(2), "/api/contacts/2/events"],
    ["getCoverage", () => api.getCoverage(2), "/api/contacts/2/coverage"],
    ["getSuggest", () => api.getSuggest(2), "/api/contacts/2/suggest"],
  ];

  test.each(cases)("%s calls %s", async (_name, invoke, expectedUrl) => {
    await invoke();
    expect(recorded[0].url).toBe(expectedUrl);
    expect(recorded[0].init?.method).toBeUndefined();
  });

  test("returns the parsed JSON payload", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => okJson({ items: [{ id: 1 }] })));
    await expect(api.getFacts(7)).resolves.toEqual({ items: [{ id: 1 }] });
  });
});

describe("query building", () => {
  test("getContacts includes pagination defaults", async () => {
    await api.getContacts();
    expect(recorded[0].url).toBe("/api/contacts?view=people&offset=0&limit=50&sort=recent");
  });

  test("getContacts adds optional filters only when provided", async () => {
    await api.getContacts("张", "pending", 20, 10, "name", "同事", "friend");
    const url = new URL(recorded[0].url, "http://localhost");
    expect(url.searchParams.get("q")).toBe("张");
    expect(url.searchParams.get("view")).toBe("pending");
    expect(url.searchParams.get("offset")).toBe("20");
    expect(url.searchParams.get("limit")).toBe("10");
    expect(url.searchParams.get("sort")).toBe("name");
    expect(url.searchParams.get("tag")).toBe("同事");
    expect(url.searchParams.get("relation")).toBe("friend");
  });

  test("getMessages uses offset when given", async () => {
    await api.getMessages(4, 40);
    expect(recorded[0].url).toBe("/api/contacts/4/messages?limit=200&offset=40");
  });

  test("getMessages prefers around_id over offset", async () => {
    await api.getMessages(4, 40, 99, 50);
    expect(recorded[0].url).toBe("/api/contacts/4/messages?limit=50&around_id=99");
  });

  test("searchMessages sends every supported filter", async () => {
    await api.searchMessages("加班", {
      limit: 10,
      offset: 5,
      from: "2024-01-01",
      to: "2024-06-01",
      sort: "relevance",
      contact_id: 3,
    });
    const url = new URL(recorded[0].url, "http://localhost");
    expect(url.pathname).toBe("/api/search");
    expect(url.searchParams.get("q")).toBe("加班");
    expect(url.searchParams.get("from_ts")).toBe("2024-01-01");
    expect(url.searchParams.get("to_ts")).toBe("2024-06-01");
    expect(url.searchParams.get("sort")).toBe("relevance");
    expect(url.searchParams.get("contact_id")).toBe("3");
  });

  test("searchFacts omits field when absent", async () => {
    await api.searchFacts("吉他");
    expect(recorded[0].url).toBe("/api/search/facts?q=%E5%90%89%E4%BB%96&limit=20&offset=0");
    await api.searchFacts("吉他", { field: "活动偏好" });
    expect(recorded[1].url).toContain("field=%E6%B4%BB%E5%8A%A8%E5%81%8F%E5%A5%BD");
  });

  test("estimateExtract without scope has no query string", async () => {
    await api.estimateExtract(1);
    expect(recorded[0].url).toBe("/api/extract/contacts/1/estimate");
  });

  test("estimateExtract encodes a full scope", async () => {
    await api.estimateExtract(1, {
      months: 6,
      max_messages: 100,
      full: true,
      provider: "cloud",
      since: "2024-01-01",
    });
    const url = new URL(recorded[0].url, "http://localhost");
    expect(url.searchParams.get("months")).toBe("6");
    expect(url.searchParams.get("max_messages")).toBe("100");
    expect(url.searchParams.get("full")).toBe("true");
    expect(url.searchParams.get("provider")).toBe("cloud");
    expect(url.searchParams.get("since")).toBe("2024-01-01");
  });

  test("estimateExtract skips null scope values", async () => {
    await api.estimateExtract(1, { months: null, max_messages: null, full: false });
    expect(recorded[0].url).toBe("/api/extract/contacts/1/estimate");
  });
});

describe("mutation wrappers", () => {
  test("each wrapper sends the documented method and body", async () => {
    await api.extractFacts(7);
    expect(recorded[0].url).toBe("/api/extract/contacts/7");
    expect(recorded[0].init?.method).toBe("POST");

    await api.decideFact(3, "accept");
    expect(recorded[1].url).toBe("/api/facts/3/accept");
    expect(recorded[1].init?.method).toBe("POST");

    await api.openDataFolder();
    expect(recorded[2].url).toBe("/api/data/open-folder");
    expect(recorded[2].init?.method).toBe("POST");

    await api.clearExtractTasks();
    expect(recorded[3].url).toBe("/api/extract/tasks/finished");
    expect(recorded[3].init?.method).toBe("DELETE");

    await api.rejectLegacyFacts(7);
    expect(recorded[4]).toMatchObject({ url: "/api/facts/reject-legacy" });
    expect(recorded[4].init?.method).toBe("POST");
    expect(bodyOf(4)).toEqual({ contact_id: 7 });

    await api.savePreferences({ quiet_days: 120 });
    expect(recorded[5].init?.method).toBe("PUT");
    expect(bodyOf(5)).toEqual({ quiet_days: 120 });

    await api.resetArchive("清空全部数据");
    expect(recorded[6].init?.method).toBe("POST");
    expect(bodyOf(6)).toEqual({ confirm: "清空全部数据" });

    await api.setStarred(5, true);
    expect(recorded[7].url).toBe("/api/contacts/5");
    expect(recorded[7].init?.method).toBe("PATCH");
    expect(bodyOf(7)).toEqual({ is_starred: 1 });

    await api.setStarred(5, false);
    expect(bodyOf(8)).toEqual({ is_starred: 0 });

    await api.touchContact(5, { channel: "微信", note: "聊了项目" });
    expect(recorded[9].url).toBe("/api/contacts/5/touch");
    expect(bodyOf(9)).toEqual({ channel: "微信", note: "聊了项目" });

    await api.undoTouch(5, { previous: { last_contact_at: null, next_due_at: null }, followup_id: 2 });
    expect(recorded[10].url).toBe("/api/contacts/5/touch/undo");
    expect(bodyOf(10)).toMatchObject({ followup_id: 2 });

    await api.setCycle(5, 14);
    expect(recorded[11].url).toBe("/api/contacts/5/cycle?days=14");
    await api.setCycle(5, null);
    expect(recorded[12].url).toBe("/api/contacts/5/cycle");

    await api.setCycleBulk([1, 2], 30);
    expect(recorded[13].url).toBe("/api/contacts/cycle-bulk");
    expect(bodyOf(13)).toEqual({ ids: [1, 2], days: 30 });

    await api.transcribeAudio("/tmp/a.silk");
    expect(recorded[14].url).toBe("/api/audio/transcribe");
    expect(bodyOf(14)).toEqual({ path: "/tmp/a.silk" });
  });

  test("extract and batch wrappers", async () => {
    await api.batchExtract({ ids: [1], only_pending: true, limit: 5, sort: "important" });
    expect(recorded[0].url).toBe("/api/extract/batch");
    expect(bodyOf()).toEqual({ ids: [1], only_pending: true, limit: 5, sort: "important" });

    await api.startExtractTask(3);
    expect(recorded[1].url).toBe("/api/extract/tasks/contacts/3");
    expect(bodyOf(1)).toEqual({
      months: 12,
      max_messages: 500,
      full: false,
      provider: null,
      since: null,
      mode: "facts_only",
    });

    await api.startExtractTask(3, { months: 6, max_messages: 100, full: true, provider: "ollama", since: "2024-01-01", mode: "full" });
    expect(bodyOf(2)).toEqual({
      months: 6,
      max_messages: 100,
      full: true,
      provider: "ollama",
      since: "2024-01-01",
      mode: "full",
    });

    await api.cancelExtractTask("t1");
    expect(recorded[3].url).toBe("/api/extract/tasks/t1/cancel");
    expect(recorded[3].init?.method).toBe("POST");

    await api.retryExtractTask("t1");
    expect(recorded[4].url).toBe("/api/extract/tasks/t1/retry");

    await api.setQueuePaused(true);
    expect(bodyOf(5)).toEqual({ paused: true });
  });

  test("import wrappers", async () => {
    await api.previewImport("C:/x.csv");
    expect(recorded[0].url).toBe("/api/import/preview");
    expect(bodyOf()).toEqual({ path: "C:/x.csv" });

    await api.commitImport({ path: "C:/x.csv", mapping: { text: "内容" }, contact_id: null, contact_name: "张三" });
    expect(recorded[1].url).toBe("/api/import/commit");
    expect(bodyOf(1)).toMatchObject({ path: "C:/x.csv", contact_name: "张三" });

    await api.scanWechat("C:/WeChat");
    expect(recorded[2].url).toBe(`/api/wechat/scan?root=${encodeURIComponent("C:/WeChat")}`);

    await api.importWechat({ account_dir: "C:/a", key_hex: "ab", repair_sender: true });
    expect(recorded[3].url).toBe("/api/wechat/import");
    expect(bodyOf(3)).toMatchObject({ account_dir: "C:/a", key_hex: "ab", repair_sender: true });

    await api.addNote({ contact_id: 1, contact_name: null, text: "备注" });
    expect(recorded[4].url).toBe("/api/notes");
    expect(bodyOf(4)).toEqual({ contact_id: 1, contact_name: null, text: "备注" });

    await api.cleanupMeFacts();
    expect(recorded[5].url).toBe("/api/wechat/cleanup-me-facts");
    expect(recorded[5].init?.method).toBe("POST");
  });

  test("lock and model wrappers", async () => {
    await api.ackDisclaimer();
    expect(recorded[0].url).toBe("/api/disclaimer/ack");

    await api.unlockApp("1234");
    expect(bodyOf(1)).toEqual({ pin: "1234" });

    await api.lockApp();
    expect(recorded[2].url).toBe("/api/lock/lock");

    await api.setupLock("1234", 10);
    expect(recorded[3].url).toBe("/api/lock/setup");
    expect(bodyOf(3)).toEqual({ pin: "1234", timeout_minutes: 10 });

    await api.disableLock("1234");
    expect(recorded[4].url).toBe("/api/lock/disable");

    await api.saveModelConfig({ kind: "cloud", api_key: "sk-x" });
    expect(recorded[5].url).toBe("/api/settings/model");
    expect(recorded[5].init?.method).toBe("PUT");
    expect(bodyOf(5)).toEqual({ kind: "cloud", api_key: "sk-x" });

    await api.testModel();
    expect(recorded[6].url).toBe("/api/settings/model/test");
  });

  test("fact wrappers", async () => {
    await api.bulkDecide([1, 2], "accept");
    expect(recorded[0].url).toBe("/api/facts/bulk");
    expect(bodyOf()).toEqual({ ids: [1, 2], action: "accept" });

    await api.patchFact(3, { value: "新值", status: "pending" });
    expect(recorded[1].url).toBe("/api/facts/3");
    expect(recorded[1].init?.method).toBe("PATCH");
    expect(bodyOf(1)).toEqual({ value: "新值", status: "pending" });

    await api.deleteFact(3);
    expect(recorded[2].url).toBe("/api/facts/3");
    expect(recorded[2].init?.method).toBe("DELETE");

    await api.restoreFact(3);
    expect(recorded[3].init?.method).toBe("PATCH");
    expect(bodyOf(3)).toEqual({ status: "active" });
  });

  test("demo and contact maintenance wrappers", async () => {
    await api.seedDemo();
    expect(recorded[0].url).toBe("/api/demo/seed");
    await api.removeDemo();
    expect(recorded[1].init?.method).toBe("DELETE");

    await api.archiveContact(4, true);
    expect(recorded[2].url).toBe("/api/contacts/4");
    expect(bodyOf(2)).toEqual({ archived: 1 });

    await api.setTier(4, "service");
    expect(bodyOf(3)).toEqual({ tier: "service" });

    await api.deleteContact(4);
    expect(recorded[4].url).toBe("/api/contacts/4?purge=true");
    await api.deleteContact(4, false);
    expect(recorded[5].url).toBe("/api/contacts/4?purge=false");

    await api.saveContactTags(4, { primary_name: "新名字", tags: ["a"], relation: "client" });
    expect(recorded[6].url).toBe("/api/contacts/4");
    expect(bodyOf(6)).toEqual({ primary_name: "新名字", tags: ["a"], relation: "client" });

    await api.snoozeContact(4, 7);
    expect(recorded[7].url).toBe("/api/contacts/4/snooze");
    expect(bodyOf(7)).toEqual({ days: 7 });

    await api.setRelationBulk([1], "family");
    expect(bodyOf(8)).toEqual({ ids: [1], relation: "family" });

    await api.starBulk([1, 2]);
    expect(bodyOf(9)).toEqual({ ids: [1, 2], starred: true });

    await api.starBulk([1], false);
    expect(bodyOf(10)).toEqual({ ids: [1], starred: false });
  });

  test("uploadImport posts the raw file with an encoded name", async () => {
    const file = new File(["hello"], "聊天 记录.csv", { type: "text/csv" });
    await expect(api.uploadImport(file)).resolves.toEqual({ ok: true });
    expect(recorded[0].url).toBe(`/api/import/upload?name=${encodeURIComponent("聊天 记录.csv")}`);
    expect(recorded[0].init?.method).toBe("POST");
    expect(recorded[0].init?.body).toBe(file);
    expect((recorded[0].init?.headers as Record<string, string>)["Content-Type"]).toBe(
      "application/octet-stream"
    );
  });
});

describe("error handling", () => {
  test("surfaces JSON detail", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(400, '{"detail":"联系人不存在：9"}')));
    await expect(api.getContact(9)).rejects.toThrow("联系人不存在：9");
  });

  test("treats a bare 500 body as a friendly message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(500, "Internal Server Error")));
    await expect(api.getContact(9)).rejects.toThrow("服务暂时出了点问题，请稍后重试");
  });

  test("HTML error pages become a status-based message", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(502, "<html>Bad Gateway</html>")));
    await expect(api.getContact(9)).rejects.toThrow("请求失败（HTTP 502）");
  });

  test("empty body falls back to status", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(409, "   ")));
    await expect(api.getContact(9)).rejects.toThrow("请求失败（HTTP 409）");
  });

  test("plain-text bodies are surfaced as-is", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(400, "boom")));
    await expect(api.getContact(9)).rejects.toThrow("boom");
  });

  test("JSON without a string detail falls back to raw text", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(400, '{"detail":42}')));
    await expect(api.getContact(9)).rejects.toThrow('{"detail":42}');
  });

  test("uploadImport rejects with the server detail", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(413, '{"detail":"文件太大"}')));
    await expect(api.uploadImport(new File(["x"], "a.csv"))).rejects.toThrow("文件太大");
  });

  test("restoreArchive rejects with the server detail", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(400, '{"detail":"不是有效的备份 zip"}')));
    await expect(api.restoreArchive(new File(["x"], "a.zip"))).rejects.toThrow("不是有效的备份 zip");
  });

  test("restoreArchive returns the backup name on success", async () => {
    const fetchMock = vi.fn(async () => okJson({ ok: true, backup: "restore-1.db" }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(api.restoreArchive(new File(["x"], "a.zip"))).resolves.toEqual({
      ok: true,
      backup: "restore-1.db",
    });
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/zip");
    expect(init.method).toBe("POST");
  });
});

describe("exportArchive", () => {
  beforeEach(() => {
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: vi.fn(() => "blob:mock"),
      revokeObjectURL: vi.fn(),
    });
    vi.spyOn(window, "setTimeout").mockImplementation((handler: TimerHandler) => {
      if (typeof handler === "function") handler();
      return 1 as unknown as number;
    });
  });

  test("downloads using the server-provided filename", async () => {
    const clicked: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download);
    });
    const headers = new Headers({
      "Content-Disposition": 'attachment; filename="contactvault-20240101-1200.zip"',
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        headers,
        blob: async () => new Blob(["zip"]),
      } as unknown as Response))
    );

    await expect(api.exportArchive()).resolves.toBe("contactvault-20240101-1200.zip");
    expect(clicked).toEqual(["contactvault-20240101-1200.zip"]);
  });

  test("falls back to a default filename without a header", async () => {
    const clicked: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      clicked.push(this.download);
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        headers: new Headers(),
        blob: async () => new Blob(["zip"]),
      } as unknown as Response))
    );

    await expect(api.exportArchive()).resolves.toBe("contactvault.zip");
    expect(clicked).toEqual(["contactvault.zip"]);
  });

  test("rejects and skips the download when the export fails", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => failResponse(400, '{"detail":"还没有任何数据可以导出"}')));
    await expect(api.exportArchive()).rejects.toThrow("还没有任何数据可以导出");
  });
});