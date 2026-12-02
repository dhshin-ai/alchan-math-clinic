"""👤 마이 탭.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
import streamlit as st
from core.data import logout_student
from core.branding import get_branding, josa
from core.ui import render_info_card, render_login_required_gate, render_page_header
from features.archive import render_question_archive_cards
from features.pass_tab import render_pass_card_vault, render_pass_grade_picker, render_stamp_board, render_streak_badge
from features.teacher import render_teacher_entry_point

def render_my_page_tab():
    render_page_header("person", "마이페이지", "내 오답노트와 PASS 기록을 모아 볼 수 있어요.", tone="alt")

    if not st.session_state.authenticated:
        render_login_required_gate("마이페이지")
    else:
        # A. 닉네임 + 스트릭 배지, B. 스탬프판 - 탭으로 가리지 않고 화면 맨 위에 항상 보이게
        render_info_card(
            "waving_hand", "반가워요", f"{st.session_state.student_name} 님",
            text=f"오늘도 {josa(get_branding()['tutor_name'], '이랑', '랑')} 목표한 미션, 완벽하게 끝내보자!",
        )

        grade_c1, grade_c2 = st.columns([3, 1])
        with grade_c1:
            grade_label = st.session_state.pass_grade or "아직 선택 안 함"
            st.caption(f"🎓 개념 PASS 반/학년: **{grade_label}**")
        with grade_c2:
            if st.button("변경하기", icon=":material/edit:", key="mypage_change_grade_btn", use_container_width=True):
                st.session_state["_show_grade_picker_in_mypage"] = not st.session_state.get(
                    "_show_grade_picker_in_mypage", False
                )

        if st.session_state.get("_show_grade_picker_in_mypage"):
            if render_pass_grade_picker("mypage", button_label="저장"):
                st.session_state["_show_grade_picker_in_mypage"] = False
                st.success(f"✅ {st.session_state.pass_grade}로 변경했습니다!")
                st.rerun()

        render_streak_badge(st.session_state.pass_records)
        render_stamp_board(st.session_state.pass_records)
        st.markdown("---")

        # C. 오답노트 / PASS 포토카드 보관함만 st.tabs로 분리
        tab_notes, tab_vault = st.tabs([":material/edit_note: 오답노트", ":material/style: PASS 포토카드"])

        with tab_notes:
            render_question_archive_cards()

        with tab_vault:
            render_pass_card_vault()

    if st.session_state.authenticated:
        st.markdown("---")
        if st.button("로그아웃", icon=":material/logout:", type="tertiary", key="mypage_logout_btn"):
            logout_student()
            st.rerun()

    # 로그인 여부와 무관하게 화면 맨 아래에 항상 둔다 - 선생님은 학생으로 로그인할
    # 필요 없이 바로 여기서 대시보드로 들어간다.
    render_teacher_entry_point()
