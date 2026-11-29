from __future__ import annotations

import io
import struct
import wave
from pathlib import Path


class SilkError(Exception):
    pass


SAMPLE_RATE = 24000
BIT_RATE = 24000


def _pysilk():
    try:
        import pysilk  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise SilkError("silk 解码组件不可用：请安装 silk-python") from exc
    return pysilk


def is_silk(path: Path) -> bool:
    with open(path, "rb") as handle:
        head = handle.read(10)
    return b"SILK" in head


def _wav_wrap(pcm: bytes, sample_rate: int) -> bytes:
    header = b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
    header += b"data" + struct.pack("<I", len(pcm))
    return header + pcm


def decode_to_wav(src: Path, dst: Path, sample_rate: int = SAMPLE_RATE) -> Path:
    src, dst = Path(src), Path(dst)
    if not src.exists():
        raise SilkError(f"找不到 silk 文件：{src}")
    if not is_silk(src):
        raise SilkError("这不是有效的 silk 文件")
    pysilk = _pysilk()
    buffer = io.BytesIO()
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(src, "rb") as fin:
            pysilk.decode(fin, buffer, sample_rate)
    except Exception as exc:  # noqa: BLE001
        raise SilkError("silk 解码失败：文件可能损坏或采样率不匹配") from exc
    pcm = buffer.getvalue()
    if not pcm:
        raise SilkError("silk 解码结果为空")
    dst.write_bytes(_wav_wrap(pcm, sample_rate))
    return dst


def encode_from_wav(src_wav: Path, dst_silk: Path, sample_rate: int = SAMPLE_RATE) -> Path:
    pysilk = _pysilk()
    with wave.open(str(src_wav), "rb") as reader:
        frames = reader.readframes(reader.getnframes())
    dst_silk = Path(dst_silk)
    buffer = io.BytesIO()
    pysilk.encode(io.BytesIO(frames), buffer, sample_rate, BIT_RATE)
    dst_silk.write_bytes(buffer.getvalue())
    return dst_silk