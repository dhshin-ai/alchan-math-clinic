-- ============================================================
-- 005: 해설 DB에 '출처'와 '검수 여부' 표시
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- source
--   'teacher_own' : 선생님이 직접 푼 풀이(손글씨 사진/태블릿 펜)로 만든 자체 해설
--   'legacy'      : 이 기능 전에 등록된 해설 (출판사 해설지를 붙여넣거나 PDF로 올렸을 수 있음)
-- reviewed     : 선생님이 내용을 확인하고 '검수 완료'를 눌렀는지
--
-- 다른 학원에 서비스할 때는 'teacher_own'만 쓰는 것이 저작권상 안전합니다.
-- 'legacy' 해설은 대시보드에서 하나씩 자체 해설로 바꿔 나갈 수 있습니다.
-- ============================================================

alter table problem_solutions add column if not exists source      text not null default 'legacy';
alter table problem_solutions add column if not exists reviewed    boolean not null default false;
alter table problem_solutions add column if not exists reviewed_at timestamptz;
