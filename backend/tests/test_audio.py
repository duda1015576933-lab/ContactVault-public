from __future__ import annotations

from pathlib import Path
import sys
import types

import pytest

from app.audio import asr
from app.audio import silk as silk_module


class FakeModel:
    def transcribe(self, path, **kwargs):
        return [type("Seg", (), {"text": " 今天聊了换工作的事 "})()], {"language": "zh"}


def test_transcribe_returns_trimmed_text(tmp_path, monkeypatch):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF0000")
    monkeypatch.setattr(asr, "_load_model", lambda size: FakeModel())
    result = asr.transcribe(wav)
    assert result["text"] == "今天聊了换工作的事"
    assert result["language"] == "zh"


def test_missing_file_raises_chinese_error(tmp_path):
    with pytest.raises(asr.AudioError) as ei:
        asr.transcribe(tmp_path / "nope.wav")
    assert "找不到音频文件" in str(ei.value)


def test_unsupported_suffix_raises(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(asr.AudioError) as ei:
        asr.transcribe(path)
    assert "不支持的音频格式" in str(ei.value)


def test_api_transcribe_endpoint(tmp_data, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config, db
    from app.main import app

    db.init_db()
    uploads = config.data_dir() / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    wav = uploads / "a.wav"
    wav.write_bytes(b"RIFF0000")
    monkeypatch.setattr(asr, "_load_model", lambda size: FakeModel())
    resp = TestClient(app).post("/api/audio/transcribe", json={"path": str(wav)})
    assert resp.status_code == 200, resp.text
    assert resp.json()["text"] == "今天聊了换工作的事"


def test_api_audio_upload_and_whitelist(tmp_data, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import db
    from app.api import audio as audio_api
    from app.main import app

    db.init_db()
    client = TestClient(app)
    monkeypatch.setattr(asr, "_load_model", lambda size: FakeModel())

    # 越界绝对路径、穿越、UNC 一律 400
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"RIFF0000")
    assert client.post("/api/audio/transcribe", json={"path": str(outside)}).status_code == 400
    assert client.post("/api/audio/transcribe", json={"path": "../secret.wav"}).status_code == 400
    assert client.post("/api/audio/transcribe", json={"path": "\\\\server\\share\\a.wav"}).status_code == 400

    # 上传非法后缀 / 空文件 / 超限
    assert client.post("/api/audio/upload?name=bad.exe", content=b"MZ").status_code == 400
    assert client.post("/api/audio/upload?name=empty.wav", content=b"").status_code == 400
    monkeypatch.setattr(audio_api, "AUDIO_UPLOAD_LIMIT", 4)
    assert client.post("/api/audio/upload?name=big.wav", content=b"12345").status_code == 400
    monkeypatch.setattr(audio_api, "AUDIO_UPLOAD_LIMIT", 50 * 1024 * 1024)

    # 合法上传并转写
    up = client.post("/api/audio/upload?name=meeting.wav", content=b"RIFF0000")
    assert up.status_code == 200, up.text
    tr = client.post("/api/audio/transcribe", json={"path": up.json()["path"]})
    assert tr.status_code == 200, tr.text
    assert tr.json()["text"] == "今天聊了换工作的事"


def test_transcribe_file_accepts_injected_loader(tmp_path):
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF0000")
    result = asr._transcribe_file(wav, "small", loader=lambda size: FakeModel())
    assert result["text"] == "今天聊了换工作的事"


def test_transcribe_file_wraps_model_failure(tmp_path):
    class Broken:
        def transcribe(self, path, **kwargs):
            raise RuntimeError("codec broken")

    wav = tmp_path / "a.wav"
    wav.write_bytes(b"RIFF0000")
    with pytest.raises(asr.AudioError) as excinfo:
        asr._transcribe_file(wav, "small", loader=lambda size: Broken())
    assert "转写失败" in str(excinfo.value)


def test_load_model_reports_missing_component(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setattr(asr, "_MODEL", None)
    with pytest.raises(asr.AudioError) as excinfo:
        asr._load_model("small")
    assert "转写组件不可用" in str(excinfo.value)


def test_load_model_uses_faster_whisper(monkeypatch):
    fake = types.ModuleType("faster_whisper")
    fake.WhisperModel = lambda size, **kwargs: FakeModel()
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setattr(asr, "_MODEL", None)
    assert asr._load_model("small").__class__ is FakeModel


def test_load_model_wraps_constructor_failure(monkeypatch):
    fake = types.ModuleType("faster_whisper")

    class Boom:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("no model")

    fake.WhisperModel = Boom
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setattr(asr, "_MODEL", None)
    with pytest.raises(asr.AudioError) as excinfo:
        asr._load_model("small")
    assert "模型加载失败" in str(excinfo.value)


def test_transcribe_silk_decodes_and_cleans_temp_wav(tmp_path, monkeypatch):
    calls = []

    def decode(src, dst):
        calls.append((src, dst))
        Path(dst).write_bytes(b"RIFF0000")

    monkeypatch.setattr(silk_module, "decode_to_wav", decode)
    monkeypatch.setattr(asr, "_load_model", lambda size: FakeModel())

    silk = tmp_path / "a.silk"
    silk.write_bytes(b"#!SILK")
    result = asr.transcribe(silk)
    assert result["text"] == "今天聊了换工作的事"
    decoded = tmp_path / "a.decoded.wav"
    assert calls == [(silk, decoded)]
    assert not decoded.exists()


def test_transcribe_silk_failure_is_audio_error(tmp_path, monkeypatch):
    def boom(src, dst):
        raise silk_module.SilkError("silk 解码失败")

    monkeypatch.setattr(silk_module, "decode_to_wav", boom)

    silk = tmp_path / "a.silk"
    silk.write_bytes(b"#!SILK")
    with pytest.raises(asr.AudioError) as excinfo:
        asr.transcribe(silk)
    assert "silk 解码失败" in str(excinfo.value)