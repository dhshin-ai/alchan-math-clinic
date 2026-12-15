-- ============================================================
-- 018: 1to7 웹앱용 로그인 소속 + 학원별 보안 규칙(RLS)
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- 지금 Streamlit 앱은 service_role 키로 접속해서 이 규칙을 건너뜁니다 → 기존 앱은 그대로 동작.
-- 새 웹앱은 브라우저에서 anon 키 + 로그인으로 접속하므로, 아래 규칙이 "남의 학원 데이터는
-- 아예 안 보이고 못 고치게" 막아 줍니다.
--
-- academy_members : 로그인 계정(auth.users) ↔ 학원 ↔ 역할
--   owner     : 학원 관리자(원장·총괄). 선생님과 같은 권한 + 나중에 계정 관리
--   teacher   : 선생님. 명단 등록·수정까지
--   assistant : 조교. 기록(출결·플래너·테스트·메모)과 현황판만. 명단은 보기만
--
-- 테이블이나 기록을 지우는 명령은 없습니다. (drop policy if exists 는 이 파일이 만든 규칙을
-- 다시 만들 때만 씁니다.)
-- ============================================================

create table if not exists academy_members (
    user_id       uuid not null references auth.users(id) on delete cascade,
    academy_id    uuid not null references academies(id) on delete cascade,
    role          text not null default 'teacher' check (role in ('owner', 'teacher', 'assistant')),
    display_name  text not null default '',
    active        boolean not null default true,
    created_at    timestamptz not null default now(),
    primary key (user_id, academy_id)
);
create index if not exists academy_members_academy_idx on academy_members (academy_id);
alter table academy_members enable row level security;

-- ---------- 도우미 함수 (security definer: 규칙 안에서 academy_members를 안전하게 읽기) ----------
create or replace function public.ops_my_role(aid uuid)
returns text language sql stable security definer set search_path = public as $$
    select m.role from academy_members m
    where m.user_id = auth.uid() and m.academy_id = aid and m.active
    limit 1
$$;

create or replace function public.ops_is_member(aid uuid)
returns boolean language sql stable security definer set search_path = public as $$
    select aid is not null and public.ops_my_role(aid) is not null
$$;

create or replace function public.ops_is_teacher(aid uuid)
returns boolean language sql stable security definer set search_path = public as $$
    select coalesce(public.ops_my_role(aid) in ('owner', 'teacher'), false)
$$;

-- 기록의 학생이 같은 학원 학생인지 (남의 학원 학생 id로 기록을 끼워 넣는 것 막기)
create or replace function public.ops_student_in(sid uuid, aid uuid)
returns boolean language sql stable security definer set search_path = public as $$
    select exists (select 1 from ops_students s where s.id = sid and s.academy_id = aid)
$$;

revoke all on function public.ops_my_role(uuid), public.ops_is_member(uuid),
                       public.ops_is_teacher(uuid), public.ops_student_in(uuid, uuid) from public, anon;
grant execute on function public.ops_my_role(uuid), public.ops_is_member(uuid),
                          public.ops_is_teacher(uuid), public.ops_student_in(uuid, uuid) to authenticated;

-- ---------- 학원 / 소속 ----------
drop policy if exists academies_member_read on academies;
create policy academies_member_read on academies
    for select to authenticated using (public.ops_is_member(id));

-- 같은 학원 사람 이름은 보이게(기록 카드에 '· 김민지'). 소속 추가·변경은 서버 함수(service_role)로만.
drop policy if exists members_same_academy_read on academy_members;
create policy members_same_academy_read on academy_members
    for select to authenticated using (public.ops_is_member(academy_id));

-- ---------- 학생 명단: 보기는 소속 전원, 등록·수정은 선생님 이상, 삭제는 없음(숨기기로 대신) ----------
drop policy if exists ops_students_read on ops_students;
create policy ops_students_read on ops_students
    for select to authenticated using (public.ops_is_member(academy_id));
drop policy if exists ops_students_insert on ops_students;
create policy ops_students_insert on ops_students
    for insert to authenticated with check (public.ops_is_teacher(academy_id));
drop policy if exists ops_students_update on ops_students;
create policy ops_students_update on ops_students
    for update to authenticated
    using (public.ops_is_teacher(academy_id)) with check (public.ops_is_teacher(academy_id));

-- ---------- 출결·플래너 / 테스트 / 메모: 소속 전원, 같은 학원 학생에게만 ----------
do $$
declare t text;
begin
    foreach t in array array['ops_days', 'ops_tests', 'ops_memos'] loop
        execute format('drop policy if exists %1$s_read on %1$s', t);
        execute format('create policy %1$s_read on %1$s for select to authenticated
                        using (public.ops_is_member(academy_id))', t);
        execute format('drop policy if exists %1$s_insert on %1$s', t);
        execute format('create policy %1$s_insert on %1$s for insert to authenticated
                        with check (public.ops_is_member(academy_id) and public.ops_student_in(student_id, academy_id))', t);
        execute format('drop policy if exists %1$s_update on %1$s', t);
        execute format('create policy %1$s_update on %1$s for update to authenticated
                        using (public.ops_is_member(academy_id))
                        with check (public.ops_is_member(academy_id) and public.ops_student_in(student_id, academy_id))', t);
        execute format('drop policy if exists %1$s_delete on %1$s', t);
        execute format('create policy %1$s_delete on %1$s for delete to authenticated
                        using (public.ops_is_member(academy_id))', t);
    end loop;
end $$;

-- ---------- 학년별 현황판: 지금까지 보안이 꺼져 있었음 → 켜고 소속 전원만 ----------
alter table ops_grade_status enable row level security;
drop policy if exists ops_grade_status_member on ops_grade_status;
create policy ops_grade_status_member on ops_grade_status
    for all to authenticated
    using (public.ops_is_member(academy_id)) with check (public.ops_is_member(academy_id));

grant select on academies, academy_members to authenticated;
grant select, insert, update on ops_students to authenticated;
grant select, insert, update, delete on ops_days, ops_tests, ops_memos, ops_grade_status to authenticated;

-- ---------- 확인: 학원이 비어 있는 1to7 기록 (0이어야 웹앱에서 다 보임) ----------
select 'ops_students' as 표, count(*) as 학원_없는_줄 from ops_students where academy_id is null
union all select 'ops_days', count(*) from ops_days where academy_id is null
union all select 'ops_tests', count(*) from ops_tests where academy_id is null
union all select 'ops_memos', count(*) from ops_memos where academy_id is null
union all select 'ops_grade_status', count(*) from ops_grade_status where academy_id is null;
