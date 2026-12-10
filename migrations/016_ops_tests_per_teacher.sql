-- ============================================================
-- 016: 첨삭 담당 선생님별로 하루 하나
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- 014에서 "학생 한 명당 하루 테스트 하나"로 막았는데, 같은 날 수학·영어 첨삭이
-- 둘 다 필요할 수 있어서 "학생 + 날짜 + 담당 선생님"마다 하나로 바꿉니다.
-- ============================================================
drop index if exists ops_tests_one_per_day;
create unique index if not exists ops_tests_one_per_teacher on ops_tests (student_id, day, teacher);
