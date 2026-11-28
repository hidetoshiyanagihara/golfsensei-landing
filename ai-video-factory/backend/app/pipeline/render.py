"""FFmpeg 編集：シーン映像＋ナレーション → 結合 → 字幕焼き込み・音量正規化 → MP4(H.264/AAC)。"""
from __future__ import annotations

from pathlib import Path

from app import config
from app.pipeline import media


def mux_scene(video: Path, audio: Path, duration: float, dest: Path) -> Path:
    """シーン映像に音声を重ね、長さを duration に揃える（音声は無音で埋める）。"""
    media.run_ffmpeg([
        "-i", str(video), "-i", str(audio),
        "-filter_complex",
        (f"[0:v]fps={media.FPS},scale={media.W}:{media.H},tpad=stop_mode=clone:stop_duration={duration},"
         f"trim=duration={duration:.3f},setpts=PTS-STARTPTS,format=yuv420p[v];"
         f"[1:a]aresample=48000,aformat=channel_layouts=stereo,adelay=120|120,apad,"
         f"atrim=duration={duration:.3f},asetpts=PTS-STARTPTS[a]"),
        "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{duration:.3f}", str(dest),
    ])
    return dest


def concat(parts: list[Path], dest: Path) -> Path:
    lst = dest.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    media.run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(dest)])
    return dest


def finalize(src: Path, ass: Path, dest: Path, watermark: str | None = None) -> Path:
    """字幕焼き込み・ラウドネス正規化(-14 LUFS)・最終エンコード。"""
    font_dir = str(Path(config.settings.font_file).parent)
    vf = f"subtitles='{ass}':fontsdir='{font_dir}'"
    if watermark:
        vf += (f",drawtext=fontfile='{config.settings.font_file}':text='{watermark}':fontsize=40:"
               f"fontcolor=white@0.85:box=1:boxcolor=0xdc2626@0.85:boxborderw=14:x=w-text_w-40:y=60")
    vf += ",format=yuv420p"
    media.run_ffmpeg([
        "-i", str(src), "-vf", vf,
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
        "-c:v", "libx264", "-profile:v", "high", "-preset", config.settings.ffmpeg_preset, "-crf", "19", "-r", str(media.FPS),
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(dest),
    ], timeout=1800)
    return dest


def thumbnail(src: Path, dest: Path, at: float = 1.0) -> Path:
    media.run_ffmpeg(["-ss", f"{at:.2f}", "-i", str(src), "-frames:v", "1", "-vf", "scale=540:-1", str(dest)])
    return dest
