-- ============================================================
-- 001: 학원(academies) 단위로 데이터 나누기 - 1단계
-- Supabase 대시보드 > SQL Editor 에 이 파일 내용을 그대로 붙여넣고 "Run" 한 번.
-- 여러 번 실행해도 안전합니다(이미 있으면 건너뜀).
--
-- 하는 일
--   1) academies 테이블을 만들고 '알찬학원'(학원 코드 ALCHAN)을 등록
--   2) users / chat_history / pass_records / daily_missions / ocr_corrections /
--      student_questions 에 academy_id 칸을 추가
--   3) 지금까지 쌓인 모든 기록을 알찬학원 소속으로 채움 (기존 학생은 코드 입력 불필요)
--   4) 진단용으로 열어 두었던 student_questions "모두 허용" 정책을 닫음
--      (앱은 service_role 키로 접근하므로 이 정책이 없어도 정상 동작)
--
-- problem_solutions(해설 DB)는 일부러 건드리지 않습니다 - 선생님이 직접 검수한
-- 자체 해설을 모든 학원이 같이 쓰는 '공통 자산'으로 두기 위함입니다.
-- ============================================================

create extension if not exists pgcrypto;

create table if not exists academies (
    id          uuid primary key default gen_random_uuid(),
    name        text not null,
    join_code   text not null unique,      -- 학생이 처음 한 번 입력하는 학원 코드 (대문자)
    created_at  timestamptz not null default now()
);
alter table academies enable row level security;

insert into academies (name, join_code)
values ('알찬학원', 'ALCHAN')
on conflict (join_code) do nothing;

alter table users             add column if not exists academy_id uuid references academies(id);
alter table chat_history      add column if not exists academy_id uuid references academies(id);
alter table pass_records      add column if not exists academy_id uuid references academies(id);
alter table daily_missions    add column if not exists academy_id uuid references academies(id);
alter table ocr_corrections   add column if not exists academy_id uuid references academies(id);
alter table student_questions add column if not exists academy_id uuid references academies(id);

create index if not exists users_academy_idx             on users (academy_id);
create index if not exists chat_history_academy_idx      on chat_history (academy_id);
create index if not exists pass_records_academy_idx      on pass_records (academy_id);
create index if not exists daily_missions_academy_idx    on daily_missions (academy_id);
create index if not exists student_questions_academy_idx on student_questions (academy_id);

-- 지금까지의 기록은 전부 알찬학원 것
do $$
declare alchan uuid;
begin
    select id into alchan from academies where join_code = 'ALCHAN';
    update users             set academy_id = alchan where academy_id is null;
    update chat_history      set academy_id = alchan where academy_id is null;
    update pass_records      set academy_id = alchan where academy_id is null;
    update daily_missions    set academy_id = alchan where academy_id is null;
    update ocr_corrections   set academy_id = alchan where academy_id is null;
    update student_questions set academy_id = alchan where academy_id is null;
end $$;

-- 진단용 임시 정책 닫기 (supabase_schema.sql 맨 아래 "원복" 안내와 같은 쿼리)
drop policy if exists "allow all student_questions (TEMP - 진단용)" on student_questions;

-- ------------------------------------------------------------
-- 새 학원 등록 예시 (필요할 때 따로 실행)
--   insert into academies (name, join_code) values ('OO수학학원', 'OOMATH');
-- ------------------------------------------------------------
