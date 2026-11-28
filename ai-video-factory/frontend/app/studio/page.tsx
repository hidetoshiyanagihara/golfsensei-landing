"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { api, dt, useApi, VIDEO_STATUS, yen } from "@/lib/api";
import { ActionButton, Badge, Card, Empty, ErrorBox, MockBadge, PageHeader, Progress, Table } from "@/components/ui";

export default function StudioPage() {
  return (
    <Suspense>
      <Studio />
    </Suspense>
  );
}

function Studio() {
  const params = useSearchParams();
  const { data: ideas, reload: reloadIdeas } = useApi<any[]>("/api/ideas?status=adopted");
  const anyActive = (v: any[] | null) => (v || []).some((x) => ["queued", "generating", "editing", "quality_check", "regen_pending"].includes(x.status));
  const [fast, setFast] = useState(true);
  const { data: videos, error, reload } = useApi<any[]>("/api/videos", fast ? 2500 : 15000);
  useEffect(() => setFast(anyActive(videos)), [videos]);
  const ready = (ideas || []).filter((i) => i.script);

  return (
    <>
      <PageHeader title="AI動画制作室" desc="採用した企画から動画を生成します。生成前に費用を見積もり、予算・1本あたり上限・本日の上限を確認します。" />
      <div className="grid gap-4 xl:grid-cols-5">
        <Card title="制作できる企画（採用済み・台本あり）" className="xl:col-span-2">
          {ready.length === 0 && <Empty>AI企画室で企画を「採用」し、台本を生成してください。</Empty>}
          <div className="space-y-3">
            {ready.map((i) => (
              <ProduceRow key={i.id} idea={i} highlight={params.get("idea") === i.id} onDone={() => { reload(); reloadIdeas(); }} />
            ))}
          </div>
        </Card>
        <Card title="生成ジョブ" className="xl:col-span-3">
          <ErrorBox error={error} />
          {videos && videos.length === 0 && <Empty>まだ動画はありません。</Empty>}
          {videos && videos.length > 0 && (
            <Table head={["動画", "状態", "進行状況", "費用（実費 / 見積）", "作成", ""]}>
              {videos.map((v) => (
                <tr key={v.id}>
                  <td className="py-3 pr-4">
                    <div className="font-medium">{v.title}</div>
                    <div className="mt-0.5 flex gap-1">
                      <MockBadge on={v.is_mock} />
                      {v.attempt_no > 1 && <Badge>{v.attempt_no}回目</Badge>}
                    </div>
                  </td>
                  <td className="py-3 pr-4">
                    <Badge tone={VIDEO_STATUS[v.status]?.tone}>{VIDEO_STATUS[v.status]?.label || v.status}</Badge>
                  </td>
                  <td className="w-48 py-3 pr-4">
                    <Progress value={v.progress} />
                    <div className="mt-1 text-[11px] text-muted">{v.current_step}</div>
                    {v.error_message && <div className="mt-1 max-w-xs text-[11px] text-danger">{v.error_message}</div>}
                  </td>
                  <td className="tabular py-3 pr-4 text-xs">
                    {yen(v.production_cost, 1)} / {yen(v.estimated_cost, 1)}
                  </td>
                  <td className="py-3 pr-4 text-xs text-muted">{dt(v.created_at)}</td>
                  <td className="py-3 text-right whitespace-nowrap">
                    {["error", "budget_stopped", "quality_failed"].includes(v.status) && (
                      <ActionButton size="sm" variant="outline" confirm="同じ動画を再実行します（上限あり）。よろしいですか？" onAction={async () => { await api(`/api/videos/${v.id}/retry`, { method: "POST" }); reload(); }}>
                        再実行
                      </ActionButton>
                    )}
                    {v.thumbnail_url && (
                      <Link className="ml-2 text-xs text-accent" href={`/videos/${v.id}`}>
                        プレビュー →
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </div>
    </>
  );
}

function ProduceRow({ idea, highlight, onDone }: { idea: any; highlight: boolean; onDone: () => void }) {
  const [est, setEst] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    api(`/api/ideas/${idea.id}/estimate`).then(setEst).catch((e) => setErr(e.message));
  }, [idea.id, idea.video_count]);
  return (
    <div className={`rounded-lg border p-3 ${highlight ? "border-accent/60" : "border-line"}`}>
      <div className="flex items-start justify-between gap-2">
        <div>
          <div className="text-sm font-medium">{idea.title}</div>
          <div className="mt-1 flex flex-wrap gap-1">
            <Badge>{idea.script.scenes.length}シーン / 約{idea.script.total_duration_sec}秒</Badge>
            <MockBadge on={idea.is_mock} />
            {idea.video_count > 0 && <Badge tone="info">作成済み {idea.video_count}本</Badge>}
          </div>
        </div>
      </div>
      <ErrorBox error={err} />
      {est && (
        <div className="mt-2 rounded-md bg-surface-2 p-2 text-xs">
          <div className="flex justify-between">
            <span className="text-muted">見積もり</span>
            <span className="tabular font-semibold">{yen(est.total_jpy, 1)}</span>
          </div>
          {est.lines.map((l: any, i: number) => (
            <div key={i} className="flex justify-between text-muted">
              <span>{l.item}</span>
              <span className="tabular">{l.jpy === null ? l.note : yen(l.jpy, 1)}</span>
            </div>
          ))}
          <div className="mt-1 flex justify-between text-muted">
            <span>予算残り / 本日</span>
            <span className="tabular">
              {yen(est.budget.remaining_jpy)} / {est.budget.generations_today}/{est.budget.daily_generation_limit}本
            </span>
          </div>
        </div>
      )}
      <div className="mt-2 flex gap-2">
        {idea.video_count === 0 ? (
          <ActionButton size="sm" disabled={est && !est.can_start} onAction={async () => { await api(`/api/ideas/${idea.id}/produce`, { method: "POST", json: {} }); onDone(); }}>
            動画を生成
          </ActionButton>
        ) : (
          <ActionButton size="sm" variant="outline" disabled={est && !est.can_start} confirm="この企画の動画をもう1本作り直します（費用が発生する場合があります）。" onAction={async () => { await api(`/api/ideas/${idea.id}/produce`, { method: "POST", json: { regenerate: true } }); onDone(); }}>
            再生成
          </ActionButton>
        )}
      </div>
      {est && !est.can_start && <p className="mt-1 text-xs text-danger">予算・1本あたり上限・本日の上限のいずれかを超えるため開始できません。</p>}
    </div>
  );
}
