-- ============================================================
-- 020: 1to7 학원 초대 링크
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- 플랫폼 관리자가 '학원 만들기 → 초대 링크'를 만들면 여기에 한 줄 생기고, 원장님이 링크를 열어
-- 아이디·비밀번호를 직접 정하면 학원이 만들어지면서 used_at 이 찍힙니다.
-- 링크 글자 자체는 저장하지 않고 sha-256 지문(token_hash)만 저장해요 (DB를 봐도 링크를 알 수 없게).
-- 이 표는 서버 함수(service_role)만 읽고 씁니다 → 보안 규칙(RLS)만 켜고 허용 규칙은 없음.
-- ============================================================
create table if not exists academy_invites (
    id            uuid primary key default gen_random_uuid(),
    token_hash    text not null unique,
    academy_name  text not null,
    join_code     text not null,
    owner_name    text not null,
    created_by    text not null default '',
    created_at    timestamptz not null default now(),
    expires_at    timestamptz not null default now() + interval '7 days',
    used_at       timestamptz,
    canceled_at   timestamptz,
    academy_id    uuid references academies(id) on delete set null
);
alter table academy_invites enable row level security;
revoke all on academy_invites from anon, authenticated;

select count(*) as 초대_수 from academy_invites;
