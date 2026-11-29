import { Link } from "react-router-dom";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import {
  addNote,
  cleanupMeFacts,
  commitImport,
  getWechatDirect,
  importWechat,
  lookupContact,
  previewImport,
  scanWechat,
  setWechatDirect,
  transcribeAudio,
  uploadImport,
  type PreviewResult,
} from "../api";
import { Icon } from "../components/Icon";
import { PageHeader } from "../components/PageHeader";

type Tab = "file" | "wechat" | "manual";

const TAB_ORDER: Tab[] = ["file", "wechat", "manual"];

const TABS: { id: Tab; label: string }[] = [
  { id: "file", label: "文件" },
  { id: "wechat", label: "微信目录" },
  { id: "manual", label: "手动记录" },
];

const FIELD_LABELS: Record<string, string> = {
  ts: "时间戳",
  sender: "发送人",
  text: "正文",
  contact: "联系人",
};

// 与 App.tsx 中的 RISK_KEY 保持一致：微信直读风险是独立同意项，未同意时禁用直读入口。
const RISK_KEY = "cv.wechat.risk.v1";

function readRiskAcked(): boolean {
  try {
    return localStorage.getItem(RISK_KEY) === "1";
  } catch {
    return false;
  }
}

function readQuery(): URLSearchParams {
  if (typeof window === "undefined") return new URLSearchParams();
  const hash = window.location.hash || "";
  const at = hash.indexOf("?");
  return new URLSearchParams(at >= 0 ? hash.slice(at + 1) : "");
}

interface PreviewPanelProps {
  preview: PreviewResult;
  mapping: Record<string, string>;
  onMappingChange: (field: string, value: string) => void;
  committing: boolean;
  onCommit: () => void;
}

function PreviewPanel({
  preview,
  mapping,
  onMappingChange,
  committing,
  onCommit,
}: PreviewPanelProps) {
  const fields = ["ts", "sender", "text"] as const;
  const columnOptions = preview.columns?.length ? preview.columns : Object.values(preview.mapping);

  return (
    <div className="preview">
      <div className="preview__top">
        <span className="preview__title">导入预览</span>
        <div className="preview__meta">
          <span>共 {preview.total_rows} 条</span>
          <span>
            来源 <strong>{preview.kind}</strong>
          </span>
        </div>
      </div>

      {preview.warnings.length > 0 && (
        <ul className="warn-list">
          {preview.warnings.map((warning, index) => (
            <li key={`${warning}-${index}`}>
              <Icon name="alert" size={14} />
              {warning}
            </li>
          ))}
        </ul>
      )}

      {Object.keys(mapping).length > 0 && (
        <div className="mapping">
          <span className="preview__title">字段映射</span>
          {fields.map((field) => (
          <div className="mapping__row" key={field}>
            <span className="chip chip--accent">{FIELD_LABELS[field] ?? field}</span>
            <span className="mapping__arrow" aria-hidden="true">
              ←
            </span>
            <select
              aria-label={`${FIELD_LABELS[field] ?? field}对应的列`}
              value={mapping[field] ?? ""}
              onChange={(event) => onMappingChange(field, event.target.value)}
            >
              {columnOptions.map((column) => (
                <option key={column} value={column}>
                  {column}
                </option>
              ))}
            </select>
          </div>
        ))}
        </div>
      )}

      {preview.sample.length > 0 && (
        <div className="sample-wrap">
          <table className="sample-table">
            <caption className="visually-hidden">导入样例，前 5 条</caption>
            <thead>
              <tr>
                <th scope="col">时间</th>
                <th scope="col">发送人</th>
                <th scope="col">内容</th>
              </tr>
            </thead>
            <tbody>
              {preview.sample.slice(0, 5).map((row, index) => (
                <tr key={index}>
                  <td className="td-time">{row.ts.replace("T", " ")}</td>
                  <td>{row.sender}</td>
                  <td>{row.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="btn-row">
        <button
          type="button"
          className="btn btn-primary"
          onClick={onCommit}
          disabled={committing}
        >
          {committing ? "导入中…" : "确认导入"}
        </button>
        <span className="field__hint">重复消息会按时间与正文自动跳过。</span>
      </div>
    </div>
  );
}

export default function ImportPage() {
  const [query] = useState(readQuery);
  const [tab, setTab] = useState<Tab>(() => {
    const wanted = query.get("tab");
    return wanted === "wechat" || wanted === "manual" ? wanted : "file";
  });
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const tabRefs = useRef<Record<Tab, HTMLButtonElement | null>>({
    file: null,
    wechat: null,
    manual: null,
  });

  const [path, setPath] = useState("");
  const [pickedName, setPickedName] = useState("");
  const [uploading, setUploading] = useState(false);
  const [contactName, setContactName] = useState("");
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [duplicate, setDuplicate] = useState<{ contact_id: number } | null>(null);

  const [wxRoot, setWxRoot] = useState("");
  const [wxAccounts, setWxAccounts] = useState<{ version: string; account_dir: string }[]>([]);
  const [wxKey, setWxKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [wxAccount, setWxAccount] = useState("");
  const [scanning, setScanning] = useState(false);
  const [importingWx, setImportingWx] = useState(false);
  const [repairSender, setRepairSender] = useState(false);
  const [cleaning, setCleaning] = useState(false);

  const [noteName, setNoteName] = useState(() => query.get("name") ?? "");
  const [noteText, setNoteText] = useState("");
  const [savingNote, setSavingNote] = useState(false);
  const [audioPath, setAudioPath] = useState("");
  const [transcribing, setTranscribing] = useState(false);

  function runTranscribe() {
    setError("");
    setTranscribing(true);
    transcribeAudio(audioPath.trim())
      .then((data) => {
        setNoteText((prev) => (prev ? `${prev}\n${data.text}` : data.text));
      })
      .catch((err: Error) => setError(err.message || "转写失败"))
      .finally(() => setTranscribing(false));
  }
  const presetName = query.get("name") ?? "";
  // 服务端开关：直读默认关闭（合规评估 §3），必须在导入页显式开启后才可用。
  const [direct, setDirect] = useState<boolean | null>(null);

  useEffect(() => {
    let alive = true;
    getWechatDirect()
      .then((data) => {
        if (alive) setDirect(data.enabled);
      })
      .catch(() => {
        if (alive) setDirect(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  // 每次渲染都读一次本地同意状态：用户在须知里勾选后，本页无需刷新即可解锁直读。
  const riskAcked = readRiskAcked();
  const canUseWechat = riskAcked && direct === true;
  // 未同意时即使 URL 指定了 wechat 也退回文件入口，避免绕过禁用。
  const activeTab: Tab = tab === "wechat" && !canUseWechat ? "file" : tab;

  function enableDirect() {
    setWechatDirect(true, true)
      .then((data) => {
        setDirect(data.enabled);
        setError("");
      })
      .catch((err: Error) => setError(err.message || "开启微信直读失败"));
  }

  function selectTab(next: Tab) {
    if (next === "wechat" && !canUseWechat) return;
    setTab(next);
    setError("");
    setResult("");
  }

  function handleTabKey(event: ReactKeyboardEvent<HTMLButtonElement>, current: Tab) {
    const index = TAB_ORDER.indexOf(current);
    let next: Tab | null = null;
    if (event.key === "ArrowRight") next = TAB_ORDER[(index + 1) % TAB_ORDER.length];
    if (event.key === "ArrowLeft") next = TAB_ORDER[(index + TAB_ORDER.length - 1) % TAB_ORDER.length];
    if (event.key === "Home") next = TAB_ORDER[0];
    if (event.key === "End") next = TAB_ORDER[TAB_ORDER.length - 1];
    if (!next) return;
    event.preventDefault();
    // 未同意直读风险时跳过被禁用的「微信目录」，否则焦点会落在 disabled 按钮上卡住。
    if (next === "wechat" && !canUseWechat) {
      next = event.key === "ArrowLeft" ? TAB_ORDER[0] : TAB_ORDER[TAB_ORDER.length - 1];
    }
    selectTab(next);
    tabRefs.current[next]?.focus();
  }


  function downloadTemplate() {
    const csv = "\ufeff时间,发送人,内容\n2026-01-01 10:00:00,对方,示例：周末一起去爬山吗\n";
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "聊天记录模板.csv";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  }

  async function pastePath() {
    try {
      const text = await navigator.clipboard.readText();
      if (!text.trim()) {
        setError("剪贴板里没有路径");
        return;
      }
      setPath(text.trim());
      setError("");
    } catch {
      setError("浏览器不给读剪贴板，请手动粘贴路径");
    }
  }

  async function pickFile(file: File) {
    // 换文件先清空旧状态，避免「预览旧 CSV、选择新文件」的混合状态。
    setPickedName(file.name);
    setPath("");
    setPreview(null);
    setMapping({});
    setDuplicate(null);
    setResult("");
    setContactName("");
    setError("");
    setUploading(true);
    try {
      const data = await uploadImport(file);
      setPath(data.path);
      setContactName(data.stem);
    } catch (err) {
      setPickedName("");
      setError(err instanceof Error ? err.message : "上传失败");
    } finally {
      setUploading(false);
    }
  }

  function runPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = path.trim();
    if (!value) {
      setError("请先填写 csv / txt 文件的完整路径");
      return;
    }
    setError("");
    setResult("");
    setPreview(null);
    setPreviewing(true);
    previewImport(value)
      .then((data) => {
        setPreview(data);
        setMapping(data.mapping);
        setDuplicate(null);
        if (!contactName && data.contact_guess) setContactName(data.contact_guess);
      })
      .catch((err: Error) => {
        setPreview(null);
        setError(err.message || "预览失败");
      })
      .finally(() => setPreviewing(false));
  }

  function submit(mode: "auto" | "merge" | "new") {
    if (!preview) return;
    setError("");
    setCommitting(true);
    commitImport({
      path,
      mapping,
      contact_id: mode === "merge" && duplicate ? duplicate.contact_id : null,
      contact_name: contactName || null,
      new_contact: mode === "new",
    })
      .then((data) => {
        setDuplicate(null);
        setResult(`已导入 ${data.inserted} 条，新建联系人 ${data.created_contact ? 1 : 0} 个`);
      })
      .catch((err: Error) => setError(err.message || "导入失败"))
      .finally(() => setCommitting(false));
  }

  function runCommit() {
    if (!preview) return;
    const name = contactName.trim();
    if (!name) {
      submit("auto");
      return;
    }
    setError("");
    lookupContact(name)
      .then((found) => {
        if (found.exists && found.contact_id !== null) {
          setDuplicate({ contact_id: found.contact_id });
        } else {
          submit("auto");
        }
      })
      .catch(() => submit("auto"));
  }

  function clearPreview() {
    setPreview(null);
    setResult("");
    setError("");
  }

  function runScan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = wxRoot.trim();
    if (!value) {
      setError("请先填写微信数据目录，例如 WeChat Files 或 xwechat_files");
      return;
    }
    setError("");
    setResult("");
    setScanning(true);
    scanWechat(value)
      .then((data) => {
        setWxAccounts(data);
        if (data[0]) setWxAccount(data[0].account_dir);
        if (data.length === 0) setError("这个目录里没有找到可读取的账号，请确认路径是否正确");
      })
      .catch((err: Error) => setError(err.message || "扫描失败"))
      .finally(() => setScanning(false));
  }

  function runCleanup() {
    if (!window.confirm("删除引用「我」说的话的事实？此操作不可撤销。")) return;
    setCleaning(true);
    cleanupMeFacts()
      .then((data) => setResult(`已清理 ${data.deleted} 条由「我」产生的事实。`))
      .catch((err: Error) => setError(err.message || "清理失败"))
      .finally(() => setCleaning(false));
  }

  function runWechatImport() {
    setError("");
    setImportingWx(true);
    importWechat({
      account_dir: wxAccount,
      key_hex: wxKey.trim() || null,
      repair_sender: repairSender,
    })
      .then((data) => setResult(`微信导入：新增 ${data.messages} 条，跳过 ${data.skipped} 条`))
      .catch((err: Error) => setError(err.message || "微信导入失败"))
      .finally(() => setImportingWx(false));
  }

  function runNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!noteText.trim()) {
      setError("先写点什么，再保存");
      return;
    }
    setError("");
    setSavingNote(true);
    addNote({
      contact_id: null,
      contact_name: noteName.trim() || null,
      text: noteText.trim(),
    })
      .then(() => {
        setResult("记录已保存");
        setNoteText("");
      })
      .catch((err: Error) => setError(err.message || "保存失败"))
      .finally(() => setSavingNote(false));
  }

  return (
    <section>
      <PageHeader
        eyebrow="进料 · 归档"
        title="导入"
        lede="三条入口：导出的聊天文件、微信数据目录，或者随手记一笔。"
      />

      <div className="tabs" role="tablist" aria-label="导入方式">
        {TABS.map((item) => {
          // 未同意直读风险时，「微信目录」入口整体禁用（键盘/点击都进不去）
          const locked = item.id === "wechat" && !canUseWechat;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              id={`tab-${item.id}`}
              aria-selected={activeTab === item.id}
              aria-controls={`panel-${item.id}`}
              aria-disabled={locked || undefined}
              disabled={locked}
              tabIndex={activeTab === item.id ? 0 : -1}
              className="tab"
              ref={(element) => {
                tabRefs.current[item.id] = element;
              }}
              onClick={() => selectTab(item.id)}
              onKeyDown={(event) => handleTabKey(event, item.id)}
            >
              {item.label}
            </button>
          );
        })}
      </div>

      {!canUseWechat && (
        <p className="field__hint" role="note">
          {!riskAcked
            ? "需先在首次使用须知中确认「本机微信库读取风险」；当前仅可使用文件导入。"
            : "微信直读默认关闭；请先开启直读并确认风险，当前仅可使用文件导入。"}
          {riskAcked && (
            <button type="button" className="btn btn-quiet" onClick={enableDirect}>
              开启微信直读
            </button>
          )}
        </p>
      )}

      {activeTab === "file" && (
        <form
          className="panel"
          role="tabpanel"
          id="panel-file"
          aria-labelledby="tab-file"
          onSubmit={runPreview}
          noValidate
        >
          <div className="panel__head">
            <div>
              <h2 className="panel__title">从文件导入</h2>
              <p className="panel__desc">
                支持 csv 与 txt。先预览条数和字段映射，确认无误再入库。
              </p>
            </div>
            <span className="chip-muted">支持 CSV / TXT</span>
          </div>

          <div className="panel-row">
            <div className="field">
              <label className="field__label" htmlFor="contact-name">
                联系人
              </label>
              <input
                id="contact-name"
                value={contactName}
                onChange={(event) => setContactName(event.target.value)}
                placeholder="默认用原始文件名，可改"
                autoComplete="off"
              />
              <span className="field__hint">
                {pickedName ? `本次文件：${pickedName}` : "预览后仍可修改；导入后也能在详情页改姓名。"}
              </span>
            </div>
          </div>

          <label
            className="dropzone"
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              const file = event.dataTransfer.files?.[0];
              if (file) pickFile(file);
            }}
          >
            <input
              type="file"
              accept=".csv,.txt"
              className="visually-hidden"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) pickFile(file);
              }}
            />
            <Icon name="file" size={18} />
            <span>
              {uploading
                ? "上传中…"
                : pickedName
                  ? `已选择：${pickedName}`
                  : "把 csv / txt 拖到这里，或点击选择文件"}
            </span>
            <span className="dropzone__hint">
              文件会先复制到本机临时目录（不离开这台电脑），导入完成后可在设置里打开目录清理。
              自动识别 UTF-8 / GBK 编码。
            </span>
          </label>

          <details className="advanced-path">
            <summary>用绝对路径导入（高级）</summary>
            <div className="field">
              <label className="field__label" htmlFor="file-path">
                文件路径
              </label>
              <input
                id="file-path"
                value={path}
                onChange={(event) => setPath(event.target.value)}
                placeholder="C:\路径\聊天记录.csv"
                autoComplete="off"
                spellCheck={false}
              />
              <div className="btn-row btn-row--tight">
                <button type="button" className="btn btn-quiet" onClick={pastePath}>
                  粘贴路径
                </button>
                <button type="button" className="btn btn-quiet" onClick={downloadTemplate}>
                  下载 CSV 模板
                </button>
              </div>
            </div>
          </details>

          <div className="btn-row">
            <button
              type="submit"
              className={preview ? "btn" : "btn btn-primary"}
              disabled={previewing || !path.trim()}
            >
              <Icon name="search" size={16} />
              {previewing ? "预览中…" : "预览"}
            </button>
            {preview && (
              <button type="button" className="btn btn-ghost" onClick={clearPreview}>
                取消预览
              </button>
            )}
          </div>

          {error && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {error}
            </p>
          )}

          {preview && (
            <PreviewPanel
              preview={preview}
              mapping={mapping}
              onMappingChange={(field, value) =>
                setMapping((prev) => ({ ...prev, [field]: value }))
              }
              committing={committing}
              onCommit={runCommit}
            />
          )}

          {duplicate && (
            <div className="notice" role="alertdialog" aria-label="同名联系人处理">
              <div>已存在同名联系人「{contactName}」，这次记录归给谁？</div>
              <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                <button type="button" className="btn" onClick={() => submit("merge")}>
                  归入现有联系人
                </button>
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={() => submit("new")}
                >
                  新建同名联系人
                </button>
              </div>
            </div>
          )}

          {result && (
            <div className="notice" role="status">
              <Icon name="check" size={16} />
              <div>
                <div>{result}</div>
                <div className="notice__actions">
                  <Link className="btn" to="/contacts/pick">
                    接下来：挑出要维护的人
                  </Link>
                </div>
              </div>
            </div>
          )}
        </form>
      )}

      {activeTab === "wechat" && (
        <form
          className="panel"
          role="tabpanel"
          id="panel-wechat"
          aria-labelledby="tab-wechat"
          onSubmit={runScan}
          noValidate
        >
          <div className="panel__head">
            <div>
              <h2 className="panel__title">读取微信目录</h2>
              <p className="panel__desc">
                扫描本机的 WeChat Files 或 xwechat_files，读取文本消息并增量归档。
              </p>
            </div>
            <span className="chip chip--seal">
              <Icon name="lock" size={13} />
              高级 · 需管理员
            </span>
          </div>

          <div className="notice notice--seal">
            <Icon name="alert" size={17} />
            <div>
              <span className="notice__title">这条路径会读微信自己的数据库</span>
              需要管理员权限：从微信进程内存里读出数据库密钥，解密本机数据库副本，只用于导入聊天文本。
              密钥仅用于打开数据库副本；程序正常结束时会清理临时文件；数据不出本机；但这一步比「导出文件」侵入性更强，对外分发时它属于高级/实验功能。
              取不到密钥时，请以管理员身份重启本应用，或改用「文件」标签导入官方导出的记录。
            </div>
          </div>

          <div className="panel-row">
            <div className="field">
              <label className="field__label" htmlFor="wx-root">
                微信数据目录
              </label>
              <input
                id="wx-root"
                value={wxRoot}
                onChange={(event) => setWxRoot(event.target.value)}
                placeholder="WeChat Files 或 xwechat_files"
                autoComplete="off"
                spellCheck={false}
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor="wx-key">
                密钥
                <span className="field__hint">可留空</span>
              </label>
              <div className="secret-field">
                <input
                  id="wx-key"
                  type={showKey ? "text" : "password"}
                  value={wxKey}
                  onChange={(event) => setWxKey(event.target.value)}
                  placeholder="自动从微信进程读取"
                  autoComplete="off"
                  spellCheck={false}
                />
                <button
                  type="button"
                  className="secret-toggle"
                  onClick={() => setShowKey((value) => !value)}
                  aria-pressed={showKey}
                  aria-label={showKey ? "隐藏密钥" : "显示密钥"}
                >
                  <Icon name={showKey ? "eye-off" : "eye"} size={14} />
                  {showKey ? "隐藏" : "显示"}
                </button>
              </div>
            </div>
          </div>

          <div className="btn-row">
            <button
              type="submit"
              className={wxAccounts.length > 0 ? "btn" : "btn btn-primary"}
              disabled={scanning}
            >
              <Icon name="folder" size={16} />
              {scanning ? "扫描中…" : "扫描账号"}
            </button>
          </div>

          {error && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {error}
            </p>
          )}

          {wxAccounts.length > 0 && (
            <>
              <div className="field">
                <label className="field__label" htmlFor="wx-account">
                  账号
                </label>
                <select
                  id="wx-account"
                  value={wxAccount}
                  onChange={(event) => setWxAccount(event.target.value)}
                >
                  {wxAccounts.map((account) => (
                    <option key={account.account_dir} value={account.account_dir}>
                      {account.version} · {account.account_dir}
                    </option>
                  ))}
                </select>
              </div>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn-primary"
                  onClick={runWechatImport}
                  disabled={!wxAccount || importingWx}
                >
                  {importingWx ? "导入中…" : "开始导入"}
                </button>
              </div>
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={repairSender}
                  onChange={(event) => setRepairSender(event.target.checked)}
                />
                <span>
                  重扫全部历史并修复发送人方向
                  <small>旧版本把双方都存成了「对方」，勾选后会重新解密并回填方向，耗时较长。</small>
                </span>
              </label>
            </>
          )}

          {result && (
            <div className="notice" role="status">
              <Icon name="check" size={16} />
              <div>
                <div>{result}</div>
                <div className="notice__actions">
                  <Link className="btn" to="/contacts/pick">
                    接下来：挑出要维护的人
                  </Link>
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={runCleanup}
                    disabled={cleaning}
                  >
                    {cleaning ? "清理中…" : "清理「我」产生的事实"}
                  </button>
                </div>
              </div>
            </div>
          )}
        </form>
      )}

      {activeTab === "manual" && (
        <form
          className="panel"
          role="tabpanel"
          id="panel-manual"
          aria-labelledby="tab-manual"
          onSubmit={runNote}
          noValidate
        >
          <div className="panel__head">
            <div>
              <h2 className="panel__title">手动记一笔</h2>
              <p className="panel__desc">
                见完面、通完电话，趁记得住的时候把关键细节写下来。
              </p>
            </div>
            {presetName && <span className="chip chip--accent">来自 {presetName} 的档案</span>}
          </div>

          <div className="field">
            <label className="field__label" htmlFor="note-name">
              联系人
            </label>
            <input
              id="note-name"
              value={noteName}
              onChange={(event) => setNoteName(event.target.value)}
              placeholder="姓名或别名"
              autoComplete="off"
            />
          </div>

          <div className="field">
            <label className="field__label" htmlFor="note-text">
              记录内容
            </label>
            <textarea
              id="note-text"
              value={noteText}
              onChange={(event) => setNoteText(event.target.value)}
              placeholder="例如：周六一起爬山，提到下个月要换工作，孩子今年上小学。"
            />
            <span className="char-count">{noteText.length} 字</span>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 8 }}>
              <input
                id="audio-path"
                aria-label="录音文件路径"
                placeholder="也可填录音路径（wav / mp3 / m4a），自动转写成文字"
                value={audioPath}
                onChange={(event) => setAudioPath(event.target.value)}
                style={{ flex: 1, minWidth: 240 }}
              />
              <button
                type="button"
                className="btn"
                onClick={runTranscribe}
                disabled={transcribing || !audioPath.trim()}
              >
                {transcribing ? "转写中…" : "转写录音"}
              </button>
            </div>
          </div>

          <div className="btn-row">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={savingNote || !noteText.trim()}
            >
              <Icon name="note" size={16} />
              {savingNote ? "保存中…" : "保存记录"}
            </button>
          </div>

          {error && (
            <p className="alert" role="alert">
              <Icon name="alert" size={16} />
              {error}
            </p>
          )}

          {result && (
            <div className="notice" role="status">
              <Icon name="check" size={16} />
              <div>
                <div>{result}</div>
                <div className="notice__actions">
                  <Link className="btn" to="/contacts/pick">
                    接下来：挑出要维护的人
                  </Link>
                </div>
              </div>
            </div>
          )}
        </form>
      )}
    </section>
  );
}