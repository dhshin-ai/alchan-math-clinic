"""🔐 로그인 유지 (학생 카카오 로그인 · 선생님 모드).

Streamlit은 새로고침하거나, 휴대폰 화면이 꺼졌다 켜지거나, 앱이 새로 배포되면 세션이 새로 시작돼서
로그인이 풀린다. 그래서 로그인할 때 서버 비밀값으로 서명한 토큰을 브라우저(localStorage)에 넣어 두고,
다시 들어오면 그 토큰을 확인해서 자동으로 로그인 상태를 되살린다.

- 토큰 = base64(내용).HMAC서명 → 브라우저에서 내용을 바꾸면 서명이 안 맞아서 버린다
- 학생 60일, 선생님 30일 뒤 만료
- 선생님 계정이 비활성화되거나, 총괄 관리자 비밀번호가 바뀌면 그 토큰은 더 이상 통하지 않는다
- 로그아웃하면 브라우저에서 지운다
"""
import base64
import hashlib
import hmac
import json
import time

import streamlit as st

from core.config import TEACHER_DASHBOARD_PASSWORD, supabase
from utils.session_store import session_store

STUDENT_SLOT, TEACHER_SLOT = "student", "teacher"
OPS_THEME_SLOT = "ops_theme"
STUDENT_DAYS, TEACHER_DAYS = 60, 30


def _secret():
    explicit = str(st.secrets.get("REMEMBER_SECRET", "") or "").strip()
    if explicit:
        return explicit.encode("utf-8")
    base = "|".join([
        "proov-remember-v1",
        str(st.secrets.get("SUPABASE_SERVICE_KEY", "") or ""),
        str(st.secrets.get("KAKAO_CLIENT_ID", "") or ""),
    ])
    return hashlib.sha256(base.encode("utf-8")).digest()


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(payload, days):
    body = dict(payload, exp=int(time.time()) + days * 86400)
    raw = _b64(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    sig = _b64(hmac.new(_secret(), raw.encode("ascii"), hashlib.sha256).digest())
    return f"{raw}.{sig}"


def read_token(token):
    """서명이 맞고 만료 전이면 내용(dict), 아니면 None."""
    try:
        raw, sig = str(token or "").split(".", 1)
        good = _b64(hmac.new(_secret(), raw.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        body = json.loads(_unb64(raw))
        if int(body.get("exp", 0)) < time.time():
            return None
        return body
    except Exception:
        return None


def _owner_fingerprint():
    return hashlib.sha256(("owner|" + TEACHER_DASHBOARD_PASSWORD).encode("utf-8")).hexdigest()[:16]


# ---------- 저장/삭제 요청 (다음 화면 그릴 때 브라우저에 반영) ----------
def _queue(slot, value):
    ops = [op for op in st.session_state.get("_remember_ops", []) if op["slot"] != slot]
    ops.append({"slot": slot, "value": value})
    st.session_state["_remember_ops"] = ops
    st.session_state["_remember_nonce"] = st.session_state.get("_remember_nonce", 0) + 1


def remember_student(kakao_id, nickname):
    _queue(STUDENT_SLOT, make_token({"k": "s", "id": str(kakao_id), "n": nickname or ""}, STUDENT_DAYS))


def remember_teacher():
    role = st.session_state.get("teacher_role")
    if role == "owner":
        payload = {"k": "o", "fp": _owner_fingerprint()}
    elif role == "teacher" and st.session_state.get("teacher_id"):
        payload = {"k": "t", "id": str(st.session_state["teacher_id"])}
    else:
        return
    _queue(TEACHER_SLOT, make_token(payload, TEACHER_DAYS))


def remember_ops_theme(name):
    """1to7 화면 색(블루/화이트)을 이 기기에 기억."""
    _queue(OPS_THEME_SLOT, name)


def forget_student():
    _queue(STUDENT_SLOT, None)


def forget_teacher():
    _queue(TEACHER_SLOT, None)


# ---------- 매 화면마다: 브라우저와 맞추고, 필요하면 로그인 되살리기 ----------
def sync_browser_store():
    """저장/삭제 요청을 브라우저에 보내고, 지금 저장된 토큰들을 돌려준다 (처음 한순간은 None)."""
    nonce = str(st.session_state.get("_remember_nonce", 0))
    result = session_store(ops=st.session_state.get("_remember_ops", []), nonce=nonce)
    if isinstance(result, dict) and str(result.get("nonce")) == nonce:
        st.session_state["_remember_ops"] = []
        return result.get("stored") or {}
    return None


def restore_teacher(token):
    """선생님 토큰이 유효하면 선생님 모드 세션 값을 채우고 True."""
    body = read_token(token)
    if not body:
        return False
    if body.get("k") == "o":
        if not TEACHER_DASHBOARD_PASSWORD or body.get("fp") != _owner_fingerprint():
            return False
        st.session_state.teacher_role = "owner"
        st.session_state.teacher_name = "총괄 관리자"
        st.session_state.staff_role = "owner"
    elif body.get("k") == "t" and supabase:
        from core.teachers import _select_teachers
        try:
            rows = _select_teachers("id, academy_id, display_name, login_id, is_active", id=body.get("id"))
        except Exception:
            return False
        if not rows or not rows[0].get("is_active"):
            return False
        row = rows[0]
        st.session_state.teacher_role = "teacher"
        st.session_state.teacher_id = row["id"]
        st.session_state.teacher_name = row.get("display_name") or row.get("login_id")
        st.session_state.teacher_academy_id = row.get("academy_id")
        st.session_state.staff_role = row.get("role") or "teacher"
    else:
        return False
    st.session_state.teacher_mode = True
    return True


def token_problem(token):
    """토큰을 못 쓰는 이유 (로그인 화면의 작은 확인 표시용). 쓸 수 있으면 ''."""
    try:
        raw, sig = str(token or "").split(".", 1)
        good = _b64(hmac.new(_secret(), raw.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return "서명 불일치"
        body = json.loads(_unb64(raw))
        if int(body.get("exp", 0)) < time.time():
            return "기간 만료"
        return ""
    except Exception:
        return "형식 오류"


def student_from_token(token):
    """(kakao_id, nickname) 또는 None."""
    body = read_token(token)
    if not body or body.get("k") != "s" or not body.get("id"):
        return None
    return body["id"], body.get("n") or ""
