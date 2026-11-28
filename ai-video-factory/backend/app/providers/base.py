"""外部サービスの共通インターフェース（Adapter方式）。

サービスを差し替えるときは、このインターフェースを実装したクラスを追加し、
registry.py で選択できるようにするだけでよい。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.schemas import AnalysisOut, IdeasOut, ReviewOut, ScriptOut


class NotConnected(Exception):
    """APIキー未設定などでサービスに接続できない。再試行しても解決しない。"""


class ProviderError(Exception):
    """外部APIのエラー。retryable=True のときだけ再試行の対象。"""

    def __init__(self, message: str, retryable: bool = False, charged_jpy: float = 0.0) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.charged_jpy = charged_jpy


@dataclass
class CallContext:
    org_id: str
    video_id: str | None = None


# ---------------- 文章AI ----------------

class LLMProvider(ABC):
    name: str = "llm"
    is_mock: bool = False

    @abstractmethod
    def generate_ideas(self, ctx: CallContext, inputs: dict[str, Any], count: int, feedback: str) -> IdeasOut: ...

    @abstractmethod
    def generate_script(self, ctx: CallContext, idea: dict[str, Any], inputs: dict[str, Any]) -> ScriptOut: ...

    @abstractmethod
    def review_video(self, ctx: CallContext, script: dict[str, Any], tech: dict[str, Any]) -> ReviewOut | None: ...

    @abstractmethod
    def analyze(self, ctx: CallContext, stats: dict[str, Any]) -> AnalysisOut: ...


# ---------------- 映像生成 ----------------

@dataclass
class GenerationHandle:
    provider: str
    request_id: str
    status: str = "queued"  # queued / in_progress / completed / failed / canceled
    output_url: str | None = None
    local_path: str | None = None
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneSpec:
    scene_number: int
    total_scenes: int
    duration: float
    prompt: str
    on_screen_text: str
    seed_text: str


class VideoGenerator(ABC):
    name: str = "video"
    is_paid: bool = False

    @abstractmethod
    def estimate_cost_jpy(self, duration: float) -> float: ...

    @abstractmethod
    def generate_video(self, spec: SceneSpec, work_dir: Path) -> GenerationHandle: ...

    @abstractmethod
    def get_generation_status(self, handle: GenerationHandle) -> GenerationHandle: ...

    @abstractmethod
    def download_video(self, handle: GenerationHandle, dest: Path) -> Path: ...

    @abstractmethod
    def cancel_generation(self, handle: GenerationHandle) -> bool: ...


# ---------------- 音声合成 ----------------

class TTSProvider(ABC):
    name: str = "tts"
    is_mock: bool = False
    license_note: str = ""

    @abstractmethod
    def estimate_cost_jpy(self, text: str) -> float: ...

    @abstractmethod
    def synthesize(self, text: str, dest: Path) -> tuple[Path, float]:
        """音声ファイルを書き出し、(パス, 実費円) を返す。"""
