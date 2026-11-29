# 人脉档案 ContactVault

把微信聊天记录（或导出的 csv / txt）整理成按人名归档、可检索的人脉档案。单机运行，数据只存本机。

## 启动

双击 `启动.bat`，浏览器会自动打开 `http://127.0.0.1:8765`。窗口关掉服务就停。

手动启动：

```powershell
cd C:\Users\<user>\Projects\ContactVault
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --app-dir backend
```

## 首次使用

1. 打开「导入」→「文件」：填 csv / txt 路径（也可先拖到某目录再复制路径），点「预览」，确认条数与列映射后「确认导入」。
2. 或「导入」→「微信目录」：填 `WeChat Files` 或 `xwechat_files` 目录，扫描出账号后用默认密钥读取（需微信已登录、必要时以管理员身份运行）。
3. 回「联系人」查看档案，用「搜索」按关键词找聊天原文。

数据目录：`%LOCALAPPDATA%\ContactVault\contactvault.db`。

## 开发

```powershell
# 后端测试
.\.venv\Scripts\python -m pytest backend/tests -v

# 前端开发与测试
cd frontend
npm.cmd install
npm.cmd test
npm.cmd run build
```

## 目录

- `backend/app`：FastAPI + sqlite3，导入器、仓储、微信直读模块
- `frontend`：React + Vite，联系人 / 详情 / 搜索 / 导入四个页面
- `docs/superpowers`：设计稿、实施计划、执行台账

## 已知限制

- 微信 4.0 的消息表结构只做了探测，未适配时会提示改用文件导入。
- 解密依赖第三方开源组件（`pywxdump` 一类），需单独安装；微信升级可能失效。
- 当前只做文本消息，语音/图片/文件不入库。
