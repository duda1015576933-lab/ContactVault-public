import os
from pathlib import Path

PORT = 8765


def data_dir() -> Path:
    override = os.environ.get("CONTACTVAULT_DATA_DIR")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        path = Path(base) / "ContactVault"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "contactvault.db"