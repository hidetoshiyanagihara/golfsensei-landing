"use client";

import { useEffect, useState } from "react";
import { api, dt, useApi, yen } from "@/lib/api";
import { ActionButton, Badge, Card, ErrorBox, PageHeader, Table } from "@/components/ui";

export default function SettingsPage() {
  const { data: s, error, reload } = useApi<any>("/api/settings");
  const { data: usage } = useApi<any>("/api/finance/usage");
  const { data: accounts } = useApi<any[]>("/api/accounts");
  const { data: jobs } = useApi<any[]>("/api/jobs");
  const [f, setF] = useState<any>(null);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (s) setF({ ...s.organization_settings, notify_email: s.organization_settings.notify_email || "" });
    const q = new URLSearchParams(window.location.search).get("tiktok");
    if (q) setMsg(q === "connected" ? "TikTokアカウントを連携しました。" : `TikTok連携に失敗しました（${q}）`);
  }, [s]);

  if (error) return <ErrorBox error={error} />;
  if (!s || !f) return <div className="text-sm text-muted">読み込み中…</div>;

  return (
    <>
      <PageHeader title="設定" desc={s.runtime.secrets_note} />
      {msg && <div className="mb-4 rounded-lg border border-line bg-surface px-4 py-2 text-sm">{msg}</div>}
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title={<span>接続状況 <Badge tone={s.mode === "production" ? "ok" : "warn"}>{s.mode_label}</Badge></span>}>
          <ul className="divide-y divide-line">
            {s.providers.map((p: any) => (
              <li key={p.key} className="py-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">{p.label}</span>
                  {p.connected ? <Badge tone={p.is_mock ? "warn" : "ok"}>{p.is_mock ? "モック" : "接続OK"}</Badge> : <Badge tone="danger">未接続</Badge>}
                </div>
                <div className="mt-1 text-xs text-muted">
                  {p.provider} — {p.message}
                </div>
                {p.env.length > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {p.env.map((e: string) => (
                      <code key={e} className="rounded bg-surface-2 px-1.5 py-0.5 text-[10px] text-muted">
                        {e}
                      </code>
                    ))}
                    {p.signup_url && (
                      <a href={p.signup_url} target="_blank" rel="noreferrer" className="text-[11px] text-accent underline">
                        取得先
                      </a>
                    )}
                  </div>
                )}
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-muted">
            モデル：{s.runtime.claude_model}（effort {s.runtime.claude_effort}）／ 1本あたりAI映像シーン数：{s.runtime.ai_video_scenes_per_video}／ 再試行上限：{s.runtime.job_max_attempts}回 ／ 為替：{s.runtime.usd_jpy}円/$
          </p>
        </Card>

        <Card title="予算と生成上限">
          <form
            className="space-y-3"
            onSubmit={async (e) => {
              e.preventDefault();
            }}
          >
            <div className="grid grid-cols-2 gap-3">
              <label className="field">
                月額予算上限（円）
                <input type="number" min={0} value={f.monthly_budget_jpy} onChange={(e) => setF({ ...f, monthly_budget_jpy: e.target.value })} />
              </label>
              <label className="field">
                1動画あたりの生成予算（円）
                <input type="number" min={0} value={f.per_video_budget_jpy} onChange={(e) => setF({ ...f, per_video_budget_jpy: e.target.value })} />
              </label>
              <label className="field">
                1日の生成上限（本）
                <input type="number" min={0} value={f.daily_generation_limit} onChange={(e) => setF({ ...f, daily_generation_limit: e.target.value })} />
              </label>
              <label className="field">
                通知先メール（記録のみ・送信は未実装）
                <input type="email" value={f.notify_email} onChange={(e) => setF({ ...f, notify_email: e.target.value })} />
              </label>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={!!f.notify_on_budget} onChange={(e) => setF({ ...f, notify_on_budget: e.target.checked })} />
              予算超過・80%到達を通知
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={!!f.notify_on_error} onChange={(e) => setF({ ...f, notify_on_error: e.target.checked })} />
              生成エラーを通知
            </label>
            <label className="flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked disabled />
              投稿には人の承認が必須（変更不可）
            </label>
            <ActionButton
              onAction={async () => {
                await api("/api/settings", {
                  method: "PATCH",
                  json: {
                    monthly_budget_jpy: Number(f.monthly_budget_jpy), per_video_budget_jpy: Number(f.per_video_budget_jpy),
                    daily_generation_limit: Number(f.daily_generation_limit), notify_email: f.notify_email || null,
                    notify_on_budget: !!f.notify_on_budget, notify_on_error: !!f.notify_on_error,
                  },
                });
                reload();
                setMsg("設定を保存しました。");
              }}
            >
              保存
            </ActionButton>
          </form>
          <div className="mt-4 rounded-lg bg-surface-2 p-3 text-xs text-muted">
            今月の使用額 {yen(s.budget.spent_jpy)} / {yen(s.budget.monthly_budget_jpy)}（残り {yen(s.budget.remaining_jpy)}）。上限に達すると新しい有料生成は止まります。
          </div>
        </Card>

        <Card title="TikTok アカウント連携（公式 OAuth）">
          <p className="mb-3 text-xs text-muted">
            TikTok for Developers でアプリを作成し、Content Posting API（video.publish）を申請してください。審査（audit）前は非公開（SELF_ONLY）投稿しかできません。
          </p>
          <ul className="space-y-2">
            {(accounts || []).filter((a) => a.platform === "tiktok").map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-2 text-sm">
                <span>
                  {a.account_name} <span className="text-muted">@{a.username}</span> {a.has_tiktok_token && <Badge tone="ok">連携済み</Badge>}
                </span>
                <ActionButton size="sm" variant="outline" onAction={async () => { const r = await api(`/api/tiktok/oauth/start?account_id=${a.id}`); window.location.href = r.authorize_url; }}>
                  {a.has_tiktok_token ? "再連携" : "連携する"}
                </ActionButton>
              </li>
            ))}
          </ul>
        </Card>

        <Card title="今月のAPI利用（サービス別）">
          {!usage || usage.by_provider.length === 0 ? (
            <p className="text-sm text-muted">データなし</p>
          ) : (
            <Table head={["サービス", "呼び出し", "費用", "キャッシュ利用", "失敗", "平均時間"]}>
              {usage.by_provider.map((u: any) => (
                <tr key={u.provider}>
                  <td className="py-2 pr-4">{u.provider}</td>
                  <td className="tabular py-2 pr-4">{u.calls}</td>
                  <td className="tabular py-2 pr-4">{yen(u.cost, 2)}</td>
                  <td className="tabular py-2 pr-4">{u.cache_hits}</td>
                  <td className="tabular py-2 pr-4">{u.failures}</td>
                  <td className="tabular py-2">{u.avg_ms ? `${(u.avg_ms / 1000).toFixed(1)}秒` : "—"}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>

        <Card title="ジョブ履歴" className="xl:col-span-2">
          <Table head={["作成", "種類", "状態", "試行", "エラー"]}>
            {(jobs || []).slice(0, 20).map((j) => (
              <tr key={j.id}>
                <td className="py-2 pr-4 text-xs text-muted">{dt(j.created_at)}</td>
                <td className="py-2 pr-4">{j.job_type}</td>
                <td className="py-2 pr-4">
                  <Badge tone={j.status === "completed" ? "ok" : j.status === "running" ? "info" : j.status === "queued" ? "neutral" : "danger"}>{j.status}</Badge>
                </td>
                <td className="tabular py-2 pr-4">
                  {j.attempts}/{j.max_attempts}
                </td>
                <td className="py-2 text-xs text-danger">{j.error_message}</td>
              </tr>
            ))}
          </Table>
        </Card>
      </div>
    </>
  );
}
