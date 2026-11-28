"""投稿前の品質評価（100点満点）と必須チェック。

- 技術チェック（解像度・コーデック・音量・黒画面・音ズレ・字幕一致）は ffprobe/ffmpeg で実測する
- 内容の採点は、本番モードでは Claude が行い、モックではルールベースの推定（その旨を明示）
- 著作権・誤情報・不適切表現・AIラベルは、最終的に人が承認画面で確認する（AIの採点だけで保証しない）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from app.pipeline import media
from app.pipeline.subtitles import parse_srt_text
from app.schemas import ReviewOut

WEIGHTS = {"hook": 25, "story": 20, "retention": 20, "visual": 15, "originality": 10, "monetization": 10}
LABELS = {"hook": "冒頭の引き", "story": "ストーリー構成", "retention": "視聴維持の期待値", "visual": "映像品質",
          "originality": "独自性", "monetization": "収益化導線"}

HUMAN_CHECKS = [
    {"key": "copyright", "label": "著作権・肖像権を侵害する素材や音源がない"},
    {"key": "facts", "label": "誤情報・誇大表現がない（数字や断定を確認した）"},
    {"key": "appropriate", "label": "不適切な内容がない（TikTokコミュニティガイドラインに沿う）"},
    {"key": "japanese", "label": "日本語と字幕が自然で正しい"},
    {"key": "ai_label", "label": "AI生成コンテンツのラベルを投稿時に設定する"},
]


def _norm(s: str) -> str:
    return re.sub(r"[\s、。！？!?,.「」『』\n]", "", s or "")


def technical_checks(video: Path, srt: Path, scenes: list[dict], target_sec: float) -> tuple[list[dict], dict]:
    info = media.probe(video)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), {})
    dur = float(info["format"]["duration"])
    v_dur = float(v.get("duration") or dur)
    a_dur = float(a.get("duration") or 0)
    num, den = (v.get("r_frame_rate") or "0/1").split("/")
    fps = float(num) / float(den or 1)
    loud = media.loudness(video)
    black = media.black_ratio(video, dur)
    frozen = media.frozen_ratio(video, dur)
    srt_text = parse_srt_text(srt) if srt.exists() else ""
    script_text = "".join(sc.get("narration") or "" for sc in scenes)
    lo, hi = target_sec * 0.75, target_sec * 1.35
    lufs = loud["integrated_lufs"]
    peak = loud["true_peak_dbfs"]

    checks = [
        {"key": "resolution", "label": "縦型 1080×1920", "required": True,
         "passed": v.get("width") == 1080 and v.get("height") == 1920, "detail": f"{v.get('width')}×{v.get('height')}"},
        {"key": "codec", "label": "H.264 / AAC / MP4", "required": True,
         "passed": v.get("codec_name") == "h264" and a.get("codec_name") == "aac" and "mp4" in info["format"]["format_name"],
         "detail": f"{v.get('codec_name')} / {a.get('codec_name')} / {info['format']['format_name']}"},
        {"key": "fps", "label": "30fps", "required": True, "passed": abs(fps - 30) < 0.5, "detail": f"{fps:.2f}fps"},
        {"key": "duration", "label": f"尺が目標({target_sec:.0f}秒)に近い", "required": True,
         "passed": lo <= dur <= hi and dur >= 5, "detail": f"{dur:.1f}秒（許容 {lo:.0f}〜{hi:.0f}秒）"},
        {"key": "av_sync", "label": "音声と映像の長さが一致", "required": True,
         "passed": abs(v_dur - a_dur) <= 0.5, "detail": f"映像 {v_dur:.2f}秒 / 音声 {a_dur:.2f}秒"},
        {"key": "loudness", "label": "音量が適切（-18〜-10 LUFS、ピーク -0.5dB以下）", "required": True,
         "passed": lufs is not None and -18 <= lufs <= -10 and (peak is None or peak <= -0.5),
         "detail": f"{lufs} LUFS / ピーク {peak} dBFS"},
        {"key": "black", "label": "黒画面・映像の破綻がない", "required": True,
         "passed": black < 0.1, "detail": f"黒画面 {black:.1%}"},
        {"key": "frozen", "label": "静止しすぎていない（参考）", "required": False,
         "passed": frozen < 0.6, "detail": f"静止区間 {frozen:.1%}"},
        {"key": "subtitles", "label": "字幕が台本と一致", "required": True,
         "passed": bool(srt_text) and _norm(srt_text) == _norm(script_text),
         "detail": f"字幕 {len(_norm(srt_text))}文字 / 台本 {len(_norm(script_text))}文字"},
    ]
    tech = {"duration": dur, "width": v.get("width"), "height": v.get("height"), "fps": fps,
            "video_codec": v.get("codec_name"), "audio_codec": a.get("codec_name"),
            "loudness_lufs": lufs, "true_peak_dbfs": peak, "black_ratio": round(black, 4),
            "frozen_ratio": round(frozen, 4), "file_size": int(info["format"].get("size") or 0)}
    return checks, tech


def rule_based_scores(script: dict, tech: dict, target_sec: float, ai_scenes: int) -> dict[str, int]:
    """モック時のルールベース推定（AIの評価ではない）。"""
    scenes = script.get("scenes") or []
    hook_text = (scenes[0].get("on_screen_text") if scenes else "") or ""
    n = len(scenes)
    avg = tech["duration"] / n if n else 99
    return {
        "hook": 18 if 0 < len(hook_text) <= 16 else 12,
        "story": 14 if 4 <= n <= 8 else 10,
        "retention": 14 if avg <= 6 and abs(tech["duration"] - target_sec) <= target_sec * 0.2 else 10,
        "visual": 12 if ai_scenes else 9,
        "originality": 5,
        "monetization": 7 if script.get("cta") else 3,
    }


def verdict(total: float) -> tuple[str, str]:
    if total >= 80:
        return "post_candidate", "投稿候補"
    if total >= 65:
        return "improve_candidate", "改善候補"
    return "regenerate_candidate", "再生成候補"


def evaluate(video: Path, srt: Path, script: dict, target_sec: float, ai_scenes: int,
             review: ReviewOut | None) -> dict[str, Any]:
    checks, tech = technical_checks(video, srt, script.get("scenes") or [], target_sec)
    if review is not None:
        raw = review.model_dump()
        scores = {k: max(0, min(WEIGHTS[k], int(raw[k]))) for k in WEIGHTS}
        kind, kind_label = "ai", "AI評価（Claude）"
        checks.append({"key": "ai_misinfo", "label": "AI判定：誤情報リスクが高くない", "required": True,
                       "passed": review.misinformation_risk != "high", "detail": review.misinformation_risk})
        checks.append({"key": "ai_inappropriate", "label": "AI判定：不適切な表現がない", "required": True,
                       "passed": not review.inappropriate, "detail": "なし" if not review.inappropriate else "あり"})
        checks.append({"key": "ai_japanese", "label": "AI判定：日本語が自然", "required": False,
                       "passed": review.japanese_natural, "detail": ""})
        comments = review.comments
    else:
        scores = rule_based_scores(script, tech, target_sec, ai_scenes)
        kind, kind_label = "rule_based", "ルールベース推定（AI未評価・モック）"
        comments = ["モックモードのため内容はAIで採点していません。数値は目安です。"]
    total = sum(scores.values())
    v, v_label = verdict(total)
    required_failed = [c for c in checks if c["required"] and not c["passed"]]
    return {
        "score": total, "scores": scores, "weights": WEIGHTS, "labels": LABELS,
        "score_kind": kind, "score_kind_label": kind_label,
        "verdict": v, "verdict_label": v_label,
        "checks": checks, "required_passed": not required_failed,
        "failed": [c["label"] for c in required_failed],
        "human_checks": HUMAN_CHECKS, "comments": comments, "tech": tech,
        "note": "AIの採点や自動チェックは、安全性や権利関係を保証するものではありません。承認前に人が確認してください。",
    }
