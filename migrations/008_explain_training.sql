-- ============================================================
-- 008: '설명 미션' (설명하기 훈련) - 개념 PASS를 대체
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 테이블을 새로 만들기만 하고, 기존 데이터는 지우거나 바꾸지 않습니다.
--
-- explain_missions : 선생님이 반별로 낸 '오늘의 설명 미션' (문제 + AI가 만든 훈련 세트)
-- explain_attempts : 학생이 단계(Lv1~3)를 할 때마다 남는 기록 (점수, 내 설명)
-- ============================================================
create table if not exists explain_missions (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    class_name    text not null,
    mission_date  date not null,
    title         text not null default '',
    book_title    text not null default '',
    problem_code  text not null default '',
    pack          jsonb not null default '{}'::jsonb,
    created_by    text not null default '',
    created_at    timestamptz not null default now()
);
create index if not exists explain_missions_lookup_idx
    on explain_missions (academy_id, class_name, mission_date);

create table if not exists explain_attempts (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    mission_id    uuid references explain_missions(id) on delete cascade,
    kakao_id      text,
    student_name  text not null default '',
    class_name    text not null default '',
    level         int  not null,
    score         int,
    max_score     int,
    passed        boolean not null default false,
    explanation   text not null default '',
    detail        jsonb not null default '{}'::jsonb,
    created_at    timestamptz not null default now()
);
create index if not exists explain_attempts_mission_idx on explain_attempts (mission_id, created_at);
create index if not exists explain_attempts_student_idx on explain_attempts (kakao_id, created_at);

-- academies 테이블이 있으면 학원 연결(외래키)도 걸어 둔다
do $$
begin
    if to_regclass('public.academies') is not null then
        if not exists (select 1 from pg_constraint where conname = 'explain_missions_academy_fk') then
            alter table explain_missions
                add constraint explain_missions_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
        end if;
        if not exists (select 1 from pg_constraint where conname = 'explain_attempts_academy_fk') then
            alter table explain_attempts
                add constraint explain_attempts_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
        end if;
    end if;
end $$;
