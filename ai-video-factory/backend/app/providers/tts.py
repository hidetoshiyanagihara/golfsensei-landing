"""音声合成（ナレーション）。

- openjtalk : Open JTalk（pyopenjtalk）。無料・ローカル・日本語。APIキー不要
- elevenlabs: ElevenLabs API（POST /v1/text-to-speech/{voice_id}）。より自然な声。有料
- mock      : 無音＋短いビープ（テスト用）
"""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

import httpx

from app import budget, config
from app.pipeline import media
from app.providers.base import NotConnected, ProviderError, TTSProvider


class OpenJTalkTTS(TTSProvider):
    name = "openjtalk"
    license_note = "Open JTalk（Modified BSD）。音声モデルの商用利用条件は同梱ライセンスを確認してください"

    def __init__(self) -> None:
        try:
            import pyopenjtalk  # noqa: F401
        except ImportError as exc:
            raise NotConnected("pyopenjtalk が未インストール（pip install pyopenjtalk-plus）") from exc

    def estimate_cost_jpy(self, text: str) -> float:
        return 0.0

    def synthesize(self, text: str, dest: Path) -> tuple[Path, float]:
        import numpy as np
        import pyopenjtalk

        x, sr = pyopenjtalk.tts(text, speed=1.12)
        pcm = np.clip(x, -32768, 32767).astype("<i2")
        wav = dest.with_suffix(".wav")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(sr))
            w.writeframes(pcm.tobytes())
        return wav, 0.0


class ElevenLabsTTS(TTSProvider):
    name = "elevenlabs"
    license_note = "ElevenLabs の有料プランは商用利用可（無料プランは帰属表示が必要・商用不可）"

    def __init__(self, client: httpx.Client | None = None) -> None:
        s = config.settings
        if not s.elevenlabs_api_key or not s.elevenlabs_voice_id:
            raise NotConnected("ElevenLabs 未接続（ELEVENLABS_API_KEY / ELEVENLABS_VOICE_ID が未設定）")
        self.client = client or httpx.Client(timeout=120)

    def estimate_cost_jpy(self, text: str) -> float:
        return budget.usd_to_jpy(len(text) / 1000 * config.settings.elevenlabs_usd_per_1k_chars)

    def synthesize(self, text: str, dest: Path) -> tuple[Path, float]:
        s = config.settings
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{s.elevenlabs_voice_id}"
        try:
            r = self.client.post(url, params={"output_format": "mp3_44100_128"},
                                 headers={"xi-api-key": s.elevenlabs_api_key, "Content-Type": "application/json"},
                                 json={"text": text, "model_id": s.elevenlabs_model_id})
        except httpx.HTTPError as exc:
            raise ProviderError(f"ElevenLabs に接続できません: {exc}", retryable=True) from exc
        if r.status_code >= 400:
            raise ProviderError(f"ElevenLabs エラー({r.status_code}): {r.text[:300]}",
                                retryable=r.status_code >= 500 or r.status_code == 429)
        mp3 = dest.with_suffix(".mp3")
        mp3.write_bytes(r.content)
        return mp3, self.estimate_cost_jpy(text)


class MockTTS(TTSProvider):
    name = "mock"
    is_mock = True
    license_note = "テスト用の合成音（音声ではありません）"

    def estimate_cost_jpy(self, text: str) -> float:
        return 0.0

    def synthesize(self, text: str, dest: Path) -> tuple[Path, float]:
        sr = 48000
        dur = max(1.5, len(text) * 0.11)
        n = int(sr * dur)
        wav = dest.with_suffix(".wav")
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            frames = bytearray()
            for i in range(n):
                t = i / sr
                v = 0.2 * math.sin(2 * math.pi * 440 * t) if (t % 1.0) < 0.08 else 0.0
                frames += struct.pack("<h", int(v * 32767))
            w.writeframes(bytes(frames))
        return wav, 0.0


def audio_duration(path: Path) -> float:
    return media.duration_of(path)
