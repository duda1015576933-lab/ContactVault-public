import { useState, type FormEvent } from "react";
import { unlockApp } from "../api";
import { Icon } from "./Icon";

interface Props {
  onUnlocked: () => void;
}

export function LockScreen({ onUnlocked }: Props) {
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pin.length < 4) {
      setError("PIN 至少 4 位数字");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await unlockApp(pin);
      setPin("");
      onUnlocked();
    } catch (err) {
      setError(err instanceof Error ? err.message : "解锁失败");
      setPin("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="lock-screen"
      role="dialog"
      aria-modal="true"
      aria-labelledby="lock-title"
    >
      <div className="lock-card">
        <div className="lock-mark" aria-hidden="true">
          档
        </div>
        <p className="page-header__eyebrow">CONTACT VAULT · 已锁定</p>
        <h1 className="lock-title" id="lock-title">
          输入 PIN 继续
        </h1>
        <p className="lock-hint">
          数据仍在本机。解锁后才能查看联系人、聊天原文与画像。
        </p>
        <form className="lock-form" onSubmit={submit}>
          <label className="visually-hidden" htmlFor="lock-pin">
            PIN
          </label>
          <input
            id="lock-pin"
            className="lock-pin"
            type="password"
            inputMode="numeric"
            autoComplete="current-password"
            pattern="[0-9]*"
            maxLength={8}
            value={pin}
            onChange={(event) => {
              setPin(event.target.value.replace(/\D/g, ""));
              setError("");
            }}
            autoFocus
            disabled={busy}
            aria-describedby="lock-feedback"
          />
          <p className="field__error" id="lock-feedback" role="alert">
            {error}
          </p>
          <button
            type="submit"
            className="btn btn-primary lock-submit"
            disabled={busy || pin.length < 4}
          >
            <Icon name="key" size={16} />
            {busy ? "解锁中…" : "解锁"}
          </button>
        </form>
        <p className="lock-foot">
          忘记 PIN？关闭程序后运行 scripts/reset-lock.py
          重置（需要本机文件访问权限）。
        </p>
      </div>
    </div>
  );
}