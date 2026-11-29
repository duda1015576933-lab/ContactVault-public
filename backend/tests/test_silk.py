import math
import struct
from pathlib import Path

import pytest

from app.audio import silk


def _tone_wav(path: Path, seconds: float = 0.3, rate: int = 24000) -> Path:
    frames = int(rate * seconds)
    data = b"".join(
        struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / rate))) for i in range(frames)
    )
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt "
    header += struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) + b"data"
    header += struct.pack("<I", len(data))
    path.write_bytes(header + data)
    return path


def test_silk_roundtrip_produces_wav(tmp_path):
    silk_file = tmp_path / "a.silk"
    silk.encode_from_wav(_tone_wav(tmp_path / "a.wav"), silk_file)
    assert silk.is_silk(silk_file)
    wav = silk.decode_to_wav(silk_file, tmp_path / "out.wav")
    assert wav.read_bytes()[:4] == b"RIFF"
    assert wav.stat().st_size > 44


def test_non_silk_file_is_rejected(tmp_path):
    bad = tmp_path / "x.silk"
    bad.write_bytes(b"not silk at all")
    with pytest.raises(silk.SilkError) as ei:
        silk.decode_to_wav(bad, tmp_path / "o.wav")
    assert "不是有效的 silk 文件" in str(ei.value)