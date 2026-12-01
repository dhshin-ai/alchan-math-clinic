-- ============================================================
-- 001: 학원(academies) 단위로 데이터 나누기 - 1단계
-- Supabase 대시보드 > SQL Editor 에 이 파일 내용을 그대로 붙여넣고 "Run" 한 번.
-- 여러 번 실행해도 안전합니다(이미 있으면 건너뜀).
-- 실제 DB에 아직 없는 테이블(예: ocr_corrections)은 자동으로 건너뜁니다.
--
-- 하는 일
--   1) academies 테이블을 만들고 '알찬학원'(학원 코드 ALCHAN)을 등록
--   2) 기록 테이블들에 academy_id 칸을 추가 (있는 테이블만)
--   3) 지금까지 쌓인 모든 기록을 알찬학원 소속으로 채움 (기존 학생은 코드 입력 불필요)
--   4) 진단용으로 열어 두었던 student_questions "모두 허용" 정책을 닫음
--
-- Supabase가 "destructive operations" 경고를 띄우는 건 4)의 drop policy와
-- 3)의 update 때문입니다. 테이블이나 기록을 지우는 명령은 없습니다.
-- ============================================================

create extension if not exists pgcrypto;

create table if not exists academies (
    id          uuid primary key default gen_random_uuid(),
    name        text not null,
    join_code   text not null unique,
    created_at  timestamptz not null default now()
);
alter table academies enable row level security;

insert into academies (name, join_code)
values ('알찬학원', 'ALCHAN')
on conflict (join_code) do nothing;

do $$
declare
    alchan uuid;
    t text;
begin
    select id into alchan from academies where join_code = 'ALCHAN';
    foreach t in array array['users', 'chat_history', 'pass_records', 'daily_missions',
                             'ocr_corrections', 'student_questions']
    loop
        if to_regclass('public.' || t) is null then
            raise notice '테이블 % 이(가) 없어서 건너뜀', t;
            continue;
        end if;
        execute format('alter table public.%I add column if not exists academy_id uuid references academies(id)', t);
        execute format('create index if not exists %I on public.%I (academy_id)', t || '_academy_idx', t);
        execute format('update public.%I set academy_id = $1 where academy_id is null', t) using alchan;
    end loop;

    -- 진단용 임시 정책 닫기 (supabase_schema.sql 맨 아래 "원복" 안내와 같은 쿼리)
    if to_regclass('public.student_questions') is not null then
        execute 'drop policy if exists "allow all student_questions (TEMP - 진단용)" on public.student_questions';
    end if;
end $$;

-- ------------------------------------------------------------
-- 새 학원 등록 예시 (필요할 때 따로 실행)
--   insert into academies (name, join_code) values ('OO수학학원', 'OOMATH');
-- ------------------------------------------------------------
