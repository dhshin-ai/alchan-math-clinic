"""📋 알찬 1to7 — PROOV와 분리된 단독 화면.

두 가지로 열 수 있다 (둘 다 같은 DB·같은 선생님/조교 계정):
  1) 따로 배포: Streamlit Cloud에서 새 앱을 만들고 Main file을 ops_app.py로 → 예: alchan-1to7.streamlit.app
  2) 지금 주소 그대로: https://alchan-math.streamlit.app/?ops

학생 화면·PROOV 메뉴는 하나도 없고, 로그인 → 1to7(기록·첨삭 대기·리포트·명단)만 보인다.
"""
import streamlit as st

from core.remember import OPS_THEME_SLOT, TEACHER_SLOT, restore_teacher, sync_browser_store
from core.teachers import logout_teacher
from features.ops_accounts import render_help, render_my_password
from features.ops_1to7 import OPS_CSS, THEMES, ops_theme_css, render_ops, theme_picker
from features.teacher import render_teacher_login_form


def render_ops_app():
    if "teacher_mode" not in st.session_state:
        st.session_state.teacher_mode = False

    # 로그인 유지 (PROOV와 같은 방식: 브라우저에 저장한 서명 토큰)
    stored = sync_browser_store()
    if stored and stored.get(OPS_THEME_SLOT) in THEMES and "ops_theme" not in st.session_state:
        st.session_state["ops_theme"] = stored[OPS_THEME_SLOT]
    if stored is not None and not st.session_state.get("_remember_checked"):
        st.session_state["_remember_checked"] = True
        if not st.session_state.teacher_mode and stored.get(TEACHER_SLOT) and restore_teacher(stored[TEACHER_SLOT]):
            st.rerun()

    if not st.session_state.teacher_mode:
        st.markdown(OPS_CSS + ops_theme_css(), unsafe_allow_html=True)
        theme_picker()
        st.markdown(
            '<div class="page-head"><span class="page-head-icon">dashboard</span><div>'
            '<p class="page-head-title">알찬 1to7</p><p class="page-head-sub">선생님 · 조교 로그인</p></div></div>',
            unsafe_allow_html=True)
        with st.container(border=True, key="ops_surface_login"):
            render_teacher_login_form(allow_assistant=True)
        st.caption("홈 화면에 추가해 두면 앱처럼 열려요. 한 번 로그인하면 이 기기에서는 유지돼요.  \n"
                   "아이디가 없으면 다혜T께 받으세요.")
        return

    render_ops()
    st.markdown("---")
    render_help()
    render_my_password()
    if st.button("로그아웃", icon=":material/logout:", key="ops_logout", use_container_width=True):
        logout_teacher()
        st.rerun()
