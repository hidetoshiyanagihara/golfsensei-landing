"""Claude API（企画・台本・品質レビュー・分析）。"""
from __future__ import annotations

import json
from typing import Any, TypeVar

import anthropic
from pydantic import BaseModel, ValidationError

from app import budget, cache, config
from app.providers.base import CallContext, LLMProvider, NotConnected, ProviderError
from app.schemas import AnalysisOut, IdeasOut, ReviewOut, ScriptOut, strict_json_schema

T = TypeVar("T", bound=BaseModel)

SYSTEM_PROMPT = """あなたは日本語ショート動画メディア（TikTok中心）の企画責任者兼脚本家です。
目的は「少ない制作費で、視聴維持と収益につながる動画」を作ることです。再生数だけを狙う企画は作りません。

必ず守ること:
- 事実として断定する内容は一般に確認できるものだけにし、不確かな数字・統計・固有名詞をでっち上げない。確認が必要な点は fact_check_notes に書く。
- 実在の人物・企業・作品のキャラクターや映像、音楽、他人の動画を使う指示を出さない（著作権・肖像権リスク）。
- 医療・投資などで誤解を招く断定や、誇大な収益表現をしない。
- AIで生成した映像を使う場合は ai_label_required を true にする。
- 予測スコアは予測であり実績ではない。根拠を短く書く。
- 日本語は自然な話し言葉。ナレーションは1シーン2文以内、字幕は1行16文字程度を目安にする。
"""


class ClaudeLLM(LLMProvider):
    name = "claude"
    is_mock = False

    def __init__(self) -> None:
        s = config.settings
        if not s.anthropic_api_key:
            raise NotConnected("Claude API 未接続（ANTHROPIC_API_KEY が未設定）")
        self.client = anthropic.Anthropic(api_key=s.anthropic_api_key, base_url=s.claude_base_url,
                                          max_retries=2, timeout=300)
        self.model = s.claude_model

    # ---- 費用 ----
    def _estimate_jpy(self, prompt_chars: int, expected_output_tokens: int) -> float:
        s = config.settings
        in_tok = prompt_chars * 1.3 + 500
        # 思考トークンも出力として課金されるので、出力見積は余裕を持たせる
        out_tok = expected_output_tokens * 2.0
        usd = in_tok / 1e6 * s.claude_input_usd_per_mtok + out_tok / 1e6 * s.claude_output_usd_per_mtok
        return budget.usd_to_jpy(usd)

    def _actual_jpy(self, usage: Any) -> float:
        s = config.settings
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cache_w = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cache_r = getattr(usage, "cache_read_input_tokens", 0) or 0
        usd = (inp * s.claude_input_usd_per_mtok + out * s.claude_output_usd_per_mtok
               + cache_w * s.claude_input_usd_per_mtok * 1.25 + cache_r * s.claude_input_usd_per_mtok * 0.05) / 1e6
        return budget.usd_to_jpy(usd)

    # ---- 共通呼び出し ----
    def _call(self, ctx: CallContext, operation: str, prompt: str, out_model: type[T],
              expected_output_tokens: int, use_cache: bool = True) -> T:
        key = cache.make_key("claude", self.model, operation, SYSTEM_PROMPT, prompt)
        if use_cache:
            hit = cache.get(key)
            if hit is not None:
                with budget.paid_call(ctx.org_id, "claude", operation, 0, ctx.video_id, "tokens") as rec:
                    rec.cache_hit = True
                    rec.set_actual(0, 0, cache="hit")
                return out_model.model_validate(hit)

        estimate = self._estimate_jpy(len(SYSTEM_PROMPT) + len(prompt), expected_output_tokens)
        with budget.paid_call(ctx.org_id, "claude", operation, estimate, ctx.video_id, "tokens") as rec:
            try:
                resp = self.client.beta.messages.create(
                    model=self.model,
                    max_tokens=16000,
                    system=SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": prompt}],
                    output_config={
                        "effort": config.settings.claude_effort,
                        "format": {"type": "json_schema", "schema": strict_json_schema(out_model)},
                    },
                    # 安全分類器による拒否時は、サーバー側で別モデルに自動フォールバック
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                )
            except anthropic.RateLimitError as exc:
                raise ProviderError(f"Claude API レート制限: {exc.message}", retryable=True) from exc
            except anthropic.APIStatusError as exc:
                retryable = exc.status_code >= 500
                raise ProviderError(f"Claude API エラー({exc.status_code}): {exc.message}", retryable=retryable) from exc
            except anthropic.APIConnectionError as exc:
                raise ProviderError("Claude API に接続できません", retryable=True) from exc

            cost = self._actual_jpy(resp.usage)
            rec.set_actual(cost, (resp.usage.input_tokens or 0) + (resp.usage.output_tokens or 0),
                           model=resp.model, request_id=getattr(resp, "_request_id", None),
                           input_tokens=resp.usage.input_tokens, output_tokens=resp.usage.output_tokens,
                           stop_reason=resp.stop_reason)
            if resp.stop_reason == "refusal":
                raise ProviderError("Claude が安全上の理由で生成を断りました（内容を見直してください）", charged_jpy=cost)
            if resp.stop_reason == "max_tokens":
                raise ProviderError("出力が長すぎて途中で切れました", charged_jpy=cost)
            text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
            try:
                parsed = out_model.model_validate(json.loads(text))
            except (json.JSONDecodeError, ValidationError) as exc:
                raise ProviderError(f"Claude の出力を解析できません: {exc}", charged_jpy=cost) from exc
        if use_cache:
            cache.put(key, "claude", parsed.model_dump())
        return parsed

    # ---- タスク ----
    def generate_ideas(self, ctx: CallContext, inputs: dict[str, Any], count: int, feedback: str) -> IdeasOut:
        prompt = f"""次の条件でTikTok向けショート動画の企画を{count}案作ってください。

条件:
{json.dumps(inputs, ensure_ascii=False, indent=2)}

過去の実績から分かっていること（実測データのみ。無ければ「なし」）:
{feedback or 'なし'}

各案について、冒頭3秒のフック、構成（4〜8段）、想定視聴者、収益化導線、CTA、投稿文、ハッシュタグ(5〜8個)、
ジャンル評価(各1〜5: 視聴需要/競合の少なさ/独自性/制作コストの低さ/収益化可能性/企画の継続性/著作権リスクの低さ)、
総合予測スコア(0〜100)と根拠を出してください。案同士は切り口を変えてください。"""
        return self._call(ctx, "generate_ideas", prompt, IdeasOut, 1800 * count)

    def generate_script(self, ctx: CallContext, idea: dict[str, Any], inputs: dict[str, Any]) -> ScriptOut:
        prompt = f"""次の企画の台本を作り、シーンに分割してください。

企画:
{json.dumps(idea, ensure_ascii=False, indent=2)}

制作条件:
- 目標の長さ: {inputs.get('duration_sec', 30)}秒（各シーン3〜8秒。合計を目標に合わせる）
- 雰囲気: {inputs.get('mood', '')}
- 縦型9:16。シーン1は冒頭3秒のフック。最後のシーンにCTA。
- on_screen_text は画面中央に大きく出す短い見出し（12文字以内）。
- image_prompt / video_prompt は英語で、実在の人物・ロゴ・既存キャラクターを含めない。縦長構図を指定する。
- 同じ映像の引き延ばしや繰り返しを避け、シーンごとに視覚的な変化をつける。"""
        return self._call(ctx, "generate_script", prompt, ScriptOut, 4000)

    def review_video(self, ctx: CallContext, script: dict[str, Any], tech: dict[str, Any]) -> ReviewOut | None:
        prompt = f"""完成した動画の台本と技術チェック結果を見て、投稿前の品質を採点してください。
映像そのものは見られないため、映像品質は技術チェック結果と映像指示から判断し、その旨をcommentsに書いてください。

採点基準: hook(0-25) 冒頭の引き / story(0-20) 構成 / retention(0-20) 視聴維持の期待値 /
visual(0-15) 映像品質 / originality(0-10) 独自性 / monetization(0-10) 収益化導線。
誤情報リスク、不適切表現、日本語の自然さも判定してください。

台本:
{json.dumps(script, ensure_ascii=False, indent=2)}

技術チェック:
{json.dumps(tech, ensure_ascii=False, indent=2)}"""
        return self._call(ctx, "review_video", prompt, ReviewOut, 1200)

    def analyze(self, ctx: CallContext, stats: dict[str, Any]) -> AnalysisOut:
        prompt = f"""次は投稿済み動画の実測データの集計です（推測値は含めていません）。
サンプル数が少ない項目は結論を出さず、caveats に「サンプル不足」と書いてください。
実績のない企画を成功事例として扱わないでください。

{json.dumps(stats, ensure_ascii=False, indent=2)}

保存率・フォロー率・完了率・平均視聴時間・制作費あたりの成果に注目して、
傾向、次に試すべき改善、次回企画案（3つ）を出してください。"""
        return self._call(ctx, "analyze", prompt, AnalysisOut, 1500, use_cache=False)
