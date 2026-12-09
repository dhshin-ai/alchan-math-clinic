"""'설명 미션'(설명하기 훈련) 저장/조회.

explain_missions: 반별 '오늘의 설명 미션' (문제 + 훈련 세트 pack)
explain_attempts: 학생이 Lv1~3를 할 때마다 남는 기록
(migrations/008_explain_training.sql)

DB가 아직 준비되지 않았거나(마이그레이션 전) 연결이 없으면 조용히 빈 값을 돌려준다.
"""
from datetime import datetime

import streamlit as st

from core.config import KST, supabase

MISSIONS = "explain_missions"
ATTEMPTS = "explain_attempts"


def today_kst_iso():
    return datetime.now(KST).date().isoformat()


def _with_academy(query, academy_id):
    return query.eq("academy_id", academy_id) if academy_id else query


@st.cache_data(ttl=60, show_spinner=False)
def load_mission_for(academy_id, class_name, date_iso):
    """그 반의 그 날짜 미션 중 가장 최근 것 1개 (없으면 None)."""
    if not supabase or not class_name:
        return None
    try:
        q = supabase.table(MISSIONS).select("*").eq("class_name", class_name).eq("mission_date", date_iso)
        rows = _with_academy(q, academy_id).order("created_at", desc=True).limit(1).execute().data or []
        return rows[0] if rows else None
    except Exception:
        return None


def list_missions_for_date(academy_id, date_iso):
    if not supabase:
        return []
    try:
        q = supabase.table(MISSIONS).select("*").eq("mission_date", date_iso)
        return _with_academy(q, academy_id).order("created_at", desc=True).execute().data or []
    except Exception:
        return []


def save_mission(academy_id, class_name, date_iso, title, book_title, problem_code, pack, created_by=""):
    """미션 저장. 돌려주는 값: (성공 여부, 에러 메시지)"""
    if not supabase:
        return False, "Supabase 연결 정보가 없어요."
    row = {
        "class_name": class_name, "mission_date": date_iso, "title": title or "",
        "book_title": book_title or "", "problem_code": problem_code or "",
        "pack": pack, "created_by": created_by or "",
    }
    if academy_id:
        row["academy_id"] = academy_id
    try:
        supabase.table(MISSIONS).insert(row).execute()
        load_mission_for.clear()
        return True, ""
    except Exception as e:
        msg = str(e)
        if "explain_missions" in msg and ("does not exist" in msg or "42P01" in msg or "PGRST205" in msg):
            msg = "설명 훈련 테이블이 아직 없어요. migrations/008_explain_training.sql을 Supabase에서 한 번 실행해 주세요."
        return False, msg


def insert_attempt(mission, level, score=None, max_score=None, passed=False, explanation="", detail=None):
    """학생 기록 1건 저장 (실패해도 학생 화면은 계속 진행)."""
    if not supabase or not mission:
        return False
    row = {
        "mission_id": mission.get("id"),
        "kakao_id": st.session_state.get("kakao_id"),
        "student_name": st.session_state.get("student_name") or "",
        "class_name": mission.get("class_name") or "",
        "level": int(level),
        "score": score, "max_score": max_score, "passed": bool(passed),
        "explanation": explanation or "", "detail": detail or {},
    }
    if mission.get("academy_id"):
        row["academy_id"] = mission["academy_id"]
    try:
        supabase.table(ATTEMPTS).insert(row).execute()
        return True
    except Exception:
        return False


def list_attempts_for_mission(mission_id):
    if not supabase or not mission_id:
        return []
    try:
        return (
            supabase.table(ATTEMPTS).select("*").eq("mission_id", mission_id)
            .order("created_at", desc=False).execute().data or []
        )
    except Exception:
        return []


def list_my_attempts(kakao_id, limit=30):
    if not supabase or not kakao_id:
        return []
    try:
        return (
            supabase.table(ATTEMPTS).select("*").eq("kakao_id", kakao_id).eq("level", 3)
            .order("created_at", desc=True).limit(limit).execute().data or []
        )
    except Exception:
        return []


def latest_mission_for_class(academy_id, class_name):
    """그 반에 낸 가장 최근(날짜 기준) 미션 1개. 없으면 None. (진도표 미션의 '다음 단원' 추천용)"""
    if not supabase or not class_name:
        return None
    try:
        q = supabase.table(MISSIONS).select("*").eq("class_name", class_name)
        rows = _with_academy(q, academy_id).order("mission_date", desc=True).limit(1).execute().data or []
        return rows[0] if rows else None
    except Exception:
        return None
