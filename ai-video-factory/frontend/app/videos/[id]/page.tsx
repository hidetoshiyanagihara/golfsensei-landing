"use client";

import Link from "next/link";
import { use, useState } from "react";
import { api, download, dt, useApi, VIDEO_STATUS, yen } from "@/lib/api";
import { ActionButton, Badge, Button, Card, ErrorBox, MockBadge, PageHeader, Table } from "@/components/ui";

export default function VideoPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { data: v, error, reload } = useApi<any>(`/api/videos/${id}`);
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  const [comment, setComment] = useState("");
  const [schedule, setSchedule] = useState("");

  if (error) return <ErrorBox error={error} />;
  if (!v) return <div className="text-sm text-muted">読み込み中…</div>;
  const rep = v.quality_report;
  const script = v.idea?.script || {};
  const allChecked = (v.human_checks || []).every((c: any) => checks[c.key]);
  const canApprove = v.status === "review" && rep?.required_passed;
  const approved = v.status === "approved" || v.status === "published";
  const activePost = (v.posts || []).find((p: any) => p.status !== "canceled");

  return (
    <>
      <PageHeader
        title={v.title}
        desc={
          <span className="flex flex-wrap items-center gap-2">
            <Badge tone={VIDEO_STATUS[v.status]?.tone}>{VIDEO_STATUS[v.status]?.label}</Badge>
            <MockBadge on={v.is_mock} />
            <span>
              {v.duration ? `${v.duration}秒` : ""} · {v.resolution || ""} · 制作費 {yen(v.production_cost, 1)}（見積 {yen(v.estimated_cost, 1)}）
            </span>
          </span>
        }
        action={<Link href="/review" className="text-sm text-muted hover:text-fg">← 一覧へ</Link>}
      />
      {v.is_mock ? (
        <div className="mb-4 rounded-lg border border-warn/40 bg-warn/10 px-4 py-2 text-sm text-warn">
          モックモードで生成した動画です（文章はテンプレート、映像に「MOCK」表示あり）。投稿には本番モードで生成し直してください。
        </div>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,360px)_1fr]">
        <div className="space-y-4">
          <Card className="p-3">
            {v.media_token ? (
              <video
                key={v.media_token}
                controls
                playsInline
                preload="metadata"
                poster={`/api/files/${id}/thumbnail.jpg?token=${v.media_token}`}
                className="aspect-[9/16] w-full rounded-lg bg-black"
                src={`/api/files/${id}/final.mp4?token=${v.media_token}`}
              />
            ) : (
              <div className="flex aspect-[9/16] items-center justify-center rounded-lg bg-surface-2 text-sm text-muted">{v.current_step || "未生成"}</div>
            )}
            {v.media_token && (
              <a className="mt-2 block text-center text-xs text-muted underline" href={`/api/files/${id}/subtitles.srt?token=${v.media_token}`} target="_blank">
                字幕ファイル（SRT）を開く
              </a>
            )}
          </Card>

          <Card title="承認">
            {!canApprove && !approved && (
              <p className="text-sm text-muted">
                {v.status === "quality_failed" ? "必須の品質チェックに不合格のため承認できません。再生成してください。" : "承認待ちの状態ではありません。"}
              </p>
            )}
            {canApprove && (
              <div className="space-y-3">
                <p className="text-xs text-muted">AIや自動チェックは安全性・権利関係を保証しません。以下を人が確認してください。</p>
                {(v.human_checks || []).map((c: any) => (
                  <label key={c.key} className="flex items-start gap-2 text-sm">
                    <input type="checkbox" className="mt-0.5" checked={!!checks[c.key]} onChange={(e) => setChecks({ ...checks, [c.key]: e.target.checked })} />
                    <span>{c.label}</span>
                  </label>
                ))}
                <textarea rows={2} placeholder="コメント（任意）" value={comment} onChange={(e) => setComment(e.target.value)} />
                <div className="flex flex-wrap gap-2">
                  <ActionButton disabled={!allChecked} onAction={async () => { await api(`/api/videos/${id}/approve`, { method: "POST", json: { checklist: checks, comment } }); reload(); }}>
                    承認
                  </ActionButton>
                  <ActionButton variant="outline" onAction={async () => { await api(`/api/videos/${id}/request-revision`, { method: "POST", json: { comment } }); reload(); }}>
                    修正依頼
                  </ActionButton>
                  <ActionButton variant="danger" confirm="却下します。よろしいですか？" onAction={async () => { await api(`/api/videos/${id}/reject`, { method: "POST", json: { comment } }); reload(); }}>
                    却下
                  </ActionButton>
                </div>
              </div>
            )}
            {approved && (
              <div className="space-y-3">
                <p className="text-sm text-accent-2">承認済みです。投稿用データを準備できます。</p>
                {!activePost && (
                  <div className="space-y-2">
                    <label className="field">
                      投稿予定日時
                      <input type="datetime-local" value={schedule} onChange={(e) => setSchedule(e.target.value)} />
                    </label>
                    <ActionButton
                      onAction={async () => {
                        await api("/api/posts", { method: "POST", json: { video_id: id, scheduled_at: schedule ? new Date(schedule).toISOString() : null } });
                        reload();
                      }}
                    >
                      投稿予約に追加
                    </ActionButton>
                  </div>
                )}
                {activePost && (
                  <p className="text-xs text-muted">
                    投稿予定：{dt(activePost.scheduled_at)}（<Link href="/posts" className="text-accent">投稿管理で確認</Link>）
                  </p>
                )}
                <ActionButton variant="outline" onAction={() => download(`/api/videos/${id}/package`, `post_${id.slice(0, 8)}.zip`)}>
                  投稿用ファイルをダウンロード
                </ActionButton>
                {v.status === "approved" && (
                  <ActionButton variant="danger" size="sm" confirm="承認を取り消し、却下にします。未公開の投稿予定も取り消されます。" onAction={async () => { await api(`/api/videos/${id}/reject`, { method: "POST", json: { comment: "承認取消" } }); reload(); }}>
                    承認を取り消す
                  </ActionButton>
                )}
              </div>
            )}
            {["quality_failed", "rejected", "revision_requested", "error"].includes(v.status) && (
              <div className="mt-3 flex flex-wrap gap-2 border-t border-line pt-3">
                <Link href="/ideas" className="rounded-lg border border-line px-3 py-1.5 text-sm hover:bg-surface-2">台本を修正する</Link>
                <ActionButton variant="outline" onAction={async () => { await api(`/api/ideas/${v.idea_id}/produce`, { method: "POST", json: { regenerate: true } }); window.location.href = "/studio"; }}>
                  再生成
                </ActionButton>
              </div>
            )}
          </Card>
        </div>

        <div className="space-y-4">
          {rep && (
            <Card
              title="品質評価"
              action={
                <div className="text-right">
                  <span className="tabular text-2xl font-semibold">{rep.score}</span>
                  <span className="text-sm text-muted"> / 100</span>
                  <div>
                    <Badge tone={rep.verdict === "post_candidate" ? "ok" : rep.verdict === "improve_candidate" ? "warn" : "danger"}>{rep.verdict_label}</Badge>
                  </div>
                </div>
              }
            >
              <p className="mb-3 text-xs text-muted">{rep.score_kind_label}</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {Object.keys(rep.weights).map((k) => (
                  <div key={k} className="flex items-center gap-2 text-xs">
                    <span className="w-28 text-muted">{rep.labels[k]}</span>
                    <span className="h-1.5 flex-1 rounded-full bg-surface-2">
                      <span className="block h-full rounded-full bg-accent" style={{ width: `${(rep.scores[k] / rep.weights[k]) * 100}%` }} />
                    </span>
                    <span className="tabular w-12 text-right">
                      {rep.scores[k]}/{rep.weights[k]}
                    </span>
                  </div>
                ))}
              </div>
              <div className="mt-4 text-xs text-muted">自動チェック（実測）</div>
              <ul className="mt-2 space-y-1">
                {rep.checks.map((c: any) => (
                  <li key={c.key} className="flex items-start gap-2 text-sm">
                    <span className={c.passed ? "text-accent-2" : c.required ? "text-danger" : "text-warn"}>{c.passed ? "✓" : "✕"}</span>
                    <span className="flex-1">
                      {c.label}
                      {!c.required && <span className="text-xs text-muted">（参考）</span>}
                    </span>
                    <span className="tabular text-xs text-muted">{c.detail}</span>
                  </li>
                ))}
              </ul>
              {(rep.comments || []).length > 0 && <p className="mt-3 text-xs text-muted">{rep.comments.join(" / ")}</p>}
              <p className="mt-2 text-[11px] text-muted">{rep.note}</p>
            </Card>
          )}

          <Card title="投稿文・ハッシュタグ">
            <p className="whitespace-pre-wrap text-sm">{script.caption || "—"}</p>
            <p className="mt-2 text-sm text-accent">{(script.hashtags || []).join(" ")}</p>
            <div className="mt-3 space-y-2 text-xs">
              <Badge tone={v.ai_label_required ? "warn" : "neutral"}>AI生成ラベル：{v.ai_label_required ? "必要" : "不要"}</Badge>
              <p className="text-muted">CTA：{script.cta || "—"}</p>
            </div>
          </Card>

          <Card title="台本">
            <ol className="space-y-2 text-sm">
              {(v.scenes || []).map((s: any) => (
                <li key={s.id} className="grid grid-cols-[32px_1fr_auto] gap-2">
                  <span className="tabular text-xs text-muted">#{s.scene_number}</span>
                  <span>
                    {s.narration}
                    {s.error_message && <span className="block text-xs text-warn">{s.error_message}</span>}
                  </span>
                  <span className="text-xs text-muted">
                    {s.duration ? `${s.duration.toFixed(1)}秒` : ""} · {s.provider || ""}
                  </span>
                </li>
              ))}
            </ol>
          </Card>

          <Card title="使用素材・権利情報">
            {(v.assets || []).map((a: any) => (
              <div key={a.id} className="text-sm">
                <div>
                  素材：<span className="text-muted">{a.source}</span>
                </div>
                <div className="text-xs text-muted">{a.license_info}</div>
              </div>
            ))}
            <p className="mt-2 text-xs text-muted">音源：BGMは使用していません（ナレーションのみ）。</p>
          </Card>

          <Card title="API利用と費用">
            <Table head={["サービス", "処理", "実費", "見積", "状態", "キャッシュ"]}>
              {(v.usage || []).map((u: any, i: number) => (
                <tr key={i}>
                  <td className="py-1.5 pr-4">{u.provider}</td>
                  <td className="py-1.5 pr-4">{u.operation}</td>
                  <td className="tabular py-1.5 pr-4">{yen(u.cost, 2)}</td>
                  <td className="tabular py-1.5 pr-4">{yen(u.estimated_cost, 2)}</td>
                  <td className="py-1.5 pr-4">{u.status}</td>
                  <td className="py-1.5">{u.cache_hit ? "利用" : ""}</td>
                </tr>
              ))}
            </Table>
          </Card>

          {(v.approvals || []).length > 0 && (
            <Card title="承認履歴">
              <ul className="space-y-2 text-sm">
                {v.approvals.map((a: any) => (
                  <li key={a.id} className="flex flex-wrap items-center gap-2">
                    <Badge tone={a.status === "approved" ? "ok" : a.status === "rejected" ? "danger" : "warn"}>{a.status}</Badge>
                    <span className="text-muted">{a.approver_email}</span>
                    <span className="text-xs text-muted">{dt(a.approved_at)}</span>
                    {a.comment && <span>— {a.comment}</span>}
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
