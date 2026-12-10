-- 1to7: 학생 한 명당 하루에 테스트 기록 하나, 메모 하나만 저장되게
-- 1) 이미 같은 날 여러 개 쌓인 것은 가장 최근 것만 남기고 지운다
delete from ops_tests where id in (
  select id from (
    select id, row_number() over (partition by student_id, day order by started_at desc) as rn
    from ops_tests) x
  where rn > 1);

delete from ops_memos where id in (
  select id from (
    select id, row_number() over (partition by student_id, day order by created_at desc) as rn
    from ops_memos) x
  where rn > 1);

-- 2) 앞으로는 DB가 아예 두 번째 것을 받지 않는다
create unique index if not exists ops_tests_one_per_day on ops_tests (student_id, day);
create unique index if not exists ops_memos_one_per_day on ops_memos (student_id, day);
