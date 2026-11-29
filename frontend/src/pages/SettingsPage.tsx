import { useEffect, useMemo, useState, type ChangeEvent, type FormEvent } from "react";
import {
  disableLock,
  exportArchive,
  getDataPath,
  getDataStats,
  getLockStatus,
  getModelConfig,
  getPreferences,
  lockApp,
  openDataFolder,
  resetArchive,
  restoreArchive,
  saveModelConfig,
  savePreferences,
  setupLock,
  testModel,
  type DataStats,
  type LockStatus,
  type ModelConfig,
  type Preferences,
} from "../api";
import { Icon } from "../components/Icon";
import { PageHeader } from "../components/PageHeader";
import { useTheme } from "../hooks/useTheme";

type Kind = "ollama" | "cloud";

interface Status {
  tone: "ok" | "error";
  text: string;
}

export default function SettingsPage() {
  const { theme, toggle } = useTheme();
  const [config, setConfig] = useState<ModelConfig | null>(null);
  const [kind, setKind] = useState<Kind>("ollama");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [ollamaModel, setOllamaModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  const [dataPath, setDataPath] = useState("");
  const [dataPathDisplay, setDataPathDisplay] = useState("");
  const [stats, setStats] = useState<DataStats | null>(null);
  const [prefs, setPrefs] = useState<Preferences | null>(null);
  const [prefsSaved, setPrefsSaved] = useState(false);
  const [resetConfirm, setResetConfirm] = useState("");
  const [resetting, setResetting] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [restoreConfirm, setRestoreConfirm] = useState("");
  const [lockStatus, setLockStatus] = useState<LockStatus | null>(null);
  const [lockPin, setLockPin] = useState("");
  const [lockTimeout, setLockTimeout] = useState(5);
  const [disablePin, setDisablePin] = useState("");
  const [lockBusy, setLockBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let alive = true;
    getModelConfig()
      .then((data) => {
        if (!alive) return;
        setConfig(data);
        setKind(data.kind);
        setBaseUrl(data.base_url);
        setModel(data.model);
        setOllamaModel(data.ollama_model);
      })
      .catch((err: Error) => {
        if (alive) setError(err.message || "读取设置失败");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    getDataPath()
      .then((data) => {
        if (!alive) return;
        setDataPath(data.path);
        setDataPathDisplay(data.display || data.path);
      })
      .catch(() => undefined);
    getDataStats()
      .then((data) => {
        if (alive) setStats(data);
      })
      .catch(() => undefined);
    getPreferences()
      .then((data) => {
        if (alive) setPrefs(data);
      })
      .catch(() => undefined);
    getLockStatus()
      .then((data) => {
        if (alive) setLockStatus(data);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const presetValue = useMemo(() => {
    const hit = (config?.presets ?? []).find(
      (item) => item.base_url === baseUrl && item.model === model
    );
    return hit ? `${hit.base_url}|${hit.model}` : "";
  }, [baseUrl, config, model]);

  const dirty = useMemo(() => {
    if (!config) return false;
    return (
      kind !== config.kind ||
      baseUrl.trim() !== config.base_url ||
      model.trim() !== config.model ||
      ollamaModel.trim() !== config.ollama_model ||
      apiKey.trim().length > 0
    );
  }, [apiKey, baseUrl, config, kind, model, ollamaModel]);

  function applyPreset(value: string) {
    if (!value) return;
    const [nextBase, nextModel] = value.split("|");
    setBaseUrl(nextBase);
    setModel(nextModel);
  }

  function validate(): boolean {
    if (kind === "cloud") {
      if (!baseUrl.trim()) {
        setError("接口地址不能为空，例如 https://api.deepseek.com/v1");
        return false;
      }
      if (!model.trim()) {
        setError("模型名不能为空，例如 deepseek-chat");
        return false;
      }
      if (!config?.has_key && !apiKey.trim()) {
        setError("还没填 API Key，测试和抽取都用不了");
        return false;
      }
    }
    return true;
  }

  async function save(showMessage = true): Promise<boolean> {
    const payload = {
      kind,
      base_url: baseUrl.trim(),
      model: model.trim(),
      ollama_model: ollamaModel.trim(),
      api_key: apiKey.trim() || undefined,
    };
    const data = await saveModelConfig(payload);
    setConfig(data);
    setApiKey("");
    if (showMessage) {
      setStatus({
        tone: "ok",
        text: kind === "cloud" ? "已保存，建议点一次「保存并测试」" : "已保存，抽取会走本地模型",
      });
    }
    return true;
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setStatus(null);
    if (!validate()) return;
    setSaving(true);
    try {
      await save();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSaving(false);
    }
  }

  async function handleSaveAndTest() {
    setError("");
    setStatus(null);
    if (!validate()) return;
    setSaving(true);
    setTesting(true);
    try {
      await save(false);
      const data = await testModel();
      // 连通成功后重新读一次状态，右上角徽章才会从「未连接」变成「可用」
      getModelConfig()
        .then(setConfig)
        .catch(() => undefined);
      setStatus({
        tone: "ok",
        text: `已保存并连通：${data.provider} · ${data.model || "本地模型"}`,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "连通测试失败");
    } finally {
      setSaving(false);
      setTesting(false);
    }
  }

  async function handleExport() {
    setExporting(true);
    try {
      const filename = await exportArchive();
      setStatus({ tone: "ok", text: `已导出：${filename}` });
    } catch (err) {
      setError(err instanceof Error ? err.message : "导出失败");
    } finally {
      setExporting(false);
    }
  }

  async function handleRestore(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (restoreConfirm.trim() !== "恢复备份") {
      setError("请先在输入框里输入「恢复备份」再选文件");
      return;
    }
    setError("");
    setRestoring(true);
    try {
      const data = await restoreArchive(file);
      setStatus({
        tone: "ok",
        text: `已恢复；恢复前的数据备份在 backups/${data.backup}`,
      });
      setRestoreConfirm("");
      window.setTimeout(() => window.location.reload(), 1600);
    } catch (err) {
      setError(err instanceof Error ? err.message : "恢复失败");
    } finally {
      setRestoring(false);
    }
  }

  async function enableLock() {
    if (!/^\d{4,8}$/.test(lockPin)) {
      setError("PIN 需要 4–8 位数字");
      return;
    }
    setLockBusy(true);
    setError("");
    try {
      const status = await setupLock(lockPin, lockTimeout);
      setLockStatus(status);
      setLockPin("");
      setStatus({ tone: "ok", text: "应用锁已启用，重启后需要 PIN 解锁" });
      window.dispatchEvent(new Event("cv:lock-changed"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "启用应用锁失败");
    } finally {
      setLockBusy(false);
    }
  }

  async function turnOffLock() {
    if (!disablePin) {
      setError("输入当前 PIN 才能关闭应用锁");
      return;
    }
    setLockBusy(true);
    setError("");
    try {
      const status = await disableLock(disablePin);
      setLockStatus(status);
      setDisablePin("");
      setStatus({ tone: "ok", text: "应用锁已关闭" });
      window.dispatchEvent(new Event("cv:lock-changed"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "关闭应用锁失败");
    } finally {
      setLockBusy(false);
    }
  }

  async function lockNow() {
    setLockBusy(true);
    try {
      await lockApp();
      window.dispatchEvent(new Event("cv:locked"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "锁定失败");
      setLockBusy(false);
    }
  }

  function updatePref(key: keyof Preferences, value: number) {
    if (!prefs) return;
    const next = { ...prefs, [key]: value };
    setPrefs(next);
    setPrefsSaved(false);
  }

  async function savePrefs() {
    if (!prefs) return;
    setError("");
    try {
      const data = await savePreferences(prefs);
      setPrefs(data);
      setPrefsSaved(true);
      setStatus({ tone: "ok", text: "偏好已保存，新提醒按新设置计算。" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存偏好失败");
    }
  }

  async function runReset() {
    if (resetConfirm !== "清空全部数据") {
      setError("请输入「清空全部数据」以确认");
      return;
    }
    setResetting(true);
    setError("");
    try {
      await resetArchive(resetConfirm);
      setResetConfirm("");
      setStats(null);
      setStatus({ tone: "ok", text: "档案已清空，模型和偏好设置保留。" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "清空失败");
    } finally {
      setResetting(false);
    }
  }

  return (
    <section>
      <PageHeader
        eyebrow="设置 · 本机"
        title="设置"
        lede="模型、数据与外观都在这一页。数据只存在这台电脑上。"
      />

      {loading && <div className="skeleton skeleton--settings" aria-hidden="true" />}

      {!loading && (
        <>
          <form className="panel settings-section" onSubmit={handleSave} noValidate>
            <div className="panel__head">
              <div>
                <h2 className="panel__title">抽取模型</h2>
                <p className="panel__desc">从聊天里抽要点用哪个模型。</p>
              </div>
              <div className="model-status-group">
                <span className="pill" data-tone={config?.ollama_ready ? "ok" : "warn"}>
                  本地 {config?.ollama_ready ? "可用" : "未连接"}
                </span>
                <span className="pill" data-tone={config?.has_key ? "ok" : "warn"}>
                  云端 {config?.has_key ? "已填 Key" : "未配置"}
                </span>
              </div>
            </div>

            <div className="notice">
              <Icon name="lock" size={16} />
              <div>
                <span className="notice__title">云端只发送待抽取的聊天片段</span>
                本机数据库、通讯录、录音都不会上传；Key 用 Windows DPAPI 加密后存本机。
              </div>
            </div>

            <fieldset className="choice-set">
              <legend className="field__label">模型来源</legend>
              <div className="choice-grid">
                <label className="choice">
                  <input
                    type="radio"
                    name="model-kind"
                    value="ollama"
                    checked={kind === "ollama"}
                    onChange={() => setKind("ollama")}
                  />
                  <span>
                    <span className="choice__title">本地 Ollama</span>
                    <span className="choice__desc">免费、离线，长对话跑得慢。</span>
                  </span>
                </label>
                <label className="choice">
                  <input
                    type="radio"
                    name="model-kind"
                    value="cloud"
                    checked={kind === "cloud"}
                    onChange={() => setKind("cloud")}
                  />
                  <span>
                    <span className="choice__title">云端 API</span>
                    <span className="choice__desc">速度快、质量稳，按量计费。</span>
                  </span>
                </label>
              </div>
            </fieldset>

            {kind === "ollama" && (
              <div className="field">
                <label className="field__label" htmlFor="ollama-model">
                  模型名
                </label>
                <input
                  id="ollama-model"
                  value={ollamaModel}
                  onChange={(event) => setOllamaModel(event.target.value)}
                  placeholder="qwen2.5:7b"
                  list="ollama-models"
                  spellCheck={false}
                  autoComplete="off"
                />
                <datalist id="ollama-models">
                  {(config?.ollama_models ?? []).map((name) => (
                    <option key={name} value={name} />
                  ))}
                </datalist>
                <span className="field__hint">
                  {config?.ollama_models?.length
                    ? "下面是从本机 ollama list 读到的模型，可直接选。"
                    : "本机 Ollama 未连接时手动填写，名称以 ollama list 为准。"}
                </span>
              </div>
            )}

            {kind === "cloud" && (
              <>
                <div className="panel-row">
                  <div className="field">
                    <label className="field__label" htmlFor="preset">
                      常用服务
                    </label>
                    <select
                      id="preset"
                      value={presetValue}
                      onChange={(event) => applyPreset(event.target.value)}
                    >
                      <option value="">自定义</option>
                      {config?.presets.map((item) => (
                        <option key={item.label} value={`${item.base_url}|${item.model}`}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="cloud-model">
                      模型名
                    </label>
                    <input
                      id="cloud-model"
                      value={model}
                      onChange={(event) => setModel(event.target.value)}
                      placeholder="deepseek-chat"
                      spellCheck={false}
                      autoComplete="off"
                    />
                  </div>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="cloud-base">
                    接口地址
                  </label>
                  <input
                    id="cloud-base"
                    value={baseUrl}
                    onChange={(event) => setBaseUrl(event.target.value)}
                    placeholder="https://api.deepseek.com/v1"
                    spellCheck={false}
                    autoComplete="off"
                  />
                  <span className="field__hint">填到 /v1 为止，程序自己接 /chat/completions。</span>
                </div>

                <div className="field">
                  <label className="field__label" htmlFor="cloud-key">
                    API Key
                    <span className="field__hint">
                      {config?.has_key ? "已保存，留空则不修改" : "必填"}
                    </span>
                  </label>
                  <div className="secret-field">
                    <input
                      id="cloud-key"
                      type={showKey ? "text" : "password"}
                      value={apiKey}
                      onChange={(event) => setApiKey(event.target.value)}
                      placeholder={config?.has_key ? "已保存（DPAPI 加密）" : "sk-..."}
                      autoComplete="off"
                      spellCheck={false}
                    />
                    <button
                      type="button"
                      className="secret-toggle"
                      onClick={() => setShowKey((value) => !value)}
                      aria-pressed={showKey}
                      aria-label={showKey ? "隐藏 Key" : "显示 Key"}
                    >
                      {showKey ? "隐藏" : "显示"}
                    </button>
                  </div>
                </div>
              </>
            )}

            {dirty && <p className="meta meta--warn">有未保存修改</p>}

            <div className="btn-row">
              <button type="submit" className="btn" disabled={saving}>
                {saving && !testing ? "保存中…" : "仅保存"}
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setError("");
                  setStatus(null);
                  setTesting(true);
                  testModel()
                    .then((data) => {
                      getModelConfig().then(setConfig).catch(() => undefined);
                      setStatus({
                        tone: "ok",
                        text: `已保存的配置可连通：${data.provider} · ${data.model || "本地模型"}`,
                      });
                    })
                    .catch((err: Error) => setError(err.message || "连通测试失败"))
                    .finally(() => setTesting(false));
                }}
                disabled={testing}
              >
                {testing ? "测试中…" : "测试已保存配置"}
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={handleSaveAndTest}
                disabled={saving || testing}
              >
                保存并测试
              </button>
            </div>

            <div aria-live="polite">
              {error && (
                <p className="alert" role="alert">
                  <Icon name="alert" size={16} />
                  {error}
                </p>
              )}
              {status && (
                <div className="notice" role="status">
                  <Icon name="check" size={16} />
                  <div>{status.text}</div>
                </div>
              )}
            </div>
          </form>

          <section className="panel settings-section" aria-labelledby="settings-data">
            <div className="panel__head">
              <div>
                <h2 className="panel__title" id="settings-data">
                  本机数据
                </h2>
                <p className="panel__desc">
                  {stats
                    ? `${stats.all_contacts ?? stats.contacts - (stats.service ?? 0)} 位联系人` +
                      `（另有服务号 ${stats.service ?? 0} 位、已归档 ${stats.archived ?? 0} 位）` +
                      ` · ${stats.messages.toLocaleString("zh-CN")} 条消息 · ${stats.facts} 条画像`
                    : "正在读取数据概况…"}
                </p>
              </div>
            </div>

            <div className="field">
              <label className="field__label" htmlFor="data-path">
                数据库位置
              </label>
              <div className="secret-field">
                <input id="data-path" value={dataPathDisplay || dataPath} readOnly className="mono" />
                <button
                  type="button"
                  className="secret-toggle"
                  onClick={() => {
                    navigator.clipboard.writeText(dataPath).then(
                      () => {
                        setCopied(true);
                        window.setTimeout(() => setCopied(false), 1500);
                      },
                      () => setCopied(false)
                    );
                  }}
                >
                  {copied ? "已复制" : "复制完整路径"}
                </button>
              </div>
              <span className="field__hint">
                显示时隐去本机用户名，复制才拿到完整路径。卸载不会删除这里的档案；换机前请先导出。
              </span>
            </div>

            <div className="btn-row">
              <button type="button" className="btn btn-quiet" onClick={handleExport} disabled={exporting}>
                <Icon name="download" size={16} />
                {exporting ? "导出中…" : "导出完整档案"}
              </button>
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() =>
                  openDataFolder().catch((err: Error) =>
                    setError(err.message || "打不开数据目录")
                  )
                }
              >
                <Icon name="folder" size={16} />
                打开数据目录
              </button>
            </div>

            <div className="field">
              <label className="field__label" htmlFor="restore-confirm">
                从备份恢复
              </label>
              <span className="field__hint">
                会覆盖当前全部数据，恢复前自动把现有数据存到数据目录的 backups
                文件夹。先输入「恢复备份」，再选择导出的 zip。
              </span>
              <div className="btn-row">
                <input
                  id="restore-confirm"
                  placeholder="输入「恢复备份」"
                  value={restoreConfirm}
                  onChange={(event) => setRestoreConfirm(event.target.value)}
                  autoComplete="off"
                />
                <label
                  className="btn btn-quiet"
                  aria-disabled={restoring}
                >
                  <Icon name="download" size={16} />
                  {restoring ? "恢复中…" : "选择备份 zip"}
                  <input
                    type="file"
                    accept=".zip,application/zip"
                    hidden
                    disabled={restoring || restoreConfirm.trim() !== "恢复备份"}
                    onChange={handleRestore}
                  />
                </label>
              </div>
            </div>

            <div className="danger-zone">
              <p className="field__label">清空档案</p>
              <p className="meta">
                删除全部联系人、消息、画像和任务，保留模型配置与偏好。此操作不可撤销，建议先导出。
              </p>
              <div className="btn-row">
                <input
                  aria-label="输入清空全部数据以确认"
                  placeholder="输入「清空全部数据」"
                  value={resetConfirm}
                  onChange={(event) => setResetConfirm(event.target.value)}
                />
                <button
                  type="button"
                  className="btn btn-quiet is-danger"
                  onClick={runReset}
                  disabled={resetting || resetConfirm !== "清空全部数据"}
                >
                  {resetting ? "清空中…" : "清空档案"}
                </button>
              </div>
            </div>
          </section>

          <section className="panel settings-section" aria-labelledby="settings-prefs" id="preferences">
            <div className="panel__head">
              <div>
                <h2 className="panel__title" id="settings-prefs">
                  提醒偏好
                </h2>
                <p className="panel__desc">
                  这些是全局默认值；单个联系人可以在详情页单独改。
                </p>
              </div>
              {prefsSaved && <span className="pill" data-tone="ok">已保存</span>}
            </div>
            {prefs ? (
              <>
                <div className="panel-row prefs-row">
                  <div className="field">
                    <label className="field__label" htmlFor="pref-cycle">
                      默认跟进周期（天）
                    </label>
                    <input
                      id="pref-cycle"
                      type="number"
                      min={1}
                      max={365}
                      value={prefs.default_cycle_days}
                      onChange={(event) =>
                        updatePref("default_cycle_days", Number(event.target.value))
                      }
                    />
                    <span className="field__hint">新设周期和「已联系」会按这个天数重算提醒。</span>
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="pref-quiet">
                      多久没聊算「很久没聊」（天）
                    </label>
                    <input
                      id="pref-quiet"
                      type="number"
                      min={7}
                      max={730}
                      value={prefs.quiet_days}
                      onChange={(event) => updatePref("quiet_days", Number(event.target.value))}
                    />
                    <span className="field__hint">超过这个天数没消息，会出现在今日页「很久没聊」。</span>
                  </div>
                  <div className="field">
                    <label className="field__label" htmlFor="pref-snooze">
                      「稍后」默认天数
                    </label>
                    <input
                      id="pref-snooze"
                      type="number"
                      min={1}
                      max={365}
                      value={prefs.snooze_days}
                      onChange={(event) => updatePref("snooze_days", Number(event.target.value))}
                    />
                    <span className="field__hint">点「稍后」时默认延后这么多天。</span>
                  </div>
                </div>
                <div className="btn-row">
                  <button type="button" className="btn btn-primary" onClick={savePrefs}>
                    保存偏好
                  </button>
                  <span className="meta">改动只影响之后的提醒，不改已排好的到期日。</span>
                </div>
              </>
            ) : (
              <div className="skeleton" aria-hidden="true" />
            )}
          </section>

          <section className="panel settings-section" aria-labelledby="settings-security">
            <div className="panel__head">
              <div>
                <h2 className="panel__title" id="settings-security">
                  应用锁
                </h2>
                <p className="panel__desc">
                  离开电脑时遮住档案。PIN 只锁界面，数据库本身没有加密。
                </p>
              </div>
            </div>

            {lockStatus?.enabled ? (
              <>
                <p className="meta">
                  已启用 · 连续 {lockStatus.timeout_minutes} 分钟无操作自动锁定 ·
                  重启应用后需要 PIN。
                </p>
                <div className="btn-row">
                  <button
                    type="button"
                    className="btn"
                    onClick={lockNow}
                    disabled={lockBusy}
                  >
                    <Icon name="key" size={16} />
                    立即锁定
                  </button>
                  <input
                    type="password"
                    inputMode="numeric"
                    autoComplete="off"
                    maxLength={8}
                    placeholder="当前 PIN"
                    aria-label="输入当前 PIN 关闭应用锁"
                    value={disablePin}
                    onChange={(event) =>
                      setDisablePin(event.target.value.replace(/\D/g, ""))
                    }
                  />
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={turnOffLock}
                    disabled={lockBusy || disablePin.length < 4}
                  >
                    关闭应用锁
                  </button>
                </div>
              </>
            ) : (
              <div className="field">
                <label className="field__label" htmlFor="new-lock-pin">
                  设置 PIN
                </label>
                <span className="field__hint">
                  4–8 位数字。忘记 PIN 可在本机运行 scripts/reset-lock.py
                  重置，建议同时保留导出的备份。
                </span>
                <div className="btn-row">
                  <input
                    id="new-lock-pin"
                    type="password"
                    inputMode="numeric"
                    autoComplete="new-password"
                    maxLength={8}
                    placeholder="4–8 位数字"
                    value={lockPin}
                    onChange={(event) =>
                      setLockPin(event.target.value.replace(/\D/g, ""))
                    }
                  />
                  <select
                    aria-label="无操作后自动锁定时间"
                    value={lockTimeout}
                    onChange={(event) => setLockTimeout(Number(event.target.value))}
                  >
                    <option value={1}>1 分钟</option>
                    <option value={5}>5 分钟</option>
                    <option value={15}>15 分钟</option>
                    <option value={30}>30 分钟</option>
                  </select>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={enableLock}
                    disabled={lockBusy || lockPin.length < 4}
                  >
                    启用应用锁
                  </button>
                </div>
              </div>
            )}
          </section>

          <section className="panel settings-section" aria-labelledby="settings-look">
            <div className="panel__head">
              <div>
                <h2 className="panel__title" id="settings-look">
                  外观
                </h2>
                <p className="panel__desc">深色模式在暗环境下更省眼。</p>
              </div>
            </div>
            <div className="btn-row">
              <button
                type="button"
                className="btn"
                aria-pressed={theme === "light"}
                onClick={() => {
                  if (theme !== "light") toggle();
                }}
              >
                浅色
              </button>
              <button
                type="button"
                className="btn"
                aria-pressed={theme === "dark"}
                onClick={() => {
                  if (theme !== "dark") toggle();
                }}
              >
                深色
              </button>
            </div>
          </section>

          <section className="panel settings-section" aria-labelledby="settings-about">
            <div className="panel__head">
              <div>
                <h2 className="panel__title" id="settings-about">
                  关于
                </h2>
                <p className="panel__desc">人脉档案 ContactVault 0.2.0 · 本机单机版</p>
              </div>
            </div>
            <ul className="about-list">
              <li>数据只存在本机，模型抽取可完全离线。</li>
              <li>Key 用 Windows DPAPI 加密，随当前用户账户绑定。</li>
              <li>
                「微信目录」直读需要管理员权限，属于高级功能；日常建议用官方客户端导出后从「文件」导入。
              </li>
              <li>导出、删除都由你主动触发，程序不会自动上传。</li>
            </ul>
            <div className="btn-row">
              <button
                type="button"
                className="btn btn-quiet"
                onClick={() => window.dispatchEvent(new Event("cv:disclaimer"))}
              >
                <Icon name="info" size={16} />
                查看使用须知
              </button>
            </div>
          </section>
        </>
      )}
    </section>
  );
}