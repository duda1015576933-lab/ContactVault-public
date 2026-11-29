from pathlib import Path

import pytest

from app.wechat import locator


def _mkv3(root: Path):
    acc = root / "wxid_abc123"
    (acc / "Msg" / "Multi").mkdir(parents=True)
    (acc / "Msg" / "Multi" / "MSG0.db").write_bytes(b"x")
    return acc


def _mkv4(root: Path):
    acc = root / "xwechat_files" / "wxid_def456"
    (acc / "db_storage" / "message").mkdir(parents=True)
    (acc / "db_storage" / "message" / "message_0.db").write_bytes(b"x")
    return acc


def test_locate_v3(tmp_path):
    _mkv3(tmp_path)
    accs = locator.locate_accounts(tmp_path)
    assert [(a.version, a.account_dir.name) for a in accs] == [("3.9", "wxid_abc123")]


def test_locate_v4_nested_root(tmp_path):
    _mkv4(tmp_path)
    accs = locator.locate_accounts(tmp_path)
    assert [(a.version, a.account_dir.name) for a in accs] == [("4.0", "wxid_def456")]


def test_empty_dir_raises_with_actionable_message(tmp_path):
    with pytest.raises(locator.UnsupportedWeChatLayout) as ei:
        locator.locate_accounts(tmp_path)
    assert "未找到微信数据目录" in str(ei.value)


def test_accepts_account_dir_itself(tmp_path):
    acc = _mkv3(tmp_path)
    assert locator.locate_accounts(acc)[0].account_dir == acc