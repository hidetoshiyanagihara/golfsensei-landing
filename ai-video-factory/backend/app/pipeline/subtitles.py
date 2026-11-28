"""字幕生成：台本のナレーションと、実際に合成した音声の長さから字幕タイミングを作る。

文字起こし（Whisper等）を使わず、原稿そのものを字幕にするので誤字が出ない。
タイミングはシーン内で文字数に比例して割り振る。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MAX_LINE = 16
MAX_LINES = 2


@dataclass
class Cue:
    start: float
    end: float
    text: str


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?])", text.strip()) if p.strip()]
    out: list[str] = []
    for p in parts:
        # 句読点だけの断片（「？。」の「。」など）は直前の文にくっつける
        if out and not re.sub(r"[。、！？!?.,\s]", "", p):
            out[-1] += p
        else:
            out.append(p)
    return out


def chunk_for_screen(sentence: str) -> list[str]:
    """1枚の字幕が 16文字×2行 に収まるように分割する。"""
    limit = MAX_LINE * MAX_LINES
    if len(sentence) <= limit:
        return [sentence]
    chunks, cur = [], ""
    for piece in re.split(r"(?<=[、,])", sentence):
        if len(cur) + len(piece) > limit and cur:
            chunks.append(cur)
            cur = ""
        while len(piece) > limit:
            chunks.append(piece[:limit])
            piece = piece[limit:]
        cur += piece
    if cur:
        chunks.append(cur)
    return chunks


def layout(text: str) -> str:
    if len(text) <= MAX_LINE:
        return text
    cut = len(text) // 2
    # 読点の近くで改行
    for d in range(0, 6):
        for i in (cut - d, cut + d):
            if 0 < i < len(text) and text[i - 1] in "、。！？":
                cut = i
                break
        else:
            continue
        break
    return text[:cut] + "\n" + text[cut:]


def build_cues(scenes: list[dict], lead_in: float = 0.12) -> list[Cue]:
    """scenes: [{start, audio_duration, narration}]"""
    cues: list[Cue] = []
    for sc in scenes:
        pieces = [c for s in split_sentences(sc["narration"] or "") for c in chunk_for_screen(s)]
        if not pieces:
            continue
        total_chars = sum(len(p) for p in pieces)
        t = sc["start"] + lead_in
        span = max(sc["audio_duration"], 0.5)
        for p in pieces:
            d = span * len(p) / total_chars
            cues.append(Cue(start=round(t, 3), end=round(t + d, 3), text=layout(p)))
            t += d
    return cues


def _ts_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _ts_ass(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def write_srt(cues: list[Cue], dest: Path) -> Path:
    out = []
    for i, c in enumerate(cues, 1):
        out.append(f"{i}\n{_ts_srt(c.start)} --> {_ts_srt(c.end)}\n{c.text}\n")
    dest.write_text("\n".join(out), encoding="utf-8")
    return dest


def write_ass(cues: list[Cue], dest: Path, font_name: str = "IPAGothic") -> Path:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},68,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,5,2,2,80,80,560,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [f"Dialogue: 0,{_ts_ass(c.start)},{_ts_ass(c.end)},Default,,0,0,0,,{c.text.replace(chr(10), '\\N')}"
             for c in cues]
    dest.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return dest


def parse_srt_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    body = [ln for ln in text.splitlines() if ln and not ln.isdigit() and "-->" not in ln]
    return "".join(body)
