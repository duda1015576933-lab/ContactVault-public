import { Link } from "react-router-dom";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import {
  uploadAudio,
  uploadImport,
  addNote,
  cleanupMeFacts,
  cancelWechatImportTask,
  commitImport,
  extractNote,
  getModelConfig,
  getWechatDirect,
  getWechatImportTask,
  lookupContact,
  previewImport,
  scanWechat,
  setWechatDirect,
  startWechatImportTask,
  transcribeAudio,
  type PreviewResult,
  type WechatImportTask,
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
  selfSender: string;
  onSelfSenderChange: (value: string) => void;
  splitByContact: boolean;
  onSplitByContactChange: (value: boolean) => void;
  committing: boolean;
  onCommit: () => void;
}

const KNOWN_SELF_FLAGS = new Set(["我", "对方", "me", "them", "self", "0", "1", "true", "false"]);

function PreviewPanel({
  preview,
  mapping,
  onMappingChange,
  selfSender,
  onSelfSenderChange,
  splitByContact,
  onSplitByContactChange,
  committing,
  onCommit,
}: PreviewPanelProps) {
  const fields = ["ts", "sender", "text"] as const;
  const columnOptions = preview.columns?.length ? preview.columns : Object.values(preview.mapping);
  const contactsDetected = preview.contacts_detected ?? [];
  const hasMultiContact = Boolean(mapping.contact) && contactsDetected.length > 1;
  const senders = preview.senders ?? [];
  const showSenderPicker =
    senders.length > 0 && senders.some((name) => !KNOWN_SELF_FLAGS.has(name.toLowerCase()));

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

      {hasMultiContact && (
        <div className="preview__multi" role="region" aria-label="多人会话检测">
          <span className="meta">
            检测到 <strong>{contactsDetected.length}</strong> 位联系人：
            {contactsDetected
              .slice(0, 6)
              .map((item) => `${item.name}(${item.count})`)
              .join("、")}
            {contactsDetected.length > 6 ? "…" : ""}
          </span>
          <label className="extract-mode-toggle" style={{ margin: 0 }}>
            <input
              type="checkbox"
              checked={splitByContact}
              onChange={(event) => onSplitByContactChange(event.target.checked)}
            />
            <span>按联系人列自动拆人导入</span>
          </label>
        </div>
      )}

      {showSenderPicker && (
        <div className="preview__sender-row">
          <label className="field__label" htmlFor="self-sender-select" style={{ margin: 0 }}>
            发送人中哪个是你（可选）
          </label>
          <select
            id="self-sender-select"
            aria-label="发送人中哪个是你"
            value={selfSender}
            onChange={(event) => onSelfSenderChange(event.target.value)}
          >
            <option value="">保持原样</option>
            {senders.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </div>
      )}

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
          {preview.kind === "csv" && columnOptions.length >= 4 && (
            <div className="mapping__row" key="contact">
              <span className="chip">联系人</span>
              <span className="mapping__arrow" aria-hidden="true">
                ←
              </span>
              <select
                aria-label="联系人对应的列"
                value={mapping.contact ?? ""}
                onChange={(event) => onMappingChange("contact", event.target.value)}
              >
                <option value="">不拆分（单一联系人）</option>
                {columnOptions.map((column) => (
                  <option key={column} value={column}>
                    {column}
                  </option>
                ))}
              </select>
            </div>
          )}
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
  const [selfSender, setSelfSender] = useState("");
  const [splitByContact, setSplitByContact] = useState(true);
  const [duplicate, setDuplicate] = useState<{ contact_id: number } | null>(null);
  const [batchFiles, setBatchFiles] = useState<
    { id: string; file: File; status: "pending" | "done" | "error"; note: string }[]
  >([]);
  const [batchRunning, setBatchRunning] = useState(false);

  const [wxRoot, setWxRoot] = useState("");
  const [wxAccounts, setWxAccounts] = useState<{ version: string; account_dir: string }[]>([]);
  const [wxKey, setWxKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [wxAccount, setWxAccount] = useState("");
  const [scanning, setScanning] = useState(false);
  const [importingWx, setImportingWx] = useState(false);
  const [wxTask, setWxTask] = useState<WechatImportTask | null>(null);
  const wxPollRef = useRef<number | null>(null);
  const [repairSender, setRepairSender] = useState(false);
  const [cleaning, setCleaning] = useState(false);

  function stopWxPoll() {
    if (wxPollRef.current !== null) {
      window.clearInterval(wxPollRef.current);
      wxPollRef.current = null;
    }
  }

  useEffect(() => () => stopWxPoll(), []);

  const [noteName, setNoteName] = useState(() => query.get("name") ?? "");
  const [noteText, setNoteText] = useState("");
  const [savingNote, setSavingNote] = useState(false);
  const [savedNote, setSavedNote] = useState<{ event_id: number; contact_id?: number } | null>(
    null
  );
  const [noteExtracting, setNoteExtracting] = useState(false);
  const [noteExtractMsg, setNoteExtractMsg] = useState("");
  const [noteCloudConfirm, setNoteCloudConfirm] = useState<{ host: string; model: string } | null>(
    null
  );
  const [audioName, setAudioName] = useState("");
  const [transcribing, setTranscribing] = useState(false);

  async function pickAudioFile(file: File) {
    setError("");
    setAudioName(file.name);
    setTranscribing(true);
    try {
      const uploaded = await uploadAudio(file);
      const data = await transcribeAudio(uploaded.path);
      setNoteText((prev) => (prev ? `${prev}\n${data.text}` : data.text));
    } catch (err) {
      setError(err instanceof Error ? err.message : "转写失败");
    } finally {
      setTranscribing(false);
    }
  }

  function runNoteExtract(skipConfirm = false) {
    if (!savedNote) return;
    setError("");
    setNoteExtractMsg("");
    const execute = () => {
      setNoteExtracting(true);
      setNoteCloudConfirm(null);
      extractNote(savedNote.event_id, { mode: "facts_only" })
        .then((data) => {
          setNoteExtractMsg(
            `提炼完成：新增 ${data.inserted} 条，待确认 ${data.pending} 条，重复跳过 ${data.dropped} 条。`
          );
        })
        .catch((err: Error) => setError(err.message || "提炼失败"))
        .finally(() => setNoteExtracting(false));
    };
    if (skipConfirm) {
      execute();
      return;
    }
    getModelConfig()
      .then((cfg) => {
        if (cfg.kind === "cloud") {
          let host = cfg.base_url;
          try {
            host = new URL(cfg.base_url).host || cfg.base_url;
          } catch {
            /* keep raw */
          }
          setNoteCloudConfirm({ host, model: cfg.model });
          return;
        }
        execute();
      })
      .catch(() => execute());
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

  async function pickFile(file: File) {
    // 换文件先清空旧状态，避免「预览旧 CSV、选择新文件」的混合状态。
    setBatchFiles([]);
    setPickedName(file.name);
    setPath("");
    setPreview(null);
    setMapping({});
    setSelfSender("");
    setSplitByContact(true);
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

  function handleFilesSelected(files: FileList | null) {
    if (!files || files.length === 0) return;
    if (files.length === 1) {
      void pickFile(files[0]);
      return;
    }
    setPickedName("");
    setPath("");
    setPreview(null);
    setMapping({});
    setDuplicate(null);
    setResult("");
    setError("");
    setBatchFiles(
      Array.from(files).map((file, idx) => ({
        id: `${file.name}-${file.size}-${idx}`,
        file,
        status: "pending",
        note: "待导入",
      }))
    );
  }

  async function runBatchImport() {
    if (batchFiles.length === 0 || batchRunning) return;
    setBatchRunning(true);
    setError("");
    setResult("");
    let totalInserted = 0;
    let totalSkipped = 0;
    let totalContacts = 0;
    let failed = 0;

    for (const entry of batchFiles) {
      if (entry.status === "done") continue;
      try {
        const up = await uploadImport(entry.file);
        const prev = await previewImport(up.path);
        const split =
          Boolean(prev.mapping.contact) && (prev.contacts_detected?.length ?? 0) > 1;
        const done = await commitImport({
          path: up.path,
          mapping: prev.mapping,
          contact_id: null,
          contact_name: split ? null : up.stem,
          new_contact: false,
          split_by_contact: split,
        });
        totalInserted += done.inserted;
        totalSkipped += done.skipped;
        totalContacts += done.multi_contact
          ? (done.contacts_created ?? 0) + (done.contacts_updated ?? 0)
          : 1;
        setBatchFiles((list) =>
          list.map((item) =>
            item.id === entry.id
              ? {
                  ...item,
                  status: "done",
                  note: `导入 ${done.inserted} 条${done.skipped ? `，跳过 ${done.skipped}` : ""}`,
                }
              : item
          )
        );
      } catch (err) {
        failed += 1;
        const msg = err instanceof Error ? err.message : "导入失败";
        setBatchFiles((list) =>
          list.map((item) =>
            item.id === entry.id ? { ...item, status: "error", note: msg } : item
          )
        );
      }
    }
    setBatchRunning(false);
    setResult(
      `批量导入完成：共导入 ${totalInserted} 条消息，涉及 ${totalContacts} 位联系人` +
        `${totalSkipped ? `（跳过 ${totalSkipped} 条重复）` : ""}` +
        `${failed ? `，${failed} 个文件失败` : ""}`
    );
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
      contact_name: split && mode === "auto" ? null : contactName || null,
      new_contact: mode === "new",
      ...(selfSender ? { self_sender: selfSender } : {}),
      ...(split ? { split_by_contact: true } : {}),
    })
      .then((data) => {
        setDuplicate(null);
        if (data.multi_contact) {
          setResult(
            `已导入 ${data.inserted} 条，新建联系人 ${data.contacts_created ?? 0} 个` +
              `${data.contacts_updated ? `，归入现有 ${data.contacts_updated} 个` : ""}`
          );
        } else {
          setResult(`已导入 ${data.inserted} 条，新建联系人 ${data.created_contact ? 1 : 0} 个`);
        }
      })
      .catch((err: Error) => setError(err.message || "导入失败"))
      .finally(() => setCommitting(false));
  }

  const split =
    Boolean(mapping.contact) && (preview?.contacts_detected?.length ?? 0) > 1 && splitByContact;

  function runCommit() {
    if (!preview) return;
    if (split) {
      submit("auto");
      return;
    }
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

  function pollWechatTask(taskId: string) {
    stopWxPoll();
    wxPollRef.current = window.setInterval(() => {
      getWechatImportTask(taskId)
        .then((next) => {
          setWxTask(next);
          if (next.status === "running") return;
          stopWxPoll();
          setImportingWx(false);
          if (next.status === "done") {
            setResult(
              next.contacts > 0
                ? `微信导入：新增 ${next.messages} 条，跳过 ${next.skipped} 条（新建联系人 ${next.contacts} 位）`
                : `微信导入：新增 ${next.messages} 条，跳过 ${next.skipped} 条`
            );
            setWxTask(null);
          } else if (next.status === "cancelled") {
            setResult("已取消微信导入，临时解密副本已清理。");
            setWxTask(null);
          } else {
            setError(next.error || "微信导入失败");
            setWxTask(null);
          }
        })
        .catch((err: Error) => {
          stopWxPoll();
          setImportingWx(false);
          setWxTask(null);
          setError(err.message || "读取微信导入进度失败");
        });
    }, 600);
  }

  function runWechatImport() {
    setError("");
    setResult("");
    setImportingWx(true);
    setWxTask(null);
    startWechatImportTask({
      account_dir: wxAccount,
      key_hex: wxKey.trim() || null,
      repair_sender: repairSender,
    })
      .then((task) => {
        setWxTask(task);
        if (task.status === "done") {
          setImportingWx(false);
          setWxTask(null);
          setResult(`微信导入：新增 ${task.messages} 条，跳过 ${task.skipped} 条`);
          return;
        }
        if (task.status === "cancelled") {
          setImportingWx(false);
          setWxTask(null);
          setResult("已取消微信导入，临时解密副本已清理。");
          return;
        }
        if (task.status === "error") {
          setImportingWx(false);
          setWxTask(null);
          setError(task.error || "微信导入失败");
          return;
        }
        pollWechatTask(task.id);
      })
      .catch((err: Error) => {
        setImportingWx(false);
        setWxTask(null);
        setError(err.message || "微信导入失败");
      });
  }

  function cancelWechatImport() {
    if (!wxTask) return;
    cancelWechatImportTask(wxTask.id).catch((err: Error) =>
      setError(err.message || "取消失败")
    );
  }

  function runNote(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!noteText.trim()) {
      setError("先写点什么，再保存");
      return;
    }
    setError("");
    setSavedNote(null);
    setNoteExtractMsg("");
    setNoteCloudConfirm(null);
    setSavingNote(true);
    addNote({
      contact_id: null,
      contact_name: noteName.trim() || null,
      text: noteText.trim(),
    })
      .then((data) => {
        setResult("记录已保存");
        setSavedNote({ event_id: data.event_id, contact_id: data.contact_id });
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
            </div>
            <div className="btn-row" style={{ margin: 0 }}>
              <button type="button" className="btn btn-quiet" onClick={downloadTemplate}>
                下载 CSV 模板
              </button>
              <span className="chip-muted">支持 CSV / TXT / MD</span>
            </div>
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
                disabled={batchFiles.length > 0 || split}
              />
              <span className="field__hint">
                {pickedName
                  ? `本次文件：${pickedName}`
                  : split
                    ? "已启用按联系人列自动拆人导入"
                    : ""}
              </span>
            </div>
          </div>

          <label
            className="dropzone"
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              handleFilesSelected(event.dataTransfer.files);
            }}
          >
            <input
              type="file"
              accept=".csv,.txt,.md"
              multiple
              className="visually-hidden"
              onChange={(event) => {
                handleFilesSelected(event.target.files);
                event.target.value = "";
              }}
            />
            <Icon name="file" size={18} />
            <span>
              {uploading
                ? "上传中…"
                : batchFiles.length > 0
                  ? `已选择 ${batchFiles.length} 个文件`
                  : pickedName
                    ? `已选择：${pickedName}`
                    : "把 csv / txt / md 拖到这里，或点击选择（支持多选）"}
            </span>
            <span className="dropzone__hint">
              文件会先复制到本机数据目录（不离开这台电脑），自动识别 UTF-8 / GBK 编码与常见微信导出表头。
            </span>
          </label>

          {batchFiles.length > 0 && (
            <div className="preview">
              <div className="preview__top">
                <span className="preview__title">批量导入队列（{batchFiles.length} 个文件）</span>
                <button
                  type="button"
                  className="btn btn-quiet"
                  disabled={batchRunning}
                  onClick={() => setBatchFiles([])}
                >
                  清空队列
                </button>
              </div>
              <ul className="import-queue">
                {batchFiles.map((entry) => (
                  <li key={entry.id} className="import-queue__item">
                    <span className="import-queue__name">{entry.file.name}</span>
                    <span className="import-queue__meta">{entry.note}</span>
                    {entry.status === "pending" && !batchRunning && (
                      <button
                        type="button"
                        className="btn btn-quiet"
                        onClick={() =>
                          setBatchFiles((list) => list.filter((item) => item.id !== entry.id))
                        }
                      >
                        移除
                      </button>
                    )}
                  </li>
                ))}
              </ul>
              <div className="btn-row">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={batchRunning || batchFiles.every((item) => item.status === "done")}
                  onClick={() => void runBatchImport()}
                >
                  {batchRunning ? "批量导入中…" : `全部导入（${batchFiles.length} 个文件）`}
                </button>
              </div>
            </div>
          )}

          {batchFiles.length === 0 && (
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
          )}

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
                setMapping((prev) => ({
                  ...prev,
                  [field]: value,
                }))
              }
              selfSender={selfSender}
              onSelfSenderChange={setSelfSender}
              splitByContact={splitByContact}
              onSplitByContactChange={setSplitByContact}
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
                {noteExtractMsg && <p className="meta">{noteExtractMsg}</p>}
                {noteCloudConfirm && (
                  <div className="notice" role="alertdialog" aria-label="笔记提炼发送确认" style={{ marginTop: 8 }}>
                    <Icon name="alert" size={16} />
                    <div>
                      将把这条记录发送到 {noteCloudConfirm.host}（{noteCloudConfirm.model}）提炼要点。
                      <div className="notice__actions">
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => runNoteExtract(true)}
                        >
                          确认并提炼
                        </button>
                        <button
                          type="button"
                          className="btn btn-quiet"
                          onClick={() => setNoteCloudConfirm(null)}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  </div>
                )}
                <div className="notice__actions">
                  {savedNote && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={noteExtracting}
                      onClick={() => runNoteExtract(false)}
                    >
                      {noteExtracting ? "提炼中…" : "从这条记录提炼画像要点"}
                    </button>
                  )}
                  {savedNote?.contact_id && (
                    <Link className="btn" to={`/contacts/${savedNote.contact_id}`}>
                      查看该联系人档案
                    </Link>
                  )}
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
                {importingWx && wxTask && (
                  <button
                    type="button"
                    className="btn btn-quiet"
                    onClick={cancelWechatImport}
                  >
                    取消导入
                  </button>
                )}
              </div>
              {importingWx && wxTask && (
                <div className="extract-progress" role="status" aria-live="polite">
                  <div
                    className="extract-progress__bar"
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={wxTask.total || 1}
                    aria-valuenow={wxTask.done}
                  >
                    <span
                      style={{
                        width: `${wxTask.total > 0 ? Math.round((wxTask.done / wxTask.total) * 100) : 25}%`,
                      }}
                    />
                  </div>
                  <span className="meta">{wxTask.stage_label}</span>
                </div>
              )}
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
              <h2 className="panel__title panel__title--lg">手动记一笔</h2>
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
              placeholder="见完面、通完电话，趁记得住的时候把关键细节写下来。"
            />
            <span className="char-count">{noteText.length} 字</span>
            <div className="audio-upload-row">
              <label className="btn btn-quiet audio-upload-btn" aria-disabled={transcribing}>
                <Icon name="file" size={15} />
                {transcribing ? "上传并转写中…" : "选择录音文件转写"}
                <input
                  type="file"
                  aria-label="选择录音文件"
                  accept=".wav,.mp3,.m4a,.flac,.ogg,.amr,.silk"
                  className="visually-hidden"
                  disabled={transcribing}
                  onChange={(event) => {
                    const file = event.target.files?.[0];
                    if (file) void pickAudioFile(file);
                    event.target.value = "";
                  }}
                />
              </label>
              <span className="field__hint">
                {audioName
                  ? `最近录音：${audioName}`
                  : "支持 wav / mp3 / m4a / flac / ogg / amr / silk，自动转写并追加到上方"}
              </span>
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
                {noteExtractMsg && <p className="meta">{noteExtractMsg}</p>}
                {noteCloudConfirm && (
                  <div className="notice" role="alertdialog" aria-label="笔记提炼发送确认" style={{ marginTop: 8 }}>
                    <Icon name="alert" size={16} />
                    <div>
                      将把这条记录发送到 {noteCloudConfirm.host}（{noteCloudConfirm.model}）提炼要点。
                      <div className="notice__actions">
                        <button
                          type="button"
                          className="btn btn-primary"
                          onClick={() => runNoteExtract(true)}
                        >
                          确认并提炼
                        </button>
                        <button
                          type="button"
                          className="btn btn-quiet"
                          onClick={() => setNoteCloudConfirm(null)}
                        >
                          取消
                        </button>
                      </div>
                    </div>
                  </div>
                )}
                <div className="notice__actions">
                  {savedNote && (
                    <button
                      type="button"
                      className="btn btn-primary"
                      disabled={noteExtracting}
                      onClick={() => runNoteExtract(false)}
                    >
                      {noteExtracting ? "提炼中…" : "从这条记录提炼画像要点"}
                    </button>
                  )}
                  {savedNote?.contact_id && (
                    <Link className="btn" to={`/contacts/${savedNote.contact_id}`}>
                      查看该联系人档案
                    </Link>
                  )}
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