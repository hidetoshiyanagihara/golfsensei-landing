"""モックの文章AI。外部APIを呼ばず、テンプレートから企画・台本を作る。

- 生成物にはすべて is_mock=1 が付き、画面に「モック」と表示される
- 数字や統計などの事実主張は入れない（誤情報を作らないため）
- 品質スコアは「ルールベース推定」として扱い、AIの評価とは区別する
"""
from __future__ import annotations

import hashlib
from typing import Any

from app import budget
from app.providers.base import CallContext, LLMProvider
from app.schemas import AnalysisOut, GenreScores, IdeaOut, IdeasOut, ReviewOut, SceneOut, ScriptOut

GENRES = {
    "ai_tech": "AI・最新テクノロジー",
    "money": "お金・節約・副業",
    "business": "ビジネス・経営",
    "ai_drama": "AIショートドラマ",
    "what_if": "もしもシリーズ",
    "trivia": "雑学・科学",
    "mystery": "怖い話・ミステリー",
}

# ジャンルごとの切り口（事実主張を含まない一般的な内容のみ）
ANGLES: dict[str, list[dict[str, Any]]] = {
    "ai_tech": [
        {"title": "AIに丸投げしていい仕事、ダメな仕事", "hook": "その作業、まだ手でやってる？",
         "points": ["下書き作りはAIが得意", "最終判断は人がやる", "社外秘は入れない", "まず1つだけ試す"]},
        {"title": "AIを使う前に決めるべき3つのこと", "hook": "AIが使えない人の共通点",
         "points": ["目的を一文で書く", "完成形の例を見せる", "確認する人を決める"]},
        {"title": "毎朝5分のAI習慣", "hook": "朝のこの5分で一日が変わる",
         "points": ["今日の予定を整理させる", "返信の下書きを作る", "やらないことを決める"]},
    ],
    "money": [
        {"title": "固定費を見直す順番", "hook": "節約は「我慢」からやると失敗する",
         "points": ["まず毎月の支出を書き出す", "使っていない契約を探す", "大きい項目から見直す", "浮いたお金の行き先を決める"]},
        {"title": "副業を始める前のチェックリスト", "hook": "副業で失敗する人はここを飛ばす",
         "points": ["会社の規則を確認する", "使える時間を数える", "小さく試して記録する"]},
        {"title": "買う前に3秒考える質問", "hook": "その買い物、本当に必要？",
         "points": ["来月も使っているか", "代わりのものはないか", "価格ではなく回数で考える"]},
    ],
    "business": [
        {"title": "会議を短くする3つのルール", "hook": "その会議、メールで済みませんか？",
         "points": ["ゴールを先に書く", "資料は事前に配る", "決まったことを最後に読み上げる"]},
        {"title": "小さな会社が最初にやるべき発信", "hook": "広告費ゼロでも始められること",
         "points": ["お客さんの質問を集める", "答えを短い動画にする", "毎週同じ曜日に出す"]},
        {"title": "仕事が速い人のメモ術", "hook": "メモを取るのに仕事が遅い理由",
         "points": ["次の行動を書く", "期限を必ず書く", "1日の終わりに見直す"]},
    ],
    "ai_drama": [
        {"title": "AIアシスタントが辞表を出した日", "hook": "「本日をもって退職します」AIが言った",
         "points": ["いつも通りの朝", "AIの突然の申し出", "理由は意外なものだった", "最後に残した一言"]},
        {"title": "未来の自分からのメッセージ", "hook": "10年後の自分から通知が来た",
         "points": ["見知らぬ通知", "未来の自分の忠告", "今日の小さな選択", "変わり始めた日常"]},
    ],
    "what_if": [
        {"title": "もしも一日が25時間あったら", "hook": "1時間増えたら、あなたは何をする？",
         "points": ["最初は睡眠に使う", "やがて予定が埋まる", "結局大事なのは使い方"]},
        {"title": "もしもスマホが1週間なかったら", "hook": "スマホなし生活、3日目に起きること",
         "points": ["1日目は落ち着かない", "時間の感覚が変わる", "人との会話が増える", "戻った後に気づくこと"]},
    ],
    "trivia": [
        {"title": "知っておくと得する思考のクセ", "hook": "あなたの判断、実はクセで決まってる",
         "points": ["最初に見た情報に引っぱられる", "損を大きく感じやすい", "知るだけで対策できる"]},
        {"title": "集中力が続く人の環境づくり", "hook": "集中できないのは意志が弱いからじゃない",
         "points": ["通知を切る", "机の上を減らす", "時間を区切る"]},
    ],
    "mystery": [
        {"title": "誰もいないはずの会議室", "hook": "夜の会議室から、声が聞こえた",
         "points": ["残業の帰り道", "灯りのついた会議室", "中には誰もいない", "机の上に残されたもの"]},
        {"title": "毎日届く差出人不明のメモ", "hook": "机に置かれたメモ、今日で7枚目",
         "points": ["最初のメモ", "少しずつ変わる内容", "差出人の正体", "最後のメモ"]},
    ],
}


def _pick(seed: str, items: list[Any], offset: int = 0) -> Any:
    h = int(hashlib.sha256(seed.encode()).hexdigest(), 16)
    return items[(h + offset) % len(items)]


class MockLLM(LLMProvider):
    name = "mock"
    is_mock = True

    def _record(self, ctx: CallContext, operation: str) -> None:
        with budget.paid_call(ctx.org_id, "mock", operation, 0, ctx.video_id, "calls") as rec:
            rec.set_actual(0, 1, note="モック生成（外部APIは呼んでいません）")

    def generate_ideas(self, ctx: CallContext, inputs: dict[str, Any], count: int, feedback: str) -> IdeasOut:
        self._record(ctx, "generate_ideas")
        genre = inputs.get("genre") or "ai_tech"
        angles = ANGLES.get(genre, ANGLES["ai_tech"])
        target = inputs.get("target") or "20〜40代の会社員"
        monetization = inputs.get("monetization") or "フォロワー獲得 → 自社サービスへの誘導"
        ideas = []
        for i in range(count):
            a = angles[i % len(angles)]
            variant = "" if i < len(angles) else f"（別案{i // len(angles) + 1}）"
            ideas.append(IdeaOut(
                title=a["title"] + variant,
                concept=f"{GENRES.get(genre, genre)}ジャンル。{target}に向けて「{a['title']}」を短くわかりやすく伝える。",
                hook=a["hook"],
                structure=["フック: " + a["hook"], *a["points"], "まとめとCTA"],
                target_audience=target,
                monetization_path=monetization,
                cta="保存して後で見返してください。続きはプロフィールから。",
                caption=f"{a['title']}｜{a['hook']}",
                hashtags=["#AI活用", "#仕事術", "#ショート動画", f"#{GENRES.get(genre, '雑学').split('・')[0]}"],
                genre_scores=GenreScores(demand=3, competition=3, originality=3, production_cost=4,
                                         monetization=3, sustainability=4, copyright_risk=5),
                predicted_score=60,
                rationale="モック生成のため予測根拠なし（固定値）。本番モードではClaudeが評価します。",
            ))
        return IdeasOut(ideas=ideas)

    def generate_script(self, ctx: CallContext, idea: dict[str, Any], inputs: dict[str, Any]) -> ScriptOut:
        self._record(ctx, "generate_script")
        structure: list[str] = idea.get("structure") or [idea.get("hook", ""), "本題", "まとめ"]
        target = float(inputs.get("duration_sec") or 30)
        lines = [s.split(": ", 1)[-1] for s in structure]
        n = len(lines)
        per = max(3.0, round(target / n, 1))
        scenes: list[SceneOut] = []
        for i, line in enumerate(lines, start=1):
            if i == 1:
                hook = (idea.get('hook') or line).rstrip("。")
                narration = f"{hook}{'' if hook[-1:] in '？！?!' else '。'}今日はここを短く解説します。"
                headline = idea.get("hook") or line
            elif i == n:
                narration = "今日のポイントはここまで。役に立ったら保存して、あとで見返してください。"
                headline = "保存して見返そう"
            else:
                narration = f"{i - 1}つ目。{line}。"
                headline = line
            scenes.append(SceneOut(
                scene_number=i, duration_sec=per, narration=narration,
                subtitle=narration, on_screen_text=headline[:14],
                visual_direction=f"抽象的なグラデーション背景に見出し「{headline[:14]}」を大きく表示",
                image_prompt=f"abstract vertical 9:16 background, soft gradient, scene {i}",
                video_prompt=f"slow camera drift over abstract gradient shapes, vertical 9:16, scene {i}",
            ))
        details = idea.get("details") or {}
        return ScriptOut(
            title=idea.get("title", "無題"),
            full_script="\n".join(s.narration for s in scenes),
            scenes=scenes,
            caption=details.get("caption") or idea.get("title", ""),
            hashtags=details.get("hashtags") or ["#AI"],
            cta=details.get("cta") or "保存してね",
            ai_label_required=True,
            fact_check_notes=["モック台本：事実主張は含めていません。本番前に内容を人が確認してください。"],
        )

    def review_video(self, ctx: CallContext, script: dict[str, Any], tech: dict[str, Any]) -> ReviewOut | None:
        # モックではAIの採点を行わない（ルールベース推定を quality.py が行う）
        return None

    def analyze(self, ctx: CallContext, stats: dict[str, Any]) -> AnalysisOut:
        self._record(ctx, "analyze")
        n = stats.get("sample_size", 0)
        caveats = ["モック分析：AIは使っていません。集計値のみに基づくルールベースのコメントです。"]
        if n < stats.get("min_samples", 3):
            caveats.append(f"実測データが{n}件のため、傾向は判断できません（サンプル不足）。")
            return AnalysisOut(summary="実測データが不足しているため、分析結果はまだ出せません。",
                               insights=[], recommendations=["まず10本以上投稿し、各動画の実測データを入力してください。"],
                               next_ideas=[], caveats=caveats)
        insights = []
        best = stats.get("top_by_save_rate")
        if best:
            insights.append(f"保存率が最も高いのは「{best['title']}」（{best['save_rate']:.2%}）。")
        recs = ["保存率・完了率の高い動画のフックと尺を次の企画に流用する。"]
        return AnalysisOut(summary=f"実測データ{n}件の集計です。", insights=insights,
                           recommendations=recs, next_ideas=[], caveats=caveats)
