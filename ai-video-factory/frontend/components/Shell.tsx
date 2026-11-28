"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { ReactNode, useEffect, useState } from "react";
import { api, getToken, setToken, useApi } from "@/lib/api";
import { Badge } from "./ui";

const NAV = [
  { href: "/", label: "ダッシュボード" },
  { href: "/accounts", label: "アカウント管理" },
  { href: "/ideas", label: "AI企画室" },
  { href: "/studio", label: "AI動画制作室" },
  { href: "/review", label: "プレビュー・承認" },
  { href: "/posts", label: "投稿管理" },
  { href: "/analytics", label: "分析室" },
  { href: "/revenue", label: "収益管理" },
  { href: "/settings", label: "設定" },
];

export function Shell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [open, setOpen] = useState(false);
  const isLogin = path === "/login";

  useEffect(() => {
    if (!isLogin && !getToken()) router.replace("/login");
    else setReady(true);
  }, [isLogin, router]);

  const { data: me } = useApi<any>(ready && !isLogin ? "/api/auth/me" : null);
  const { data: notes, reload: reloadNotes } = useApi<any[]>(ready && !isLogin ? "/api/notifications" : null, 15000);
  const unread = (notes || []).filter((n) => !n.read);

  if (isLogin) return <>{children}</>;
  if (!ready) return null;

  return (
    <div className="min-h-screen md:flex">
      <aside className={`${open ? "block" : "hidden"} border-b border-line bg-surface md:block md:min-h-screen md:w-60 md:shrink-0 md:border-b-0 md:border-r`}>
        <div className="hidden px-5 py-6 md:block">
          <Logo />
        </div>
        <nav className="flex flex-col gap-0.5 px-3 pb-4">
          {NAV.map((n) => {
            const active = n.href === "/" ? path === "/" : path.startsWith(n.href) || (n.href === "/review" && path.startsWith("/videos"));
            return (
              <Link
                key={n.href}
                href={n.href}
                onClick={() => setOpen(false)}
                className={`rounded-lg px-3 py-2 text-sm transition ${active ? "bg-accent/10 text-accent" : "text-muted hover:bg-surface-2 hover:text-fg"}`}
              >
                {n.label}
              </Link>
            );
          })}
        </nav>
        {me && (
          <div className="border-t border-line px-5 py-4 text-xs text-muted">
            <div className="truncate">{me.email}</div>
            <div className="mt-1 flex items-center gap-2">
              <span>{me.organizations?.find((o: any) => o.id === me.organization_id)?.name}</span>
              <Badge>{me.role}</Badge>
            </div>
            <button
              className="mt-3 text-muted underline hover:text-fg"
              onClick={() => {
                setToken(null);
                router.replace("/login");
              }}
            >
              ログアウト
            </button>
          </div>
        )}
      </aside>
      <div className="min-w-0 flex-1">
        <header className="sticky top-0 z-10 flex items-center justify-between gap-3 border-b border-line bg-bg/90 px-4 py-3 backdrop-blur md:px-8">
          <div className="flex min-w-0 items-center gap-3">
            <button className="rounded-md border border-line px-2 py-1 text-sm md:hidden" onClick={() => setOpen(!open)} aria-label="メニュー">
              ☰
            </button>
            <span className="md:hidden">
              <Logo />
            </span>
            {me && (
              <Badge tone={me.mode === "production" ? "ok" : "warn"}>
                {me.mode === "production" ? "本番モード" : (
                  <>
                    <span className="sm:hidden">モック</span>
                    <span className="hidden sm:inline">モックモード（有料APIを呼びません）</span>
                  </>
                )}
              </Badge>
            )}
          </div>
          <details className="relative">
            <summary className="cursor-pointer list-none rounded-lg border border-line px-3 py-1.5 text-xs text-muted hover:text-fg">
              通知 {unread.length > 0 && <span className="ml-1 rounded-full bg-danger px-1.5 text-white">{unread.length}</span>}
            </summary>
            <div className="absolute right-0 mt-2 w-[min(92vw,380px)] rounded-xl border border-line bg-surface p-3 shadow-2xl">
              {(notes || []).length === 0 && <div className="p-3 text-sm text-muted">通知はありません</div>}
              <ul className="max-h-80 space-y-2 overflow-y-auto">
                {(notes || []).slice(0, 20).map((n) => (
                  <li key={n.id} className={`rounded-lg border border-line p-2 text-xs ${n.read ? "text-muted" : "text-fg"}`}>
                    <Badge tone={n.level === "error" ? "danger" : n.level === "warning" ? "warn" : "info"}>{n.level}</Badge>
                    <p className="mt-1">{n.message}</p>
                  </li>
                ))}
              </ul>
              {unread.length > 0 && (
                <button className="mt-2 text-xs text-accent" onClick={async () => { await api("/api/notifications/read-all", { method: "POST" }); reloadNotes(); }}>
                  すべて既読にする
                </button>
              )}
            </div>
          </details>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6 md:px-8 md:py-8">{children}</main>
      </div>
    </div>
  );
}

function Logo() {
  return (
    <div className="flex items-center gap-2">
      <span className="h-2.5 w-2.5 rounded-sm bg-accent shadow-[0_0_12px_var(--accent)]" />
      <span className="whitespace-nowrap text-xs font-semibold tracking-[0.14em] md:text-sm md:tracking-[0.18em]">AI VIDEO FACTORY</span>
    </div>
  );
}
