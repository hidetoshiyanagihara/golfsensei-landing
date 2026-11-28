"use client";

import { useState } from "react";
import { api, dt, useApi, yen } from "@/lib/api";
import { ActionButton, Badge, Button, Card, Empty, ErrorBox, PageHeader, Stat, Table } from "@/components/ui";

const TYPES: Record<string, string> = { creator_rewards: "Creator Rewards", affiliate: "アフィリエイト", sponsorship: "企業案件", own_product: "自社商品", own_service: "自社サービス", other: "その他" };
const UNITS: Record<string, string> = { media: "事業A：自社メディア", agency: "事業B：制作・運用代行", saas: "事業C：SaaS" };
const EXP: Record<string, string> = { server: "サーバー", database: "データベース", subscription: "サブスク", ai_api: "AI API（手入力分）", outsourcing: "外注", ads: "広告", other: "その他" };

export default function RevenuePage() {
  const { data: s, error, reload } = useApi<any>("/api/finance/summary");
  const { data: revs, reload: rr } = useApi<any[]>("/api/finance/revenues");
  const { data: exps, reload: re } = useApi<any[]>("/api/finance/expenses");
  const { data: accounts } = useApi<any[]>("/api/accounts");
  const { data: videos } = useApi<any[]>("/api/videos");
  const all = () => { reload(); rr(); re(); };
  const m = s?.month;

  return (
    <>
      <PageHeader title="収益管理" desc={s?.note} />
      <ErrorBox error={error} />
      {m && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
          <Stat label="今月の確定売上" value={yen(m.confirmed_revenue)} tone="ok" />
          <Stat label="今月の見込み売上" value={yen(m.estimated_revenue)} hint="未確定" />
          <Stat label="今月のAPI費用" value={yen(m.api_cost, 1)} />
          <Stat label="今月のその他経費" value={yen(m.other_expenses)} />
          <Stat label="営業利益（確定ベース）" value={yen(m.operating_profit)} tone={m.operating_profit < 0 ? "danger" : "ok"} />
        </div>
      )}
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card title="売上を記録">
          <RevenueForm accounts={accounts || []} videos={videos || []} onSaved={all} />
        </Card>
        <Card title="経費を記録">
          <ExpenseForm videos={videos || []} onSaved={all} />
        </Card>
        <Card title="事業別（全期間）">
          {!s || s.by_business_unit.length === 0 ? (
            <Empty>データなし</Empty>
          ) : (
            <ul className="space-y-2 text-sm">
              {s.by_business_unit.map((u: any, i: number) => (
                <li key={i} className="flex justify-between">
                  <span>
                    {UNITS[u.business_unit]} <Badge tone={u.status === "confirmed" ? "ok" : "warn"}>{u.status === "confirmed" ? "確定" : "見込み"}</Badge>
                  </span>
                  <span className="tabular">{yen(u.amount)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-2">
        <Card title="動画別の損益（確定売上 − 制作費 − 関連経費）">
          {!s || s.by_video.length === 0 ? (
            <Empty>データなし</Empty>
          ) : (
            <Table head={["動画", "確定", "見込み", "制作費", "利益"]}>
              {s.by_video.map((v: any) => (
                <tr key={v.id}>
                  <td className="py-2 pr-4">{v.title}</td>
                  <td className="tabular py-2 pr-4">{yen(v.confirmed_revenue)}</td>
                  <td className="tabular py-2 pr-4 text-muted">{yen(v.estimated_revenue)}</td>
                  <td className="tabular py-2 pr-4">{yen(v.production_cost + v.other_cost, 1)}</td>
                  <td className={`tabular py-2 ${v.profit < 0 ? "text-danger" : "text-accent-2"}`}>{yen(v.profit, 1)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="アカウント別の損益">
          {!s || s.by_account.length === 0 ? (
            <Empty>データなし</Empty>
          ) : (
            <Table head={["アカウント", "確定", "見込み", "制作費", "利益"]}>
              {s.by_account.map((a: any) => (
                <tr key={a.id}>
                  <td className="py-2 pr-4">{a.account_name}</td>
                  <td className="tabular py-2 pr-4">{yen(a.confirmed_revenue)}</td>
                  <td className="tabular py-2 pr-4 text-muted">{yen(a.estimated_revenue)}</td>
                  <td className="tabular py-2 pr-4">{yen(a.production_cost, 1)}</td>
                  <td className={`tabular py-2 ${a.profit < 0 ? "text-danger" : "text-accent-2"}`}>{yen(a.profit, 1)}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="売上の記録">
          {(revs || []).length === 0 ? (
            <Empty>データなし</Empty>
          ) : (
            <Table head={["日付", "種類", "金額", "状態", "紐付け", ""]}>
              {(revs || []).map((r) => (
                <tr key={r.id}>
                  <td className="py-2 pr-4 text-xs text-muted">{dt(r.recorded_at)}</td>
                  <td className="py-2 pr-4">{TYPES[r.revenue_type]}</td>
                  <td className="tabular py-2 pr-4">{yen(r.amount)}</td>
                  <td className="py-2 pr-4">
                    <Badge tone={r.status === "confirmed" ? "ok" : "warn"}>{r.status === "confirmed" ? "確定" : "見込み"}</Badge>
                  </td>
                  <td className="py-2 pr-4 text-xs text-muted">{r.video_title || r.account_name || "—"}</td>
                  <td className="py-2 text-right">
                    {r.status === "estimated" && (
                      <ActionButton size="sm" variant="ghost" confirm="報酬画面などで確定額を確認しましたか？確定にします。" onAction={async () => { await api(`/api/finance/revenues/${r.id}`, { method: "PATCH", json: { status: "confirmed" } }); all(); }}>
                        確定にする
                      </ActionButton>
                    )}
                  </td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
        <Card title="経費の記録">
          {(exps || []).length === 0 ? (
            <Empty>データなし</Empty>
          ) : (
            <Table head={["日付", "種類", "金額", "メモ"]}>
              {(exps || []).map((e) => (
                <tr key={e.id}>
                  <td className="py-2 pr-4 text-xs text-muted">{dt(e.recorded_at)}</td>
                  <td className="py-2 pr-4">{EXP[e.expense_type]}</td>
                  <td className="tabular py-2 pr-4">{yen(e.amount)}</td>
                  <td className="py-2 text-xs text-muted">{e.note}</td>
                </tr>
              ))}
            </Table>
          )}
        </Card>
      </div>
    </>
  );
}

function RevenueForm({ accounts, videos, onSaved }: { accounts: any[]; videos: any[]; onSaved: () => void }) {
  const init = { revenue_type: "affiliate", amount: "", status: "estimated", business_unit: "media", account_id: "", video_id: "", note: "" };
  const [f, setF] = useState<any>(init);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const s = (k: string) => ({ value: f[k], onChange: (e: any) => setF({ ...f, [k]: e.target.value }) });
  return (
    <form
      className="space-y-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setErr(null);
        try {
          await api("/api/finance/revenues", { method: "POST", json: { ...f, amount: Number(f.amount), account_id: f.account_id || null, video_id: f.video_id || null } });
          setF(init);
          onSaved();
        } catch (e) {
          setErr((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="grid grid-cols-2 gap-3">
        <label className="field">
          種類
          <select {...s("revenue_type")}>
            {Object.entries(TYPES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="field">
          金額（円）<input type="number" min={0} required {...s("amount")} />
        </label>
      </div>
      <div className="grid grid-cols-2 gap-3">
        <label className="field">
          状態
          <select {...s("status")}>
            <option value="estimated">見込み（未確定）</option>
            <option value="confirmed">確定</option>
          </select>
        </label>
        <label className="field">
          事業
          <select {...s("business_unit")}>
            {Object.entries(UNITS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      </div>
      <label className="field">
        アカウント
        <select {...s("account_id")}>
          <option value="">—</option>
          {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_name}</option>)}
        </select>
      </label>
      <label className="field">
        動画
        <select {...s("video_id")}>
          <option value="">—</option>
          {videos.map((v) => <option key={v.id} value={v.id}>{v.title}</option>)}
        </select>
      </label>
      <label className="field">
        メモ<input {...s("note")} />
      </label>
      {f.revenue_type === "creator_rewards" && f.status === "confirmed" && (
        <p className="text-xs text-warn">Creator Rewards は TikTok の報酬画面で確定額を確認してから「確定」で記録してください。</p>
      )}
      <ErrorBox error={err} />
      <Button type="submit" busy={busy} className="w-full">記録</Button>
    </form>
  );
}

function ExpenseForm({ videos, onSaved }: { videos: any[]; onSaved: () => void }) {
  const init = { expense_type: "server", amount: "", related_video_id: "", note: "" };
  const [f, setF] = useState<any>(init);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const s = (k: string) => ({ value: f[k], onChange: (e: any) => setF({ ...f, [k]: e.target.value }) });
  return (
    <form
      className="space-y-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setErr(null);
        try {
          await api("/api/finance/expenses", { method: "POST", json: { ...f, amount: Number(f.amount), related_video_id: f.related_video_id || null } });
          setF(init);
          onSaved();
        } catch (e) {
          setErr((e as Error).message);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="grid grid-cols-2 gap-3">
        <label className="field">
          種類
          <select {...s("expense_type")}>
            {Object.entries(EXP).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="field">
          金額（円）<input type="number" min={0} required {...s("amount")} />
        </label>
      </div>
      <label className="field">
        関連する動画
        <select {...s("related_video_id")}>
          <option value="">—</option>
          {videos.map((v) => <option key={v.id} value={v.id}>{v.title}</option>)}
        </select>
      </label>
      <label className="field">
        メモ<input {...s("note")} />
      </label>
      <p className="text-xs text-muted">API利用料は自動で記録されます。ここにはサーバー代などを入力してください（月間予算に含まれます）。</p>
      <ErrorBox error={err} />
      <Button type="submit" busy={busy} className="w-full">記録</Button>
    </form>
  );
}
