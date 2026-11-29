/**
 * 前端集成测试用的「假服务端」。
 *
 * 不是 mock 掉 src/api.ts，而是替换全局 fetch，让组件 → api.ts → HTTP → 状态机
 * 这条真实链路完整跑起来；每个用例都能拿到请求日志，并对服务端状态做断言。
 */
import { vi } from "vitest";

export interface ServerRequest {
  method: string;
  path: string;
  query: URLSearchParams;
  body: any;
  init?: RequestInit;
}

export interface ServerReply {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
}

export interface Route {
  method?: string;
  path: RegExp;
  handle: (
    req: ServerRequest,
    state: Record<string, any>
  ) => ServerReply | Promise<ServerReply>;
}

export interface FakeServer {
  requests: ServerRequest[];
  state: Record<string, any>;
  unmatched: string[];
  callsTo: (method: string, pathLike: string) => ServerRequest[];
  restore: () => void;
}

function toResponse(reply: ServerReply): Response {
  const status = reply.status ?? 200;
  const headers = new Map<string, string>();
  for (const [key, value] of Object.entries(reply.headers ?? {})) {
    headers.set(key.toLowerCase(), value);
  }
  const isText = typeof reply.body === "string";
  if (!headers.has("content-type")) {
    headers.set("content-type", isText ? "text/plain; charset=utf-8" : "application/json");
  }
  const raw = isText ? (reply.body as string) : JSON.stringify(reply.body ?? null);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: String(status),
    headers: { get: (name: string) => headers.get(name.toLowerCase()) ?? null },
    text: async () => raw,
    json: async () => JSON.parse(raw),
    blob: async () => new Blob([raw]),
  } as unknown as Response;
}

async function readBody(init?: RequestInit): Promise<any> {
  const body = init?.body;
  if (body === undefined || body === null) return undefined;
  if (typeof body === "string") {
    try {
      return JSON.parse(body);
    } catch {
      return body;
    }
  }
  return body;
}

export function createFakeServer(
  routes: Route[],
  initialState: Record<string, any> = {}
): FakeServer {
  const originalFetch = globalThis.fetch;
  const requests: ServerRequest[] = [];
  const unmatched: string[] = [];
  const state: Record<string, any> = initialState;

  const fakeFetch = vi.fn(async (input: any, init?: RequestInit) => {
    const rawUrl = typeof input === "string" ? input : input?.url ?? String(input);
    const url = new URL(rawUrl, "http://testserver");
    const request: ServerRequest = {
      method: (init?.method ?? "GET").toUpperCase(),
      path: url.pathname,
      query: url.searchParams,
      body: await readBody(init),
      init,
    };
    requests.push(request);

    for (const route of routes) {
      if (route.method && route.method !== request.method) continue;
      if (!route.path.test(request.path)) continue;
      const reply = await route.handle(request, state);
      return toResponse(reply);
    }

    unmatched.push(`${request.method} ${request.path}`);
    return toResponse({
      status: 404,
      body: { detail: `unmatched route: ${request.method} ${request.path}` },
    });
  });

  globalThis.fetch = fakeFetch as unknown as typeof fetch;

  return {
    requests,
    state,
    unmatched,
    callsTo: (method: string, pathLike: string) =>
      requests.filter(
        (req) => req.method === method.toUpperCase() && req.path.startsWith(pathLike)
      ),
    restore: () => {
      globalThis.fetch = originalFetch;
    },
  };
}

/** App 外壳必需的两个接口：锁状态与使用须知。 */
export function shellRoutes(
  lock: { enabled: boolean; locked: boolean; timeout_minutes: number } = {
    enabled: false,
    locked: false,
    timeout_minutes: 5,
  }
): Route[] {
  return [
    { method: "GET", path: /^\/api\/lock\/status$/, handle: () => ({ body: lock }) },
    { method: "GET", path: /^\/api\/meta$/, handle: () => ({ body: { disclaimer_acked: true } }) },
    { method: "POST", path: /^\/api\/disclaimer\/ack$/, handle: () => ({ body: { ok: true } }) },
    // 微信直读默认关闭：导入页挂载时会读一次开关状态，未登记会落到 unmatched。
    { method: "GET", path: /^\/api\/wechat\/direct$/, handle: () => ({ body: { enabled: false } }) },
    { method: "POST", path: /^\/api\/wechat\/direct$/, handle: () => ({ body: { enabled: true } }) },
  ];
}