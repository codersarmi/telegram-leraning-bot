-- Run this script in Supabase Studio -> SQL Editor.
-- The bot uses the service_role key server-side, so RLS is enabled and
-- client-facing access is not granted. Never expose SUPABASE_KEY to users.

create extension if not exists pgcrypto;

create table if not exists public.modules (
    id uuid primary key default gen_random_uuid(),
    title text not null,
    description text not null default '',
    position integer not null unique check (position > 0),
    is_published boolean not null default true,
    created_at timestamptz not null default now()
);

create table if not exists public.lessons (
    id uuid primary key default gen_random_uuid(),
    module_id uuid not null references public.modules(id) on delete cascade,
    title text not null,
    telegram_file_id text not null,
    telegram_message_id bigint,
    media_type text not null default 'video' check (media_type in ('video', 'document')),
    duration_seconds integer,
    position integer not null check (position > 0),
    created_at timestamptz not null default now(),
    unique (module_id, position)
);

create table if not exists public.quizzes (
    id uuid primary key default gen_random_uuid(),
    module_id uuid not null unique references public.modules(id) on delete cascade,
    title text not null default 'Module Quiz',
    passing_score_percent integer not null default 70 check (passing_score_percent between 1 and 100),
    created_at timestamptz not null default now()
);

create table if not exists public.quiz_questions (
    id uuid primary key default gen_random_uuid(),
    quiz_id uuid not null references public.quizzes(id) on delete cascade,
    question_text text not null,
    options jsonb not null check (jsonb_typeof(options) = 'array'),
    correct_option integer not null check (correct_option >= 0),
    position integer not null check (position > 0),
    created_at timestamptz not null default now(),
    unique (quiz_id, position)
);

create table if not exists public.students (
    telegram_user_id bigint primary key,
    username text,
    first_name text not null default '',
    last_name text not null default '',
    registered_at timestamptz not null default now(),
    last_seen_at timestamptz not null default now()
);

create table if not exists public.module_progress (
    telegram_user_id bigint not null references public.students(telegram_user_id) on delete cascade,
    module_id uuid not null references public.modules(id) on delete cascade,
    video_sent_at timestamptz,
    unlocked_at timestamptz not null default now(),
    completed_at timestamptz,
    best_score_percent numeric(5,2),
    attempts_count integer not null default 0,
    primary key (telegram_user_id, module_id)
);

create table if not exists public.quiz_attempts (
    id uuid primary key default gen_random_uuid(),
    telegram_user_id bigint not null references public.students(telegram_user_id) on delete cascade,
    quiz_id uuid not null references public.quizzes(id) on delete cascade,
    score integer not null check (score >= 0),
    total integer not null check (total > 0),
    percentage numeric(5,2) not null check (percentage between 0 and 100),
    answers jsonb not null default '{}'::jsonb,
    submitted_at timestamptz not null default now()
);

alter table public.lessons add column if not exists media_type text not null default 'video';
alter table public.lessons drop constraint if exists lessons_media_type_check;
alter table public.lessons add constraint lessons_media_type_check check (media_type in ('video', 'document'));

create index if not exists lessons_module_position_idx on public.lessons(module_id, position);
create index if not exists questions_quiz_position_idx on public.quiz_questions(quiz_id, position);
create index if not exists progress_user_idx on public.module_progress(telegram_user_id);
create index if not exists attempts_user_idx on public.quiz_attempts(telegram_user_id, submitted_at desc);

alter table public.modules enable row level security;
alter table public.lessons enable row level security;
alter table public.quizzes enable row level security;
alter table public.quiz_questions enable row level security;
alter table public.students enable row level security;
alter table public.module_progress enable row level security;
alter table public.quiz_attempts enable row level security;

-- No anon/authenticated policies are created intentionally. The server-side
-- service_role key bypasses RLS, while the database remains closed to clients.
