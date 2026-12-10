"""👨‍🏫 선생님 계정과 학원 관리.

- 총괄 관리자(owner): Secrets의 TEACHER_DASHBOARD_PASSWORD로 들어온 사람(다혜T).
  모든 학원을 골라 볼 수 있고, 학원·선생님 계정을 만들고, 공통 해설 DB를 관리한다.
- 학원 선생님(teacher): teachers 테이블의 아이디/비밀번호로 들어온 사람.
  자기 학원 기록만 본다.

- 조교(assistant): teachers 테이블에서 role='assistant'인 계정 (migrations/015).
  1to7 앱에서만 쓰고, PROOV 선생님 대시보드에는 못 들어간다.

비밀번호는 표준 라이브러리 pbkdf2-sha256(소금 + 반복 210,000회)으로 해시해서 저장한다.
"""
import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

import streamlit as st

from core.config import supabase

PBKDF2_ITERATIONS = 210_000
LOGIN_ID_PATTERN = re.compile(r"^[a-z0-9_.-]{3,30}$")
JOIN_CODE_PATTERN = re.compile(r"^[A-Z0-9]{3,20}$")
ROLES = {"teacher": "선생님", "assistant": "조교"}


def _select_teachers(cols, **eq):
    """role 칸(015)이 아직 없는 DB에서도 동작하게: 없으면 role 빼고 다시 읽고 'teacher'로 채운다."""
    for with_role in (True, False):
        q = supabase.table("teachers").select(cols + (", role" if with_role else ""))
        for k, v in eq.items():
            q = q.eq(k, v)
        try:
            rows = q.order("created_at").execute().data or []
        except Exception:
            if with_role:
                continue
            raise
        for r in rows:
            r["role"] = r.get("role") if r.get("role") in ROLES else "teacher"
        return rows
    return []


@st.cache_data(ttl=60, show_spinner=False)
def roles_enabled():
    """teachers.role 칸이 있는지 (015 실행 여부)."""
    if not supabase:
        return False
    try:
        supabase.table("teachers").select("role").limit(1).execute()
        return True
    except Exception:
        return False


# ---------- 비밀번호 ----------
def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PBKDF2_ITERATIONS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode()
    )


def verify_password(password, stored):
    try:
        algo, iterations, salt_b64, digest_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), base64.b64decode(salt_b64), int(iterations)
        )
        return hmac.compare_digest(digest, base64.b64decode(digest_b64))
    except Exception:
        return False


def generate_temp_password():
    """읽기 쉬운 임시 비밀번호 (헷갈리는 0/O, 1/l 제외) 10자."""
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(10))


# ---------- 로그인 ----------
def authenticate_teacher(login_id, password):
    """맞으면 {"id", "academy_id", "display_name", "login_id"}, 아니면 None.
    없는 아이디여도 같은 시간만큼 해시 계산을 해서, 응답 시간으로 아이디 존재 여부를 알 수 없게 한다."""
    login_id = (login_id or "").strip().lower()
    row = None
    if supabase and login_id:
        try:
            rows = _select_teachers("id, academy_id, display_name, login_id, password_hash, is_active, created_at",
                                    login_id=login_id)
            row = rows[0] if rows else None
        except Exception:
            row = None
    if not row:
        verify_password(password or "", hash_password("dummy-password"))
        return None
    if not row.get("is_active") or not verify_password(password or "", row.get("password_hash", "")):
        return None
    try:
        supabase.table("teachers").update(
            {"last_login_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", row["id"]).execute()
    except Exception:
        pass
    return {k: row.get(k) for k in ("id", "academy_id", "display_name", "login_id", "role")}


# ---------- 학원 ----------
def list_academies():
    if not supabase:
        return []
    try:
        res = supabase.table("academies").select("id, name, join_code, created_at").order("created_at").execute()
        return res.data or []
    except Exception:
        return []


def create_academy(name, join_code):
    """(성공 여부, 메시지)"""
    name = (name or "").strip()
    join_code = (join_code or "").strip().upper()
    if not name:
        return False, "학원 이름을 입력해 주세요."
    if not JOIN_CODE_PATTERN.match(join_code):
        return False, "학원 코드는 영문 대문자·숫자 3~20자로 만들어 주세요. (예: OOMATH)"
    try:
        supabase.table("academies").insert({"name": name, "join_code": join_code}).execute()
        return True, f"'{name}' 학원을 만들었어요. 학생용 학원 코드: {join_code}"
    except Exception as e:
        if "duplicate" in str(e).lower() or "23505" in str(e):
            return False, "이미 쓰고 있는 학원 코드예요. 다른 코드를 써 주세요."
        return False, f"학원을 만들지 못했어요: {e}"


# ---------- 선생님 계정 ----------
def list_teachers(academy_id=None):
    if not supabase:
        return []
    try:
        eq = {"academy_id": academy_id} if academy_id else {}
        return _select_teachers("id, academy_id, login_id, display_name, is_active, created_at, last_login_at", **eq)
    except Exception:
        return []


def create_teacher(academy_id, login_id, display_name, role="teacher"):
    """(성공 여부, 메시지, 임시 비밀번호). 임시 비밀번호는 이때 한 번만 보여준다."""
    login_id = (login_id or "").strip().lower()
    if not academy_id:
        return False, "학원을 골라 주세요.", None
    if not LOGIN_ID_PATTERN.match(login_id):
        return False, "아이디는 영문 소문자·숫자·밑줄(_)·점(.)·하이픈(-) 3~30자로 만들어 주세요.", None
    if role not in ROLES:
        return False, "역할을 골라 주세요.", None
    if role != "teacher" and not roles_enabled():
        return False, "조교 계정은 Supabase에서 migrations/015_staff_roles.sql을 먼저 실행해야 만들 수 있어요.", None
    temp_password = generate_temp_password()
    row = {
        "academy_id": academy_id,
        "login_id": login_id,
        "display_name": (display_name or "").strip(),
        "password_hash": hash_password(temp_password),
    }
    if roles_enabled():
        row["role"] = role
    try:
        supabase.table("teachers").insert(row).execute()
        return True, f"{ROLES[role]} 계정 '{login_id}'을(를) 만들었어요.", temp_password
    except Exception as e:
        if "duplicate" in str(e).lower() or "23505" in str(e):
            return False, "이미 있는 아이디예요. 다른 아이디를 써 주세요.", None
        return False, f"계정을 만들지 못했어요: {e}", None


def reset_teacher_password(teacher_id):
    """(성공 여부, 새 임시 비밀번호)"""
    temp_password = generate_temp_password()
    try:
        supabase.table("teachers").update(
            {"password_hash": hash_password(temp_password)}
        ).eq("id", teacher_id).execute()
        return True, temp_password
    except Exception:
        return False, None


def change_own_password(teacher_id, current_password, new_password):
    """선생님이 임시 비밀번호를 자기 비밀번호로 바꾼다. (성공 여부, 메시지)"""
    if len(new_password or "") < 8:
        return False, "새 비밀번호는 8자 이상으로 해 주세요."
    try:
        res = supabase.table("teachers").select("password_hash").eq("id", teacher_id).limit(1).execute()
        rows = res.data or []
        if not rows or not verify_password(current_password or "", rows[0].get("password_hash", "")):
            return False, "지금 비밀번호가 맞지 않아요."
        supabase.table("teachers").update(
            {"password_hash": hash_password(new_password)}
        ).eq("id", teacher_id).execute()
        return True, "비밀번호를 바꿨어요."
    except Exception as e:
        return False, f"비밀번호를 바꾸지 못했어요: {e}"


def set_teacher_active(teacher_id, active):
    try:
        supabase.table("teachers").update({"is_active": bool(active)}).eq("id", teacher_id).execute()
        return True
    except Exception:
        return False


def set_teacher_role(teacher_id, role):
    if role not in ROLES or not roles_enabled():
        return False
    try:
        supabase.table("teachers").update({"role": role}).eq("id", teacher_id).execute()
        return True
    except Exception:
        return False


# ---------- 세션 상태 ----------
def is_owner():
    return st.session_state.get("teacher_role") == "owner"


def is_assistant():
    """조교 계정으로 들어왔는지. (teacher_role은 학원 범위용으로 'teacher' 그대로 두고, 역할은 staff_role로 본다)"""
    return st.session_state.get("staff_role") == "assistant"


def logout_teacher():
    from core.remember import forget_teacher  # 로그인 유지 토큰도 지운다
    forget_teacher()
    for key in ("teacher_mode", "teacher_role", "teacher_id", "teacher_name",
                "teacher_academy_id", "owner_view_academy_id", "staff_role", "teacher_pw_input", "teacher_login_id_input"):
        st.session_state.pop(key, None)
    st.session_state.teacher_mode = False
