import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App.tsx";

// 本机崩溃日志：把未捕获异常写进数据目录的 crash.log（不含聊天内容）。
// 每次页面加载最多上报 3 条，且失败静默，不影响主流程。
let reported = 0;

function report(message: string, stack?: string) {
  if (reported >= 3) return;
  reported += 1;
  void fetch("/api/diagnostics/client-error", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, stack: stack ?? "", url: location.href }),
  }).catch(() => undefined);
}

window.addEventListener("error", (event) => {
  report(event.message || "unknown error", event.error instanceof Error ? event.error.stack : undefined);
});

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  const message = reason instanceof Error ? reason.message : String(reason);
  report(`unhandledrejection: ${message}`, reason instanceof Error ? reason.stack : undefined);
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);