-- ============================================================
-- 021: 관리쌤 학원별 이용 상태 (무료 체험 · 이용 중 · 무료 · 해지)
-- Supabase 대시보드 > SQL Editor 에 붙여넣고 "Run" 한 번. 여러 번 실행해도 안전합니다.
--
-- academy_billing : 학원마다 한 줄
--   status        : trial(무료 체험) / active(이용 중) / free(계속 무료, 예: 알찬학원) / canceled(해지)
--   paid_until    : 이 날짜(한국 시간)까지 쓸 수 있음. 체험이면 체험 끝나는 날
--   monthly_price : 월 요금(원, VAT 별도)
--   customer_key, billing_key, card_label, auto_renew : 토스페이먼츠 카드 자동결제용 (서버 함수만 씀)
-- billing_events  : 입금 확인·카드 결제·기간 변경 기록 (서버 함수만 씀)
--
-- 새 학원이 생기면(학원 만들기·초대 링크) 자동으로 30일 무료 체험 줄이 생겨요 (트리거).
-- 브라우저는 표를 직접 못 읽고, ops_billing() 함수로 안전한 칸만 봐요 (빌링키는 절대 안 나감).
-- ============================================================
create table if not exists academy_billing (
    academy_id     uuid primary key references academies(id) on delete cascade,
    status         text not null default 'trial' check (status in ('trial', 'active', 'free', 'canceled')),
    paid_until     date,
    monthly_price  integer not null default 29000 check (monthly_price >= 0),
    customer_key   text,
    billing_key    text,
    card_label     text not null default '',
    auto_renew     boolean not null default false,
    memo           text not null default '',
    updated_at     timestamptz not null default now()
);
alter table academy_billing enable row level security;
revoke all on academy_billing from anon, authenticated;

create table if not exists billing_events (
    id                uuid primary key default gen_random_uuid(),
    academy_id        uuid not null references academies(id) on delete cascade,
    kind              text not null,               -- trial / manual / card / change / refund
    amount            integer not null default 0,  -- 원
    months            integer not null default 0,
    paid_until_after  date,
    note              text not null default '',
    created_by        text not null default '',
    created_at        timestamptz not null default now()
);
create index if not exists billing_events_academy_idx on billing_events (academy_id, created_at desc);
alter table billing_events enable row level security;
revoke all on billing_events from anon, authenticated;

-- 새 학원 → 30일 무료 체험
create or replace function public.billing_on_new_academy()
returns trigger language plpgsql security definer set search_path = public as $$
begin
    insert into academy_billing (academy_id, status, paid_until)
    values (new.id, 'trial', ((now() at time zone 'Asia/Seoul')::date + 30))
    on conflict (academy_id) do nothing;
    insert into billing_events (academy_id, kind, paid_until_after, note, created_by)
    values (new.id, 'trial', ((now() at time zone 'Asia/Seoul')::date + 30), '30일 무료 체험 시작', '자동');
    return new;
end $$;
drop trigger if exists academies_billing_trial on academies;
create trigger academies_billing_trial after insert on academies
    for each row execute function public.billing_on_new_academy();

-- 이미 있는 학원: 알찬학원은 계속 무료, 나머지는 오늘부터 30일 체험
insert into academy_billing (academy_id, status, paid_until, memo)
select id, case when join_code = 'ALCHAN' then 'free' else 'trial' end,
       case when join_code = 'ALCHAN' then null else ((now() at time zone 'Asia/Seoul')::date + 30) end,
       case when join_code = 'ALCHAN' then '알찬학원 (만든 곳)' else '' end
from academies
on conflict (academy_id) do nothing;

-- 브라우저용: 내 학원 이용 상태 (안전한 칸만). 소속이 아니면 아무것도 안 나옴
create or replace function public.ops_billing(aid uuid)
returns table (status text, paid_until date, monthly_price integer, card_label text, auto_renew boolean,
               usable boolean, days_left integer)
language sql stable security definer set search_path = public as $$
    select b.status, b.paid_until, b.monthly_price, b.card_label, b.auto_renew,
           (b.status = 'free' or (b.paid_until is not null and b.paid_until >= (now() at time zone 'Asia/Seoul')::date)),
           case when b.paid_until is null then null
                else b.paid_until - (now() at time zone 'Asia/Seoul')::date end
    from academy_billing b
    where b.academy_id = aid and public.ops_is_member(aid)
$$;
revoke all on function public.ops_billing(uuid) from public, anon;
grant execute on function public.ops_billing(uuid) to authenticated;

select a.name as 학원, b.status as 상태, b.paid_until as 쓸_수_있는_날
from academy_billing b join academies a on a.id = b.academy_id order by a.created_at;
