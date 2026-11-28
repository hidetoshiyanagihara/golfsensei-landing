"""アプリ設定。秘密情報はすべて環境変数から読み込み、コードやDBに平文で置かない。"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """backend/.env があれば読み込む（既に設定済みの環境変数は上書きしない）。"""
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float | None) -> float | None:
    raw = _env(name)
    if raw == "":
        return default
    return float(raw)


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name).lower()
    if raw == "":
        return default
    return raw in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # mock: 外部の有料APIを一切呼ばない（AI文章はテンプレート生成）。production: 実APIを使う。
    app_mode: str = field(default_factory=lambda: _env("APP_MODE", "mock"))
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'data' / 'factory.db'}")
    )
    storage_dir: Path = field(default_factory=lambda: Path(_env("STORAGE_DIR", str(BASE_DIR / "storage"))))
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET"))
    encryption_key: str = field(default_factory=lambda: _env("APP_ENCRYPTION_KEY"))
    cors_origins: list[str] = field(
        default_factory=lambda: [o for o in _env("CORS_ORIGINS", "http://localhost:3200").split(",") if o]
    )
    allow_signup: bool = field(default_factory=lambda: _env_bool("ALLOW_SIGNUP", True))

    # --- Claude API ---
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    # 明示的に指定（環境に残った ANTHROPIC_BASE_URL を暗黙に拾わないため）
    claude_base_url: str = field(default_factory=lambda: _env("CLAUDE_BASE_URL", "https://api.anthropic.com"))
    claude_model: str = field(default_factory=lambda: _env("CLAUDE_MODEL", "claude-opus-5-5"))
    claude_effort: str = field(default_factory=lambda: _env("CLAUDE_EFFORT", "medium"))
    # USD / 100万トークン（Claude Opus 5.5 の公開価格。モデルを変えたら合わせて変更）
    claude_input_usd_per_mtok: float = field(default_factory=lambda: _env_float("CLAUDE_INPUT_USD_PER_MTOK", 4.0))
    claude_output_usd_per_mtok: float = field(default_factory=lambda: _env_float("CLAUDE_OUTPUT_USD_PER_MTOK", 20.0))

    # --- 映像生成 ---
    # local: FFmpegで作るモーショングラフィック（無料・実ファイル） / higgsfield: Higgsfield API / mock
    video_provider: str = field(default_factory=lambda: _env("VIDEO_PROVIDER", "local"))
    higgsfield_api_key_id: str = field(default_factory=lambda: _env("HF_API_KEY_ID"))
    higgsfield_api_key_secret: str = field(default_factory=lambda: _env("HF_API_KEY_SECRET"))
    higgsfield_base_url: str = field(default_factory=lambda: _env("HIGGSFIELD_BASE_URL", "https://api.higgsfield.ai"))
    # 使うモデルのパス（Higgsfield Console のモデルページで確認して設定する。例: bytedance/seedance-2.0/text-to-video）
    higgsfield_model_path: str = field(default_factory=lambda: _env("HIGGSFIELD_MODEL_PATH"))
    # 1秒あたりの費用（USD）。未設定だと本番生成を止める（料金不明のまま課金しないため）
    higgsfield_usd_per_second: float | None = field(
        default_factory=lambda: _env_float("HIGGSFIELD_USD_PER_SECOND", None)
    )
    higgsfield_max_clip_seconds: float = field(
        default_factory=lambda: _env_float("HIGGSFIELD_MAX_CLIP_SECONDS", 10.0)
    )
    # AI映像を使うシーン数の上限（残りはローカル映像）。コスト最適化用
    ai_video_scenes_per_video: int = field(default_factory=lambda: int(_env("AI_VIDEO_SCENES_PER_VIDEO", "2")))

    # --- 音声 ---
    # openjtalk: 無料のローカル日本語音声合成 / elevenlabs / mock
    tts_provider: str = field(default_factory=lambda: _env("TTS_PROVIDER", "openjtalk"))
    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"))
    elevenlabs_voice_id: str = field(default_factory=lambda: _env("ELEVENLABS_VOICE_ID"))
    elevenlabs_model_id: str = field(default_factory=lambda: _env("ELEVENLABS_MODEL_ID", "eleven_multilingual_v2"))
    elevenlabs_usd_per_1k_chars: float = field(
        default_factory=lambda: _env_float("ELEVENLABS_USD_PER_1K_CHARS", 0.30)
    )

    # --- TikTok ---
    tiktok_client_key: str = field(default_factory=lambda: _env("TIKTOK_CLIENT_KEY"))
    tiktok_client_secret: str = field(default_factory=lambda: _env("TIKTOK_CLIENT_SECRET"))
    tiktok_redirect_uri: str = field(default_factory=lambda: _env("TIKTOK_REDIRECT_URI"))
    # TikTok の審査（audit）を通過したら true にする。false の間は SELF_ONLY（非公開）投稿しか試せない
    tiktok_client_audited: bool = field(default_factory=lambda: _env_bool("TIKTOK_CLIENT_AUDITED", False))
    tiktok_direct_post_enabled: bool = field(default_factory=lambda: _env_bool("TIKTOK_DIRECT_POST_ENABLED", False))

    # --- 予算 ---
    usd_jpy: float = field(default_factory=lambda: _env_float("USD_JPY", 155.0))
    default_monthly_budget_jpy: float = field(default_factory=lambda: _env_float("MONTHLY_BUDGET_JPY", 50000.0))
    default_per_video_budget_jpy: float = field(default_factory=lambda: _env_float("PER_VIDEO_BUDGET_JPY", 1500.0))
    default_daily_generation_limit: int = field(default_factory=lambda: int(_env("DAILY_GENERATION_LIMIT", "10")))
    job_max_attempts: int = field(default_factory=lambda: int(_env("JOB_MAX_ATTEMPTS", "3")))
    max_regenerations_per_idea: int = field(default_factory=lambda: int(_env("MAX_REGENERATIONS_PER_IDEA", "3")))

    # --- 動画 ---
    font_file: str = field(
        default_factory=lambda: _env("FONT_FILE", "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf")
    )
    # 最終エンコードの速度/画質（本番: medium、テスト: ultrafast）
    ffmpeg_preset: str = field(default_factory=lambda: _env("FFMPEG_PRESET", "medium"))
    ffmpeg_bin: str = field(default_factory=lambda: _env("FFMPEG_BIN", "ffmpeg"))
    ffprobe_bin: str = field(default_factory=lambda: _env("FFPROBE_BIN", "ffprobe"))
    run_worker: bool = field(default_factory=lambda: _env_bool("RUN_WORKER", True))

    @property
    def is_mock(self) -> bool:
        return self.app_mode != "production"

    def __post_init__(self) -> None:
        if self.app_mode not in ("mock", "production"):
            raise ValueError("APP_MODE は mock か production を指定してください")
        if not self.jwt_secret:
            if self.app_mode == "production":
                raise RuntimeError("本番モードでは JWT_SECRET の設定が必須です")
            # 開発用: プロセスごとにランダム生成（再起動するとログインし直しになる）
            self.jwt_secret = secrets.token_urlsafe(48)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        if self.database_url.startswith("sqlite:///"):
            Path(self.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)


settings = Settings()


def reload_settings() -> Settings:
    """テスト用：環境変数を読み直す。"""
    global settings
    settings = Settings()
    return settings
