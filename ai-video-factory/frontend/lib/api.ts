"use client";

import { useCallback, useEffect, useRef, useState } from "react";

const TOKEN_KEY = "avf_token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(t: string | null) {
  try {
    if (t) localStorage.setItem(TOKEN_KEY, t);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* プライベートモード等では保存できない */
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function api<T = any>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(init.headers as Record<string, string>) };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let body = init.body;
  if (init.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(init.json);
  }
  const res = await fetch(path, { ...init, headers, body });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
    setToken(null);
    window.location.href = "/login";
  }
  if (!res.ok) {
    let msg = `エラー (${res.status})`;
    try {
      const d = await res.json();
      if (typeof d.detail === "string") msg = d.detail;
      else if (Array.isArray(d.detail)) msg = d.detail.map((x: any) => `${(x.loc || []).slice(-1)[0]}: ${x.msg}`).join(" / ");
    } catch {
      /* JSON以外 */
    }
    throw new ApiError(res.status, msg);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : (res as unknown)) as T;
}

export async function download(path: string, filename: string) {
  const res = await api<Response>(path);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/** GET を取得し、reload() で再取得。intervalMs を渡すとポーリング。 */
export function useApi<T = any>(path: string | null, intervalMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (alive.current) {
        setData(d);
        setError(null);
      }
    } catch (e) {
      if (alive.current) setError((e as Error).message);
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    alive.current = true;
    reload();
    let t: ReturnType<typeof setInterval> | undefined;
    if (intervalMs) t = setInterval(reload, intervalMs);
    return () => {
      alive.current = false;
      if (t) clearInterval(t);
    };
  }, [reload, intervalMs]);

  return { data, error, loading, reload, setData };
}

export const yen = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined ? "データなし" : `¥${Number(v).toLocaleString("ja-JP", { maximumFractionDigits: digits })}`;

export const num = (v: number | null | undefined) =>
  v === null || v === undefined ? "データなし" : Number(v).toLocaleString("ja-JP");

export const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? "—" : `${(v * 100).toFixed(digits)}%`;

export const dt = (v: string | null | undefined) =>
  v ? new Date(v).toLocaleString("ja-JP", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : "—";

export const GENRES: Record<string, string> = {
  ai_tech: "AI・最新テクノロジー",
  money: "お金・節約・副業",
  business: "ビジネス・経営",
  ai_drama: "AIショートドラマ",
  what_if: "もしもシリーズ",
  trivia: "雑学・科学",
  mystery: "怖い話・ミステリー",
};

export const VIDEO_STATUS: Record<string, { label: string; tone: Tone }> = {
  queued: { label: "待機中", tone: "neutral" },
  generating: { label: "生成中", tone: "info" },
  editing: { label: "編集中", tone: "info" },
  quality_check: { label: "品質評価中", tone: "info" },
  review: { label: "承認待ち", tone: "warn" },
  quality_failed: { label: "品質NG", tone: "danger" },
  approved: { label: "承認済み", tone: "ok" },
  rejected: { label: "却下", tone: "danger" },
  revision_requested: { label: "修正依頼", tone: "warn" },
  published: { label: "公開済み", tone: "ok" },
  error: { label: "エラー", tone: "danger" },
  regen_pending: { label: "再生成待ち", tone: "warn" },
  budget_stopped: { label: "予算で停止", tone: "danger" },
};

export const POST_STATUS: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "下書き", tone: "neutral" },
  scheduled: { label: "予約", tone: "info" },
  ready: { label: "投稿データ準備済み", tone: "warn" },
  processing: { label: "TikTok処理中", tone: "info" },
  published: { label: "公開確認済み", tone: "ok" },
  failed: { label: "失敗", tone: "danger" },
  canceled: { label: "取消", tone: "neutral" },
};

export type Tone = "neutral" | "info" | "ok" | "warn" | "danger";
