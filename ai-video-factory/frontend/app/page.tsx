"use client";

import { useState } from "react";
import { GENRES, num, useApi, VIDEO_STATUS, yen } from "@/lib/api";
import { Badge, Card, ErrorBox, PageHeader, Progress, Stat } from "@/components/ui";
import { BarSeries, LineSeries } from "@/components/charts";

export default function Dashboard() {
  const { data: d, error } = useApi<any>("/api/dashboard", 30000);
  const [range, setRange] = useState<"daily" | "weekly" | "monthly">("daily");
  if (error) return <ErrorBox error={error} />;
  if (!d) return <div className="text-sm text-muted">読み込み中…</div>;
  const k = d.kpi;
  const b = d.budget;
  const views = { daily: d.series.daily_views, weekly: d.series.weekly_views, monthly: d.series.monthly_views }[range];
  const xKey = { daily: "day", weekly: "week", monthly: "month" }[range];
  const revenue = mergeRevenue(d.series.revenue);

  return (
    <>
      <PageHeader title="ダッシュボード" desc={d.note} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-6">
        <Stat label="運営アカウント" value={num(k.accounts)} />
        <Stat label="総投稿数（公開確認済み）" value={num(k.posts_total)} />
        <Stat label="本日の投稿数" value={num(k.posts_today)} />
        <Stat label="今月の総再生数" value={num(k.month_views)} />
        <Stat label="今月のフォロワー増加" value={num(k.month_followers)} />
        <Stat label="1本あたり平均再生" value={num(k.avg_views_per_video)} />
        <Stat label="今月の推定売上（見込み）" value={yen(k.month_estimated_revenue)} hint="未確定。利益には含めない" />
        <Stat label="今月の実際の売上（確定）" value={yen(k.month_actual_revenue)} tone="ok" />
        <Stat label="今月のAPI利用料" value={yen(b.api_jpy, 1)} />
        <Stat label="今月の動画制作費" value={yen(k.month_production_cost, 1)} />
        <Stat label="営業利益（確定売上ベース）" value={yen(k.operating_profit)} tone={k.operating_profit != null && k.operating_profit < 0 ? "danger" : "ok"} />
        <Stat label="1本あたり制作コスト" value={yen(k.cost_per_video, 1)} />
      </div>

      <div className="mt-6 grid gap-4 lg:grid-cols-3">
        <Card
          className="lg:col-span-2"
          title="再生数の推移（実測）"
          action={
            <div className="flex gap-1">
              {(["daily", "weekly", "monthly"] as const).map((r) => (
                <button key={r} onClick={() => setRange(r)} className={`rounded-md px-2 py-1 text-xs ${range === r ? "bg-accent/15 text-accent" : "text-muted"}`}>
                  {{ daily: "日別", weekly: "週別", monthly: "月別" }[r]}
                </button>
              ))}
            </div>
          }
        >
          <LineSeries data={views} x={xKey} lines={[{ key: "views", name: "再生数", color: "var(--chart-1)" }]} />
        </Card>
        <Card title="月間予算">
          <div className="tabular text-2xl font-semibold">
            {yen(b.spent_jpy)} <span className="text-sm text-muted">/ {yen(b.monthly_budget_jpy)}</span>
          </div>
          <div className="mt-3">
            <Progress value={(b.usage_ratio || 0) * 100} />
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-2 text-xs text-muted">
            <dt>API実費</dt>
            <dd className="tabular text-right text-fg">{yen(b.api_jpy, 1)}</dd>
            <dt>予約中（生成中の見積）</dt>
            <dd className="tabular text-right text-fg">{yen(b.reserved_jpy, 1)}</dd>
            <dt>その他経費</dt>
            <dd className="tabular text-right text-fg">{yen(b.expenses_jpy)}</dd>
            <dt>残り</dt>
            <dd className={`tabular text-right ${b.remaining_jpy <= 0 ? "text-danger" : "text-accent-2"}`}>{yen(b.remaining_jpy)}</dd>
            <dt>本日の生成</dt>
            <dd className="tabular text-right text-fg">
              {b.generations_today} / {b.daily_generation_limit}本
            </dd>
          </dl>
          {b.stopped && <p className="mt-3 text-xs text-danger">予算上限に達したため、新しい有料生成は停止中です。</p>}
        </Card>
        <Card title="アカウント別 再生数">
          <BarSeries data={d.series.by_account} x="name" bars={[{ key: "views", name: "再生数", color: "var(--chart-1)" }]} />
        </Card>
        <Card title="ジャンル別 再生数">
          <BarSeries data={d.series.by_genre.map((g: any) => ({ ...g, name: GENRES[g.name] || g.name }))} x="name" bars={[{ key: "views", name: "再生数", color: "var(--chart-3)" }]} />
        </Card>
        <Card title="制作パイプライン">
          {d.pipeline.length === 0 ? (
            <p className="text-sm text-muted">データなし</p>
          ) : (
            <ul className="space-y-2">
              {d.pipeline.map((p: any) => (
                <li key={p.status} className="flex items-center justify-between text-sm">
                  <Badge tone={VIDEO_STATUS[p.status]?.tone}>{VIDEO_STATUS[p.status]?.label || p.status}</Badge>
                  <span className="tabular">{p.n}本</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="売上推移（確定・見込み）" className="lg:col-span-2">
          <BarSeries
            data={revenue}
            x="day"
            bars={[
              { key: "confirmed", name: "確定", color: "var(--chart-2)" },
              { key: "estimated", name: "見込み", color: "var(--chart-4)" },
            ]}
          />
        </Card>
        <Card title="コスト推移（API実費）">
          <LineSeries data={d.series.cost} x="day" lines={[{ key: "amount", name: "円", color: "var(--chart-4)" }]} />
        </Card>
      </div>
    </>
  );
}

function mergeRevenue(rows: any[]) {
  const m: Record<string, any> = {};
  for (const r of rows || []) {
    m[r.day] = m[r.day] || { day: r.day, confirmed: 0, estimated: 0 };
    m[r.day][r.status] = r.amount;
  }
  return Object.values(m);
}
