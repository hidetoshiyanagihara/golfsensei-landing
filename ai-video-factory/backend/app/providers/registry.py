"""モードと環境変数から、使うプロバイダを選ぶ。接続状況を画面に出すための情報もここで作る。"""
from __future__ import annotations

from typing import Any

from app import config
from app.providers.base import LLMProvider, NotConnected, TTSProvider, VideoGenerator


def get_llm() -> LLMProvider:
    if config.settings.is_mock:
        from app.providers.llm_mock import MockLLM
        return MockLLM()
    from app.providers.llm_claude import ClaudeLLM
    return ClaudeLLM()  # 未設定なら NotConnected


def get_local_video() -> VideoGenerator:
    from app.providers.video_local import LocalMotionGraphics
    return LocalMotionGraphics()


def get_ai_video() -> VideoGenerator | None:
    """AI映像（有料）。モックモード・未選択なら None（ローカル映像のみで作る）。"""
    s = config.settings
    if s.is_mock or s.video_provider != "higgsfield":
        return None
    from app.providers.video_higgsfield import HiggsfieldVideo
    return HiggsfieldVideo()  # 未設定なら NotConnected


def get_tts() -> TTSProvider:
    s = config.settings
    from app.providers.tts import ElevenLabsTTS, MockTTS, OpenJTalkTTS
    choice = s.tts_provider
    if s.is_mock and choice == "elevenlabs":
        choice = "openjtalk"  # モックでは有料APIを呼ばない
    if choice == "elevenlabs":
        return ElevenLabsTTS()
    if choice == "mock":
        return MockTTS()
    try:
        return OpenJTalkTTS()
    except NotConnected:
        if s.is_mock:
            return MockTTS()
        raise


def _check(factory) -> tuple[bool, str, str | None]:  # noqa: ANN001
    try:
        p = factory()
    except NotConnected as exc:
        return False, str(exc), None
    except Exception as exc:  # noqa: BLE001
        return False, f"初期化エラー: {exc}", None
    if p is None:
        return True, "使用しない設定", None
    return True, "接続OK（設定済み）", getattr(p, "name", None)


def provider_status() -> dict[str, Any]:
    s = config.settings
    llm_ok, llm_msg, llm_name = _check(get_llm)
    vid_ok, vid_msg, vid_name = _check(get_ai_video)
    tts_ok, tts_msg, tts_name = _check(get_tts)
    from app.providers import tiktok
    try:
        tiktok.ensure_configured()
        tt_ok, tt_msg = True, "クライアント設定済み（アカウント連携はOAuthで行う）"
    except NotConnected as exc:
        tt_ok, tt_msg = False, str(exc)
    return {
        "mode": s.app_mode,
        "mode_label": "モック（外部の有料APIを呼びません）" if s.is_mock else "本番（実APIを使用）",
        "providers": [
            {"key": "llm", "label": "文章AI（企画・台本・分析）", "provider": llm_name or "claude",
             "connected": llm_ok, "message": llm_msg if not s.is_mock else "モック：テンプレート生成（Claude未使用）",
             "is_mock": s.is_mock, "env": ["ANTHROPIC_API_KEY", "CLAUDE_MODEL"],
             "signup_url": "https://platform.claude.com/"},
            {"key": "ai_video", "label": "AI映像生成", "provider": vid_name or s.video_provider,
             "connected": vid_ok and vid_name is not None,
             "message": ("モック：AI映像は使わずローカル映像のみ" if s.is_mock else vid_msg),
             "is_mock": s.is_mock, "env": ["HF_API_KEY_ID", "HF_API_KEY_SECRET", "HIGGSFIELD_MODEL_PATH", "HIGGSFIELD_USD_PER_SECOND", "VIDEO_PROVIDER=higgsfield"],
             "signup_url": "https://console.higgsfield.ai"},
            {"key": "local_video", "label": "ローカル映像（FFmpeg・無料）", "provider": "local",
             "connected": True, "message": "利用可能", "is_mock": False, "env": ["FONT_FILE"], "signup_url": None},
            {"key": "tts", "label": "ナレーション音声", "provider": tts_name or s.tts_provider,
             "connected": tts_ok, "message": tts_msg, "is_mock": tts_name == "mock",
             "env": ["TTS_PROVIDER", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"],
             "signup_url": "https://elevenlabs.io/"},
            {"key": "subtitles", "label": "字幕", "provider": "script-aligned",
             "connected": True, "message": "台本と音声の長さから自動生成（Whisper不要）", "is_mock": False,
             "env": [], "signup_url": None},
            {"key": "tiktok", "label": "TikTok 公式API", "provider": "tiktok",
             "connected": tt_ok,
             "message": tt_msg + ("" if s.tiktok_client_audited else "／未審査：非公開(SELF_ONLY)投稿のみ可"),
             "is_mock": False, "direct_post_enabled": s.tiktok_direct_post_enabled and tt_ok,
             "audited": s.tiktok_client_audited,
             "env": ["TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI", "TIKTOK_CLIENT_AUDITED", "TIKTOK_DIRECT_POST_ENABLED"],
             "signup_url": "https://developers.tiktok.com/"},
            {"key": "database", "label": "データベース", "provider": "sqlite" if s.database_url.startswith("sqlite") else "postgresql",
             "connected": True,
             "message": "ローカルSQLite（Supabase未接続）" if s.database_url.startswith("sqlite") else "PostgreSQL 接続",
             "is_mock": False, "env": ["DATABASE_URL"], "signup_url": "https://supabase.com/"},
        ],
    }
