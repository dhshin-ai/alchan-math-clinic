"""다혜T의 1:1 수학 클리닉 - 진입점.

이 파일은 페이지 설정, 세션 초기화, 로그인 처리, 탭 이동만 담당한다.
실제 기능은 아래 모듈에 있다:
  core/config.py        설정값·비밀키·Supabase 클라이언트
  core/data.py          DB 읽기/쓰기, 카카오 로그인
  core/notify.py        텔레그램·슬랙 알림
  core/ui.py            공용 화면 요소(CSS, 오류 안내, 수식 렌더링)
  features/clinic.py    ❓ 질문 / 🔍 첨삭 탭
  features/handwriting.py  손글씨·펜 풀이 판독과 검증
  features/pass_tab.py  💮 개념PASS
  features/my_page.py   👤 마이
  features/teacher.py   👨‍🏫 선생님 대시보드
"""
import html
import os
import sys
from pathlib import Path

import streamlit as st

# 🔄 새 코드 자동 반영
# Streamlit Cloud는 GitHub에 merge되면 새 파일을 받아 오지만, 이미 불러온 하위 모듈
# (core/, features/, utils/)은 파이썬이 메모리에 들고 있는 예전 버전을 계속 쓴다
# (app.py를 여러 파일로 나눈 뒤 merge할 때마다 Reboot가 필요했던 원인).
# 그래서 매 실행마다 우리 코드 파일들의 수정 시각을 보고, 바뀌었으면 그 모듈들을
# 메모리에서 지워 이번 실행에서 새로 불러오게 한다.
_APP_DIR = Path(__file__).resolve().parent
_OWN_PACKAGES = ("core", "features", "utils")


def _own_code_version():
    latest = 0.0
    for pkg in _OWN_PACKAGES:
        for py in (_APP_DIR / pkg).rglob("*.py"):
            try:
                latest = max(latest, py.stat().st_mtime)
            except OSError:
                pass
    return latest


_code_version = _own_code_version()
if getattr(sys, "_alchan_code_version", None) not in (None, _code_version):
    for _name in list(sys.modules):
        if _name.split(".")[0] in _OWN_PACKAGES:
            _mod_file = getattr(sys.modules[_name], "__file__", "") or ""
            if _mod_file and os.path.realpath(_mod_file).startswith(str(_APP_DIR)):
                del sys.modules[_name]
sys._alchan_code_version = _code_version

from core.config import KAKAO_CLIENT_ID, MODE_OPTIONS, supabase
from core.academy import render_academy_join_gate
from core.branding import get_branding, remember_academy_from_url
from core.data import exchange_kakao_code, load_student_data, persist_current_student
from core.ui import inject_custom_css
from features.clinic import render_mistake_review_tab, render_question_clinic_tab
from features.my_page import render_my_page_tab
from features.pass_tab import render_pass_tab
from features.teacher import render_teacher_dashboard

# 🎨 학원이 나눠준 링크(?academy=코드)로 들어왔으면 그 학원 이름으로 화면을 보여준다.
remember_academy_from_url()
BRAND = get_branding()

st.set_page_config(
    page_title=BRAND["app_title"],
    page_icon="👩‍🏫",
    layout="centered",  # 모바일 앱 셸 - 480px 폭으로 CSS에서 한 번 더 강제한다
    initial_sidebar_state="expanded",
)

# ==========================================
# 📲 PWA(홈 화면 앱 아이콘) 설정
# manifest.json과 아이콘은 static/ 폴더에 있고, .streamlit/config.toml의
# enableStaticServing = true 덕분에 /app/static/... 경로로 서빙된다 - Streamlit은
# 레포 최상위 파일을 바로 "/manifest.json"으로 서빙해주지 않으므로, 실제로 동작하는
# 이 경로를 쓴다. 학생이 사파리/크롬에서 "홈 화면에 추가"를 하면 주소창 없는
# standalone 앱처럼 열린다.
# ==========================================
st.markdown(
    f"""
    <link rel="manifest" href="/app/static/manifest.json">
    <meta name="theme-color" content="#3A449A">
    <link rel="apple-touch-icon" href="/app/static/icon-192.png">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <meta name="apple-mobile-web-app-title" content="{html.escape(BRAND['short_title'])}">
    """,
    unsafe_allow_html=True,
)
inject_custom_css()


if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
if "student_name" not in st.session_state:
    st.session_state.student_name = ""
if "student_grade" not in st.session_state:
    st.session_state.student_grade = "공통수학1"
if "slack_thread_ts" not in st.session_state:
    st.session_state.slack_thread_ts = None
if "kakao_id" not in st.session_state:
    st.session_state.kakao_id = None
if "kakao_login_error" not in st.session_state:
    st.session_state.kakao_login_error = None
if "kakao_login_error_detail" not in st.session_state:
    st.session_state.kakao_login_error_detail = None
if "clinic_messages" not in st.session_state:
    st.session_state.clinic_messages = []
if "review_messages" not in st.session_state:
    st.session_state.review_messages = []
if "clinic_last_upload_key" not in st.session_state:
    st.session_state.clinic_last_upload_key = None
if "review_last_upload_key" not in st.session_state:
    st.session_state.review_last_upload_key = None
if "clinic_archive_entry_id" not in st.session_state:
    st.session_state.clinic_archive_entry_id = None
if "review_archive_entry_id" not in st.session_state:
    st.session_state.review_archive_entry_id = None
if "upload_mode" not in st.session_state:
    st.session_state.upload_mode = None
if "question_archive" not in st.session_state:
    st.session_state.question_archive = []
if "pass_topic" not in st.session_state:
    st.session_state.pass_topic = None
if "pass_messages" not in st.session_state:
    st.session_state.pass_messages = []
if "pass_completed" not in st.session_state:
    st.session_state.pass_completed = False
if "pass_failed" not in st.session_state:
    st.session_state.pass_failed = False
if "pass_records" not in st.session_state:
    st.session_state.pass_records = []
if "pass_concept_summary" not in st.session_state:
    st.session_state.pass_concept_summary = ""
if "pass_completed_date" not in st.session_state:
    st.session_state.pass_completed_date = ""
if "pass_completed_time" not in st.session_state:
    st.session_state.pass_completed_time = ""
if "pass_grade" not in st.session_state:
    st.session_state.pass_grade = ""
if "teacher_mode" not in st.session_state:
    st.session_state.teacher_mode = False
if "selected_mode" not in st.session_state:
    st.session_state.selected_mode = MODE_OPTIONS[0]

# ==========================================
# 📱 QR코드로 바로 '💮 개념 PASS'로 직행
# 선생님 대시보드가 찍는 QR은 앱 주소 끝에 "?tab=pass"를 붙여서 만든다. 로그인이
# 안 된 학생은 이 상태로 로그인 게이트를 먼저 보고, 로그인 버튼이 get_kakao_login_url
# (state=selected_mode)로 이 선택을 카카오 왕복에 실어 보내므로 로그인 후에도 그대로
# PASS 탭에 떨어진다. 한 번 반영한 뒤 쿼리 파라미터를 지워야 - 안 지우면 다른 탭을
# 눌러도 다음 리런마다 계속 PASS 탭으로 되돌아가 버린다.
# ==========================================
if st.query_params.get("tab") == "pass":
    st.session_state.selected_mode = "💮 개념PASS"
    st.query_params.clear()

st.markdown(
    f"""
    <div style="
        background: linear-gradient(135deg, #EEF1FB, #E3F2F1);
        border: 1px solid rgba(58, 68, 154, 0.12);
        border-radius: 20px;
        padding: 1.3rem 1.5rem;
        margin-bottom: 1rem;
    ">
        <div style="font-size: 1.45rem; font-weight: 900; color: #3A449A; letter-spacing: -0.01em;">
            👩‍🏫 {html.escape(BRAND['app_title'])}
        </div>
        <div style="font-size: 0.82rem; font-weight: 600; color: #64748B; margin-top: 0.35rem; line-height: 1.5;">
            빈틈없는 오답 분석부터 완벽한 실전 대비까지, 나만의 맞춤 수학 솔루션
        </div>
        <div style="font-size: 0.86rem; color: #475569; margin-top: 0.7rem; line-height: 1.5;">
            {html.escape(BRAND['welcome_text'])}
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if not supabase:
    st.error(
        "⚠️ 데이터베이스(Supabase)가 아직 연결되지 않았습니다. "
        "SUPABASE_URL / SUPABASE_SERVICE_KEY를 Secrets에 설정하기 전까지는 "
        "로그인·질문·PASS 기록이 저장되지 않습니다. (선생님에게 문의)"
    )

# ==========================================
# 🔓 로그아웃 (사이드바, 학생 화면은 그대로 평범한 접힌 사이드바)
# "선생님 모드" 진입은 태블릿/모바일에서 사이드바를 열기 번거로워서
# '👤 마이페이지' 화면 맨 아래의 render_teacher_entry_point()로 옮겼다.
# (메인 화면에는 로그인 상태를 알리는 텍스트를 일절 띄우지 않는다)
# ==========================================
with st.sidebar:
    if st.session_state.authenticated:
        if st.button("🔓 로그아웃", use_container_width=True, key="sidebar_logout_btn"):
            persist_current_student()
            for key in [
                "authenticated", "student_name", "kakao_id",
                "clinic_messages", "review_messages", "clinic_last_upload_key", "review_last_upload_key",
                "clinic_archive_entry_id", "review_archive_entry_id", "question_archive",
                "slack_thread_ts", "pass_topic", "pass_messages", "pass_completed", "pass_failed",
                "pass_records", "pass_concept_summary", "pass_completed_date", "pass_completed_time",
                "pass_card_bytes", "pass_grade", "pass_fail_archive_entry_id", "upload_mode",
                "academy_id",
            ]:
                st.session_state.pop(key, None)
            st.rerun()

if st.session_state.teacher_mode:
    render_teacher_dashboard()
    st.stop()

# ==========================================
# 🔐 카카오 로그인 콜백 처리
# (인가 코드(code) → 액세스 토큰 → 닉네임/고유 회원번호 조회)
# 탭이 항상 먼저 보이는 구조라, 이 콜백 처리만은 로그인 여부와 무관하게 맨 위에서 돌아야 한다.
# ==========================================
if not st.session_state.authenticated and "code" in st.query_params:
    auth_code = st.query_params.get("code")
    returned_state = st.query_params.get("state") or ""
    st.query_params.clear()
    # state = "모드" 또는 "모드|학원코드" (학원 링크로 들어와 로그인한 경우)
    returned_mode, _, returned_academy = returned_state.partition("|")
    if returned_academy:
        st.session_state.brand_academy_code = returned_academy.strip().upper()[:20]
    # 카카오가 그대로 돌려준 state로 로그인 전에 보고 있던 모드를 복원한다.
    # (st.tabs는 파이썬에서 활성 탭을 지정할 방법이 없어서, 모드 네비게이션을
    # st.radio + selected_mode로 구현해야 리다이렉트 왕복 후에도 복귀가 가능하다)
    if returned_mode in MODE_OPTIONS:
        st.session_state.selected_mode = returned_mode
    if not KAKAO_CLIENT_ID:
        st.session_state.kakao_login_error = "카카오 로그인 설정(KAKAO_CLIENT_ID)이 비어 있습니다. 선생님에게 문의해 주세요."
    else:
        try:
            kakao_id, nickname = exchange_kakao_code(auth_code)
            st.session_state.kakao_id = kakao_id
            st.session_state.student_name = nickname

            # 콴다처럼 과목/학년을 묻지 않고 카카오 인증만 끝나면 바로 들어간다 -
            # '처음 로그인인지'는 더 이상 student_grade 유무로 가리지 않는다(그 컬럼은
            # 실제 users 테이블에 없어 늘 비어 있다). users에 행이 있으면(saved) 그냥
            # 돌아온 학생으로 보고 과거 기록을 복원하고, 없으면 첫 로그인으로 보고
            # 빈 상태로 시작한다.
            saved = load_student_data(kakao_id)
            if saved:
                # 질문 클리닉/오답 첨삭 화면은 매번 백지로 시작한다 (콴다처럼) -
                # clinic_messages/review_messages는 일부러 복원하지 않는다. 지난 질문은
                # question_archive(= Supabase chat_history 테이블)에 그대로 남아 있어서
                # '👤 마이페이지 > 📝 오답노트'에서 언제든 다시 볼 수 있다.
                st.session_state.question_archive = saved.get("question_archive", [])
                st.session_state.pass_topic = saved.get("pass_topic")
                st.session_state.pass_messages = saved.get("pass_messages", [])
                st.session_state.pass_completed = saved.get("pass_completed", False)
                st.session_state.pass_failed = False
                st.session_state.pass_records = saved.get("pass_records", [])
                st.session_state.pass_concept_summary = saved.get("pass_concept_summary", "")
                st.session_state.pass_completed_date = saved.get("pass_completed_date", "")
                st.session_state.pass_completed_time = ""
                st.session_state.pass_grade = saved.get("pass_grade", "")
                st.session_state.academy_id = saved.get("academy_id")
            else:
                # 첫 로그인 (이전 세션의 흔적이 섞이지 않게 초기화)
                st.session_state.clinic_messages = []
                st.session_state.review_messages = []
                st.session_state.question_archive = []
                st.session_state.pass_topic = None
                st.session_state.pass_messages = []
                st.session_state.pass_completed = False
                st.session_state.pass_failed = False
                st.session_state.pass_records = []
                st.session_state.pass_concept_summary = ""
                st.session_state.pass_completed_date = ""
                st.session_state.pass_completed_time = ""
                st.session_state.pass_grade = ""
            st.session_state.pop("pass_card_bytes", None)
            st.session_state.authenticated = True
        except Exception as e:
            st.session_state.kakao_login_error = "😥 카카오 로그인에 실패했어요. 잠시 후 다시 시도해 주세요."
            st.session_state.kakao_login_error_detail = str(e)
    st.rerun()

if not st.session_state.authenticated and "error" in st.query_params:
    st.query_params.clear()
    st.session_state.kakao_login_error = "카카오 로그인이 취소되었습니다."
    st.rerun()


# 🏫 로그인했는데 아직 학원이 정해지지 않은 학생은 학원 코드부터 받는다.
if render_academy_join_gate():
    st.stop()

# st.tabs는 파이썬에서 활성 탭을 지정할 방법이 없어 카카오 로그인 리다이렉트 후
# 항상 첫 탭으로 돌아가 버린다. st.radio는 selected_mode로 복원 가능하므로 이걸 쓴다.
st.radio(
    "모드 선택",
    MODE_OPTIONS,
    key="selected_mode",
    horizontal=True,
    label_visibility="collapsed",
)
st.markdown("---")

if st.session_state.selected_mode == "❓ 질문":
    render_question_clinic_tab()
elif st.session_state.selected_mode == "🔍 첨삭":
    render_mistake_review_tab()
elif st.session_state.selected_mode == "💮 개념PASS":
    render_pass_tab()
elif st.session_state.selected_mode == "👤 마이":
    render_my_page_tab()
