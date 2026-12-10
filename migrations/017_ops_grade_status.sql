-- ============================================================
-- 017: 학년별 지금 하는 것 (1to7 맨 위 '지금' 판)
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- 학원 + 학년마다 한 줄: 수업/특강/자습/테스트/쉬는 시간/식사/하원 + 교실 + 한 줄 메모
-- 날짜가 지나면 화면에서는 '아직 안 정함'으로 보임 (지난 값은 그대로 두고 덮어씀)
-- ============================================================
create table if not exists ops_grade_status (
    id          uuid primary key default gen_random_uuid(),
    academy_id  uuid,
    grade       text not null,
    activity    text not null default '',
    room        text not null default '',
    note        text not null default '',
    updated_by  text not null default '',
    updated_at  timestamptz not null default now()
);
create unique index if not exists ops_grade_status_one on ops_grade_status (academy_id, grade);
