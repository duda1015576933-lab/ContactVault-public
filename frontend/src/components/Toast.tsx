import { useEffect } from "react";
import { Icon } from "./Icon";

interface ToastProps {
  message: string;
  tone?: "ok" | "error";
  onDone: () => void;
}

export function Toast({ message, tone = "ok", onDone }: ToastProps) {
  useEffect(() => {
    const timer = window.setTimeout(onDone, 4200);
    return () => window.clearTimeout(timer);
  }, [message, onDone]);

  return (
    <div
      className={`toast${tone === "error" ? " toast--error" : ""}`}
      role={tone === "error" ? "alert" : "status"}
    >
      <Icon name={tone === "error" ? "alert" : "check"} size={16} />
      <span>{message}</span>
    </div>
  );
}