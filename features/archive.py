"""📁 나의 오답노트 카드.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
import streamlit as st
from core.storage import show_student_photo
from core.branding import get_branding
from core.config import supabase
from core.data import _iso_to_kst_label

GENERAL_QUESTION_PROBLEM_CODE = "일반질문"


def _is_general_question(row):
    """student_questions 행이 '🔍 오답 첨삭'의 손글씨 첨삭이 아니라 '❓ 질문 클리닉'의
    텍스트 질문인지 구분한다 (log_student_question이 problem_code="일반질문"으로
    남긴 행)."""
    return (row.get("problem_code") or "") == GENERAL_QUESTION_PROBLEM_CODE


def _format_student_question_labels(row):
    """student_questions 행 1건을 (기능 라벨, 문제 라벨) 표시용 문자열로 바꾼다 -
    마이페이지 오답노트와 선생님 대시보드가 같은 표기를 쓰도록 한곳에 모아 둔다."""
    if _is_general_question(row):
        return "❓ 질문 클리닉", "💬 일반 질문"
    problem_code = row.get("problem_code")
    problem_label = f"문제 {problem_code}번" if problem_code else "문제 번호 미인식"
    return "🔍 오답 첨삭", problem_label


def render_question_archive_cards():
    """'👤 마이페이지 > 📝 오답노트' - student_questions을 Supabase에서 직접 조회해
    날짜별로 묶어 보여준다.

    예전에는 st.session_state.question_archive(로그인 시 한 번 복원해 둔 캐시)를
    그렸는데, 그 캐시가 세션에만 있다 보니 새로고침 등으로 세션이 새로 시작되면
    로그인하기 전까지 빈 화면만 보이는 문제가 있었다. 이제는 이 함수가 호출될
    때마다 - 세션 상태가 뭘 들고 있든 상관없이 - DB를 직접 조회한다.
    """
    kakao_id = st.session_state.get("kakao_id")
    if not kakao_id:
        st.info("로그인하면 오답노트를 볼 수 있어요.")
        return
    if not supabase:
        st.error(
            "🚨 Supabase 연결 정보(SUPABASE_URL/SUPABASE_SERVICE_KEY)가 설정되지 않아 "
            "오답노트를 불러올 수 없어요."
        )
        return

    try:
        res = (
            supabase.table("student_questions")
            .select("*")
            .eq("kakao_id", kakao_id)
            .order("created_at", desc=True)
            .execute()
        )
        rows = res.data or []
    except Exception as e:
        st.error(f"🚨 오답노트를 불러오는 중 DB 오류가 발생했어요.\n\n상세 원인: {e!r}")
        return

    if not rows:
        st.info(
            "아직 저장된 기록이 없어요. '🔍 오답 첨삭'에서 사진을 올리거나 '❓ 질문 클리닉'에서 "
            "질문을 주고받으면 여기에 차곡차곡 쌓여요!"
        )
        return

    by_date = {}
    for row in rows:
        date_key = (row.get("created_at") or "")[:10] or "날짜 미상"
        by_date.setdefault(date_key, []).append(row)

    for date_key in sorted(by_date.keys(), reverse=True):
        st.markdown(f"#### 🗓️ {date_key}")
        for row in by_date[date_key]:
            feature_label, problem_label = _format_student_question_labels(row)
            created_label = _iso_to_kst_label(row.get("created_at"))
            with st.expander(f"{feature_label} · {problem_label} · {created_label}"):
                if row.get("image_url"):
                    show_student_photo(row["image_url"], width=280)
                if row.get("ocr_text"):
                    st.markdown("**🙋 학생 질문**" if _is_general_question(row) else "**📝 판독된 풀이**")
                    st.code(row["ocr_text"])
                st.markdown(f"**🤖 {get_branding()['tutor_name']}의 답변**" if _is_general_question(row) else f"**🤖 {get_branding()['tutor_name']}의 첨삭**")
                st.markdown(row.get("ai_feedback") or "-")
