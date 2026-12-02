-- ============================================================
-- 009: 단원별 풀이 원칙
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 새 테이블만 만들고 기존 데이터는 건드리지 않습니다.
--
-- 문제마다 해설을 쌓지 않아도, 단원마다 "이렇게 풀게 해라 / 이건 쓰지 마라"를 적어 두면
-- 질문·첨삭·설명 미션의 AI가 모든 문제에서 그 원칙을 따릅니다. (학원별로 따로)
-- ============================================================
create table if not exists unit_rules (
    id          uuid primary key default gen_random_uuid(),
    academy_id  uuid,
    grade       text not null default '',
    unit        text not null,
    rules       text not null default '',
    updated_at  timestamptz not null default now()
);
create index if not exists unit_rules_academy_idx on unit_rules (academy_id, grade);

do $$
begin
    if to_regclass('public.academies') is not null
       and not exists (select 1 from pg_constraint where conname = 'unit_rules_academy_fk') then
        alter table unit_rules
            add constraint unit_rules_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
    end if;
end $$;
