-- ============================================================
-- 006: 운영 DB에 빠져 있던 칸 채우기 (2026-12-01 DB 상태 점검에서 발견)
-- chat_history.feature/messages, pass_records.topic 이 없어서 오답노트 카드와
-- 개념PASS 통과 기록이 한 번도 저장되지 않고 있었다(두 테이블 0건).
-- 앱이 쓰는 칸을 전부 '없으면 추가'로 넣는다. 여러 번 실행해도 안전.
-- ============================================================

alter table chat_history add column if not exists kakao_id   text;
alter table chat_history add column if not exists feature    text not null default '';
alter table chat_history add column if not exists messages   jsonb not null default '[]'::jsonb;
alter table chat_history add column if not exists created_at timestamptz not null default now();
alter table chat_history add column if not exists updated_at timestamptz not null default now();

alter table pass_records add column if not exists kakao_id        text;
alter table pass_records add column if not exists topic           text not null default '';
alter table pass_records add column if not exists concept_summary text;
alter table pass_records add column if not exists created_at      timestamptz not null default now();

alter table daily_missions    add column if not exists grade        text;
alter table daily_missions    add column if not exists concept_text text not null default '';
alter table student_questions add column if not exists student_name text;
alter table student_questions add column if not exists problem_code text;
alter table student_questions add column if not exists image_url    text;
alter table student_questions add column if not exists ocr_text     text;
alter table student_questions add column if not exists ai_feedback  text;

create index if not exists chat_history_kakao_id_idx on chat_history (kakao_id);
create index if not exists pass_records_kakao_id_idx on pass_records (kakao_id);
