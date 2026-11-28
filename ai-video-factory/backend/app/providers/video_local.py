"""ローカル映像生成（無料）：FFmpegでモーショングラフィックのシーン映像を作る。

外部APIを使わずに実際の映像ファイルを作れるので、MP4出力までの全工程を
APIキーなしで実動作させられる。AI映像（Higgsfield）を使わないシーンの素材にも使う。
著作権：外部素材を一切使わず、プログラムで描画しているため権利上の問題はない（フォントは IPAフォントライセンス）。
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from app import config
from app.pipeline import media
from app.providers.base import GenerationHandle, SceneSpec, VideoGenerator

PALETTES = [
    ("0x0f2027", "0x203a43", "0x2c5364"),
    ("0x101820", "0x0b3d3a", "0x17a589"),
    ("0x1a1a2e", "0x16213e", "0x0f3460"),
    ("0x0d1b2a", "0x1b263b", "0x415a77"),
    ("0x14141f", "0x2b1f3a", "0x3d5a80"),
    ("0x0b132b", "0x1c2541", "0x3a506b"),
]


class LocalMotionGraphics(VideoGenerator):
    name = "local"
    is_paid = False

    def estimate_cost_jpy(self, duration: float) -> float:
        return 0.0

    def generate_video(self, spec: SceneSpec, work_dir: Path) -> GenerationHandle:
        work_dir.mkdir(parents=True, exist_ok=True)
        out = work_dir / f"scene_{spec.scene_number:02d}_local.mp4"
        h = int(hashlib.sha256(spec.seed_text.encode()).hexdigest(), 16)
        pal = PALETTES[h % len(PALETTES)]
        c0, c1, c2 = pal[(spec.scene_number) % 3], pal[(spec.scene_number + 1) % 3], pal[(spec.scene_number + 2) % 3]
        lines = media.wrap_jp(spec.on_screen_text or "", 8).split("\n")[:4]
        text_files = []
        for i, line in enumerate(lines):
            tf = work_dir / f"scene_{spec.scene_number:02d}_line{i}.txt"
            tf.write_text(line, encoding="utf-8")
            text_files.append(tf)
        font = config.settings.font_file
        d = spec.duration
        progress_w = int(media.W * spec.scene_number / max(spec.total_scenes, 1))
        accent = "0x22d3ee"
        x0, y0 = (h >> 8) % 400, (h >> 16) % 600
        vf = ",".join([
            # ゆっくり動く光の玉
            f"drawbox=x='{x0}+200*sin(t*0.6)':y='{y0}+300*cos(t*0.4)':w=520:h=520:color={accent}@0.06:t=fill",
            f"drawbox=x='{media.W - 600 - x0 // 2}+160*cos(t*0.5)':y='{media.H - 900 - y0 // 2}+220*sin(t*0.3)':w=600:h=600:color=0x10b981@0.05:t=fill",
            "gblur=sigma=40",
            "vignette=PI/5",
            # 上部の進行バー（視聴維持の手がかり）
            f"drawbox=x=0:y=0:w={media.W}:h=10:color=white@0.12:t=fill",
            f"drawbox=x=0:y=0:w={progress_w}:h=10:color={accent}@0.9:t=fill",
            # 見出し（1行ずつ中央揃え・フェードイン＋わずかに浮き上がる）
            *[
                (f"drawtext=fontfile='{font}':textfile='{tf}':expansion=none:fontsize=104:fontcolor=white:"
                 f"x=(w-text_w)/2:y=h*0.36-{len(text_files) * 70}+{i * 140}+30*max(0\\,1-t/0.5):"
                 f"alpha='min(1\\,t/0.4)':box=1:boxcolor=black@0.35:boxborderw=22:"
                 f"shadowcolor=black@0.6:shadowx=0:shadowy=6")
                for i, tf in enumerate(text_files)
            ],
            # アクセントライン
            f"drawbox=x=(iw-160)/2:y=ih*0.52:w=160:h=8:color={accent}@0.9:t=fill",
            "format=yuv420p",
        ])
        media.run_ffmpeg([
            "-f", "lavfi", "-i",
            f"gradients=s={media.W}x{media.H}:r={media.FPS}:d={d:.3f}:c0={c0}:c1={c1}:c2={c2}:nb_colors=3:speed=0.015:seed={h % 100000}",
            "-vf", vf, "-t", f"{d:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an", str(out),
        ])
        return GenerationHandle(provider=self.name, request_id=str(uuid.uuid4()), status="completed", local_path=str(out))

    def get_generation_status(self, handle: GenerationHandle) -> GenerationHandle:
        return handle

    def download_video(self, handle: GenerationHandle, dest: Path) -> Path:
        src = Path(handle.local_path or "")
        if src != dest:
            dest.write_bytes(src.read_bytes())
        return dest

    def cancel_generation(self, handle: GenerationHandle) -> bool:
        return False
