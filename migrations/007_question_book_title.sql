-- ============================================================
-- 007: 학생 질문/첨삭 기록에 '교재명' 남기기
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 지금까지는 문제 번호만 남아서 "어느 교재의 몇 번"인지 알 수 없었습니다.
-- 선생님 대시보드의 '🧩 해설이 필요한 문제' 목록이 이 칸을 씁니다.
-- (이전 기록은 '교재 미기록'으로 보입니다)
-- ============================================================
alter table student_questions add column if not exists book_title text;
create index if not exists student_questions_book_code_idx on student_questions (book_title, problem_code);
