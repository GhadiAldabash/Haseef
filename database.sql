-- جداول حصيف. الصقي الملف كامل في Supabase ← SQL Editor ← Run
-- آمن تشغلينه أكثر من مرة.

create table if not exists public.meetings (
  id          text primary key,
  topic       text,
  goal        text,                          -- القرار المطلوب
  points      jsonb not null default '[]',
  constraints text,
  meeting_date date,
  speakers    jsonb not null default '[]',
  transcript  text,
  created_at  timestamptz not null default now()
);

create table if not exists public.reports (
  meeting_id  text primary key references public.meetings(id) on delete cascade,
  title       text not null,
  data        jsonb not null,                -- التقرير كامل كما كتبه الوكيل
  created_at  timestamptz not null default now()
);

create table if not exists public.decisions (
  number      bigint generated always as identity primary key,
  meeting_id  text not null references public.meetings(id) on delete cascade,
  decision_id text not null,                 -- D1, D2 ...
  decision    text not null,
  owner       text,
  reason      text,
  rejected    jsonb not null default '[]',   -- الخيارات المرفوضة
  violations  jsonb not null default '[]',   -- مخالفات مرتبطة بالقرار
  status      text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  decided_by  text,
  decided_at  timestamptz,
  unique (meeting_id, decision_id),
  check ((status = 'pending') = (decided_by is null and decided_at is null))
);
create index if not exists decisions_status on public.decisions (status, number desc);

-- الحماية: ما يقرأ ولا يكتب إلا السيرفر بالمفتاح السري
alter table public.meetings  enable row level security;
alter table public.reports   enable row level security;
alter table public.decisions enable row level security;
revoke all on public.meetings, public.reports, public.decisions from anon, authenticated;
grant usage on schema public to service_role;
grant select, insert, update on public.meetings, public.reports, public.decisions to service_role;
grant usage, select on all sequences in schema public to service_role;

notify pgrst, 'reload schema';
