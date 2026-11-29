import { useCallback, useEffect, useState, type MouseEvent as ReactMouseEvent } from "react";
import { HashRouter, Link, NavLink, Navigate, Route, Routes } from "react-router-dom";
import { ackDisclaimer, exportArchive, getLockStatus, getMeta, lockApp, revokeWechatRiskAck, type LockStatus } from "./api";
import { DisclaimerDialog } from "./components/DisclaimerDialog";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { Icon } from "./components/Icon";
import { LockScreen } from "./components/LockScreen";
import { Toast } from "./components/Toast";
import { useTheme } from "./hooks/useTheme";
import BatchPage from "./pages/BatchPage";
import ContactPage from "./pages/ContactPage";
import ContactsPage from "./pages/ContactsPage";
import ImportPage from "./pages/ImportPage";
import SearchPage from "./pages/SearchPage";
import PickPage from "./pages/PickPage";
import SettingsPage from "./pages/SettingsPage";
import TodayPage from "./pages/TodayPage";

// 同意内容已随「双同意」变更，旧 v1 同意不得沿用，因此键版本升级到 v2。
const ACK_KEY = "cv.disclaimer.v2";
// 本机微信库直读风险是独立同意项，单独一个本地键。
const RISK_KEY = "cv.wechat.risk.v1";

function navClass({ isActive }: { isActive: boolean }) {
  return isActive ? "active" : undefined;
}

function NotFound() {
  return (
    <section className="notfound">
      <p className="page-header__eyebrow">404</p>
      <h1 className="page-header__title">这页不存在</h1>
      <p className="page-header__lede">地址可能写错了，或者这个页面已经被移走。</p>
      <div className="btn-row">
        <Link className="btn btn-primary" to="/">
          回到今日
        </Link>
        <Link className="btn" to="/contacts">
          翻联系人
        </Link>
      </div>
    </section>
  );
}

function safeRead(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeWrite(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* 忽略存储失败 */
  }
}

function safeRemove(key: string) {
  try {
    localStorage.removeItem(key);
  } catch {
    /* 忽略存储失败 */
  }
}

interface ToastState {
  id: number;
  message: string;
  tone: "ok" | "error";
}

function useIsMobile() {
  const [mobile, setMobile] = useState(
    () =>
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(max-width: 900px)").matches
  );
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const mq = window.matchMedia("(max-width: 900px)");
    const onChange = () => setMobile(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return mobile;
}

export default function App() {
  const { theme, toggle } = useTheme();
  const isMobile = useIsMobile();
  const [ackOpen, setAckOpen] = useState(false);
  const [backendReady, setBackendReady] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [lock, setLock] = useState<LockStatus | null | undefined>(undefined);

  const showToast = useCallback((message: string, tone: "ok" | "error" = "ok") => {
    setToast({ id: Date.now(), message, tone });
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  const acceptAck = useCallback((opts: { wechatRisk: boolean }) => {
    setAckOpen(false);
    safeWrite(ACK_KEY, "1");
    // 通用隐私/使用须知始终上报；直读风险只在用户勾选后单独上报一次。
    ackDisclaimer("disclaimer").catch(() => {
      /* 旧版服务没有该接口时，本地记住即可 */
    });
    if (opts.wechatRisk) {
      safeWrite(RISK_KEY, "1");
      ackDisclaimer("wechat_risk").catch(() => {
        /* 同上：本地已记住，不阻断使用 */
      });
    } else {
      // 改选「仅使用文件导入」：必须同时撤销本地与后端的直读风险同意，
      // 否则曾勾选过的用户仍会看到已解锁的「微信目录」入口。
      safeRemove(RISK_KEY);
      revokeWechatRiskAck().catch(() => {
        /* 旧版服务没有该接口时，本地撤销已足够锁住入口 */
      });
    }
  }, []);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (!window.location.hash.startsWith("#/search")) {
          window.location.hash = "#/search";
        }
        window.setTimeout(() => {
          document.getElementById("search-q")?.focus();
        }, 120);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    function openDisclaimer() {
      setAckOpen(true);
    }
    window.addEventListener("cv:disclaimer", openDisclaimer as EventListener);
    return () => window.removeEventListener("cv:disclaimer", openDisclaimer as EventListener);
  }, []);

  useEffect(() => {
    let alive = true;
    const refresh = () => {
      getLockStatus()
        .then((data) => {
          if (alive) setLock(data);
        })
        .catch(() => {
          if (alive) setLock(null);
        });
    };
    refresh();
    const timer = window.setInterval(refresh, 20_000);
    const onChange = () => refresh();
    window.addEventListener("cv:locked", onChange);
    window.addEventListener("cv:lock-changed", onChange);
    return () => {
      alive = false;
      window.clearInterval(timer);
      window.removeEventListener("cv:locked", onChange);
      window.removeEventListener("cv:lock-changed", onChange);
    };
  }, []);

  useEffect(() => {
    let alive = true;
    let probe: number | undefined;
    let fallback: number | undefined;
    const localAck = safeRead(ACK_KEY) === "1";

    // 稍后再探测后端能力，避免与首屏数据请求同时占用数据库连接。
    probe = window.setTimeout(() => {
      getMeta()
        .then((meta) => {
          if (!alive) return;
          setBackendReady(true);
          // 两路同意各自同步：后端已记住的项直接落到本地，其余交给本地值决定是否弹窗。
          if (meta.disclaimer_acked) {
            safeWrite(ACK_KEY, "1");
          } else if (!localAck) {
            setAckOpen(true);
          }
          if (meta.wechat_read_risk_acked) {
            safeWrite(RISK_KEY, "1");
          }
        })
        .catch(() => {
          if (!alive) return;
          setBackendReady(false);
          if (!localAck) {
            fallback = window.setTimeout(() => {
              if (alive) setAckOpen(true);
            }, 700);
          }
        });
    }, 500);

    return () => {
      alive = false;
      if (probe) window.clearTimeout(probe);
      if (fallback) window.clearTimeout(fallback);
    };
  }, []);

  const handleExport = useCallback(async () => {
    setExporting(true);
    try {
      const filename = await exportArchive();
      showToast(`档案已导出：${filename}`);
    } catch (error) {
      showToast(error instanceof Error ? error.message : "导出失败，请稍后再试", "error");
    } finally {
      setExporting(false);
    }
  }, [showToast]);

  const handleLockNow = useCallback(async () => {
    try {
      await lockApp();
      setLock((prev) => (prev ? { ...prev, locked: true } : prev));
    } catch (error) {
      showToast(error instanceof Error ? error.message : "锁定失败", "error");
    }
  }, [showToast]);

  function skipToMain(event: ReactMouseEvent<HTMLAnchorElement>) {
    event.preventDefault();
    const main = document.getElementById("main");
    main?.focus();
    main?.scrollIntoView({ block: "start" });
  }

  if (lock === undefined) {
    return <div className="boot-screen" aria-busy="true" />;
  }

  if (lock?.locked) {
    return <LockScreen onUnlocked={() => window.location.reload()} />;
  }

  const tools = (
    <>
      <button type="button" className="tool-btn" onClick={() => setAckOpen(true)}>
        <Icon name="info" size={16} />
        使用须知
      </button>
      {lock?.enabled && (
        <button type="button" className="tool-btn" onClick={handleLockNow}>
          <Icon name="key" size={16} />
          立即锁定
        </button>
      )}
      {backendReady && (
        <button
          type="button"
          className="tool-btn"
          onClick={handleExport}
          disabled={exporting}
        >
          <Icon name="download" size={16} />
          {exporting ? "导出中…" : "导出档案"}
        </button>
      )}
      <button type="button" className="tool-btn" onClick={toggle}>
        <Icon name={theme === "dark" ? "sun" : "moon"} size={16} />
        {theme === "dark" ? "浅色模式" : "深色模式"}
      </button>
    </>
  );

  return (
    <HashRouter>
      <a className="skip-link" href="#main" onClick={skipToMain}>
        跳到主要内容
      </a>

      <div className="shell">
        <aside className="sidebar">
          <div className="brand">
            <div className="brand__mark" aria-hidden="true">
              档
            </div>
            <div className="brand__text">
              <div className="brand__name">人脉档案</div>
              <div className="brand__sub">CONTACT VAULT</div>
            </div>
          </div>

          <nav className="nav" aria-label="主导航">
            <NavLink to="/" end className={navClass}>
              <Icon name="clock" size={18} />
              今日
            </NavLink>
            <NavLink to="/contacts" className={navClass}>
              <Icon name="users" size={18} />
              联系人
            </NavLink>
            <NavLink to="/search" className={navClass}>
              <Icon name="search" size={18} />
              搜索
            </NavLink>
            <NavLink to="/import" className={navClass}>
              <Icon name="import" size={18} />
              导入
            </NavLink>
            <NavLink to="/settings" className={navClass}>
              <Icon name="key" size={18} />
              设置
            </NavLink>
          </nav>

          <div className="sidebar-foot">
            <div className="local-note">
              <Icon name="shield" size={16} />
              <div>
                <strong>数据只存本机</strong>
                「文件」导入官方导出的聊天；「微信目录」直读属高级功能。
              </div>
            </div>
            {!isMobile && <div className="tool-list">{tools}</div>}
            <div className="sidebar-meta">CV · LOCAL · 2026</div>
          </div>
        </aside>

        <main className="main" id="main" tabIndex={-1}>
          <div className="main__inner">
            <ErrorBoundary>
              <Routes>
              <Route path="/" element={<TodayPage />} />
              <Route path="/contacts" element={<ContactsPage />} />
              <Route path="/contacts/pick" element={<PickPage />} />
              <Route path="/contacts/:id" element={<ContactPage />} />
              <Route path="/search" element={<SearchPage />} />
              <Route path="/import" element={<ImportPage />} />
              <Route path="/extract" element={<Navigate to="/contacts/extract" replace />} />
              <Route path="/contacts/extract" element={<BatchPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<NotFound />} />
              </Routes>
            </ErrorBoundary>

            {isMobile && (
              <footer className="app-foot" aria-label="本机工具">
                {tools}
              </footer>
            )}
          </div>
        </main>
      </div>

      <nav className="mobile-tabbar" aria-label="移动端主导航">
        <NavLink to="/" end className={navClass}>
          <Icon name="clock" size={20} />
          <span>今日</span>
        </NavLink>
        <NavLink to="/contacts" className={navClass}>
          <Icon name="users" size={20} />
          <span>联系人</span>
        </NavLink>
        <NavLink to="/search" className={navClass}>
          <Icon name="search" size={20} />
          <span>搜索</span>
        </NavLink>
        <NavLink to="/import" className={navClass}>
          <Icon name="import" size={20} />
          <span>导入</span>
        </NavLink>
        <NavLink to="/settings" className={navClass}>
          <Icon name="key" size={20} />
          <span>设置</span>
        </NavLink>
      </nav>

      <DisclaimerDialog open={ackOpen} onAccept={acceptAck} />
      {toast && (
        <Toast
          key={toast.id}
          message={toast.message}
          tone={toast.tone}
          onDone={dismissToast}
        />
      )}
    </HashRouter>
  );
}