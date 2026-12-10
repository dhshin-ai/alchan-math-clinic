-- ============================================================
-- 015: 선생님 / 조교 역할
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- teachers.role
--   teacher   : 지금까지와 같음 (PROOV 선생님 대시보드 + 1to7 전체)
--   assistant : 조교. 1to7에서 기록·첨삭 대기·명단 보기만. PROOV 선생님 대시보드와
--               1to7 리포트·명단 고치기는 못 들어감
-- 기존 계정은 모두 teacher 로 남습니다.
-- ============================================================
alter table teachers add column if not exists role text not null default 'teacher';

do $$
begin
    if not exists (select 1 from pg_constraint where conname = 'teachers_role_check') then
        alter table teachers add constraint teachers_role_check check (role in ('teacher', 'assistant'));
    end if;
end $$;
