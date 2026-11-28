"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { api, download, dt, POST_STATUS, useApi } from "@/lib/api";
import { ActionButton, Badge, Button, Card, Empty, ErrorBox, MockBadge, PageHeader } from "@/components/ui";

export default function PostsPage() {
  const { data: posts, error, reload } = useApi<any[]>("/api/posts");
  const { data: settings } = useApi<any>("/api/settings");
  const tiktok = settings?.providers?.find((p: any) => p.key === "tiktok");
  const [month, setMonth] = useState(() => {
    const d = new Date();
    return new Date(d.getFullYear(), d.getMonth(), 1);
  });

  return (
    <>
      <PageHeader
        title="投稿管理"
        desc="初期は人がTikTokアプリで投稿します。「投稿用データを準備」→ ダウンロード → アプリで投稿 → 投稿URLを記録、で「公開確認済み」になります。"
      />
      <div className="mb-4 rounded-lg border border-line bg-surface px-4 py-3 text-xs text-muted">
        TikTok 公式API：
        {tiktok?.direct_post_enabled ? (
          <span className="text-accent-2"> 直接投稿が有効{tiktok.audited ? "（審査済み）" : "（未審査：非公開投稿のみ）"}</span>
        ) : (
          <span> 無効（{tiktok?.message || "未設定"}）。非公式な自動操作は使いません。</span>
        )}
      </div>
      <ErrorBox error={error} />
      <div className="grid gap-4 xl:grid-cols-5">
        <Card
          title={`${month.getFullYear()}年${month.getMonth() + 1}月`}
          className="xl:col-span-2"
          action={
            <div className="flex gap-1">
              <Button size="sm" variant="ghost" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}>
                ←
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}>
                →
              </Button>
            </div>
          }
        >
          <Calendar month={month} posts={posts || []} />
        </Card>
        <div className="space-y-3 xl:col-span-3">
          {posts && posts.length === 0 && <Empty>投稿予定はありません。承認済みの動画から「投稿予約に追加」してください。</Empty>}
          {(posts || [])
            .filter((p) => p.status !== "canceled")
            .map((p) => (
              <PostCard key={p.id} p={p} reload={reload} tiktokEnabled={!!tiktok?.direct_post_enabled} />
            ))}
        </div>
      </div>
    </>
  );
}

function Calendar({ month, posts }: { month: Date; posts: any[] }) {
  const cells = useMemo(() => {
    const first = new Date(month);
    const start = new Date(first);
    start.setDate(1 - first.getDay());
    return Array.from({ length: 42 }, (_, i) => {
      const d = new Date(start);
      d.setDate(start.getDate() + i);
      return d;
    });
  }, [month]);
  const byDay: Record<string, any[]> = {};
  for (const p of posts) {
    const when = p.published_at || p.scheduled_at;
    if (!when || p.status === "canceled") continue;
    const k = new Date(when).toDateString();
    (byDay[k] = byDay[k] || []).push(p);
  }
  return (
    <div className="grid grid-cols-7 gap-1 text-[11px]">
      {["日", "月", "火", "水", "木", "金", "土"].map((d) => (
        <div key={d} className="pb-1 text-center text-muted">
          {d}
        </div>
      ))}
      {cells.map((d) => {
        const items = byDay[d.toDateString()] || [];
        const inMonth = d.getMonth() === month.getMonth();
        const today = d.toDateString() === new Date().toDateString();
        return (
          <div key={d.toISOString()} className={`min-h-16 rounded-md border p-1 ${today ? "border-accent/60" : "border-line"} ${inMonth ? "" : "opacity-40"}`}>
            <div className="tabular text-muted">{d.getDate()}</div>
            {items.map((p) => (
              <div key={p.id} className={`mt-0.5 truncate rounded px-1 ${p.status === "published" ? "bg-accent-2/20 text-accent-2" : "bg-accent/15 text-accent"}`} title={p.video?.title}>
                {p.video?.title}
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

function PostCard({ p, reload, tiktokEnabled }: { p: any; reload: () => void; tiktokEnabled: boolean }) {
  const [url, setUrl] = useState("");
  const [edit, setEdit] = useState(false);
  const [caption, setCaption] = useState(p.caption || "");
  const [when, setWhen] = useState(p.scheduled_at ? toLocal(p.scheduled_at) : "");
  const [privacy, setPrivacy] = useState<string[] | null>(null);
  const [choice, setChoice] = useState("SELF_ONLY");
  const [copied, setCopied] = useState("");
  const tags = (p.hashtags || []).join(" ");
  const copy = async (text: string, what: string) => {
    await navigator.clipboard.writeText(text);
    setCopied(what);
    setTimeout(() => setCopied(""), 1500);
  };

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={POST_STATUS[p.status]?.tone}>{POST_STATUS[p.status]?.label}</Badge>
            <MockBadge on={p.video?.is_mock} />
            {p.method === "tiktok_api" && <Badge tone="info">公式API</Badge>}
          </div>
          <Link href={`/videos/${p.video_id}`} className="mt-1 block font-medium hover:text-accent">
            {p.video?.title}
          </Link>
          <div className="text-xs text-muted">
            {p.account ? `@${p.account.username}` : "アカウント未設定"} · 予定 {dt(p.scheduled_at)}
            {p.published_at && ` · 公開 ${dt(p.published_at)}`}
          </div>
          {p.post_url && (
            <a href={p.post_url} target="_blank" rel="noreferrer" className="block break-all text-xs text-accent underline">
              {p.post_url}
            </a>
          )}
          {p.error_message && <div className="mt-1 text-xs text-danger">{p.error_message}</div>}
        </div>
      </div>

      {edit ? (
        <div className="mt-3 space-y-2">
          <textarea rows={3} value={caption} onChange={(e) => setCaption(e.target.value)} />
          <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
          <div className="flex gap-2">
            <ActionButton size="sm" onAction={async () => { await api(`/api/posts/${p.id}`, { method: "PATCH", json: { caption, scheduled_at: when ? new Date(when).toISOString() : null } }); setEdit(false); reload(); }}>
              保存
            </ActionButton>
            <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>
              キャンセル
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-3 rounded-md bg-surface-2 p-3 text-sm">
          <p className="whitespace-pre-wrap">{p.caption}</p>
          <p className="mt-1 text-accent">{tags}</p>
          {p.video?.ai_label_required ? <p className="mt-2 text-xs text-warn">投稿時に「AI生成コンテンツ」ラベルをオンにしてください。</p> : null}
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        {["draft", "scheduled"].includes(p.status) && (
          <ActionButton size="sm" onAction={async () => { await api(`/api/posts/${p.id}/prepare`, { method: "POST" }); reload(); }}>
            投稿用データを準備
          </ActionButton>
        )}
        {p.status !== "canceled" && (
          <>
            <ActionButton size="sm" variant="outline" onAction={() => download(`/api/videos/${p.video_id}/package`, `post_${p.video_id.slice(0, 8)}.zip`)}>
              動画とテキストをダウンロード
            </ActionButton>
            <Button size="sm" variant="outline" onClick={() => copy(`${p.caption || ""}\n\n${tags}`, "投稿文")}>
              投稿文をコピー
            </Button>
            <Button size="sm" variant="outline" onClick={() => copy(tags, "ハッシュタグ")}>
              ハッシュタグをコピー
            </Button>
          </>
        )}
        {!["published", "processing", "canceled"].includes(p.status) && (
          <>
            <Button size="sm" variant="ghost" onClick={() => setEdit(true)}>
              編集
            </Button>
            <ActionButton size="sm" variant="ghost" confirm="この投稿予定を取り消しますか？" onAction={async () => { await api(`/api/posts/${p.id}/cancel`, { method: "POST" }); reload(); }}>
              取消
            </ActionButton>
          </>
        )}
        {copied && <span className="text-xs text-accent-2">{copied}をコピーしました</span>}
      </div>

      {p.status === "ready" && (
        <div className="mt-4 grid gap-3 border-t border-line pt-3 md:grid-cols-2">
          <div className="space-y-2">
            <div className="text-xs text-muted">投稿完了チェック（TikTokアプリで投稿した後）</div>
            <input placeholder="https://www.tiktok.com/@.../video/..." value={url} onChange={(e) => setUrl(e.target.value)} />
            <ActionButton size="sm" disabled={!url} onAction={async () => { await api(`/api/posts/${p.id}/confirm-manual`, { method: "POST", json: { post_url: url } }); reload(); }}>
              投稿完了を記録
            </ActionButton>
          </div>
          <div className="space-y-2">
            <div className="text-xs text-muted">TikTok 公式APIで投稿</div>
            {!tiktokEnabled && <p className="text-xs text-muted">無効（設定画面を参照）。</p>}
            {tiktokEnabled && !privacy && (
              <ActionButton size="sm" variant="outline" onAction={async () => { const info = await api(`/api/tiktok/creator-info?account_id=${p.account_id}`); setPrivacy(info.privacy_level_options || []); }}>
                投稿者情報を確認
              </ActionButton>
            )}
            {tiktokEnabled && privacy && (
              <>
                <select value={choice} onChange={(e) => setChoice(e.target.value)}>
                  {privacy.map((o) => (
                    <option key={o} value={o}>
                      {o}
                    </option>
                  ))}
                </select>
                <ActionButton size="sm" confirm="TikTokに送信します。よろしいですか？" onAction={async () => { await api(`/api/posts/${p.id}/publish-tiktok`, { method: "POST", json: { privacy_level: choice } }); reload(); }}>
                  公式APIで送信
                </ActionButton>
              </>
            )}
          </div>
        </div>
      )}
      {p.status === "processing" && (
        <div className="mt-3">
          <ActionButton size="sm" variant="outline" onAction={async () => { await api(`/api/posts/${p.id}/sync-status`, { method: "POST" }); reload(); }}>
            TikTokの処理状況を確認
          </ActionButton>
        </div>
      )}
    </Card>
  );
}

function toLocal(iso: string) {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
