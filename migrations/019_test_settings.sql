-- 019 확인용 테스트 (아무것도 남지 않음). 019 실행 후 SQL Editor에서 Run → "019 테스트 통과"
begin;
insert into academies (id, name, join_code) values
    ('aaaaaaaa-0000-0000-0000-00000000000a', '테스트A', 'ZZTESTA'),
    ('bbbbbbbb-0000-0000-0000-00000000000b', '테스트B', 'ZZTESTB');
insert into auth.users (id, email) values
    ('11111111-0000-0000-0000-000000000001', 'zz_teacher_a@1to7.test'),
    ('22222222-0000-0000-0000-000000000002', 'zz_assistant_a@1to7.test');
insert into academy_members (user_id, academy_id, role) values
    ('11111111-0000-0000-0000-000000000001', 'aaaaaaaa-0000-0000-0000-00000000000a', 'teacher'),
    ('22222222-0000-0000-0000-000000000002', 'aaaaaaaa-0000-0000-0000-00000000000a', 'assistant');
insert into ops_settings (academy_id, rooms) values ('bbbbbbbb-0000-0000-0000-00000000000b', '["B학원 비밀 교실"]');

set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"11111111-0000-0000-0000-000000000001"}', true);
do $$
declare n int;
begin
    select count(*) into n from ops_settings where academy_id = 'bbbbbbbb-0000-0000-0000-00000000000b';
    if n <> 0 then raise exception '틀림: A선생님에게 B학원 설정이 보임'; end if;
    insert into ops_settings (academy_id, rooms) values ('aaaaaaaa-0000-0000-0000-00000000000a', '["A교실"]');
    update ops_settings set rooms = '["해킹"]' where academy_id = 'bbbbbbbb-0000-0000-0000-00000000000b';
    get diagnostics n = row_count;
    if n <> 0 then raise exception '틀림: A선생님이 B학원 설정을 고침'; end if;
end $$;
select set_config('request.jwt.claims', '{"sub":"22222222-0000-0000-0000-000000000002"}', true);
do $$
declare n int;
begin
    select count(*) into n from ops_settings where academy_id = 'aaaaaaaa-0000-0000-0000-00000000000a';
    if n <> 1 then raise exception '틀림: A조교가 자기 학원 설정을 못 봄'; end if;
    update ops_settings set rooms = '["조교가 바꿈"]' where academy_id = 'aaaaaaaa-0000-0000-0000-00000000000a';
    get diagnostics n = row_count;
    if n <> 0 then raise exception '틀림: 조교가 학원 설정을 고침'; end if;
end $$;
reset role;
select '019 테스트 통과' as 결과;
rollback;
