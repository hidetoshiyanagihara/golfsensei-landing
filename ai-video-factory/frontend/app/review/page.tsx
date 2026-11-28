"use client";

import Link from "next/link";
import { useState } from "react";
import { dt, useApi, VIDEO_STATUS, yen } from "@/lib/api";
import { Badge, Card, Empty, ErrorBox, MockBadge, PageHeader } from "@/components/ui";

const TABS = [
  { k: "review", l: "承認待ち" },
  { k: "approved", l: "承認済み" },
  { k: "quality_failed", l: "品質NG" },
  { k: "revision_requested", l: "修正依頼" },
  { k: "rejected", l: "却下" },
  { k: "published", l: "公開済み" },
];

export default function ReviewList() {
  const [tab, setTab] = useState("review");
  const { data, error } = useApi<any[]>(`/api/videos?status=${tab}`, 10000);
  return (
    <>
      <PageHeader title="プレビュー・承認" desc="品質チェックに合格した動画だけが承認待ちになります。承認されていない動画は投稿処理に進めません。" />
      <div className="mb-4 flex flex-wrap gap-1">
        {TABS.map((t) => (
          <button key={t.k} onClick={() => setTab(t.k)} className={`rounded-md px-3 py-1.5 text-xs ${tab === t.k ? "bg-accent/15 text-accent" : "text-muted hover:text-fg"}`}>
            {t.l}
          </button>
        ))}
      </div>
      <ErrorBox error={error} />
      {data && data.length === 0 && <Empty>該当する動画はありません。</Empty>}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
        {(data || []).map((v) => (
          <Link key={v.id} href={`/videos/${v.id}`}>
            <Card className="h-full p-3 transition hover:border-accent/50">
              <Thumb id={v.id} token={v.media_token} />
              <div className="mt-2 line-clamp-2 text-sm font-medium">{v.title}</div>
              <div className="mt-1 flex flex-wrap items-center gap-1">
                <Badge tone={VIDEO_STATUS[v.status]?.tone}>{VIDEO_STATUS[v.status]?.label}</Badge>
                <MockBadge on={v.is_mock} />
              </div>
              <div className="mt-2 flex justify-between text-[11px] text-muted">
                <span>品質 {v.quality_score ?? "—"}点</span>
                <span>{yen(v.production_cost, 1)}</span>
              </div>
              <div className="text-[11px] text-muted">{dt(v.created_at)}</div>
            </Card>
          </Link>
        ))}
      </div>
    </>
  );
}

function Thumb({ id, token }: { id: string; token: string | null }) {
  if (!token) return <div className="aspect-[9/16] w-full rounded-lg bg-surface-2" />;
  // eslint-disable-next-line @next/next/no-img-element
  return <img alt="" className="aspect-[9/16] w-full rounded-lg object-cover" src={`/api/files/${id}/thumbnail.jpg?token=${token}`} />;
}
