from __future__ import annotations

from pathlib import Path

SUPPORTED = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".amr", ".silk"}
_MODEL = None


class AudioError(Exception):
    pass


def _load_model(size: str):
    global _MODEL
    if _MODEL is None:
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:  # noqa: BLE001
            raise AudioError(
                "转写组件不可用：请安装 faster-whisper 后重试（pip install faster-whisper）"
            ) from exc
        try:
            _MODEL = WhisperModel(size, device="cpu", compute_type="int8")
        except Exception as exc:  # noqa: BLE001
            raise AudioError("模型加载失败，请检查网络或改用更小的模型") from exc
    return _MODEL


def transcribe(path: Path, model_size: str = "small") -> dict:
    path = Path(path)
    if not path.exists():
        raise AudioError(f"找不到音频文件：{path}")
    if path.suffix.lower() not in SUPPORTED:
        raise AudioError(f"不支持的音频格式：{path.suffix}")
    if path.suffix.lower() == ".silk":
        from app.audio import silk

        wav = path.with_suffix(".decoded.wav")
        try:
            silk.decode_to_wav(path, wav)
        except silk.SilkError as exc:
            raise AudioError(str(exc)) from exc
        try:
            return _transcribe_file(wav, model_size)
        finally:
            wav.unlink(missing_ok=True)
    return _transcribe_file(path, model_size)


def _transcribe_file(path: Path, model_size: str, loader=None) -> dict:
    model = (loader or _load_model)(model_size)
    try:
        segments, info = model.transcribe(str(path), language="zh", vad_filter=True)
        text = "".join(segment.text for segment in segments).strip()
    except Exception as exc:  # noqa: BLE001
        raise AudioError("转写失败：音频可能损坏或编码不受支持") from exc
    return {"text": text, "language": getattr(info, "language", "zh")}