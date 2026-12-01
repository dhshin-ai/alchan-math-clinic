-- ============================================================
-- 003: 학원별 선생님 계정
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 001_academies.sql 을 먼저 실행해야 합니다.
--
-- 선생님은 '아이디 + 비밀번호'로 선생님 모드에 들어가고, 자기 학원 기록만 봅니다.
-- 비밀번호는 원문이 아니라 해시(pbkdf2-sha256)로만 저장됩니다.
-- 계정은 총괄 관리자(Secrets의 TEACHER_DASHBOARD_PASSWORD로 들어온 사람)가
-- 선생님 대시보드의 '🏫 학원·선생님 관리'에서 만듭니다.
-- ============================================================

create extension if not exists pgcrypto;

create table if not exists teachers (
    id             uuid primary key default gen_random_uuid(),
    academy_id     uuid not null references academies(id) on delete cascade,
    login_id       text not null unique,          -- 소문자로 저장
    display_name   text not null default '',
    password_hash  text not null,
    is_active      boolean not null default true,
    created_at     timestamptz not null default now(),
    last_login_at  timestamptz
);
create index if not exists teachers_academy_idx on teachers (academy_id);
alter table teachers enable row level security;
