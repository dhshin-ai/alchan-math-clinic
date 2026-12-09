-- ============================================================
-- 013: 1to7 운영 (조교·선생님 공용: 현황판 · 테스트/첨삭 대기열 · 플래너 확인 · 리포트 메모)
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 새 테이블만 만들고 기존 데이터는 건드리지 않습니다.
--
-- ops_students : 1to7 학생 명단 (PROOV 계정이 없어도 이름만으로 등록)
-- ops_days     : 학생별 그날 상태(등원·수업 중·자습…)와 플래너 확인
-- ops_tests    : 테스트 → 채점 대기 → 첨삭 대기 → 완료
-- ops_memos    : 조교·선생님이 남기는 한 줄 메모 (주간 리포트 재료)
-- ============================================================
create table if not exists ops_students (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    name          text not null,
    grade         text not null default '',
    kakao_id      text not null default '',
    active        boolean not null default true,
    created_at    timestamptz not null default now()
);
create index if not exists ops_students_academy_idx on ops_students (academy_id, active);

create table if not exists ops_days (
    id              uuid primary key default gen_random_uuid(),
    academy_id      uuid,
    student_id      uuid not null,
    day             date not null,
    status          text not null default '미등원',
    place           text not null default '',
    planner_done    boolean not null default false,
    planner_rate    integer,
    planner_memo    text not null default '',
    planner_by      text not null default '',
    updated_by      text not null default '',
    updated_at      timestamptz not null default now(),
    unique (student_id, day)
);
create index if not exists ops_days_lookup_idx on ops_days (academy_id, day);

create table if not exists ops_tests (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    student_id    uuid not null,
    day           date not null,
    title         text not null default '',
    status        text not null default 'testing',
    score         text not null default '',
    wrong         text not null default '',
    teacher       text not null default '',
    started_at    timestamptz not null default now(),
    updated_at    timestamptz not null default now(),
    created_by    text not null default ''
);
create index if not exists ops_tests_lookup_idx on ops_tests (academy_id, day, status);

create table if not exists ops_memos (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    student_id    uuid not null,
    day           date not null,
    text          text not null default '',
    author        text not null default '',
    created_at    timestamptz not null default now()
);
create index if not exists ops_memos_lookup_idx on ops_memos (student_id, day);

do $$
begin
    if to_regclass('public.academies') is not null then
        if not exists (select 1 from pg_constraint where conname = 'ops_students_academy_fk') then
            alter table ops_students
                add constraint ops_students_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
        end if;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'ops_days_student_fk') then
        alter table ops_days
            add constraint ops_days_student_fk foreign key (student_id) references ops_students(id) on delete cascade;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'ops_tests_student_fk') then
        alter table ops_tests
            add constraint ops_tests_student_fk foreign key (student_id) references ops_students(id) on delete cascade;
    end if;
    if not exists (select 1 from pg_constraint where conname = 'ops_memos_student_fk') then
        alter table ops_memos
            add constraint ops_memos_student_fk foreign key (student_id) references ops_students(id) on delete cascade;
    end if;
end $$;

alter table ops_students enable row level security;
alter table ops_days     enable row level security;
alter table ops_tests    enable row level security;
alter table ops_memos    enable row level security;
