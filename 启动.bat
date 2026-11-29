@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo 找不到虚拟环境 .venv，请先按 README 安装依赖。
  pause
  exit /b 1
)
if not exist "frontend\dist\index.html" (
  echo 前端尚未构建，正在构建……
  pushd frontend
  call npm.cmd run build
  popd
)
echo 正在启动人脉档案，浏览器稍后会自动打开……
start "" cmd /c "timeout /t 3 >nul & start http://127.0.0.1:8765"
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8765 --app-dir backend
echo.
echo 服务已停止。按任意键关闭窗口。
pause >nul
