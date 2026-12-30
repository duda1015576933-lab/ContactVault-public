# 变更记录

## 0.3.0（2026-12-30）

### 新增
- 抽取稳健档开关：界面默认走 `facts_only`（仅抽基础档案、家庭、身体忌口与近况），勾选后可切回含 8 个软偏好字段的 `full` 模式；后端 API 缺省保持 `full` 兼容旧调用。
- 文件与录音导入增强：支持多文件队列批量导入、`.md` 文件、WeChatMsg / MemoTrace / 留痕常见表头识别、按联系人列自动拆人（`split_by_contact`）、`self_sender` 发送方向校正，以及 `POST /api/audio/upload` 录音上传转写。
- 微信直读异步任务化：新增 `POST /api/wechat/tasks`、`GET /api/wechat/tasks/{id}`、`POST /api/wechat/tasks/{id}/cancel`，展示阶段进度并支持取消；取消与异常路径均清理临时解密目录与 `keys*.json`。同步 `POST /api/wechat/import` 保持可用。
- 今日页「很久没聊」加权排序与筛选：优先星标、已设关系、近一年内活跃对象；新增「只看星标与已设关系」开关和「按关系套用默认周期」按钮（`POST /api/contacts/cycle-by-relation`，家人/客户 30 天、朋友 60 天、同事 90 天，仅填补未设周期的联系人）。
- 档案页闭环：支持「+ 添加要点」（`POST /api/contacts/{id}/facts`，`source_type='manual'`），以及点击聊天来源引用跳回原消息（不在当前页时自动 `around_id` 加载定位）。

### 改进
- 抽取质量：增加 6 条只读上文参考（`_locate` 仍限定当前分块）、已知画像注入提示词防重复、问答语境规则及 30 天归一化去重（保留数字与连字符编号差异）。
- 手动笔记支持保存后直接提炼画像要点（`POST /api/notes/{event_id}/extract`）。
- 设置页非阻塞渲染：本机数据、提醒偏好、应用锁分区先渲染，仅模型卡片等待探测；Ollama 本机探测超时从 5.0s 收紧至 0.8s。
- 两字中文搜索合并 `count_messages` 与 `count_contacts` 为单次 SQL 扫描（`count_messages_and_contacts`）。
- 数据库补充 3 个高频复合索引（`idx_messages_contact_ts`、`idx_facts_contact_status`、`idx_timeline_contact_ts`）；备份恢复后自动执行迁移与刷新最近联系时间。
- 界面精简与交互收口：去掉列表纯装饰左色条与重复字段说明，危险确认（清理事实、清空队列记录、删除联系人）改为行内展开不再弹二级框，常规状态标签回归中性色（仅逾期与异常标红），单操作条目改为整行可点，各页统一为一套与内容对齐的骨架屏，按钮文案写明具体动作。
- 测试规模：后端 **756** 条、前端 **280** 条。

### 修复
- 微信 4.0 读取器增加 zstd（`\x28\xb5\x2f\xfd`）正文解压，联系人列表 `last_text` 过滤空串。
- 统一档案页所有抽取入口的云端发送确认与预估口径，移除重复的 `<option value={0}>` 与旧版「用绝对路径导入（高级）」入口。
- 头像首字 `initials()` 过滤零宽、控制与盲文空白字符，避免空白头像。
- 启动脚本 `launcher.py` 支持 `CONTACTVAULT_NO_BROWSER=1`，便于自动化冒烟检查。

### 交付物
- `ContactVault-Setup-0.3.0.exe`、`ContactVault-win64.zip`（SHA-256 见 `SHA256SUMS.txt`）

## 0.2.0（2026-11-30）

### 新增
- 联系人档案页「导出 Markdown」：基本信息 + 当前画像要点 + 最近 200 条消息。
- 待确认要点批量处理：「全部采纳（硬事实）」与「全部忽略」；软偏好候选不参与批量采纳。
- 本机崩溃日志 `crash.log`：主线程/子线程未捕获异常、HTTP 500、前端 `error`/`unhandledrejection` 均写入本机，不上报。
- 随包《使用说明与免责》与 `SHA256SUMS.txt`；对外文档包（合规摘要 / 取消语义 / FAQ）。
- `scripts/sign-artifacts.ps1`：Authenticode 签名与验证流程（证书需自备）。

### 改进
- 大档案时间线按日分组离屏渲染（`content-visibility`），长列表首开更顺。
- 前端覆盖率 61.43% → **85.76%**（1430→1554 行），门禁 `FrontendMinLine` 58 → **83%**。
- 测试规模：后端 **731** 条、前端 **270** 条。

### 修复
- 挑人页关系下拉继承全局 `select{width:100%}`，把姓名压成竖排。
- 勾选框套用文本框焦点光晕（绿色描边），风险同意项文字与勾选框不同行。
- 首次引导卡 `padding: var(--space-7)` 使用的是未定义变量，导致内容贴住红色边条。
- 使用须知弹层删除多余引导句与底部提示后，保留三条须知 + 独立风险同意。

### 交付物
- `ContactVault-Setup-0.2.0.exe`、`ContactVault-win64.zip`（SHA-256 见 `SHA256SUMS.txt`）
- 源码：公开库 <https://github.com/duda1015576933-lab/ContactVault-public>

## 0.1.0

首个内部版本：文件导入、档案页、关系简报、待确认收敛、应用锁、导出/恢复。