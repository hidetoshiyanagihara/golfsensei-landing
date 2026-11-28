"use client";

import { useState } from "react";
import { api, num, useApi, yen } from "@/lib/api";
import { ActionButton, Badge, Button, Card, Empty, ErrorBox, PageHeader, Table } from "@/components/ui";

const PLATFORMS: Record<string, string> = { tiktok: "TikTok", youtube_shorts: "YouTube Shorts（今後対応）", instagram_reels: "Instagram Reels（今後対応）" };
const MONET: Record<string, string> = { not_monetized: "未収益化", applying: "申請中", monetized: "収益化済み" };
const STATUS: Record<string, { l: string; t: any }> = { active: { l: "運用中", t: "ok" }, paused: { l: "一時停止", t: "warn" }, stopped: { l: "停止", t: "danger" } };

const blank = { platform: "tiktok", account_name: "", username: "", niche: "", target_audience: "", posting_frequency: "1日1本", account_url: "", monetization_status: "not_monetized", followers: "" };

export default function AccountsPage() {
  const { data, error, reload } = useApi<any[]>("/api/accounts");
  const [form, setForm] = useState<any>(blank);
  const [editing, setEditing] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    const body: any = { ...form, followers: form.followers === "" ? null : Number(form.followers), account_url: form.account_url || null };
    try {
      if (editing) {
        delete body.platform;
        await api(`/api/accounts/${editing}`, { method: "PATCH", json: body });
      } else await api("/api/accounts", { method: "POST", json: body });
      setForm(blank);
      setEditing(null);
      reload();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const f = (k: string) => ({ value: form[k] ?? "", onChange: (e: any) => setForm({ ...form, [k]: e.target.value }) });

  return (
    <>
      <PageHeader title="アカウント管理" desc="運用するSNSアカウント。初期はTikTokを優先。再生数・収益は実測値のみ集計します。" />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title={editing ? "アカウントを編集" : "アカウントを追加"}>
          <form onSubmit={save} className="space-y-3">
            <label className="field">
              プラットフォーム
              <select {...f("platform")} disabled={!!editing}>
                {Object.entries(PLATFORMS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              アカウント名<input required {...f("account_name")} />
            </label>
            <label className="field">
              ユーザー名（@なし）<input required {...f("username")} />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="field">
                ジャンル<input {...f("niche")} placeholder="AI活用" />
              </label>
              <label className="field">
                投稿頻度<input {...f("posting_frequency")} />
              </label>
            </div>
            <label className="field">
              ターゲット<input {...f("target_audience")} placeholder="20〜40代の会社員" />
            </label>
            <label className="field">
              アカウントURL<input type="url" {...f("account_url")} placeholder="https://www.tiktok.com/@..." />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="field">
                収益化状況
                <select {...f("monetization_status")}>
                  {Object.entries(MONET).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                フォロワー数（実数）<input type="number" min={0} {...f("followers")} />
              </label>
            </div>
            <ErrorBox error={err} />
            <div className="flex gap-2">
              <Button type="submit" busy={busy}>
                {editing ? "保存" : "追加"}
              </Button>
              {editing && (
                <Button type="button" variant="ghost" onClick={() => { setEditing(null); setForm(blank); }}>
                  キャンセル
                </Button>
              )}
            </div>
          </form>
        </Card>
        <Card title="登録済みアカウント" className="lg:col-span-2">
          <ErrorBox error={error} />
          {data && data.length === 0 && <Empty>まだアカウントがありません。左のフォームから追加してください。</Empty>}
          {data && data.length > 0 && (
            <Table head={["アカウント", "ジャンル / ターゲット", "フォロワー", "投稿数", "月間再生", "月間収益（確定）", "状態", ""]}>
              {data.map((a) => (
                <tr key={a.id}>
                  <td className="py-3 pr-4">
                    <div className="font-medium">{a.account_name}</div>
                    <div className="text-xs text-muted">
                      {PLATFORMS[a.platform]?.split("（")[0]} @{a.username} {a.has_tiktok_token && <Badge tone="ok">API連携済</Badge>}
                    </div>
                  </td>
                  <td className="py-3 pr-4 text-xs text-muted">
                    {a.niche || "—"}
                    <br />
                    {a.target_audience || ""}
                  </td>
                  <td className="tabular py-3 pr-4">{num(a.followers)}</td>
                  <td className="tabular py-3 pr-4">{num(a.post_count)}</td>
                  <td className="tabular py-3 pr-4">{num(a.monthly_views)}</td>
                  <td className="tabular py-3 pr-4">{yen(a.monthly_revenue)}</td>
                  <td className="py-3 pr-4">
                    <Badge tone={STATUS[a.status]?.t}>{STATUS[a.status]?.l}</Badge>
                    <div className="mt-1 text-[11px] text-muted">{MONET[a.monetization_status]}</div>
                  </td>
                  <td className="py-3 text-right whitespace-nowrap">
                    <Button size="sm" variant="ghost" onClick={() => { setEditing(a.id); setForm({ ...blank, ...a, followers: a.followers ?? "", account_url: a.account_url ?? "" }); }}>
                      編集
                    </Button>
                    {a.status === "active" ? (
                      <ActionButton size="sm" variant="ghost" onAction={async () => { await api(`/api/accounts/${a.id}`, { method: "PATCH", json: { status: "paused" } }); reload(); }}>
                        停止
                      </ActionButton>
                    ) : (
                      <ActionButton size="sm" variant="ghost" onAction={async () => { await api(`/api/accounts/${a.id}`, { method: "PATCH", json: { status: "active" } }); reload(); }}>
                        再開
                      </ActionButton>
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
