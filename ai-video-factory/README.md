# AI VIDEO FACTORY（MVP）

AI動画の企画、台本、シーン分割、映像・音声・字幕の生成、FFmpeg編集、品質評価、人による承認、投稿準備、分析、収益管理までを、1つの管理画面でまとめて扱います。

- **frontend/**：Next.js 16 / TypeScript / Tailwind CSS 4 / Recharts（shadcn/ui 方式の自作UI部品）
- **backend/**：Python 3.13 / FastAPI / SQLAlchemy / FFmpeg / 非同期ジョブ処理
- **supabase/migrations/**：本番用の PostgreSQL スキーマと RLS（PostgreSQL 16 で適用・分離を検証済み）
- **e2e/**：ブラウザで画面を最初から最後まで操作するテスト（Playwright）

## 起動方法（ローカル）

必要なもの：Python 3.11以上、Node.js 20以上、FFmpeg（libx264 / libass 付き）、日本語フォント

```bash
# 1) バックエンド
cd ai-video-factory/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # 最初は APP_MODE=mock のままでOK（APIキー不要）
.venv/bin/uvicorn app.main:app --port 8000

# 2) 管理画面（別ターミナル）
cd ai-video-factory/frontend
npm install
npm run build && npm start    # http://localhost:3200
```

http://localhost:3200 を開き、「アカウントを作成する」から登録します。そのあと、次の順に操作します。

アカウント追加 → AI企画室で企画を生成して採用 → 台本を生成 → AI動画制作室で動画を生成（30秒の動画で約1分） → プレビュー・承認 → 投稿管理

日本語フォントを入れていない環境では、次のどちらかを行ってください。

- `apt install fonts-ipafont-gothic` を実行する
- `.env` の `FONT_FILE` にフォントファイルのパスを指定する

## モード

| モード | 文章（企画・台本） | 映像 | 音声 | 費用 |
|---|---|---|---|---|
| `mock`（初期値） | テンプレート生成（画面に「モック」と表示） | FFmpegのモーショングラフィック | Open JTalk（無料・ローカル） | 0円 |
| `production` | Claude API | Higgsfield（AI映像）＋ローカル映像 | Open JTalk または ElevenLabs | 従量課金 |

- モックで作った動画には「MOCK」の透かしが入ります。公式APIでの投稿はできません。
- 本番モードでAPIキーが足りない場合、そのサービスは設定画面に「未接続」と表示されます。生成しようとすると 503 エラーで止まります。仮の結果で処理を進めることはありません。

## 必要なAPIキー（本番）

| サービス | 用途 | 環境変数 | 取得先 |
|---|---|---|---|
| Claude API | 企画・台本・品質レビュー・分析 | `ANTHROPIC_API_KEY` | https://platform.claude.com/ |
| Higgsfield API | AI映像（任意） | `HF_API_KEY_ID` / `HF_API_KEY_SECRET` / `HIGGSFIELD_MODEL_PATH` / `HIGGSFIELD_USD_PER_SECOND` / `VIDEO_PROVIDER=higgsfield` | https://console.higgsfield.ai |
| ElevenLabs | 高品質なナレーション（任意） | `ELEVENLABS_API_KEY` / `ELEVENLABS_VOICE_ID` / `TTS_PROVIDER=elevenlabs` | https://elevenlabs.io |
| TikTok for Developers | OAuth と公式投稿（任意・審査あり） | `TIKTOK_CLIENT_KEY` / `TIKTOK_CLIENT_SECRET` / `TIKTOK_REDIRECT_URI` | https://developers.tiktok.com |
| （必須） | ログイントークンの署名・外部トークンの暗号化 | `JWT_SECRET` / `APP_ENCRYPTION_KEY` | 自分で生成（`.env.example` 参照） |

注意点：

- Higgsfield API の料金は、Web版サブスク（Starter など）のクレジットではありません。APIアカウントの残高（USD）から引かれます。
- `HIGGSFIELD_USD_PER_SECOND` を設定していないと、料金が分からないまま課金されるのを防ぐため、AI映像の生成を止めます。
- TikTok は、審査（audit）が終わるまで非公開（SELF_ONLY）でしか投稿できません。
- 自社アカウントへの投稿だけを目的とするアプリが、TikTok の審査に通るとは限りません。最新の規約を確認してください。

## 月額の想定費用（1日2本＝月60本の場合）

| 項目 | 想定 | 月額 | 根拠・注意 |
|---|---|---|---|
| Claude API（Opus 5.5） | 企画＋台本＋品質レビューで約0.23ドル/本 | 約2,100円 | 入力4ドル・出力20ドル/100万トークン。思考トークンを含めた見積もり |
| Higgsfield API | 1本あたりAI映像2シーン×5秒 | 約9,300円（仮定） | **API単価は未確認**。0.10ドル/秒と仮定した値。Console の見積もりで確認すること |
| ナレーション | Open JTalk | 0円 | ElevenLabs Starter にすると約800円（料金は要確認） |
| バックエンド（FFmpeg） | 小さめのVPS | 約1,000〜2,000円 | 長時間のFFmpeg処理は Vercel では動かせない |
| フロントエンド | Vercel | 0〜3,100円 | 商用利用は Pro（20ドル）が必要。VPS に同居させれば0円 |
| Supabase | Free → Pro | 0〜3,900円 | 動画1本は約6MB。Free（1GB）は約3か月で埋まる |
| **合計** | | **約1.3万〜2.1万円** | 月額予算 50,000円の範囲内 |

コストの調整は `AI_VIDEO_SCENES_PER_VIDEO` で行います。冒頭のフックだけをAI映像にし、残りを無料のローカル映像にするのが、費用対効果のよい初期構成です。

## コストを守る仕組み（実装済み）

- 有料APIはすべて `budget.paid_call()` を通して呼びます。流れは次のとおりです。
  1. 呼ぶ前に見積額を「予約」として記録する
  2. 月間予算と1本あたり予算の残りを確認し、超えるなら呼ばずに停止して通知する
  3. 呼んだあとに実費で確定する
- 動画を生成する前に費用を見積もり、画面に表示します。予算、1本あたりの上限、1日の生成上限のどれかを超える場合は開始できません。
- 再試行は、一時的なエラーのときだけ最大3回まで行います。予算超過、未接続、入力不備の場合は再試行しません。
- 手動での再実行と再生成にも上限があります。
- 同じ企画（同じアカウント・同じタイトル）は重複して作りません。生成中の企画を二重に生成することもできません。
- 同じプロンプトに対する Claude の応答、ナレーション、AI映像はキャッシュして再利用します。キャッシュを使った場合も、0円の行として記録します。

## 安全性（実装済み）

- 承認されていない動画は、投稿予約、投稿用ファイルのダウンロード、公式APIでの送信のいずれもできません。この制限は API とデータベースのトリガーの両方でかけています。
- 承認するには、必須の品質チェックに合格していることに加え、人が5項目を確認したチェック（著作権、誤情報、不適切表現、日本語、AIラベル）が必要です。
- 「公開済み」になるのは次のどちらかの場合だけです。
  - 人が TikTok の投稿URLを入力したとき
  - 公式APIの状態が `PUBLISH_COMPLETE` になったとき
- 公式APIで投稿する前には、毎回次を確認します。
  - 投稿者情報（公開範囲の選択肢、尺の上限）
  - 審査の状態（未審査なら SELF_ONLY のみ）
- 非公式なブラウザ自動操作は実装していません。
- 外部APIのトークンは Fernet で暗号化して保存します。APIキーは環境変数だけで扱い、ブラウザには送りません。
- 組織ごとにデータを分けています（APIの全クエリと Supabase の RLS）。権限は viewer / editor / admin / owner の4段階で、承認は admin 以上が行えます。
- そのほかの対策：ログインのレート制限、入力値の検証、アップロードファイルの中身による形式確認（PNG / JPEG / MP4、200MBまで）、操作ログ（audit_logs）、セキュリティヘッダー。

## テスト

```bash
cd backend && .venv/bin/python -m pytest -q          # 26件（実際にMP4を生成するため数分かかる）
# 画面の通しテスト（バックエンド :8000 と フロント :3200 を起動しておく）
cd e2e && SHOTS_DIR=./shots node ui_flow.js
```

## データのバックアップ方針

- **SQLite（ローカル）**：`backend/data/factory.db` と `backend/storage/` を毎日コピーします（例：cron で `sqlite3 factory.db ".backup ..."`）。
- **Supabase**：Pro プランの日次バックアップ、または PITR を使います。動画ファイルは Storage に移したうえでバックアップ対象にします。

## 実装状況

「実動作」は、この環境で実際に動かして確認したものです。外部APIはキーがないため、スタブで仕様どおりにリクエストを組み立てて処理できることだけを確認しています（契約テスト）。

| 機能 | 状態 |
|---|---|
| 企画生成 → 台本 → シーン分割 → 映像素材 → ナレーション → 字幕 → FFmpeg編集 → MP4 → 管理画面で再生 | ✅ 実動作（モック文章＋ローカル映像＋Open JTalk音声） |
| 品質評価（解像度、コーデック、fps、尺、音ズレ、ラウドネス、黒画面、字幕一致を実測） | ✅ 実動作 |
| 承認フロー、投稿用データの準備、ZIPダウンロード、投稿完了の記録 | ✅ 実動作 |
| 分析（実測と推測の区別、取得元と日時の保存、切り口別の集計、サンプル不足の判定） | ✅ 実動作 |
| 収益（見込みと確定の区別）、経費、損益、予算管理、通知 | ✅ 実動作 |
| ダッシュボード（データがなければ「データなし」と表示） | ✅ 実動作 |
| Claude API アダプタ | ⚠️ 契約テストのみ（実際のキーでは未実行） |
| Higgsfield アダプタ | ⚠️ 契約テストのみ（公式ドキュメントの仕様に準拠） |
| ElevenLabs アダプタ | ⚠️ 実装のみ（未テスト） |
| TikTok の OAuth と Content Posting API | ⚠️ 契約テストのみ（アプリ審査が必要） |
| Supabase(PostgreSQL) のスキーマと RLS | ✅ PostgreSQL 16 で適用と組織分離を検証済み |
| バックエンドを Supabase に接続して動かす | ❌ 未対応（現在は SQLite。boolean / jsonb 型の調整が必要） |
| Supabase Storage | ❌ 未対応（ローカルディスクに保存） |
| 市場・トレンドデータの自動取得 | ❌ 未実装（AIによるジャンル評価のみ） |
| 定期実行（企画の定期生成、自動レポート） | ❌ 未実装（LEVEL 2 以降） |
| TikTok の分析データの自動同期 | ❌ 未実装（手入力。取得元を記録する） |
| メール通知の送信 | ❌ 未実装（アプリ内通知のみ。宛先は保存できる） |
| 画像生成API、Whisper | ❌ 不使用（字幕は台本と音声の長さから作るため誤字が出ない） |
| SaaS機能（招待画面、プラン、請求） | ❌ 未実装（組織分離と権限の土台のみ） |
