"""数据目录解析：环境变量优先，否则落到 LOCALAPPDATA/ContactVault。"""

from pathlib import Path

import tomllib

from app import config


def test_data_dir_prefers_explicit_override(tmp_path, monkeypatch):
    target = tmp_path / "自定义目录"
    monkeypatch.setenv("CONTACTVAULT_DATA_DIR", str(target))
    resolved = config.data_dir()
    assert resolved == target
    assert resolved.is_dir()
    assert config.db_path() == target / "contactvault.db"


def test_data_dir_defaults_under_localappdata(tmp_path, monkeypatch):
    monkeypatch.delenv("CONTACTVAULT_DATA_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.data_dir() == tmp_path / "ContactVault"


def test_data_dir_falls_back_to_home(tmp_path, monkeypatch):
    monkeypatch.delenv("CONTACTVAULT_DATA_DIR", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert config.data_dir() == tmp_path / "ContactVault"


def test_coverage_omit_only_allows_vendor():
    cfg = tomllib.loads(
        (Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8")
    )
    omit = cfg["tool"]["coverage"]["run"]["omit"]
    assert omit == ["app/wechat/vendor/*"], f"覆盖率 omit 出现回潮：{omit}"