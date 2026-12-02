"""🎨 학원별 화면 이름 - 앱 이름, 선생님 호칭, 환영 문구, 개념PASS 반 목록.

지금 보고 있는 사람이 어느 학원 소속인지에 따라 값이 바뀐다.
  1) 선생님 모드: 대시보드에서 보고 있는 학원
  2) 로그인한 학생: 그 학생의 학원
  3) 로그인 전: 주소의 ?academy=코드 (학원이 나눠준 링크), 없으면 기본 학원(알찬학원)

academies 테이블이나 004 마이그레이션이 없으면 예전 화면(알찬학원·다혜T) 그대로 보인다.
"""
import streamlit as st

from core.academy import TEACHER_ACADEMY_CODE, academies_enabled, find_academy_by_code, teacher_academy_id
from core.config import PASS_GRADE_LEVELS, supabase

# 제품 이름 - 모든 학원 화면에 공통으로 붙는다. 학원 이름·선생님 이름은 아래 브랜딩 값이 그대로 산다.
PRODUCT_NAME = "PROOV"
PRODUCT_TAGLINE = "학원용 수학 AI"

# 예전 화면 그대로 (마이그레이션 전 / 알찬학원)
LEGACY_BRAND = {
    "academy_id": None,
    "academy_name": "알찬학원",
    "app_title": "다혜T의 1:1 수학 클리닉",
    "short_title": "다혜T 수학",
    "tutor_name": "다혜T",
    "welcome_text": "안녕! 다혜T의 1:1 수학 클리닉에 온 걸 환영해 😊 선생님이랑 같이 너의 진짜 수학 실력을 만들어보자!",
    "pass_grades": list(PASS_GRADE_LEVELS),
}
DEFAULT_PASS_GRADES = ["중1", "중2", "중3", "고1", "고2", "고3"]


def has_batchim(word):
    """마지막 글자에 받침이 있는지. 한글이 아니면(예: '다혜T') 받침 없음으로 본다."""
    if not word:
        return False
    ch = word.strip()[-1]
    if "가" <= ch <= "힣":
        return (ord(ch) - ord("가")) % 28 != 0
    return False


def josa(word, with_batchim, without_batchim):
    """josa('선생님', '이', '가') -> '선생님이', josa('다혜T', '이', '가') -> '다혜T가'"""
    return f"{word}{with_batchim if has_batchim(word) else without_batchim}"


@st.cache_data(ttl=300, show_spinner=False)
def _brand_for(academy_id):
    if not (academy_id and supabase):
        return dict(LEGACY_BRAND)
    try:
        res = supabase.table("academies").select("*").eq("id", academy_id).limit(1).execute()
        rows = res.data or []
    except Exception:
        rows = []
    if not rows:
        return dict(LEGACY_BRAND)
    row = rows[0]
    name = (row.get("name") or "").strip() or "우리 학원"
    tutor = (row.get("tutor_name") or "").strip() or "선생님"
    has_tutor = bool((row.get("tutor_name") or "").strip())
    app_title = (row.get("app_title") or "").strip() or (f"{tutor}의 수학" if has_tutor else f"{name} 수학")
    grades = row.get("pass_grades")
    if not isinstance(grades, list) or not [g for g in grades if str(g).strip()]:
        grades = DEFAULT_PASS_GRADES
    return {
        "academy_id": academy_id,
        "academy_name": name,
        "app_title": app_title,
        "short_title": app_title if len(app_title) <= 12 else f"{tutor} 수학",
        "tutor_name": tutor,
        "welcome_text": (row.get("welcome_text") or "").strip()
        or f"안녕! {app_title}에 온 걸 환영해 😊 선생님이랑 같이 너의 진짜 수학 실력을 만들어보자!",
        "pass_grades": [str(g).strip() for g in grades if str(g).strip()],
    }


def current_academy_id():
    if not academies_enabled():
        return None
    if st.session_state.get("teacher_mode"):
        return teacher_academy_id()
    if st.session_state.get("academy_id"):
        return st.session_state.get("academy_id")
    code = st.session_state.get("brand_academy_code") or TEACHER_ACADEMY_CODE
    row = find_academy_by_code(code)
    return row["id"] if row else None


def get_branding(academy_id=None):
    """지금 화면에 쓸 이름들. academy_id를 주면 그 학원 기준."""
    return _brand_for(academy_id or current_academy_id())


def clear_branding_cache():
    _brand_for.clear()


def remember_academy_from_url():
    """학원이 나눠준 링크(?academy=코드)로 들어오면 그 학원을 기억해 둔다 (로그인 전 화면 이름 +
    로그인 후 자동 소속에 쓰임)."""
    code = st.query_params.get("academy")
    if code:
        st.session_state.brand_academy_code = str(code).strip().upper()[:20]


def update_academy_branding(academy_id, app_title, tutor_name, welcome_text, pass_grades):
    """(성공 여부, 메시지)"""
    grades = [g.strip() for g in (pass_grades or []) if g.strip()]
    if not grades:
        return False, "반(학년)을 한 개 이상 적어 주세요."
    if len(grades) > 30:
        return False, "반은 30개까지만 만들 수 있어요."
    try:
        supabase.table("academies").update({
            "app_title": (app_title or "").strip() or None,
            "tutor_name": (tutor_name or "").strip() or None,
            "welcome_text": (welcome_text or "").strip() or None,
            "pass_grades": grades,
        }).eq("id", academy_id).execute()
        clear_branding_cache()
        return True, "저장했어요. 학생 화면에는 최대 5분 안에 반영돼요."
    except Exception as e:
        msg = str(e)
        if "column" in msg or "42703" in msg or "PGRST204" in msg:
            return False, "학원 화면 설정 칸이 아직 없어요. Supabase에서 migrations/004_academy_branding.sql을 실행해 주세요."
        return False, f"저장하지 못했어요: {msg}"
