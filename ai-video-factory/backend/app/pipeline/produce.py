"""動画制作パイプライン（ジョブとしてバックグラウンドで実行）。

1. 台本のシーンを読み込む          4. 映像素材（AI映像 or ローカル映像）
2. 事前見積もり・予算確認          5. シーンごとに音声と映像を合成
3. ナレーション音声を合成          6. 字幕生成 → 結合 → 字幕焼き込み・音量正規化 → MP4
                                   7. 品質評価 → 承認待ち or 品質NG
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from app import budget, cache, config, db
from app.pipeline import media, quality, render, subtitles
from app.providers import registry
from app.providers.base import CallContext, GenerationHandle, NotConnected, ProviderError, SceneSpec


def video_dir(org_id: str, video_id: str) -> Path:
    d = config.settings.storage_dir / org_id / "videos" / video_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _set(video_id: str, **values: Any) -> None:
    values["updated_at"] = db.now()
    with db.tx() as conn:
        db.update(conn, "videos", {"id": video_id}, values)


def _scene(scene_id: str, **values: Any) -> None:
    with db.tx() as conn:
        db.update(conn, "video_scenes", {"id": scene_id}, values)


def estimate_video_cost(script: dict, ai_scene_count: int) -> dict[str, Any]:
    """生成前の費用見積もり（円）。"""
    llm_review = 0.0
    tts_cost = 0.0
    ai_cost = 0.0
    lines: list[dict] = []
    try:
        tts = registry.get_tts()
        tts_cost = sum(tts.estimate_cost_jpy(sc.get("narration") or "") for sc in script.get("scenes", []))
        lines.append({"item": f"ナレーション（{tts.name}）", "jpy": round(tts_cost, 1)})
    except NotConnected as exc:
        lines.append({"item": "ナレーション", "jpy": None, "note": str(exc)})
    ai = None
    try:
        ai = registry.get_ai_video()
    except NotConnected as exc:
        lines.append({"item": "AI映像", "jpy": None, "note": str(exc)})
    if ai is not None:
        for sc in (script.get("scenes") or [])[:ai_scene_count]:
            ai_cost += ai.estimate_cost_jpy(float(sc.get("duration_sec") or 5) + 1.0)
        lines.append({"item": f"AI映像（{ai.name}・{min(ai_scene_count, len(script.get('scenes') or []))}シーン）",
                      "jpy": round(ai_cost, 1)})
    else:
        lines.append({"item": "映像（ローカル・FFmpeg）", "jpy": 0})
    if not config.settings.is_mock:
        s = config.settings
        llm_review = budget.usd_to_jpy((4000 * s.claude_input_usd_per_mtok + 2400 * s.claude_output_usd_per_mtok) / 1e6)
        lines.append({"item": "品質レビュー（Claude）", "jpy": round(llm_review, 1)})
    total = tts_cost + ai_cost + llm_review
    return {"total_jpy": round(total, 1), "lines": lines}


def _make_visual(ctx: CallContext, spec: SceneSpec, work: Path, use_ai: bool, scene_id: str) -> tuple[Path, str]:
    """シーン映像を作る。AI映像が失敗したらローカル映像に切り替える（無限再試行しない）。"""
    local = registry.get_local_video()
    if use_ai:
        ai = registry.get_ai_video()
        if ai is not None:
            key = cache.make_key("video", ai.name, config.settings.higgsfield_model_path, spec.prompt, round(spec.duration, 1))
            hit = cache.get(key)
            dest = work / f"scene_{spec.scene_number:02d}_ai.mp4"
            if hit and Path(hit["path"]).exists():
                shutil.copy(hit["path"], dest)
                with budget.paid_call(ctx.org_id, ai.name, "generate_video", 0, ctx.video_id, "seconds") as rec:
                    rec.cache_hit = True
                    rec.set_actual(0, spec.duration, cache="hit")
                return dest, ai.name
            estimate = ai.estimate_cost_jpy(spec.duration)
            try:
                with budget.paid_call(ctx.org_id, ai.name, "generate_video", estimate, ctx.video_id, "seconds") as rec:
                    handle: GenerationHandle = ai.generate_video(spec, work)
                    _scene(scene_id, status="generating", provider=ai.name)
                    handle = ai.wait(handle) if hasattr(ai, "wait") else handle
                    if handle.status != "completed":
                        # failed / nsfw / canceled は課金されない（Higgsfield の仕様）
                        raise ProviderError(f"AI映像の生成に失敗（{handle.status}: {handle.error or ''}）")
                    ai.download_video(handle, dest)
                    rec.set_actual(estimate, spec.duration, request_id=handle.request_id,
                                   note="実費はHiggsfieldの残高で確認してください（見積額で記録）")
                cache.put(key, "video", {"path": str(dest)})
                return dest, ai.name
            except budget.BudgetExceeded:
                raise
            except ProviderError as exc:
                _scene(scene_id, error_message=f"AI映像失敗→ローカル映像で代替: {exc}")
    h = local.generate_video(spec, work)
    return Path(h.local_path or ""), local.name


def produce_video(video_id: str) -> None:
    with db.tx() as conn:
        video = db.row(conn, "SELECT * FROM videos WHERE id=:id", id=video_id)
        if not video:
            raise ProviderError("動画が見つかりません")
        idea = db.row(conn, "SELECT * FROM content_ideas WHERE id=:id", id=video["idea_id"])
    org_id = video["organization_id"]
    script = db.loads(idea["script"], {})
    inputs = db.loads(idea["inputs"], {})
    target = float(inputs.get("duration_sec") or 30)
    scenes_in = script.get("scenes") or []
    if not scenes_in:
        raise ProviderError("台本にシーンがありません。先に台本を生成してください")
    ctx = CallContext(org_id=org_id, video_id=video_id)
    work = video_dir(org_id, video_id)
    for old in work.glob("*"):
        if old.is_file():
            old.unlink()

    # --- 事前見積もりと予算確認 ---
    ai_count = config.settings.ai_video_scenes_per_video
    est = estimate_video_cost(script, ai_count)
    with db.tx() as conn:
        budget.ensure_can_spend(conn, org_id, est["total_jpy"], video_id)
    _set(video_id, status="generating", progress=5, current_step="シーン準備", estimated_cost=est["total_jpy"],
         error_message=None)

    # --- シーン行を作り直す ---
    with db.tx() as conn:
        db.execute(conn, "DELETE FROM video_scenes WHERE video_id = :v", v=video_id)
        scene_rows = []
        for sc in scenes_in:
            r = {"id": db.new_id(), "video_id": video_id, "scene_number": int(sc["scene_number"]),
                 "narration": sc.get("narration"), "subtitle": sc.get("subtitle"),
                 "visual_direction": sc.get("visual_direction"), "prompt": sc.get("video_prompt"),
                 "status": "pending"}
            db.insert(conn, "video_scenes", r)
            scene_rows.append(r)

    tts = registry.get_tts()
    n = len(scene_rows)
    timeline: list[dict] = []
    parts: list[Path] = []
    providers_used: dict[str, int] = {}
    t = 0.0
    for i, (row_, sc) in enumerate(zip(scene_rows, scenes_in), start=1):
        _set(video_id, progress=5 + int(70 * (i - 1) / n), current_step=f"シーン {i}/{n}：ナレーション合成")
        narration = sc.get("narration") or ""
        # --- ナレーション（キャッシュ利用） ---
        key = cache.make_key("tts", tts.name, config.settings.elevenlabs_voice_id if tts.name == "elevenlabs" else "", narration)
        hit = cache.get(key)
        audio_dest = work / f"scene_{i:02d}_voice"
        if hit and Path(hit["path"]).exists():
            audio = audio_dest.with_suffix(Path(hit["path"]).suffix)
            shutil.copy(hit["path"], audio)
            with budget.paid_call(org_id, tts.name, "tts", 0, video_id, "chars") as rec:
                rec.cache_hit = True
                rec.set_actual(0, len(narration), cache="hit")
        else:
            with budget.paid_call(org_id, tts.name, "tts", tts.estimate_cost_jpy(narration), video_id, "chars") as rec:
                audio, cost = tts.synthesize(narration, audio_dest)
                rec.set_actual(cost, len(narration))
            keep = config.settings.storage_dir / "_cache" / f"{key.split(':')[1]}{audio.suffix}"
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(audio, keep)
            cache.put(key, "tts", {"path": str(keep)})
        a_dur = media.duration_of(audio)
        dur = round(max(a_dur + 0.45, 2.5), 3)

        # --- 映像素材 ---
        _set(video_id, current_step=f"シーン {i}/{n}：映像素材生成")
        spec = SceneSpec(scene_number=i, total_scenes=n, duration=dur,
                         prompt=sc.get("video_prompt") or sc.get("visual_direction") or "",
                         on_screen_text=sc.get("on_screen_text") or "", seed_text=video["title"])
        clip, prov = _make_visual(ctx, spec, work, use_ai=i <= ai_count, scene_id=row_["id"])
        providers_used[prov] = providers_used.get(prov, 0) + 1
        part = render.mux_scene(clip, audio, dur, work / f"part_{i:02d}.mp4")
        parts.append(part)
        _scene(row_["id"], status="completed", provider=prov, duration=dur,
               asset_url=f"{clip.name}", audio_url=f"{audio.name}")
        timeline.append({"start": t, "audio_duration": a_dur, "narration": narration})
        t += dur

    # --- 編集 ---
    _set(video_id, status="editing", progress=80, current_step="字幕生成・FFmpeg編集")
    cues = subtitles.build_cues(timeline)
    srt = subtitles.write_srt(cues, work / "subtitles.srt")
    ass = subtitles.write_ass(cues, work / "subtitles.ass")
    joined = render.concat(parts, work / "joined.mp4")
    watermark = "MOCK 投稿前に本番生成してください" if config.settings.is_mock else None
    final = render.finalize(joined, ass, work / "final.mp4", watermark)
    thumb = render.thumbnail(final, work / "thumbnail.jpg", at=min(1.0, t / 2))
    for p in [*parts, joined, joined.with_suffix(".txt"), *work.glob("scene_*_line*.txt")]:
        p.unlink(missing_ok=True)

    # --- 品質評価 ---
    _set(video_id, status="quality_check", progress=92, current_step="品質評価")
    ai_scenes = sum(v for k, v in providers_used.items() if k not in ("local",))
    review = None
    llm = registry.get_llm()
    tech_preview = {"duration": t, "scenes": n, "providers": providers_used}
    review = llm.review_video(ctx, script, tech_preview)
    report = quality.evaluate(final, srt, script, target, ai_scenes, review)
    status = "review" if report["required_passed"] else "quality_failed"
    _set(video_id, status=status, progress=100, current_step="完了" if status == "review" else "品質チェック不合格",
         file_url="final.mp4", thumbnail_url="thumbnail.jpg", subtitle_url="subtitles.srt",
         duration=round(report["tech"]["duration"], 2), resolution=f"{report['tech']['width']}x{report['tech']['height']}",
         quality_score=report["score"], quality_report=report, providers=providers_used,
         ai_label_required=bool(script.get("ai_label_required", True) or ai_scenes > 0))
    with db.tx() as conn:
        db.insert(conn, "assets", {"id": db.new_id(), "organization_id": org_id, "video_id": video_id,
                                   "asset_type": "video", "file_url": "final.mp4",
                                   "source": "+".join(sorted(providers_used)) + f"+tts:{tts.name}",
                                   "license_info": f"映像: {', '.join(sorted(providers_used))} / 音声: {tts.license_note} / フォント: IPAフォントライセンス / BGM: なし",
                                   "commercial_use": None, "created_at": db.now()})
        if status == "quality_failed":
            db.notify(conn, org_id, "warning", f"「{video['title']}」が品質チェックに不合格：{'、'.join(report['failed'])}")
