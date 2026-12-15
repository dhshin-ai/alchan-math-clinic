-- ============================================================
-- 018 확인용 테스트 (실행해도 아무것도 남지 않음: 맨 끝에서 전부 되돌림)
-- 018을 먼저 실행한 뒤, SQL Editor에 붙여넣고 "Run".
-- 가짜 학원 2개(테스트A, 테스트B)와 가짜 계정 3개를 만들어서
-- 서로의 학생·기록이 보이거나 고쳐지는지 시험하고, 끝나면 rollback 합니다.
-- 마지막 결과가 "모든 테스트 통과"면 성공. 하나라도 틀리면 빨간 오류가 나며 무엇이 틀렸는지 알려 줍니다.
-- ============================================================
begin;

insert into academies (id, name, join_code) values
    ('aaaaaaaa-0000-0000-0000-00000000000a', '테스트A', 'ZZTESTA'),
    ('bbbbbbbb-0000-0000-0000-00000000000b', '테스트B', 'ZZTESTB');
insert into auth.users (id, email) values
    ('11111111-0000-0000-0000-000000000001', 'zz_teacher_a@1to7.test'),
    ('22222222-0000-0000-0000-000000000002', 'zz_assistant_a@1to7.test'),
    ('33333333-0000-0000-0000-000000000003', 'zz_teacher_b@1to7.test');
insert into academy_members (user_id, academy_id, role, display_name) values
    ('11111111-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'teacher', 'A선생님'),
    ('22222222-0000-0000-0000-000000000002', 'aaaaaaaa-0000-0000-0000-00000000000a', 'assistant', 'A조교'),
    ('33333333-0000-0000-0000-000000000003', 'bbbbbbbb-0000-0000-0000-00000000000b', 'teacher', 'B선생님');
insert into ops_students (id, academy_id, name, grade) values
    ('a5a5a5a5-0000-0000-0000-0000000000a1', 'aaaaaaaa-0000-0000-0000-00000000000a', 'A학생', '중3'),
    ('b5b5b5b5-0000-0000-0000-0000000000b1', 'bbbbbbbb-0000-0000-0000-00000000000b', 'B학생', '고1');
insert into ops_memos (academy_id, student_id, day, text) values
    ('bbbbbbbb-0000-0000-0000-00000000000b', 'b5b5b5b5-0000-0000-0000-0000000000b1', current_date, 'B학원 비밀 메모');
insert into ops_grade_status (academy_id, grade, activity) values
    ('bbbbbbbb-0000-0000-0000-00000000000b', '고1', '수업');

-- ---------- A학원 선생님으로 로그인 ----------
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"11111111-0000-0000-0000-000000000001","role":"authenticated"}', true);
do $$
declare n int;
begin
    select count(*) into n from academies where join_code like 'ZZTEST%';
    if n <> 1 then raise exception '틀림: A선생님에게 학원이 % 개 보임 (1이어야 함)', n; end if;
    select count(*) into n from ops_students;
    if n <> 1 then raise exception '틀림: A선생님에게 학생이 % 명 보임 (A학생 1명이어야 함)', n; end if;
    select count(*) into n from ops_memos;
    if n <> 0 then raise exception '틀림: A선생님에게 B학원 메모가 보임'; end if;
    select count(*) into n from ops_grade_status;
    if n <> 0 then raise exception '틀림: A선생님에게 B학원 현황판이 보임'; end if;
    select count(*) into n from academy_members;
    if n <> 2 then raise exception '틀림: A선생님에게 소속 사람이 % 명 보임 (A학원 2명이어야 함)', n; end if;

    -- 남의 학원 기록 고치기 → 0줄
    update ops_memos set text = '해킹' where text = 'B학원 비밀 메모';
    get diagnostics n = row_count;
    if n <> 0 then raise exception '틀림: A선생님이 B학원 메모를 고침'; end if;
    delete from ops_grade_status;
    get diagnostics n = row_count;
    if n <> 0 then raise exception '틀림: A선생님이 B학원 현황판을 지움'; end if;

    -- B학원 이름으로 끼워 넣기 → 막혀야 함
    begin
        insert into ops_students (academy_id, name) values ('bbbbbbbb-0000-0000-0000-00000000000b', '침입');
        raise exception '틀림: A선생님이 B학원에 학생을 넣음';
    exception when insufficient_privilege then null; end;
    -- 내 학원 기록인 척 B학생 출결 → 막혀야 함
    begin
        insert into ops_days (academy_id, student_id, day, status)
        values ('aaaaaaaa-0000-0000-0000-00000000000a', 'b5b5b5b5-0000-0000-0000-0000000000b1', current_date, '출석');
        raise exception '틀림: A선생님이 B학생 출결을 남김';
    exception when insufficient_privilege then null; end;
    -- 내 기록을 B학원으로 옮기기 → 막혀야 함
    begin
        update ops_students set academy_id = 'bbbbbbbb-0000-0000-0000-00000000000b' where name = 'A학생';
        raise exception '틀림: A선생님이 학생을 B학원으로 옮김';
    exception when insufficient_privilege then null; end;
    -- 소속 표 직접 고치기 → 막혀야 함 (권한 올리기 방지)
    begin
        insert into academy_members (user_id, academy_id, role)
        values ('11111111-0000-0000-0000-000000000001', 'bbbbbbbb-0000-0000-0000-00000000000b', 'owner');
        raise exception '틀림: A선생님이 스스로 B학원 소속이 됨';
    exception when insufficient_privilege then null; end;

    -- 내 학원은 정상 동작
    insert into ops_students (academy_id, name, grade) values ('aaaaaaaa-0000-0000-0000-00000000000a', 'A학생2', '중2');
    insert into ops_memos (academy_id, student_id, day, text)
    values ('aaaaaaaa-0000-0000-0000-00000000000a', 'a5a5a5a5-0000-0000-0000-0000000000a1', current_date, '정상 메모');
    insert into ops_grade_status (academy_id, grade, activity) values ('aaaaaaaa-0000-0000-0000-00000000000a', '중3', '자습');
end $$;

-- ---------- A학원 조교로 로그인 ----------
select set_config('request.jwt.claims', '{"sub":"22222222-0000-0000-0000-000000000002","role":"authenticated"}', true);
do $$
declare n int;
begin
    select count(*) into n from ops_students;
    if n <> 2 then raise exception '틀림: A조교에게 학생이 % 명 보임 (2명이어야 함)', n; end if;
    insert into ops_days (academy_id, student_id, day, status)
    values ('aaaaaaaa-0000-0000-0000-00000000000a', 'a5a5a5a5-0000-0000-0000-0000000000a1', current_date, '출석');
    begin
        insert into ops_students (academy_id, name) values ('aaaaaaaa-0000-0000-0000-00000000000a', '조교가 등록');
        raise exception '틀림: 조교가 명단에 학생을 등록함';
    exception when insufficient_privilege then null; end;
    update ops_students set name = '조교가 바꿈' where name = 'A학생';
    get diagnostics n = row_count;
    if n <> 0 then raise exception '틀림: 조교가 학생 이름을 바꿈'; end if;
end $$;

-- ---------- 로그인 안 한 사람(anon) ----------
reset role;
set local role anon;
select set_config('request.jwt.claims', '', true);
do $$
declare n int;
begin
    begin
        select count(*) into n from ops_students;
    exception when insufficient_privilege then n := 0; end;
    if n <> 0 then raise exception '틀림: 로그인 안 한 사람에게 학생이 보임'; end if;
    begin
        select count(*) into n from ops_grade_status;
    exception when insufficient_privilege then n := 0; end;
    if n <> 0 then raise exception '틀림: 로그인 안 한 사람에게 현황판이 보임'; end if;
end $$;

reset role;
select '모든 테스트 통과' as 결과;
rollback;
