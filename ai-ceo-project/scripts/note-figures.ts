/**
 * note の下書きの図・見出し画像の副題を差し替える（GitHub Actions：.github/workflows/ai_ceo_note_figures.yml から代表者の指示で実行）
 *   CONTENT_ID … 投稿の番号（note のもの）
 *   EXTRA      … JSON：{"header_subtitle": "…", "figures": [{"title": "…", "points": ["…"]}]}（渡した項目だけ差し替える）
 * 本文・タイトルは管理画面で直す（図は管理画面で直せないため、このスクリプトを使う）。投稿済みのものは変えない。
 */
import { batch, get, getDb } from "../lib/database/db";
import * as repo from "../lib/database/repo";
import { parseExtra, type NoteFigure } from "../lib/marketing/note-format";

export function validateExtra(input: unknown): { header_subtitle?: string; figures?: NoteFigure[] } {
  if (!input || typeof input !== "object") throw new Error("EXTRA は JSON のオブジェクトにしてください");
  const v = input as Record<string, unknown>;
  const out: { header_subtitle?: string; figures?: NoteFigure[] } = {};
  if (v.header_subtitle !== undefined) {
    if (typeof v.header_subtitle !== "string" || v.header_subtitle.length > 40) throw new Error("header_subtitle は40字までの文字列");
    out.header_subtitle = v.header_subtitle;
  }
  if (v.figures !== undefined) {
    if (!Array.isArray(v.figures) || v.figures.length > 6) throw new Error("figures は6個までの配列");
    out.figures = v.figures.map((f, i) => {
      const fig = f as Record<string, unknown>;
      if (typeof fig.title !== "string" || fig.title.length > 30) throw new Error(`図${i + 1}の title は30字まで`);
      if (!Array.isArray(fig.points) || fig.points.length > 6 || fig.points.some((p) => typeof p !== "string" || p.length > 40))
        throw new Error(`図${i + 1}の points は40字までの文字を6個まで`);
      return { title: fig.title, points: fig.points as string[] };
    });
  }
  return out;
}

async function main() {
  const id = Number(process.env.CONTENT_ID);
  if (!Number.isInteger(id) || id < 1) throw new Error("CONTENT_ID が正しくありません");
  const patch = validateExtra(JSON.parse(process.env.EXTRA ?? "null"));
  const db = await getDb();
  const row = await get<{ platform: string; status: string; extra: string | null }>(db, "SELECT platform, status, extra FROM content_posts WHERE id = ? AND data_kind = 'actual'", [id]);
  if (!row) throw new Error(`投稿 #${id} が見つかりません`);
  if (row.platform !== "note") throw new Error("note の投稿だけ変えられます");
  if (["posted", "posting", "skipped"].includes(row.status)) throw new Error("投稿済み・見送りのものは変えません");
  const next = { ...parseExtra(row.extra), ...patch };
  await batch(db, [
    { sql: "UPDATE content_posts SET extra = ? WHERE id = ?", args: [JSON.stringify(next), id] },
    repo.auditStmt("owner", "content.figures_edited", `content:${id}`, { keys: Object.keys(patch), via: "github-actions" }),
  ]);
  console.log(`投稿 #${id} の図を差し替えました（${Object.keys(patch).join("・")}）`);
}

if (process.argv[1]?.endsWith("note-figures.ts")) {
  main().catch((e) => {
    console.error("エラー：", e instanceof Error ? e.message : e);
    process.exit(1);
  });
}
