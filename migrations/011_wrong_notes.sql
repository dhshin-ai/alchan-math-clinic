-- ============================================================
-- 011: PROOV 오답노트 (컴퓨터가 정리하고, 학생이 마지막 한 줄을 직접 쓰는 오답노트)
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 새 테이블만 만들고 기존 데이터는 건드리지 않습니다.
--
-- 첨삭이 끝난 문제마다: 틀린 줄, 왜 틀렸나(개념/계산/조건), 바른 한 줄, 다음엔 이것부터,
-- 학생이 직접 쓴 한 줄, 며칠 뒤 다시 풀 비슷한 문제와 그 결과(status)를 남긴다.
-- 나중에 이해도 지도·학부모 화면이 이 기록을 근거로 쓴다.
-- ============================================================
create table if not exists wrong_notes (
    id             uuid primary key default gen_random_uuid(),
    academy_id     uuid,
    kakao_id       text,
    student_name   text not null default '',
    source         text not null default 'review',   -- 어디서 만들어졌나 (review = 첨삭)
    book_title     text not null default '',
    problem_code   text not null default '',
    unit           text not null default '',
    problem_text   text not null default '',
    lines          jsonb not null default '[]'::jsonb, -- [{text, status: ok|wrong|after}]
    error_type     text not null default '',          -- 개념 | 계산 | 조건
    why            text not null default '',
    correct_line   text not null default '',
    next_check     text not null default '',
    reflection     text not null default '',          -- 학생이 직접 쓴 '내가 왜 틀렸는지'
    retry_problem  text not null default '',
    retry_answer   text not null default '',
    retry_due      date,
    retry_tries    int  not null default 0,
    status         text not null default 'open',      -- open | fixed
    fixed_at       timestamptz,
    created_at     timestamptz not null default now()
);
create index if not exists wrong_notes_student_idx on wrong_notes (kakao_id, created_at desc);
create index if not exists wrong_notes_academy_idx on wrong_notes (academy_id, created_at desc);

do $$
begin
    if to_regclass('public.academies') is not null
       and not exists (select 1 from pg_constraint where conname = 'wrong_notes_academy_fk') then
        alter table wrong_notes
            add constraint wrong_notes_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
    end if;
end $$;
