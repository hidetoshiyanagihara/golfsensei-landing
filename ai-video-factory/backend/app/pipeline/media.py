"""FFmpeg / ffprobe の薄いラッパー。"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from app import config

W, H, FPS = 1080, 1920, 30


class MediaError(Exception):
    pass


def run_ffmpeg(args: list[str], timeout: int = 600) -> str:
    cmd = [config.settings.ffmpeg_bin, "-hide_banner", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise MediaError(f"ffmpeg 失敗: {proc.stderr[-1500:]}")
    return proc.stderr


def probe(path: Path) -> dict[str, Any]:
    cmd = [config.settings.ffprobe_bin, "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise MediaError(f"ffprobe 失敗: {proc.stderr[-500:]}")
    return json.loads(proc.stdout)


def duration_of(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def loudness(path: Path) -> dict[str, float | None]:
    """EBU R128 の統合ラウドネス(LUFS)と True Peak を測る。"""
    err = run_ffmpeg(["-nostats", "-i", str(path), "-filter_complex", "ebur128=peak=true", "-f", "null", "-"])
    summary = err[err.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    return {"integrated_lufs": float(i.group(1)) if i else None, "true_peak_dbfs": float(tp.group(1)) if tp else None}


def black_ratio(path: Path, total: float) -> float:
    err = run_ffmpeg(["-i", str(path), "-vf", "blackdetect=d=0.3:pix_th=0.05", "-an", "-f", "null", "-"])
    black = sum(float(m) for m in re.findall(r"black_duration:([\d.]+)", err))
    return black / total if total else 0.0


def frozen_ratio(path: Path, total: float) -> float:
    err = run_ffmpeg(["-i", str(path), "-vf", "freezedetect=n=-60dB:d=2", "-an", "-f", "null", "-"])
    frozen = sum(float(m) for m in re.findall(r"freeze_duration: ([\d.]+)", err))
    return frozen / total if total else 0.0


def wrap_jp(text: str, width: int) -> str:
    """日本語を指定文字数で折り返す（句読点で行頭を始めない簡易禁則）。"""
    text = text.replace("\n", "")
    lines: list[str] = []
    cur = ""
    for ch in text:
        cur += ch
        if len(cur) >= width:
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    # 行頭に句読点が来たら前の行の末尾へ移す
    for i in range(1, len(lines)):
        while lines[i] and lines[i][0] in "。、！？」）":
            lines[i - 1] += lines[i][0]
            lines[i] = lines[i][1:]
    return "\n".join(line for line in lines if line)


def normalize_clip(src: Path, dest: Path, duration: float) -> Path:
    """外部生成の映像を 1080x1920 / 30fps / 指定秒数 に揃える（短い場合は最終フレームで埋める）。"""
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
          f"tpad=stop_mode=clone:stop_duration={duration},format=yuv420p")
    run_ffmpeg(["-i", str(src), "-t", f"{duration:.3f}", "-vf", vf, "-an", "-c:v", "libx264", "-preset", "veryfast",
                "-crf", "20", str(dest)])
    return dest
