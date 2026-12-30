import os
import sys
import threading
import time
import webbrowser
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent

if FROZEN:
    os.environ.setdefault("CONTACTVAULT_DIST", str(ROOT / "frontend" / "dist"))
else:
    sys.path.insert(0, str(ROOT / "backend"))
    os.environ.setdefault("CONTACTVAULT_DIST", str(ROOT / "frontend" / "dist"))

os.environ.setdefault("CONTACTVAULT_PORT", "8765")
PORT = int(os.environ.get("CONTACTVAULT_PORT", "8765"))


def open_browser() -> None:
    time.sleep(3)
    webbrowser.open(f"http://127.0.0.1:{PORT}")


def main() -> None:
    import uvicorn

    from app.main import app

    if os.environ.get("CONTACTVAULT_NO_BROWSER") != "1":
        threading.Thread(target=open_browser, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="info")


if __name__ == "__main__":
    main()