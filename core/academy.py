"""🏫 학원(academy) 단위 데이터 분리 - 1단계.

- 학생은 카카오 로그인 후 처음 한 번 '학원 코드'를 입력해 소속 학원을 정한다.
- 학생이 남기는 기록(질문/첨삭/PASS/OCR 교정/첨삭 로그)에는 academy_id가 같이 저장된다.
- 선생님 대시보드와 '오늘의 미션'은 학원별로 나뉜다.

migrations/001_academies.sql을 아직 실행하지 않은 환경에서도 앱이 멈추지 않도록,
academies 테이블이 없으면 이 기능 전체가 조용히 꺼지고 기존(단일 학원)처럼 동작한다.
"""
import streamlit as st

from core.config import supabase

# 선생님 대시보드가 보여줄 학원. 지금은 선생님 로그인이 하나뿐이라 Secrets로 정한다
# (다음 단계에서 학원별 선생님 계정으로 바꿀 예정).
TEACHER_ACADEMY_CODE = str(st.secrets.get("TEACHER_ACADEMY_CODE", "") or "").strip().upper() or "ALCHAN"


@st.cache_data(ttl=300, show_spinner=False)
def academies_enabled():
    """academies 테이블이 실제로 있는지 (마이그레이션 실행 여부)."""
    if not supabase:
        return False
    try:
        supabase.table("academies").select("id").limit(1).execute()
        return True
    except Exception:
        return False


@st.cache_data(ttl=300, show_spinner=False)
def find_academy_by_code(code):
    """학원 코드 → {"id", "name", "join_code"} 또는 None. 대소문자/공백 무시."""
    code = (code or "").strip().upper()
    if not (code and supabase):
        return None
    try:
        res = supabase.table("academies").select("id, name, join_code").eq("join_code", code).limit(1).execute()
        rows = res.data or []
        return rows[0] if rows else None
    except Exception:
        return None


@st.cache_data(ttl=300, show_spinner=False)
def get_academy(academy_id):
    if not (academy_id and supabase):
        return None
    try:
        res = supabase.table("academies").select("id, name, join_code").eq("id", academy_id).limit(1).execute()
        rows = res.data or []
        return rows[0] if rows else None
    except Exception:
        return None


def teacher_academy_id():
    """선생님 대시보드가 다루는 학원 id. 기능이 꺼져 있으면 None(= 필터 없음).

    - 학원 선생님 계정으로 들어온 경우: 그 선생님의 학원 (바꿀 수 없음)
    - 총괄 관리자: 대시보드 맨 위에서 고른 학원, 안 골랐으면 TEACHER_ACADEMY_CODE 학원
    """
    if not academies_enabled():
        return None
    if st.session_state.get("teacher_role") == "teacher":
        return st.session_state.get("teacher_academy_id")
    if st.session_state.get("owner_view_academy_id"):
        return st.session_state.get("owner_view_academy_id")
    row = find_academy_by_code(TEACHER_ACADEMY_CODE)
    return row["id"] if row else None


def student_academy_id():
    """로그인한 학생의 학원 id (세션에 저장). 기능이 꺼져 있으면 None."""
    if not academies_enabled():
        return None
    return st.session_state.get("academy_id")


def load_user_academy_id(kakao_id):
    """users.academy_id 조회. 없거나 실패하면 None."""
    if not (supabase and kakao_id and academies_enabled()):
        return None
    try:
        res = supabase.table("users").select("academy_id").eq("kakao_id", kakao_id).limit(1).execute()
        rows = res.data or []
        return rows[0].get("academy_id") if rows else None
    except Exception:
        return None


def assign_user_academy(kakao_id, academy_id):
    """학생을 학원에 소속시킨다. users 행이 아직 없을 수도 있어 upsert한다."""
    if not (supabase and kakao_id and academy_id):
        return False
    try:
        supabase.table("users").upsert({
            "kakao_id": kakao_id,
            "nickname": st.session_state.get("student_name") or "",
            "academy_id": academy_id,
        }).execute()
        return True
    except Exception:
        return False


def insert_with_academy(table, payload, academy_id):
    """payload에 academy_id를 붙여 insert한다. academy_id 칸이 없는 환경(마이그레이션 전)에서
    실패하면 academy_id 없이 한 번 더 시도해서, 이 기능 때문에 기존 저장이 깨지지 않게 한다."""
    if academy_id:
        try:
            return supabase.table(table).insert({**payload, "academy_id": academy_id}).execute()
        except Exception:
            pass
    return supabase.table(table).insert(payload).execute()


def render_academy_join_gate():
    """로그인했지만 아직 학원이 정해지지 않은 학생에게 학원 코드 입력 화면을 보여준다.

    True를 돌려주면 이 화면을 그렸다는 뜻 - 호출한 쪽(app.py)은 st.stop()으로 탭을 그리지 않는다.
    """
    if not (st.session_state.get("authenticated") and academies_enabled()):
        return False
    if st.session_state.get("academy_id"):
        return False

    kakao_id = st.session_state.get("kakao_id")
    saved = load_user_academy_id(kakao_id)
    if saved:
        st.session_state.academy_id = saved
        return False

    # 학원이 나눠준 링크(?academy=코드)로 들어와 로그인했다면 코드 입력 없이 바로 소속시킨다.
    link_code = st.session_state.get("brand_academy_code")
    if link_code:
        row = find_academy_by_code(link_code)
        if row and kakao_id and assign_user_academy(kakao_id, row["id"]):
            st.session_state.academy_id = row["id"]
            st.toast(f"{row['name']}에 등록됐어요!")
            return False

    st.markdown("### 🏫 우리 학원을 알려 주세요")
    st.caption("선생님께 받은 **학원 코드**를 처음 한 번만 입력하면 돼요.")
    with st.form("academy_join_form"):
        code = st.text_input("학원 코드", placeholder="예: ALCHAN", max_chars=20)
        submitted = st.form_submit_button("입장하기", type="primary", use_container_width=True)
    if submitted:
        row = find_academy_by_code(code)
        if not row:
            st.error("학원 코드를 찾을 수 없어요. 선생님께 다시 확인해 주세요.")
        elif kakao_id and not assign_user_academy(kakao_id, row["id"]):
            st.error("학원 등록 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요.")
        else:
            st.session_state.academy_id = row["id"]
            st.success(f"{row['name']}에 등록됐어요!")
            st.rerun()
    return True
