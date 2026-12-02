"""단원별 풀이 원칙 (migrations/009_unit_rules.sql).

문제마다 자체 해설을 쌓지 않아도, 단원마다 '이렇게 풀게 / 이건 쓰지 마' 원칙을 적어 두면
AI가 모든 문제에서 그 원칙을 따른다. 학원별로 따로 저장한다.

method_notes_block()이 프롬프트에 붙일 글을 만든다 - custom_notes.txt(예전 방식)도 함께 넣는다.
"""
from datetime import datetime, timezone

import streamlit as st

from core.academy import student_academy_id, teacher_academy_id
from core.config import supabase

TABLE = "unit_rules"
GRADE_OPTIONS = ["중1", "중2", "중3", "공통수학1", "공통수학2", "대수", "미적분Ⅰ", "확률과 통계", "미적분Ⅱ", "기하", "기타"]
MAX_PROMPT_CHARS = 8000


def _scoped(query, academy_id):
    return query.eq("academy_id", academy_id) if academy_id else query


@st.cache_data(ttl=120, show_spinner=False)
def list_unit_rules(academy_id):
    if not supabase:
        return []
    try:
        rows = _scoped(supabase.table(TABLE).select("*"), academy_id).execute().data or []
    except Exception:
        return []
    order = {g: i for i, g in enumerate(GRADE_OPTIONS)}
    return sorted(rows, key=lambda r: (order.get(r.get("grade", ""), 99), r.get("unit", "")))


def save_unit_rule(academy_id, grade, unit, rules, rule_id=None):
    """(성공 여부, 메시지). 같은 학원·학년·단원이면 덮어쓴다."""
    if not supabase:
        return False, "Supabase 연결 정보가 없어요."
    unit, rules = (unit or "").strip(), (rules or "").strip()
    if not unit or not rules:
        return False, "단원 이름과 원칙을 둘 다 적어 주세요."
    row = {"grade": grade or "", "unit": unit, "rules": rules,
           "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        if not rule_id:
            same = [r for r in list_unit_rules(academy_id) if r.get("grade") == row["grade"] and r.get("unit") == unit]
            rule_id = same[0]["id"] if same else None
        if rule_id:
            supabase.table(TABLE).update(row).eq("id", rule_id).execute()
        else:
            if academy_id:
                row["academy_id"] = academy_id
            supabase.table(TABLE).insert(row).execute()
        list_unit_rules.clear()
        return True, ""
    except Exception as e:
        msg = str(e)
        if "unit_rules" in msg and ("does not exist" in msg or "42P01" in msg or "PGRST205" in msg):
            msg = "단원별 원칙 테이블이 아직 없어요. migrations/009_unit_rules.sql을 Supabase에서 한 번 실행해 주세요."
        return False, msg


def delete_unit_rule(rule_id):
    if not supabase or not rule_id:
        return False
    try:
        supabase.table(TABLE).delete().eq("id", rule_id).execute()
        list_unit_rules.clear()
        return True
    except Exception:
        return False


def _legacy_notes():
    try:
        with open("custom_notes.txt", "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def method_notes_block(academy_id=None, for_teacher=False):
    """프롬프트 끝에 붙일 '선생님 풀이 원칙' 블록. 없으면 빈 문자열."""
    if academy_id is None:
        academy_id = teacher_academy_id() if for_teacher else student_academy_id()
    parts = []
    for r in list_unit_rules(academy_id):
        head = f"[{r.get('grade') or '공통'} / {r.get('unit')}]"
        parts.append(f"{head}\n{r.get('rules', '').strip()}")
    legacy = _legacy_notes()
    if legacy:
        parts.append(legacy)
    if not parts:
        return ""
    body = "\n\n".join(parts)[:MAX_PROMPT_CHARS]
    return (
        "\n\n[선생님의 단원별 풀이 원칙 - 반드시 따를 것]\n"
        "이 문제가 속한 단원의 원칙만 골라 따르고, 해당 단원이 없으면 무시해라. "
        "원칙에서 '쓰지 마라'고 한 방법은 더 쉬워 보여도 쓰지 마라.\n\n" + body
    )
