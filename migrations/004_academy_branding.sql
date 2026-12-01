-- ============================================================
-- 004: 학원마다 앱 이름·선생님 호칭·반(학년) 목록을 따로 정하기
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
-- 001_academies.sql 을 먼저 실행해야 합니다.
--
-- 값이 비어 있는 학원은 앱이 기본값을 씁니다:
--   앱 이름 = "{학원 이름} 수학 클리닉", 선생님 호칭 = "선생님", 반 목록 = 중1~고3
-- 알찬학원은 지금 화면 그대로 보이도록 현재 값을 채워 둡니다.
-- 각 학원 선생님은 선생님 대시보드의 '🎨 우리 학원 화면 설정'에서 직접 바꿀 수 있습니다.
-- ============================================================

alter table academies add column if not exists app_title    text;   -- 예: 다혜T의 1:1 수학 클리닉
alter table academies add column if not exists tutor_name   text;   -- 예: 다혜T  (AI가 "다혜T의 역질문 힌트"처럼 씀)
alter table academies add column if not exists welcome_text text;   -- 첫 화면 환영 문구
alter table academies add column if not exists pass_grades  jsonb;  -- 예: ["중1","중2","고1(원종)"]

update academies set
    app_title    = coalesce(app_title, '다혜T의 1:1 수학 클리닉'),
    tutor_name   = coalesce(tutor_name, '다혜T'),
    welcome_text = coalesce(welcome_text, '안녕! 다혜T의 1:1 수학 클리닉에 온 걸 환영해 😊 선생님이랑 같이 너의 진짜 수학 실력을 만들어보자!'),
    pass_grades  = coalesce(pass_grades, '["중1", "중2", "중3", "고1(원종)", "고1(수주,덕산)", "고2", "고3"]'::jsonb)
where join_code = 'ALCHAN';
