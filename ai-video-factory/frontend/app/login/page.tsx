"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, setToken } from "@/lib/api";
import { Button, ErrorBox } from "@/components/ui";

export default function LoginPage() {
  const router = useRouter();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [org, setOrg] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const res =
        mode === "login"
          ? await api("/api/auth/login", { method: "POST", json: { email, password } })
          : await api("/api/auth/signup", { method: "POST", json: { email, password, organization_name: org } });
      setToken(res.token);
      router.replace("/");
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl border border-line bg-surface p-7">
        <div className="mb-2 flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-sm bg-accent shadow-[0_0_12px_var(--accent)]" />
          <span className="text-sm font-semibold tracking-[0.18em]">AI VIDEO FACTORY</span>
        </div>
        <h1 className="text-lg font-semibold">{mode === "login" ? "ログイン" : "新規登録"}</h1>
        <label className="field">
          メールアドレス
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </label>
        <label className="field">
          パスワード（8文字以上）
          <input type="password" required minLength={mode === "signup" ? 8 : 1} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} />
        </label>
        {mode === "signup" && (
          <label className="field">
            組織名
            <input required value={org} onChange={(e) => setOrg(e.target.value)} placeholder="例：自社メディア事業部" />
          </label>
        )}
        <ErrorBox error={err} />
        <Button type="submit" busy={busy} className="w-full">
          {mode === "login" ? "ログイン" : "登録してはじめる"}
        </Button>
        <button type="button" className="w-full text-center text-xs text-muted hover:text-fg" onClick={() => setMode(mode === "login" ? "signup" : "login")}>
          {mode === "login" ? "アカウントを作成する" : "ログインに戻る"}
        </button>
      </form>
    </div>
  );
}
