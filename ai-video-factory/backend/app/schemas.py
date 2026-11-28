"""AIの出力スキーマ（Claude の構造化出力とモック生成の両方で使う）。"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class GenreScores(BaseModel):
    """1〜5の予測評価（AIの予測であり実績ではない）。"""
    demand: int
    competition: int
    originality: int
    production_cost: int
    monetization: int
    sustainability: int
    copyright_risk: int


class IdeaOut(BaseModel):
    title: str
    concept: str
    hook: str
    structure: list[str]
    target_audience: str
    monetization_path: str
    cta: str
    caption: str
    hashtags: list[str]
    genre_scores: GenreScores
    predicted_score: int
    rationale: str


class IdeasOut(BaseModel):
    ideas: list[IdeaOut]


class SceneOut(BaseModel):
    scene_number: int
    duration_sec: float
    narration: str
    subtitle: str
    on_screen_text: str
    visual_direction: str
    image_prompt: str
    video_prompt: str


class ScriptOut(BaseModel):
    title: str
    full_script: str
    scenes: list[SceneOut]
    caption: str
    hashtags: list[str]
    cta: str
    ai_label_required: bool
    fact_check_notes: list[str]


class ReviewOut(BaseModel):
    hook: int
    story: int
    retention: int
    visual: int
    originality: int
    monetization: int
    japanese_natural: bool
    misinformation_risk: Literal["low", "medium", "high"]
    inappropriate: bool
    comments: list[str]


class AnalysisOut(BaseModel):
    summary: str
    insights: list[str]
    recommendations: list[str]
    next_ideas: list[str]
    caveats: list[str]


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic のスキーマを構造化出力用に整える（全プロパティ必須・追加プロパティ禁止）。"""
    schema = model.model_json_schema()

    def fix(node: Any) -> None:
        if isinstance(node, dict):
            node.pop("title", None)
            if node.get("type") == "object" and "properties" in node:
                node["additionalProperties"] = False
                node["required"] = list(node["properties"].keys())
            for v in node.values():
                fix(v)
        elif isinstance(node, list):
            for v in node:
                fix(v)

    fix(schema)
    return schema
