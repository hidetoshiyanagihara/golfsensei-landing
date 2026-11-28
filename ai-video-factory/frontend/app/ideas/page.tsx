"use client";

import Link from "next/link";
import { useState } from "react";
import { api, GENRES, useApi } from "@/lib/api";
import { ActionButton, Badge, Button, Card, Empty, ErrorBox, MockBadge, PageHeader } from "@/components/ui";

const SCORE_LABELS: Record<string, string> = {
  demand: "視聴需要", competition: "競合の少なさ", originality: "独自性", production_cost: "制作コストの低さ",
  monetization: "収益化", sustainability: "企画の継続性", copyright_risk: "著作権リスクの低さ",
};
const IDEA_STATUS: Record<string, { l: string; t: any }> = {
  proposed: { l: "提案", t: "info" }, adopted: { l: "採用", t: "ok" }, rejected: { l: "却下", t: "danger" },
};

export default function IdeasPage() {
  const { data: accounts } = useApi<any[]>("/api/accounts");
  const [filter, setFilter] = useState<string>("");
  const { data: ideas, error, reload } = useApi<any[]>(`/api/ideas${filter ? `?status=${filter}` : ""}`);
  const [form, setForm] = useState<any>({
    account_id: "", genre: "ai_tech", target: "20〜40代の会社員", duration_sec: 30, mood: "テンポよく、落ち着いた信頼感",
    purpose: "フォロワー獲得", monetization: "プロフィールリンクから自社サービスへ誘導", planned_post_date: "", count: 3,
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<any>(null);
  const [openId, setOpenId] = useState<string | null>(null);

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const body = { ...form, account_id: form.account_id || null, planned_post_date: form.planned_post_date || null, duration_sec: Number(form.duration_sec), count: Number(form.count) };
      const r = await api("/api/ideas/generate", { method: "POST", json: body });
      setResult(r);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const f = (k: string) => ({ value: form[k], onChange: (e: any) => setForm({ ...form, [k]: e.target.value }) });

  return (
    <>
      <PageHeader title="AI企画室" desc="収益につながる企画を優先して生成します。予測スコアはAIの予測であり、実績ではありません。" />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="企画を生成">
          <form onSubmit={generate} className="space-y-3">
            <label className="field">
              アカウント
              <select {...f("account_id")}>
                <option value="">（指定なし）</option>
                {(accounts || []).filter((a) => a.status === "active").map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.account_name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              ジャンル
              <select {...f("genre")}>
                {Object.entries(GENRES).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              ターゲット<input {...f("target")} />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="field">
                動画の長さ（秒）<input type="number" min={10} max={180} {...f("duration_sec")} />
              </label>
              <label className="field">
                生成する案の数<input type="number" min={1} max={5} {...f("count")} />
              </label>
            </div>
            <label className="field">
              雰囲気<input {...f("mood")} />
            </label>
            <label className="field">
              目的<input {...f("purpose")} />
            </label>
            <label className="field">
              収益化方法<input {...f("monetization")} />
            </label>
            <label className="field">
              投稿予定日<input type="date" {...f("planned_post_date")} />
            </label>
            <ErrorBox error={err} />
            <Button type="submit" busy={busy} className="w-full">
              {busy ? "生成中…" : "企画を生成"}
            </Button>
            {result && (
              <p className="text-xs text-muted">
                {result.created.length}件生成（{result.provider}
                {result.is_mock ? "・モック" : ""}）。
                {result.skipped_duplicates.length > 0 && `重複のため ${result.skipped_duplicates.length}件をスキップ。`}
                {result.feedback_used ? "過去の実測データを反映しました。" : "実測データが不足のため実績は反映していません。"}
              </p>
            )}
          </form>
        </Card>

        <div className="space-y-3 xl:col-span-2">
          <div className="flex gap-1">
            {["", "proposed", "adopted", "rejected"].map((s) => (
              <button key={s} onClick={() => setFilter(s)} className={`rounded-md px-3 py-1.5 text-xs ${filter === s ? "bg-accent/15 text-accent" : "text-muted hover:text-fg"}`}>
                {s ? { proposed: "提案中", adopted: "採用済み", rejected: "却下済み" }[s] : "すべて"}
              </button>
            ))}
          </div>
          <ErrorBox error={error} />
          {ideas && ideas.length === 0 && <Empty>企画はまだありません。</Empty>}
          {(ideas || []).map((i) => (
            <IdeaCard key={i.id} idea={i} open={openId === i.id} onToggle={() => setOpenId(openId === i.id ? null : i.id)} reload={reload} />
          ))}
        </div>
      </div>
    </>
  );
}

function IdeaCard({ idea, open, onToggle, reload }: { idea: any; open: boolean; onToggle: () => void; reload: () => void }) {
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState({ title: idea.title, hook: idea.hook, concept: idea.concept });
  const d = idea.details || {};
  const script = idea.script;
  const setStatus = async (status: string) => {
    await api(`/api/ideas/${idea.id}`, { method: "PATCH", json: { status } });
    reload();
  };
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={IDEA_STATUS[idea.status]?.t}>{IDEA_STATUS[idea.status]?.l}</Badge>
            <Badge>{GENRES[idea.genre] || idea.genre}</Badge>
            <MockBadge on={idea.is_mock} />
            {script && <Badge tone="ok">台本あり（{script.scenes.length}シーン / {script.total_duration_sec}秒）</Badge>}
            {idea.video_count > 0 && <Badge tone="info">動画 {idea.video_count}本</Badge>}
          </div>
          {edit ? (
            <div className="mt-3 space-y-2">
              <input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} />
              <input value={draft.hook} onChange={(e) => setDraft({ ...draft, hook: e.target.value })} />
              <textarea rows={3} value={draft.concept} onChange={(e) => setDraft({ ...draft, concept: e.target.value })} />
              <div className="flex gap-2">
                <ActionButton size="sm" onAction={async () => { await api(`/api/ideas/${idea.id}`, { method: "PATCH", json: draft }); setEdit(false); reload(); }}>
                  保存
                </ActionButton>
                <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>
                  キャンセル
                </Button>
              </div>
            </div>
          ) : (
            <>
              <h3 className="mt-2 text-base font-semibold">{idea.title}</h3>
              <p className="mt-1 text-sm text-accent">フック：{idea.hook}</p>
              <p className="mt-1 text-sm text-muted">{idea.concept}</p>
            </>
          )}
        </div>
        <div className="text-right">
          <div className="text-xs text-muted">予測スコア</div>
          <div className="tabular text-2xl font-semibold">{idea.estimated_score ?? "—"}</div>
          <div className="text-[10px] text-muted">{idea.is_mock ? "モック固定値" : "AI予測（実績ではない）"}</div>
        </div>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        {idea.status !== "adopted" && <ActionButton size="sm" onAction={() => setStatus("adopted")}>採用</ActionButton>}
        {idea.status !== "rejected" && <ActionButton size="sm" variant="danger" onAction={() => setStatus("rejected")}>却下</ActionButton>}
        {idea.status === "rejected" && <ActionButton size="sm" variant="outline" onAction={() => setStatus("proposed")}>提案に戻す</ActionButton>}
        <Button size="sm" variant="outline" onClick={() => setEdit(!edit)}>
          修正
        </Button>
        {idea.status !== "rejected" && (
          <ActionButton size="sm" variant="outline" onAction={async () => { await api(`/api/ideas/${idea.id}/script`, { method: "POST" }); reload(); }}>
            {script ? "台本を作り直す" : "台本を生成"}
          </ActionButton>
        )}
        {idea.status === "adopted" && script && (
          <Link href={`/studio?idea=${idea.id}`} className="rounded-lg bg-accent/15 px-2.5 py-1 text-xs font-medium text-accent hover:bg-accent/25">
            動画制作へ →
          </Link>
        )}
        <Button size="sm" variant="ghost" onClick={onToggle}>
          {open ? "閉じる" : "詳細"}
        </Button>
      </div>

      {open && (
        <div className="mt-4 grid gap-4 border-t border-line pt-4 text-sm md:grid-cols-2">
          <div className="space-y-2">
            <Detail label="想定視聴者" v={idea.target_audience} />
            <Detail label="ストーリー構成" v={<ol className="list-decimal pl-5">{(idea.structure || []).map((s: string, i: number) => <li key={i}>{s}</li>)}</ol>} />
            <Detail label="収益化導線" v={d.monetization_path} />
            <Detail label="CTA" v={d.cta} />
            <Detail label="投稿文" v={d.caption} />
            <Detail label="ハッシュタグ" v={(d.hashtags || []).join(" ")} />
            <Detail label="根拠" v={d.rationale} />
          </div>
          <div>
            <div className="mb-2 text-xs text-muted">ジャンル評価（1〜5・AI予測）</div>
            <ul className="space-y-1.5">
              {Object.entries(idea.score_breakdown || {}).map(([k, v]: any) => (
                <li key={k} className="flex items-center gap-2 text-xs">
                  <span className="w-32 text-muted">{SCORE_LABELS[k] || k}</span>
                  <span className="h-1.5 flex-1 rounded-full bg-surface-2">
                    <span className="block h-full rounded-full bg-accent" style={{ width: `${(v / 5) * 100}%` }} />
                  </span>
                  <span className="tabular w-4 text-right">{v}</span>
                </li>
              ))}
            </ul>
          </div>
          {script && (
            <div className="md:col-span-2">
              <div className="mb-2 text-xs text-muted">台本・シーン（{script.generated_by}{script.edited_by_human ? "・人が修正済み" : ""}）</div>
              <ScriptEditor idea={idea} reload={reload} />
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function ScriptEditor({ idea, reload }: { idea: any; reload: () => void }) {
  const [scenes, setScenes] = useState<any[]>(idea.script.scenes);
  const [dirty, setDirty] = useState(false);
  const upd = (i: number, k: string, v: string) => {
    const s = [...scenes];
    s[i] = { ...s[i], [k]: v };
    setScenes(s);
    setDirty(true);
  };
  return (
    <div className="space-y-2">
      {scenes.map((s, i) => (
        <div key={i} className="grid gap-2 rounded-lg border border-line p-3 md:grid-cols-[40px_1fr_1fr]">
          <div className="tabular text-xs text-muted">#{i + 1}</div>
          <label className="field">
            ナレーション（＝字幕）
            <textarea rows={2} value={s.narration} onChange={(e) => upd(i, "narration", e.target.value)} />
          </label>
          <div className="space-y-2">
            <label className="field">
              画面の見出し
              <input value={s.on_screen_text} onChange={(e) => upd(i, "on_screen_text", e.target.value)} />
            </label>
            <label className="field">
              映像プロンプト
              <input value={s.video_prompt} onChange={(e) => upd(i, "video_prompt", e.target.value)} />
            </label>
          </div>
        </div>
      ))}
      {(idea.script.fact_check_notes || []).length > 0 && (
        <div className="rounded-lg border border-warn/30 bg-warn/5 p-3 text-xs text-warn">
          確認が必要な点：{idea.script.fact_check_notes.join(" / ")}
        </div>
      )}
      {dirty && (
        <ActionButton size="sm" onAction={async () => { await api(`/api/ideas/${idea.id}/script`, { method: "PUT", json: { scenes } }); setDirty(false); reload(); }}>
          台本の修正を保存
        </ActionButton>
      )}
    </div>
  );
}

function Detail({ label, v }: { label: string; v: any }) {
  return (
    <div>
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-0.5">{v || "—"}</div>
    </div>
  );
}
