"""👤 마이 탭.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
import streamlit as st
from core.data import logout_student
from core.branding import get_branding, josa
from core.ui import render_info_card, render_login_required_gate, render_page_header
from features.archive import render_question_archive_cards
from core.explain_db import list_my_attempts
from features.explain import render_class_picker
from features.teacher import render_teacher_entry_point
from features.wrong_notes import render_my_wrong_notes
from core.understanding import build_unit_map, fetch_student_activity
from features.understanding_view import render_unit_map

def render_my_page_tab():
    render_page_header("person", "마이페이지", "내 오답노트와 설명 미션 기록을 모아 볼 수 있어요.", tone="alt")

    if not st.session_state.authenticated:
        render_login_required_gate("마이페이지")
    else:
        render_info_card(
            "waving_hand", "반가워요", f"{st.session_state.student_name} 님",
            text=f"오늘도 {josa(get_branding()['tutor_name'], '이랑', '랑')} 목표한 미션, 완벽하게 끝내보자!",
        )

        grade_c1, grade_c2 = st.columns([3, 1])
        with grade_c1:
            grade_label = st.session_state.pass_grade or "아직 선택 안 함"
            st.caption(f"내 반: **{grade_label}** (설명 미션이 이 반 기준으로 나와요)")
        with grade_c2:
            if st.button("변경하기", icon=":material/edit:", key="mypage_change_grade_btn", use_container_width=True):
                st.session_state["_show_grade_picker_in_mypage"] = not st.session_state.get(
                    "_show_grade_picker_in_mypage", False
                )

        if st.session_state.get("_show_grade_picker_in_mypage"):
            if render_class_picker("mypage", button_label="저장"):
                st.session_state["_show_grade_picker_in_mypage"] = False
                st.success(f"{st.session_state.pass_grade}로 바꿨어요!")
                st.rerun()

        st.markdown("##### 내 이해도 지도")
        st.caption("점수가 아니라 내가 한 설명과 틀린 줄을 근거로 단원마다 표시해요.")
        render_unit_map(build_unit_map(fetch_student_activity(st.session_state.get("kakao_id"))), "student")
        st.markdown("---")

        render_my_wrong_notes()
        st.markdown("---")

        render_my_explain_records()
        st.markdown("---")

        st.markdown("##### 질문·첨삭 기록")
        render_question_archive_cards()

    if st.session_state.authenticated:
        st.markdown("---")
        if st.button("로그아웃", icon=":material/logout:", type="tertiary", key="mypage_logout_btn"):
            logout_student()
            st.rerun()

    # 로그인 여부와 무관하게 화면 맨 아래에 항상 둔다 - 선생님은 학생으로 로그인할
    # 필요 없이 바로 여기서 대시보드로 들어간다.
    render_teacher_entry_point()


def render_my_explain_records():
    """'설명 미션' Lv3 기록 (최근순). 같은 미션은 최고 점수 1개만."""
    st.markdown("##### 내 설명 기록")
    best = {}
    for a in list_my_attempts(st.session_state.get("kakao_id")):
        if (a.get("detail") or {}).get("finished"):
            continue
        mid = a.get("mission_id")
        if mid not in best or (a.get("score") or 0) > (best[mid].get("score") or 0):
            best[mid] = a
    if not best:
        st.caption("아직 설명 기록이 없어요. '설명' 탭에서 오늘의 미션에 도전해 보자!")
        return
    for a in list(best.values())[:10]:
        detail = a.get("detail") or {}
        score = f"{a.get('score')}/{a.get('max_score')}점"
        when = str(a.get("created_at") or "")[:10]
        with st.expander(f"{when} · {score}{' · 통과' if a.get('passed') else ''}"):
            st.write(a.get("explanation") or "")
            if detail.get("missing_sentence"):
                st.caption("이 문장을 넣으면 만점: " + detail["missing_sentence"])
