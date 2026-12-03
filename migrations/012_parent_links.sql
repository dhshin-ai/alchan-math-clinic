-- ============================================================
-- 012: 학부모 확인 링크 + 선생님 한마디
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 새 테이블만 만들고 기존 데이터는 건드리지 않습니다.
--
-- parent_links     : 학생마다 학부모에게 보내는 링크 (선생님이 언제든 끊을 수 있음)
-- student_comments : 학부모 화면에 나오는 '선생님 한마디'
-- ============================================================
create table if not exists parent_links (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    kakao_id      text not null,
    student_name  text not null default '',
    created_by    text not null default '',
    created_at    timestamptz not null default now(),
    revoked_at    timestamptz
);
create index if not exists parent_links_student_idx on parent_links (kakao_id, created_at desc);

create table if not exists student_comments (
    id            uuid primary key default gen_random_uuid(),
    academy_id    uuid,
    kakao_id      text not null,
    author        text not null default '',
    text          text not null default '',
    created_at    timestamptz not null default now()
);
create index if not exists student_comments_student_idx on student_comments (kakao_id, created_at desc);

do $$
begin
    if to_regclass('public.academies') is not null then
        if not exists (select 1 from pg_constraint where conname = 'parent_links_academy_fk') then
            alter table parent_links
                add constraint parent_links_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
        end if;
        if not exists (select 1 from pg_constraint where conname = 'student_comments_academy_fk') then
            alter table student_comments
                add constraint student_comments_academy_fk foreign key (academy_id) references academies(id) on delete cascade;
        end if;
    end if;
end $$;
