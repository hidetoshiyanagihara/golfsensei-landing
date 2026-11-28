-- AI VIDEO FACTORY: Supabase (PostgreSQL) スキーマ + RLS
-- 適用: Supabase ダッシュボードの SQL Editor に貼り付けて実行、または `supabase db push`
--
-- 方針
-- - 顧客データはすべて organization_id で分離し、RLS で「自分が所属する組織の行だけ」読める・書けるようにする
-- - バックエンド（FastAPI）は service_role キーで接続する想定。service_role は RLS をバイパスするため、
--   バックエンド側でも全クエリを organization_id で絞り込んでいる（二重の防御）
-- - 外部APIのトークンは暗号化済みの値だけを保存する（*_enc カラム）
-- - 注意: 現在のMVPはバックエンド独自のログイン（users.password_hash）を使っている。
--   Supabase Auth に移行する場合は users.id = auth.users.id とし、password_hash を廃止する。

create extension if not exists pgcrypto;

create table if not exists users (
  id uuid primary key default gen_random_uuid(),
  email text not null unique,
  password_hash text,
  role text not null default 'member',
  created_at timestamptz not null default now()
);

create table if not exists organizations (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  plan text not null default 'internal',
  created_at timestamptz not null default now()
);

create table if not exists organization_members (
  organization_id uuid not null references organizations(id) on delete cascade,
  user_id uuid not null references users(id) on delete cascade,
  role text not null default 'editor' check (role in ('viewer','editor','admin','owner')),
  primary key (organization_id, user_id)
);

create table if not exists org_settings (
  organization_id uuid primary key references organizations(id) on delete cascade,
  monthly_budget_jpy numeric not null default 50000,
  per_video_budget_jpy numeric not null default 1500,
  daily_generation_limit int not null default 10,
  require_approval boolean not null default true,
  notify_email text,
  notify_on_budget boolean not null default true,
  notify_on_error boolean not null default true,
  updated_at timestamptz not null default now()
);

create table if not exists social_accounts (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  platform text not null default 'tiktok' check (platform in ('tiktok','youtube_shorts','instagram_reels')),
  account_name text not null,
  username text not null,
  niche text,
  target_audience text,
  posting_frequency text,
  account_url text,
  monetization_status text not null default 'not_monetized',
  followers int,
  status text not null default 'active' check (status in ('active','paused','stopped')),
  created_at timestamptz not null default now()
);

create table if not exists content_ideas (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  account_id uuid references social_accounts(id) on delete set null,
  title text not null,
  concept text,
  target_audience text,
  hook text,
  genre text,
  structure jsonb,
  script jsonb,
  details jsonb,
  inputs jsonb,
  estimated_score numeric,          -- AIの予測値（実績ではない）
  score_breakdown jsonb,
  fingerprint text not null,        -- 重複企画の防止
  is_mock boolean not null default false,
  provider text,
  status text not null default 'proposed' check (status in ('proposed','adopted','rejected')),
  planned_post_date date,
  created_at timestamptz not null default now(),
  unique (organization_id, fingerprint)
);

create table if not exists videos (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  idea_id uuid not null references content_ideas(id),
  account_id uuid references social_accounts(id) on delete set null,
  title text not null,
  file_url text,
  thumbnail_url text,
  subtitle_url text,
  duration numeric,
  resolution text,
  production_cost numeric not null default 0,
  estimated_cost numeric,
  quality_score numeric,
  quality_report jsonb,
  ai_label_required boolean not null default true,
  is_mock boolean not null default false,
  providers jsonb,
  status text not null default 'queued',
  progress int not null default 0,
  current_step text,
  error_message text,
  attempt_no int not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists video_scenes (
  id uuid primary key default gen_random_uuid(),
  video_id uuid not null references videos(id) on delete cascade,
  scene_number int not null,
  narration text,
  subtitle text,
  visual_direction text,
  prompt text,
  asset_url text,
  audio_url text,
  provider text,
  duration numeric,
  status text not null default 'pending',
  error_message text
);

create table if not exists assets (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  video_id uuid references videos(id) on delete set null,
  asset_type text not null,
  file_url text not null,
  source text not null,
  license_info text,
  commercial_use boolean,
  created_at timestamptz not null default now()
);

create table if not exists approvals (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  video_id uuid not null references videos(id) on delete cascade,
  approved_by uuid references users(id),
  status text not null check (status in ('approved','rejected','revision_requested')),
  comment text,
  checklist jsonb,
  approved_at timestamptz not null default now()
);

create table if not exists posts (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  video_id uuid not null references videos(id),
  account_id uuid references social_accounts(id) on delete set null,
  scheduled_at timestamptz,
  published_at timestamptz,
  platform_post_id text,
  post_url text,
  caption text,
  hashtags jsonb,
  method text not null default 'manual' check (method in ('manual','tiktok_api')),
  publish_id text,
  status text not null default 'draft' check (status in ('draft','scheduled','ready','processing','published','failed','canceled')),
  error_message text,
  created_at timestamptz not null default now()
);

create table if not exists analytics (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  post_id uuid not null references posts(id) on delete cascade,
  views int, likes int, comments int, shares int, saves int,
  average_watch_time numeric,
  completion_rate numeric check (completion_rate between 0 and 1),
  followers_gained int, profile_visits int, link_clicks int,
  is_estimate boolean not null default false,   -- 推測値は成績集計から除外
  source text not null,                         -- 取得元
  measured_at timestamptz not null,             -- 取得日時
  created_at timestamptz not null default now()
);

create table if not exists revenues (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  account_id uuid references social_accounts(id) on delete set null,
  video_id uuid references videos(id) on delete set null,
  business_unit text not null default 'media' check (business_unit in ('media','agency','saas')),
  revenue_type text not null check (revenue_type in ('creator_rewards','affiliate','sponsorship','own_product','own_service','other')),
  amount numeric not null check (amount >= 0),
  status text not null default 'estimated' check (status in ('estimated','confirmed')),  -- 未確定を確定売上にしない
  source text,
  note text,
  recorded_at timestamptz not null default now()
);

create table if not exists expenses (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  expense_type text not null,
  amount numeric not null check (amount >= 0),
  related_video_id uuid references videos(id) on delete set null,
  note text,
  recorded_at timestamptz not null default now()
);

create table if not exists api_usage (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  video_id uuid references videos(id) on delete set null,
  provider text not null,
  operation text not null,
  units numeric,
  unit_type text,
  estimated_cost numeric,
  cost numeric not null default 0,
  status text not null,
  cache_hit boolean not null default false,
  duration_ms int,
  detail jsonb,
  created_at timestamptz not null default now()
);

create table if not exists ai_generation_jobs (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  job_type text not null,
  target_id uuid,
  provider text,
  status text not null default 'queued',
  attempts int not null default 0,
  max_attempts int not null default 3,
  error_message text,
  payload jsonb,
  created_at timestamptz not null default now(),
  started_at timestamptz,
  completed_at timestamptz
);

create table if not exists cache_entries (
  key text primary key,
  kind text not null,
  value jsonb not null,
  created_at timestamptz not null default now()
);

create table if not exists oauth_tokens (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  account_id uuid references social_accounts(id) on delete cascade,
  provider text not null,
  open_id text,
  scope text,
  access_token_enc text not null,   -- 暗号化済み（平文保存しない）
  refresh_token_enc text,
  expires_at timestamptz,
  created_at timestamptz not null default now()
);

create table if not exists oauth_states (
  state text primary key,
  organization_id uuid not null references organizations(id) on delete cascade,
  account_id uuid,
  created_at timestamptz not null default now()
);

create table if not exists notifications (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid not null references organizations(id) on delete cascade,
  level text not null,
  message text not null,
  read boolean not null default false,
  created_at timestamptz not null default now()
);

create table if not exists audit_logs (
  id uuid primary key default gen_random_uuid(),
  organization_id uuid references organizations(id) on delete cascade,
  user_id uuid,
  action text not null,
  entity text,
  entity_id text,
  detail jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_ideas_org on content_ideas(organization_id);
create index if not exists idx_videos_org on videos(organization_id);
create index if not exists idx_posts_org on posts(organization_id);
create index if not exists idx_usage_org_created on api_usage(organization_id, created_at);
create index if not exists idx_jobs_status on ai_generation_jobs(status);

-- ---------------------------------------------------------------- RLS

create or replace function is_org_member(org uuid, min_role text default 'viewer')
returns boolean language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from organization_members m
    where m.organization_id = org and m.user_id = auth.uid()
      and array_position(array['viewer','editor','admin','owner'], m.role)
          >= array_position(array['viewer','editor','admin','owner'], min_role)
  );
$$;

do $$
declare t text;
begin
  foreach t in array array['social_accounts','content_ideas','videos','assets','approvals','posts','analytics',
                           'revenues','expenses','api_usage','ai_generation_jobs','notifications','org_settings']
  loop
    execute format('alter table %I enable row level security', t);
    execute format('drop policy if exists %I on %I', t || '_read', t);
    execute format('drop policy if exists %I on %I', t || '_write', t);
    execute format('create policy %I on %I for select using (is_org_member(organization_id))', t || '_read', t);
    execute format('create policy %I on %I for all using (is_org_member(organization_id, ''editor'')) with check (is_org_member(organization_id, ''editor''))', t || '_write', t);
  end loop;
end $$;

-- 承認は admin 以上だけ
drop policy if exists approvals_write on approvals;
create policy approvals_write on approvals for all
  using (is_org_member(organization_id, 'admin')) with check (is_org_member(organization_id, 'admin'));

-- 未承認の動画は投稿テーブルに入れられない（DB側でも強制）
create or replace function ensure_video_approved() returns trigger language plpgsql as $$
begin
  if not exists (select 1 from approvals a where a.video_id = new.video_id and a.status = 'approved') then
    raise exception '承認されていない動画は投稿できません';
  end if;
  return new;
end $$;
drop trigger if exists trg_posts_require_approval on posts;
create trigger trg_posts_require_approval before insert on posts for each row execute function ensure_video_approved();

-- シーンは親の動画の組織に従う
alter table video_scenes enable row level security;
drop policy if exists video_scenes_read on video_scenes;
create policy video_scenes_read on video_scenes for select
  using (exists (select 1 from videos v where v.id = video_id and is_org_member(v.organization_id)));

-- 組織・メンバー
alter table organizations enable row level security;
drop policy if exists organizations_read on organizations;
create policy organizations_read on organizations for select using (is_org_member(id));
alter table organization_members enable row level security;
drop policy if exists members_read on organization_members;
create policy members_read on organization_members for select using (is_org_member(organization_id));
drop policy if exists members_admin on organization_members;
create policy members_admin on organization_members for all
  using (is_org_member(organization_id, 'owner')) with check (is_org_member(organization_id, 'owner'));

-- 秘密情報・内部テーブルはクライアントから一切触らせない（service_role のみ）
alter table oauth_tokens enable row level security;
alter table oauth_states enable row level security;
alter table cache_entries enable row level security;
alter table users enable row level security;
alter table audit_logs enable row level security;
drop policy if exists audit_read on audit_logs;
create policy audit_read on audit_logs for select using (is_org_member(organization_id, 'admin'));
drop policy if exists users_self on users;
create policy users_self on users for select using (id = auth.uid());
