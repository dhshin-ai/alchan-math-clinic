-- ============================================================
-- 010: 학생 사진 저장소를 비공개로
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- ⚠️ 앱 코드(사진을 서명 주소로 보여주는 PR)를 먼저 merge한 뒤에 실행하세요.
--    순서가 바뀌면 그 사이에 선생님 화면의 사진이 잠깐 안 보입니다.
--
-- 지금까지는 사진 주소만 알면 누구나 볼 수 있었습니다. 실행 후에는 앱(선생님 화면·학생 오답노트)
-- 안에서만, 1시간 동안만 열리는 주소로 보입니다. 사진 파일 자체는 지우지 않습니다.
-- 되돌리려면 아래 public = false 를 true 로 바꿔 다시 실행하면 됩니다.
-- ============================================================
update storage.buckets
set public = false
where id in ('student_uploads', 'ocr-corrections');

-- 확인용: 두 줄 모두 public = false 로 나오면 끝
select id, public from storage.buckets where id in ('student_uploads', 'ocr-corrections');
