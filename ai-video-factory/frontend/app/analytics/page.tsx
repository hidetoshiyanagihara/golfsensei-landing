"use client";

import { useState } from "react";
import { api, dt, GENRES, num, pct, useApi, yen } from "@/lib/api";
import { ActionButton, Badge, Button, Card, Empty, ErrorBox, PageHeader, Table } from "@/components/ui";
import { BarSeries } from "@/components/charts";

const DIMS: Record<string, string> = { genre: "ジャンル別", title: "タイトル別", hook: "冒頭フック別", duration: "動画尺別", post_hour: "投稿時間別", cta: "CTA別", cost: "制作コスト別" };
const SOURCES: Record<string, string> = { manual_tiktok_studio: "手入力（TikTok Studio）", manual_other: "手入力（その他）", tiktok_api: "TikTok API" };

export default function AnalyticsPage() {
  const { data: s, error, reload } = useApi<any>("/api/analytics/summary");
  const { data: rows, reload: reloadRows } = useApi<any[]>("/api/analytics");
  const { data: posts } = useApi<any[]>("/api/posts");
  const [dim, setDim] = useState("genre");
  const [ai, setAi] = useState<any>(null);
  const published = (posts || []).filter((p) => p.status === "published");

  return (
    <>
      <PageHeader title="分析室" desc={s?.note} />
      <ErrorBox error={error} />
      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="実測データを登録">
          {published.length === 0 ? (
            <Empty>公開確認済みの投稿がありません。投稿管理で「投稿完了を記録」すると入力できます。</Empty>
          ) : (
            <MetricForm posts={published} onSaved={() => { reload(); reloadRows(); }} />
          )}
        </Card>

        <div className="space-y-4 xl:col-span-2">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <MiniStat label="実測データのある動画" v={s ? `${s.sample_size}本` : "—"} />
            <MiniStat label="未入力の公開動画" v={s ? `${s.published_without_data}本` : "—"} />
            <MiniStat label="傾向判断に必要な件数" v={s ? `${s.min_samples}本以上/グループ` : "—"} />
            <MiniStat label="成功事例（実測・上位）" v={s?.top_performers?.length ? `${s.top_performers.length}本` : "なし"} />
          </div>

          <Card
            title="切り口別の成績（実測のみ）"
            action={
              <select className="w-auto text-xs" value={dim} onChange={(e) => setDim(e.target.value)}>
                {Object.entries(DIMS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            }
          >
            {s && s.by[dim].length === 0 ? (
              <Empty>データなし</Empty>
            ) : (
              s && (
                <>
                  <BarSeries
                    data={s.by[dim].map((g: any) => ({ ...g, name: dim === "genre" ? GENRES[g.group] || g.group : g.group, save: g.avg_save_rate ? +(g.avg_save_rate * 100).toFixed(2) : 0, comp: g.avg_completion_rate ? +(g.avg_completion_rate * 100).toFixed(1) : 0 }))}
                    x="name"
                    bars={[
                      { key: "save", name: "保存率(%)", color: "var(--chart-2)" },
                      { key: "comp", name: "完了率(%)", color: "var(--chart-1)" },
                    ]}
                    height={200}
                  />
                  <Table head={["グループ", "本数", "平均再生", "平均視聴時間", "完了率", "保存率", "フォロー率", "1000再生あたり費用", "確定収益"]}>
                    {s.by[dim].map((g: any) => (
                      <tr key={g.group} className={g.insufficient ? "text-muted" : ""}>
                        <td className="py-2 pr-4">
                          {dim === "genre" ? GENRES[g.group] || g.group : g.group} {g.insufficient && <Badge>サンプル不足</Badge>}
                        </td>
                        <td className="tabular py-2 pr-4">{g.n}</td>
                        <td className="tabular py-2 pr-4">{num(g.avg_views)}</td>
                        <td className="tabular py-2 pr-4">{g.avg_watch_time != null ? `${g.avg_watch_time.toFixed(1)}秒` : "—"}</td>
                        <td className="tabular py-2 pr-4">{pct(g.avg_completion_rate)}</td>
                        <td className="tabular py-2 pr-4">{pct(g.avg_save_rate, 2)}</td>
                        <td className="tabular py-2 pr-4">{pct(g.avg_follow_rate, 2)}</td>
                        <td className="tabular py-2 pr-4">{g.cost_per_1k_views != null ? yen(g.cost_per_1k_views, 1) : "—"}</td>
                        <td className="tabular py-2">{yen(g.total_revenue)}</td>
                      </tr>
                    ))}
                  </Table>
                </>
              )
            )}
          </Card>

          <Card
            title="AIによる改善提案"
            action={
              <ActionButton size="sm" onAction={async () => setAi(await api("/api/analytics/ai-analysis", { method: "POST" }))}>
                分析する
              </ActionButton>
            }
          >
            {!ai && <p className="text-sm text-muted">実測データが{s?.min_samples ?? 3}本未満のときはAIを呼ばずに終了します（費用を使わないため）。</p>}
            {ai && (
              <div className="space-y-3 text-sm">
                <div className="flex gap-2">
                  {ai.provider && <Badge>{ai.provider}</Badge>}
                  {ai.is_mock && <Badge tone="warn">モック分析</Badge>}
                  {ai.skipped && <Badge tone="warn">未実行</Badge>}
                </div>
                <p>{ai.summary}</p>
                <List title="分かったこと" items={ai.insights} />
                <List title="次に試すこと" items={ai.recommendations} />
                <List title="次回の企画案" items={ai.next_ideas} />
                <List title="注意" items={ai.caveats} muted />
              </div>
            )}
          </Card>
        </div>
      </div>

      <Card title="動画ごとの実測データ" className="mt-4">
        {!s || s.videos.length === 0 ? (
          <Empty>公開確認済みの動画はまだありません。</Empty>
        ) : (
          <Table head={["動画", "再生", "平均視聴", "完了率", "保存率", "フォロー率", "プロフ/リンク", "制作費", "取得元", "計測日時"]}>
            {s.videos.map((v: any) => (
              <tr key={v.post_id}>
                <td className="py-2 pr-4">{v.title}</td>
                {v.has_data ? (
                  <>
                    <td className="tabular py-2 pr-4">{num(v.views)}</td>
                    <td className="tabular py-2 pr-4">{v.average_watch_time != null ? `${v.average_watch_time}秒` : "—"}</td>
                    <td className="tabular py-2 pr-4">{pct(v.completion_rate)}</td>
                    <td className="tabular py-2 pr-4">{pct(v.save_rate, 2)}</td>
                    <td className="tabular py-2 pr-4">{pct(v.follow_rate, 2)}</td>
                    <td className="tabular py-2 pr-4">
                      {v.profile_visits ?? "—"} / {v.link_clicks ?? "—"}
                    </td>
                    <td className="tabular py-2 pr-4">{yen(v.production_cost, 1)}</td>
                    <td className="py-2 pr-4 text-xs">{SOURCES[v.source] || v.source}</td>
                    <td className="py-2 text-xs text-muted">{dt(v.measured_at)}</td>
                  </>
                ) : (
                  <td colSpan={9} className="py-2 text-xs text-muted">
                    実測データ未入力
                  </td>
                )}
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Card title="登録履歴（推測値を含む全記録）" className="mt-4">
        {(rows || []).length === 0 ? (
          <Empty>データなし</Empty>
        ) : (
          <Table head={["動画", "再生", "保存", "完了率", "区分", "取得元", "計測日時"]}>
            {(rows || []).map((r) => (
              <tr key={r.id}>
                <td className="py-2 pr-4">{r.title}</td>
                <td className="tabular py-2 pr-4">{num(r.views)}</td>
                <td className="tabular py-2 pr-4">{num(r.saves)}</td>
                <td className="tabular py-2 pr-4">{pct(r.completion_rate)}</td>
                <td className="py-2 pr-4">{r.is_estimate ? <Badge tone="warn">推測値（集計対象外）</Badge> : <Badge tone="ok">実測</Badge>}</td>
                <td className="py-2 pr-4 text-xs">{SOURCES[r.source] || r.source}</td>
                <td className="py-2 text-xs text-muted">{dt(r.measured_at)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

function MetricForm({ posts, onSaved }: { posts: any[]; onSaved: () => void }) {
  const [f, setF] = useState<any>({ post_id: posts[0]?.id, source: "manual_tiktok_studio", is_estimate: false, measured_at: new Date().toISOString().slice(0, 16) });
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fields: [string, string, string?][] = [
    ["views", "再生数"], ["likes", "いいね"], ["comments", "コメント"], ["shares", "シェア"], ["saves", "保存数"],
    ["followers_gained", "フォロワー増加"], ["average_watch_time", "平均視聴時間（秒）", "0.1"], ["completion_rate_pct", "視聴完了率（%）", "0.1"],
    ["profile_visits", "プロフィールアクセス"], ["link_clicks", "外部リンククリック"],
  ];
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const body: any = { post_id: f.post_id, source: f.source, is_estimate: f.is_estimate, measured_at: new Date(f.measured_at).toISOString() };
      for (const [k] of fields) {
        if (f[k] === undefined || f[k] === "") continue;
        if (k === "completion_rate_pct") body.completion_rate = Number(f[k]) / 100;
        else body[k] = Number(f[k]);
      }
      await api("/api/analytics", { method: "POST", json: body });
      setF({ ...f, ...Object.fromEntries(fields.map(([k]) => [k, ""])) });
      onSaved();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={save} className="space-y-3">
      <label className="field">
        投稿
        <select value={f.post_id} onChange={(e) => setF({ ...f, post_id: e.target.value })}>
          {posts.map((p) => (
            <option key={p.id} value={p.id}>
              {p.video?.title}
            </option>
          ))}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-3">
        {fields.map(([k, l, step]) => (
          <label key={k} className="field">
            {l}
            <input type="number" min={0} step={step || "1"} value={f[k] ?? ""} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
          </label>
        ))}
      </div>
      <label className="field">
        取得元
        <select value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })}>
          {Object.entries(SOURCES).filter(([k]) => k !== "tiktok_api").map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        計測日時
        <input type="datetime-local" value={f.measured_at} onChange={(e) => setF({ ...f, measured_at: e.target.value })} />
      </label>
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={f.is_estimate} onChange={(e) => setF({ ...f, is_estimate: e.target.checked })} />
        推測値（実測ではない）— 成績の集計には含めません
      </label>
      <ErrorBox error={err} />
      <Button type="submit" busy={busy} className="w-full">
        登録
      </Button>
    </form>
  );
}

function MiniStat({ label, v }: { label: string; v: string }) {
  return (
    <div className="rounded-xl border border-line bg-surface p-3">
      <div className="text-[11px] text-muted">{label}</div>
      <div className="tabular mt-1 text-lg font-semibold">{v}</div>
    </div>
  );
}

function List({ title, items, muted }: { title: string; items: string[]; muted?: boolean }) {
  if (!items?.length) return null;
  return (
    <div>
      <div className="text-xs text-muted">{title}</div>
      <ul className={`mt-1 list-disc space-y-0.5 pl-5 ${muted ? "text-muted" : ""}`}>
        {items.map((x, i) => (
          <li key={i}>{x}</li>
        ))}
      </ul>
    </div>
  );
}
