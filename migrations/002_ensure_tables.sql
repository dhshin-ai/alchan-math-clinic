-- ============================================================
-- 002: 앱이 쓰는 테이블·칸·사진 저장소가 전부 있는지 맞추기
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 이미 있는 것은 건너뛰고, 없는 것만 만듭니다. 기존 데이터는 건드리지 않습니다.
--
-- 배경: 운영 DB가 supabase_schema.sql과 조금씩 달라져 있어서(예: ocr_corrections
-- 테이블 없음, users.pass_grade 칸 없음) 일부 기록이 조용히 저장되지 않고 있었습니다.
-- 001_academies.sql을 먼저 실행한 뒤에 실행하세요.
-- ============================================================

create extension if not exists pgcrypto;

-- ---------- 테이블 (없으면 생성) ----------
create table if not exists users (
    kakao_id   text primary key,
    nickname   text not null default '',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create table if not exists chat_history (
    id         uuid primary key default gen_random_uuid(),
    kakao_id   text not null references users(kakao_id) on delete cascade,
    feature    text not null default '',
    messages   jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);
create table if not exists pass_records (
    id              uuid primary key default gen_random_uuid(),
    kakao_id        text not null references users(kakao_id) on delete cascade,
    topic           text not null default '',
    concept_summary text,
    created_at      timestamptz not null default now()
);
create table if not exists daily_missions (
    id           uuid primary key default gen_random_uuid(),
    grade        text not null,
    concept_text text not null default '',
    created_at   timestamptz not null default now()
);
create table if not exists ocr_corrections (
    id                uuid primary key default gen_random_uuid(),
    kakao_id          text references users(kakao_id) on delete cascade,
    original_ocr_text text not null default '',
    user_edited_text  text not null default '',
    image_url         text,
    created_at        timestamptz not null default now()
);
create table if not exists problem_solutions (
    id              uuid primary key default gen_random_uuid(),
    book_title      text not null,
    problem_code    text not null,
    chapter_name    text not null default '',
    reference_steps jsonb not null default '[]'::jsonb,
    pitfalls        jsonb not null default '[]'::jsonb,
    created_at      timestamptz not null default now(),
    updated_at      timestamptz not null default now(),
    unique (book_title, problem_code)
);
create table if not exists student_questions (
    id           uuid primary key default gen_random_uuid(),
    kakao_id     text references users(kakao_id) on delete cascade,
    student_name text,
    problem_code text,
    image_url    text,
    ocr_text     text,
    ai_feedback  text,
    created_at   timestamptz not null default now()
);

-- ---------- 칸 (운영 DB에서 빠져 있던 것들) ----------
alter table users          add column if not exists pass_grade text;
alter table users          add column if not exists updated_at timestamptz not null default now();
alter table chat_history   add column if not exists updated_at timestamptz not null default now();
alter table pass_records   add column if not exists concept_summary text;
alter table pass_records   add column if not exists created_at timestamptz not null default now();
alter table problem_solutions add column if not exists chapter_name text not null default '';
alter table problem_solutions add column if not exists pitfalls jsonb not null default '[]'::jsonb;
alter table problem_solutions add column if not exists updated_at timestamptz not null default now();

-- 학원 칸: 001 실행 때 테이블이 없어서 건너뛴 곳(예: ocr_corrections)까지 채움
do $$
declare
    alchan uuid;
    t text;
begin
    if to_regclass('public.academies') is null then
        raise notice 'academies 테이블이 없어요 - 001_academies.sql을 먼저 실행하세요';
        return;
    end if;
    select id into alchan from academies where join_code = 'ALCHAN';
    foreach t in array array['users', 'chat_history', 'pass_records', 'daily_missions',
                             'ocr_corrections', 'student_questions']
    loop
        execute format('alter table public.%I add column if not exists academy_id uuid references academies(id)', t);
        execute format('create index if not exists %I on public.%I (academy_id)', t || '_academy_idx', t);
        execute format('update public.%I set academy_id = $1 where academy_id is null', t) using alchan;
    end loop;
end $$;

-- ---------- 색인 ----------
create index if not exists chat_history_kakao_id_idx       on chat_history (kakao_id);
create index if not exists pass_records_kakao_id_idx       on pass_records (kakao_id);
create index if not exists ocr_corrections_kakao_id_idx    on ocr_corrections (kakao_id);
create index if not exists student_questions_kakao_id_idx  on student_questions (kakao_id);
create index if not exists student_questions_created_at_idx on student_questions (created_at desc);

-- ---------- 보안: 공개 키로는 아무것도 못 읽고 쓰게 (앱은 service_role 키라 영향 없음) ----------
alter table users             enable row level security;
alter table chat_history      enable row level security;
alter table pass_records      enable row level security;
alter table daily_missions    enable row level security;
alter table ocr_corrections   enable row level security;
alter table problem_solutions enable row level security;
alter table student_questions enable row level security;

-- ---------- 사진 저장소(Storage 버킷) ----------
-- 앱이 첨삭 풀이 사진을 올리는 곳. 지금 앱은 공개 URL로 저장하므로 public 버킷으로 만든다.
-- (나중에 비공개 버킷 + 서명 URL로 바꾸는 것을 권장 - 학생 풀이 사진 보호)
do $$
begin
    if to_regclass('storage.buckets') is null then
        raise notice 'storage 스키마가 없어 버킷 생성을 건너뜀 (Supabase가 아닌 DB)';
        return;
    end if;
    insert into storage.buckets (id, name, public) values ('student_uploads', 'student_uploads', true)
        on conflict (id) do nothing;
    insert into storage.buckets (id, name, public) values ('ocr-corrections', 'ocr-corrections', true)
        on conflict (id) do nothing;
end $$;
