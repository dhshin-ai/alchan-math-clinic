"""👨‍🏫 선생님 대시보드·해설 DB 관리·선생님 모드 진입.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from utils.pdf_parser import extract_pdf_text
from utils.pdf_parser import is_pdf_image_available
from utils.pdf_parser import is_pdf_parser_available
from utils.pdf_parser import is_scanned_pdf_text
from utils.pdf_parser import parse_bulk_solutions
from utils.pdf_parser import parse_scanned_solutions
from utils.solution_db import list_registered_problems
from utils.solution_db import save_problem_solution
import anthropic
import hmac
import json
import re
from datetime import datetime, timedelta, timezone

import streamlit as st
from core.storage import show_student_photo
import time
from core.config import KST, MODEL_NAME, TEACHER_DASHBOARD_PASSWORD, TEACHER_LOGIN_LOCK_SECONDS, TEACHER_LOGIN_MAX_FAILS, api_key, supabase
from core.academy import academies_enabled, get_academy, teacher_academy_id
from core.branding import clear_branding_cache, get_branding, update_academy_branding
from features.needed_solutions import render_needed_solutions_section
from features.own_solution import render_own_solution_maker
from features.explain_teacher import render_explain_class_status, render_explain_mission_maker
from features.plan_missions import render_plan_missions
from features.unit_rules_admin import render_unit_rules_section
from features.understanding_view import render_student_insight_section
from core.teachers import (
    authenticate_teacher, change_own_password, create_academy, create_teacher, is_assistant, is_owner,
    list_academies,
    list_teachers, logout_teacher, reset_teacher_password, set_teacher_active,
)
from core.health import render_db_health_banner
from core.remember import remember_teacher
from core.data import _iso_to_kst_label, fetch_student_questions
from core.ui import get_response_text, render_page_header, show_friendly_error
from features.archive import _format_student_question_labels, _is_general_question

def render_student_questions_dashboard_section():
    """선생님 대시보드의 메인 섹션 - student_questions(🔍 오답 첨삭 + ❓ 질문 클리닉
    통합 로그)를 최신순으로 보여준다.

    총 건수/오답 첨삭/일반 질문 통계를 표 위에 st.metric 뱃지로 먼저 띄워서, 대시보드에
    들어오는 순간 바로 한눈에 들어오게 한다(_is_general_question/_format_student_question_labels
    로 두 종류를 구분).
    """
    # 📅 날짜를 골라 그날 기록만 본다 (기본: 오늘). 한국 시간 하루 = UTC 범위로 바꿔서 조회.
    today = datetime.now(KST).date()
    if "sq_day" not in st.session_state:
        st.session_state["sq_day"] = today
    def _shift_day(days):
        st.session_state["sq_day"] = min(today, st.session_state["sq_day"] + timedelta(days=days))

    nav1, nav2, nav3 = st.columns([1, 2, 1])
    nav1.button("전날", icon=":material/chevron_left:", use_container_width=True, key="sq_prev",
                on_click=_shift_day, args=(-1,))
    nav2.date_input("날짜", key="sq_day", max_value=today, label_visibility="collapsed")
    nav3.button("다음날", icon=":material/chevron_right:", use_container_width=True, key="sq_next",
                on_click=_shift_day, args=(1,), disabled=st.session_state["sq_day"] >= today)
    day = st.session_state["sq_day"]
    start = datetime(day.year, day.month, day.day, tzinfo=KST)
    sq_ok, sq_rows, sq_err = fetch_student_questions(
        start.astimezone(timezone.utc).isoformat(), (start + timedelta(days=1)).astimezone(timezone.utc).isoformat())
    if not sq_ok:
        show_friendly_error(sq_err, "😥 학생 질문/첨삭 기록을 불러오는 중 문제가 생겼어요.")
        return
    if not sq_rows:
        st.info(f"{day.month}월 {day.day}일에는 질문·첨삭 기록이 없어요.")
        return

    f1, f2 = st.columns(2)
    names = sorted({row.get("student_name") or "익명 학생" for row in sq_rows})
    who = f1.selectbox("학생", ["전체 학생"] + names, key="sq_who")
    kind = f2.selectbox("구분", ["전체", "첨삭", "질문"], key="sq_kind")
    if who != "전체 학생":
        sq_rows = [r for r in sq_rows if (r.get("student_name") or "익명 학생") == who]
    if kind == "첨삭":
        sq_rows = [r for r in sq_rows if not _is_general_question(r)]
    elif kind == "질문":
        sq_rows = [r for r in sq_rows if _is_general_question(r)]
    if not sq_rows:
        st.info("조건에 맞는 기록이 없어요.")
        return

    general_count = sum(1 for row in sq_rows if _is_general_question(row))
    review_count = len(sq_rows) - general_count

    metric_c1, metric_c2, metric_c3 = st.columns(3)
    metric_c1.metric("기록", f"{len(sq_rows)}건")
    metric_c2.metric("첨삭", f"{review_count}건")
    metric_c3.metric("질문", f"{general_count}건")

    st.markdown(f"#### {day.month}월 {day.day}일 질문·첨삭 기록 (최신순)")
    table_rows = []
    for row in sq_rows:
        feature_label, problem_label = _format_student_question_labels(row)
        table_rows.append({
            "구분": feature_label,
            "학생": row.get("student_name") or "익명 학생",
            "문제번호": problem_label,
            "시각": _iso_to_kst_label(row.get("created_at")),
            "AI 피드백": (
                (row.get("ai_feedback") or "")[:50] + "…"
                if len(row.get("ai_feedback") or "") > 50 else (row.get("ai_feedback") or "-")
            ),
        })
    st.dataframe(table_rows, use_container_width=True, hide_index=True)

    st.markdown("##### 문항별 상세 보기 (사진·질문 내용·AI 답변)")
    for row in sq_rows:
        student = row.get("student_name") or "익명 학생"
        feature_label, problem_label = _format_student_question_labels(row)
        created_label = _iso_to_kst_label(row.get("created_at"))
        with st.expander(f"👤 {student} · {feature_label} · {problem_label} · {created_label}"):
            if row.get("image_url"):
                show_student_photo(row["image_url"], width=280)
            st.markdown("**🙋 질문 내용**" if _is_general_question(row) else "**📝 OCR 텍스트**")
            st.code(row.get("ocr_text") or "-")
            st.markdown("**🤖 AI 답변**" if _is_general_question(row) else "**🤖 AI 피드백**")
            st.markdown(row.get("ai_feedback") or "-")


SOLUTION_CONVERTER_SYSTEM_PROMPT = (
    "너는 수학 해설지를 정제하는 전문가다. 원장님이 붙여넣은 해설지 텍스트를 정확히 4단계의 "
    "'정석 사고 단계'로 구조화하고, 학생들이 이 문제에서 자주 틀리는 함정(pitfalls)을 뽑아내라.\n"
    "1단계: 핵심 성질 파악 (문제에서 주어진 조건으로부터 바로 도출되는 성질/정의)\n"
    "2단계: 관계식 수립 (1단계를 바탕으로 세우는 방정식/부등식)\n"
    "3단계: 식 전개/변형 (전개, 인수분해, 이항 등 대수적 변형 과정)\n"
    "4단계: 계산 도출 (동류항 정리 등 최종 계산과 답)\n\n"
    "반드시 아래 JSON 형식으로만 출력하라 (다른 설명, 머리말, 코드블록 표시 없이 JSON 그 자체만):\n"
    "{\n"
    '  "reference_steps": [\n'
    '    {"step": 1, "title": "핵심 성질 파악", "content": "..."},\n'
    '    {"step": 2, "title": "관계식 수립", "content": "..."},\n'
    '    {"step": 3, "title": "식 전개/변형", "content": "..."},\n'
    '    {"step": 4, "title": "계산 도출", "content": "..."}\n'
    "  ],\n"
    '  "pitfalls": ["...", "..."]\n'
    "}"
)


def convert_solution_to_reference_steps(raw_solution_text):
    """원장님이 '📚 해설 DB 관리'에 붙여넣은 해설지 텍스트를 4단계 정석 사고 단계 + 자주 틀리는
    함정(JSON)으로 정제한다.

    모델이 ```json 코드블록으로 감싸서 답하는 경우까지 방어적으로 벗겨내고 파싱한다. 파싱
    실패 시 예외를 그대로 올려서, 호출하는 쪽(관리자 페이지)이 에러 메시지를 보여주고
    원장님이 다시 시도하게 한다 - 이 단계는 사람이 검토/수정하는 초안 생성이라, 조용히
    기본값으로 넘어가면 오히려 잘못된 해설이 그대로 저장될 위험이 있다.
    """
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=1500,
        system=SOLUTION_CONVERTER_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"다음 해설지를 정제해줘:\n\n{raw_solution_text}"}],
    )
    raw = get_response_text(response).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    return json.loads(cleaned)


def _render_solution_db_single_tab():
    """'✍️ 단건 수동 등록' 탭 - 문제 1개씩 해설지 텍스트를 붙여넣어 등록한다."""
    info_c1, info_c2, info_c3 = st.columns(3)
    with info_c1:
        sdb_book_title = st.text_input("교재명", value="쎈 중3-2", key="sdb_book_title")
    with info_c2:
        sdb_problem_code = st.text_input("문제 번호", value="0353", key="sdb_problem_code")
    with info_c3:
        sdb_chapter_name = st.text_input("단원명", placeholder="예: 원과 직선", key="sdb_chapter_name")

    raw_solution_text = st.text_area(
        "해설지 텍스트 붙여넣기",
        key="sdb_raw_solution_text",
        height=140,
        placeholder="해설지에서 복사한 텍스트를 그대로 붙여넣으세요.",
    )

    if st.button(
        "정석 사고 단계로 자동 변환", icon=":material/auto_awesome:", key="sdb_convert_btn", disabled=not raw_solution_text.strip()
    ):
        if not api_key:
            st.error("API 키가 설정되지 않았습니다.")
        else:
            with st.spinner("해설지를 정석 사고 단계로 정제하는 중입니다..."):
                try:
                    converted = convert_solution_to_reference_steps(raw_solution_text)
                    st.session_state["_sdb_steps_pending"] = json.dumps(
                        converted.get("reference_steps", []), ensure_ascii=False, indent=2
                    )
                    st.session_state["_sdb_pitfalls_pending"] = json.dumps(
                        converted.get("pitfalls", []), ensure_ascii=False, indent=2
                    )
                    st.success("✅ 변환 완료! 아래 내용을 검토하고 필요하면 직접 수정해 주세요.")
                    st.rerun()
                except Exception as e:
                    show_friendly_error(e, "😥 자동 변환 중 문제가 생겼어요. 원문을 다듬어 다시 시도해 주세요.")

    # mission_text_input과 같은 이유로, 위젯이 이미 생성된 뒤에는 그 키의 session_state를
    # 직접 바꿀 수 없다 - _sdb_*_pending에 적어두고 rerun하면 위젯 생성 '전'인 여기서 반영된다.
    if "_sdb_steps_pending" in st.session_state:
        st.session_state["sdb_steps_text"] = st.session_state.pop("_sdb_steps_pending")
    if "_sdb_pitfalls_pending" in st.session_state:
        st.session_state["sdb_pitfalls_text"] = st.session_state.pop("_sdb_pitfalls_pending")

    steps_text = st.text_area(
        "정석 사고 단계 (JSON, 검토/수정 가능)", key="sdb_steps_text", height=220,
        placeholder='[{"step": 1, "title": "핵심 성질 파악", "content": "..."}, ...]',
    )
    pitfalls_text = st.text_area(
        "자주 틀리는 함정 (JSON, 검토/수정 가능)", key="sdb_pitfalls_text", height=120,
        placeholder='["...", "..."]',
    )

    if st.button("DB에 정석 해설 등록", icon=":material/save:", key="sdb_save_btn", type="primary", use_container_width=True):
        if not sdb_book_title.strip() or not sdb_problem_code.strip():
            st.warning("교재명과 문제 번호를 입력해 주세요.")
        else:
            try:
                reference_steps = json.loads(steps_text) if steps_text.strip() else []
                pitfalls = json.loads(pitfalls_text) if pitfalls_text.strip() else []
            except Exception as e:
                st.error(f"😥 JSON 형식이 올바르지 않아요: {e}")
            else:
                save_ok, save_err = save_problem_solution(
                    sdb_book_title, sdb_problem_code, sdb_chapter_name, reference_steps, pitfalls
                )
                if save_ok:
                    st.success(f"✅ {sdb_book_title} - {sdb_problem_code} 정석 해설을 등록했어요!")
                    st.rerun()
                else:
                    st.error(f"😥 저장 중 문제가 생겼어요.\n\n상세 에러: {save_err}")


def _render_solution_db_bulk_tab():
    """'📄 PDF 대량 등록 (Bulk)' 탭 - 해설지 PDF 한 권을 통째로 올려 문항 단위로 쪼개서
    한꺼번에 등록한다."""
    st.caption("해설지 PDF를 통째로 올리면 문항별로 쪼개서 한꺼번에 DB에 등록할 수 있어요.")

    bulk_c1, bulk_c2 = st.columns(2)
    with bulk_c1:
        bulk_book_title = st.text_input("교재명", value="쎈 중3-2", key="sdb_bulk_book_title")
    with bulk_c2:
        bulk_chapter_name = st.text_input("단원명", placeholder="예: 원과 직선", key="sdb_bulk_chapter_name")

    if not is_pdf_parser_available() and not is_pdf_image_available():
        st.warning(
            "PDF 파싱 라이브러리(PyPDF2/pypdfium2)가 아직 이 환경에 설치되지 않았어요. "
            "선생님에게 문의해 주세요."
        )
        return

    uploaded_pdf = st.file_uploader("해설지 PDF 업로드", type=["pdf"], key="sdb_bulk_pdf")

    if st.button(
        "전체 문항 자동 추출 및 등록", icon=":material/rocket_launch:",
        key="sdb_bulk_run_btn",
        type="primary",
        use_container_width=True,
        disabled=not uploaded_pdf,
    ):
        if not api_key:
            st.error("API 키가 설정되지 않았습니다.")
        elif not bulk_book_title.strip():
            st.warning("교재명을 입력해 주세요.")
        else:
            pdf_bytes = uploaded_pdf.getvalue()

            # 1단계: 텍스트 추출을 먼저 시도해 보고, 페이지당 글자수가 너무 적으면
            # (스캔본/이미지 PDF로 판단) 바로 Vision 모드로 전환한다.
            pdf_text = ""
            if is_pdf_parser_available():
                try:
                    pdf_text = extract_pdf_text(pdf_bytes)
                except Exception:
                    pdf_text = ""
            is_scanned = is_scanned_pdf_text(pdf_text)

            progress_bar = st.progress(0.0)

            def _on_progress(done, total):
                if total:
                    progress_bar.progress(done / total)

            problems = None
            try:
                if is_scanned:
                    st.info("ℹ️ 스캔본(이미지) PDF가 감지되어 Vision AI 모드로 자동 전환하여 문항을 분석합니다...")
                    if not is_pdf_image_available():
                        st.error(
                            "스캔본(이미지) PDF로 보이는데 Vision 변환 라이브러리(pypdfium2)가 "
                            "설치되지 않아 처리할 수 없어요. 선생님에게 문의해 주세요."
                        )
                    else:
                        st.caption("스캔본 모드는 처리 시간/비용 때문에 앞쪽 5페이지까지만 분석해요.")
                        with st.spinner(
                            "PDF를 이미지로 변환하고 Vision AI로 문항을 분석하는 중입니다. "
                            "(시간이 다소 소요됩니다)..."
                        ):
                            problems = parse_scanned_solutions(
                                pdf_bytes, MODEL_NAME, api_key, progress_callback=_on_progress,
                            )
                else:
                    with st.spinner("PDF를 분석하여 문항별로 쪼개고 있습니다. (시간이 다소 소요됩니다)..."):
                        problems = parse_bulk_solutions(
                            pdf_text, MODEL_NAME, api_key, progress_callback=_on_progress,
                        )
            except Exception as e:
                show_friendly_error(e, "😥 PDF 분석 중 문제가 생겼어요.")
            progress_bar.empty()

            if problems is not None:
                if not problems:
                    st.warning(
                        "문항을 하나도 추출하지 못했어요. 문항 번호를 알아보기 어려운 화질이거나 "
                        "해설 서식이 특이한 PDF일 수 있어요."
                    )
                else:
                    st.success(f"✅ {len(problems)}개 문항을 추출했어요! 아래 목록을 확인하고 등록해 주세요.")
                    st.session_state["_sdb_bulk_problems"] = problems
                    st.session_state["_sdb_bulk_book_title"] = bulk_book_title
                    st.session_state["_sdb_bulk_chapter_name"] = bulk_chapter_name

    pending_problems = st.session_state.get("_sdb_bulk_problems")
    if pending_problems:
        st.markdown(f"##### 🔍 추출된 {len(pending_problems)}개 문항")
        st.dataframe(
            [
                {
                    "문제번호": p.get("problem_code", "-"),
                    "단계 수": len(p.get("reference_steps") or []),
                    "함정 수": len(p.get("pitfalls") or []),
                }
                for p in pending_problems
            ],
            use_container_width=True,
            hide_index=True,
        )
        with st.expander("JSON 원본 보기"):
            st.code(json.dumps(pending_problems, ensure_ascii=False, indent=2), language="json")

        if st.button(
            f"{len(pending_problems)}개 문항 전체 DB에 등록", icon=":material/save:",
            key="sdb_bulk_save_btn",
            type="primary",
            use_container_width=True,
        ):
            saved_book_title = st.session_state.get("_sdb_bulk_book_title", bulk_book_title)
            saved_chapter_name = st.session_state.get("_sdb_bulk_chapter_name", bulk_chapter_name)
            success_count = 0
            failed = []
            with st.spinner(f"{len(pending_problems)}개 문항을 등록하는 중입니다..."):
                for problem in pending_problems:
                    code = str(problem.get("problem_code", "")).strip()
                    if not code:
                        failed.append(("(번호 없음)", "problem_code가 비어 있어 건너뜀"))
                        continue
                    save_ok, save_err = save_problem_solution(
                        saved_book_title, code, saved_chapter_name,
                        problem.get("reference_steps", []), problem.get("pitfalls", []),
                    )
                    if save_ok:
                        success_count += 1
                    else:
                        failed.append((code, save_err))

            if failed:
                st.warning(f"⚠️ {success_count}개 등록 완료, {len(failed)}개는 실패/건너뜀.")
                with st.expander("실패/건너뜀 목록 보기"):
                    for code, err in failed:
                        st.caption(f"- {code}: {err}")
            else:
                st.success(f"✅ {success_count}개 문항을 모두 등록했어요!")
            st.session_state.pop("_sdb_bulk_problems", None)
            st.rerun()


def render_solution_db_admin_section():
    """원장님용 '📚 해설 DB 관리' - 교과과정 표준 해설을 등록/수정하고 현황을 확인한다.

    등록된 해설은 손글씨 풀이 첨삭의 2단계 검증에서 '바이블'로 쓰인다
    (app.py의 get_problem_solution()/format_reference_solution() 참고).
    """
    st.markdown("#### 해설 DB 관리")
    st.caption(
        "교과과정 표준 해설을 등록해두면, 손글씨 첨삭에서 학생 풀이를 이 해설과 "
        "대조해 더 정밀하게 채점해요. 등록 안 된 문제는 기존 방식으로 자동 전환돼요."
    )

    render_needed_solutions_section()

    tab_own, tab_single, tab_bulk = st.tabs(
        [":material/draw: 내 풀이로 만들기 (자체 해설)", ":material/notes: 해설 텍스트로 등록", ":material/picture_as_pdf: PDF 대량 등록"]
    )
    with tab_own:
        render_own_solution_maker()
    with tab_single:
        st.caption("⚠️ 출판사 해설지 문장을 그대로 넣으면, 다른 학원에 서비스할 때 저작권 문제가 생길 수 있어요. "
                   "가능하면 '내 풀이로 만들기'를 써 주세요.")
        _render_solution_db_single_tab()
    with tab_bulk:
        st.caption("⚠️ 출판사 해설지 PDF로 만든 해설은 '기존 해설'로 표시돼요. 다른 학원 서비스용으로는 "
                   "자체 해설로 바꿔 나가는 걸 권해요.")
        _render_solution_db_bulk_tab()

    st.markdown("##### 등록 현황")
    registered = list_registered_problems()
    if registered:
        own = sum(1 for r in registered if r.get("source") == "teacher_own" and r.get("reviewed"))
        st.progress(own / len(registered), text=f"자체 해설 {own} / 전체 {len(registered)}문제")
    if not registered:
        st.info("아직 등록된 문제가 없어요.")
    else:
        st.dataframe(
            [
                {
                    "출처": "✅ 자체(검수)" if row.get("source") == "teacher_own" and row.get("reviewed")
                    else ("✏️ 자체(미검수)" if row.get("source") == "teacher_own" else "📄 기존"),
                    "교재명": row.get("book_title", "-"),
                    "문제번호": row.get("problem_code", "-"),
                    "단원명": row.get("chapter_name", "-"),
                    "단계 수": len(row.get("reference_steps") or []),
                    "함정 수": len(row.get("pitfalls") or []),
                    "등록/수정": _iso_to_kst_label(row.get("updated_at") or row.get("created_at")),
                }
                for row in registered
            ],
            use_container_width=True,
            hide_index=True,
        )


def render_teacher_dashboard():
    """학생들에게는 보이지 않는, 비밀번호로만 들어오는 선생님 전용 대시보드.

    학생 화면은 480px 폰 폭으로 고정하지만, 이 관리자 화면은 표/여러 칼럼 폼을
    다루는 데스크톱 도구라 그 제약이 오히려 방해가 된다. inject_custom_css()보다
    늦게(이 함수가 호출되는 시점에) 적용되는 스타일이라 동일 우선순위(!important)
    규칙 중 나중 것이 이긴다는 CSS 캐스케이드 규칙으로 폭을 다시 넓힌다.
    """
    st.markdown(
        "<style>.main .block-container { max-width: 1100px !important; }</style>",
        unsafe_allow_html=True,
    )

    # 역할 정보가 없는 세션(이전 버전에서 들어온 경우 등)은 다시 로그인하게 한다.
    if st.session_state.get("teacher_role") not in ("owner", "teacher"):
        logout_teacher()
        st.rerun()

    # 조교 계정은 PROOV 선생님 대시보드(학생 질문·첨삭 기록)를 못 본다 (같은 주소의 ?ops 로그인이 남아 있어도).
    if is_assistant():
        st.warning("조교 계정은 1to7 앱에서만 쓸 수 있어요.")
        if st.button("로그아웃", icon=":material/logout:", key="teacher_dashboard_exit_assistant"):
            logout_teacher()
            st.rerun()
        return

    owner = is_owner()

    # 🩺 DB 건강 점검 - 빠진 테이블/칸/버킷이나 DB 일시정지를 바로 보이게 (총괄 관리자만)
    if owner:
        render_db_health_banner()

    # 학원 선생님 계정인데 학원 정보를 못 찾으면 다른 학원 기록이 섞여 보일 수 있으므로 막는다.
    if not owner and not teacher_academy_id():
        st.error("학원 정보를 확인할 수 없어요. 총괄 관리자에게 문의해 주세요.")
        if st.button("종료", icon=":material/logout:", key="teacher_dashboard_exit_noacademy"):
            logout_teacher()
            st.rerun()
        return

    # ---------- 맨 위: 누가 어느 학원으로 들어왔는지 + 종료 ----------
    my_academy_id = teacher_academy_id()
    my_academy = (get_academy(my_academy_id) or {}) if my_academy_id else {}
    top_c1, top_c2 = st.columns([4, 1])
    with top_c1:
        st.subheader("PROOV 선생님 대시보드")
        who = "총괄 관리자" if owner else f"{st.session_state.get('teacher_name') or ''} 선생님"
        academy_line = (
            f" · **{my_academy.get('name', '')}** · 학생용 학원 코드 **{my_academy.get('join_code', '')}**"
            if my_academy else ""
        )
        st.caption(f"{who}{academy_line}")
    with top_c2:
        if st.button("종료", icon=":material/logout:", use_container_width=True, key="teacher_dashboard_exit"):
            logout_teacher()
            st.rerun()

    # 🏫 총괄 관리자는 어느 학원을 볼지 고른다
    if owner and academies_enabled():
        academies = list_academies()
        if academies:
            ids = [a["id"] for a in academies]
            current = teacher_academy_id()
            st.selectbox(
                "보고 있는 학원",
                ids,
                index=ids.index(current) if current in ids else 0,
                format_func=lambda i: next(f"{a['name']} ({a['join_code']})" for a in academies if a["id"] == i),
                key="owner_view_academy_id",
            )

    _render_student_preview_bar()

    # ---------- 메뉴: 한 번에 한 화면만 (첨삭 화면과 같은 카드 버튼) ----------
    menu_cards = [
        ("mission", "설명 미션", "오늘 미션 내기 · 반 현황", "record_voice_over"),
        ("records", "학생 기록", "이해도 지도 · 학부모 링크", "insights"),
        ("solutions", "해설·풀이 원칙", "단원별 원칙 · 자체 해설", "menu_book"),
        ("settings", "설정", "학원 화면 · 계정 관리", "settings"),
    ]
    if st.session_state.get("teacher_menu") not in [m[0] for m in menu_cards]:
        st.session_state["teacher_menu"] = "mission"
    menu = st.session_state["teacher_menu"]
    grid = st.columns(2) + st.columns(2)  # 2 x 2 (폭이 좁아도 글자가 잘리지 않게)
    for col, (key, title, sub, icon) in zip(grid, menu_cards):
        on = "_on" if key == menu else ""
        if col.button(f"**{title}**  \n{sub}", icon=f":material/{icon}:", use_container_width=True,
                      key=f"card_tmenu_{key}{on}"):
            st.session_state["teacher_menu"] = key
            st.rerun()
    st.markdown("---")

    if menu == "mission":
        tab_make, tab_plan, tab_status = st.tabs(["오늘 미션 내기", "진도별 미션 여러 개", "반 현황"])
        with tab_plan:
            render_plan_missions()
        with tab_make:
            render_explain_mission_maker()
        with tab_status:
            render_explain_class_status()

    elif menu == "records":
        tab_insight, tab_log = st.tabs([":material/insights: 학생별 이해도·학부모", ":material/forum: 질문·첨삭 기록"])
        with tab_insight:
            render_student_insight_section()
        with tab_log:
            render_student_questions_dashboard_section()

    elif menu == "solutions":
        if owner:
            # 공통 해설 DB는 모든 학원이 같이 쓰는 자산이라 총괄 관리자만 고친다.
            tab_rules, tab_db = st.tabs(["단원별 풀이 원칙", "해설 DB (자체 해설 만들기·등록)"])
            with tab_rules:
                render_unit_rules_section()
            with tab_db:
                render_solution_db_admin_section()
        else:
            render_unit_rules_section()

    else:  # settings
        render_branding_settings_section()
        if owner:
            render_academy_admin_section()
            st.markdown("---")
            _render_demo_section()
            _render_db_write_test()
        else:
            render_change_password_section()


def _render_student_preview_bar():
    """체험학원일 때만: 체험 학생으로 학생 화면을 직접 눌러 볼 수 있게 한다 (진짜 학생 계정은 불가)."""
    from core.demo import STUDENTS, demo_academy_id

    aid = teacher_academy_id()
    if not aid or aid != demo_academy_id():
        return
    names = dict(STUDENTS)
    with st.container(border=True):
        c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
        kid = c1.selectbox("학생 화면 미리보기", list(names), format_func=lambda k: f"{names[k]} 학생으로 보기", index=len(names) - 1,
                           key="preview_pick")
        if c2.button("학생 화면 열기", icon=":material/smartphone:", type="primary",
                     use_container_width=True, key="preview_open"):
            st.session_state["preview_request"] = (kid, names[kid])
            st.session_state.teacher_mode = False
            st.rerun()


def _render_demo_section():
    """총괄 관리자 전용: 다른 학원 시연용 체험학원 만들기/오늘 기준으로 새로 채우기."""
    from core.demo import DEMO_CODE, DEMO_LOGIN, DEMO_NAME, demo_academy_id, seed_demo

    with st.expander("체험학원 (다른 학원 시연용)", icon=":material/storefront:"):
        exists = bool(demo_academy_id())
        st.caption(
            f"**{DEMO_NAME}**에 중3 학생 5명, 최근 7일 설명 미션 4개, 오답노트·질문 기록, 학부모 링크를 채워요. "
            f"원장님께 선생님 아이디 **{DEMO_LOGIN}**와 아래 비밀번호를 알려 드리면 바로 둘러볼 수 있어요."
        )
        if exists:
            st.caption("다시 채우면 체험학원 기록만 지우고 오늘 날짜 기준으로 새로 만들어요. 알찬학원 기록은 그대로예요.")
        with st.form("demo_seed_form"):
            pw = st.text_input("체험용 선생님 비밀번호 (6자 이상)", type="password")
            label = "오늘 기준으로 다시 채우기" if exists else "체험학원 만들기"
            if st.form_submit_button(label, icon=":material/auto_awesome:", type="primary"):
                with st.spinner("체험 기록을 채우는 중..."):
                    ok, msg = seed_demo(pw)
                (st.success if ok else st.error)(msg)
                if ok:
                    list_academies_clear()
                    st.caption(f"학생용 학원 코드: {DEMO_CODE}")


def _render_db_write_test():
    with st.expander("DB 통신 상태 점검 (문제 있을 때만 펼쳐서 확인)", icon=":material/build:"):
        if st.button("DB 연결 및 쓰기 테스트 (student_questions)", icon=":material/lan:", type="primary", key="teacher_db_force_test_btn"):
            if not supabase:
                st.error("🚨 Supabase Client 객체가 None입니다. Secrets 설정을 확인하세요.")
            else:
                try:
                    res = (
                        supabase.table("student_questions")
                        .insert({"problem_code": "TEST-000", "ai_feedback": "선생님 모드 직접 테스트", "ocr_text": "연결 확인"})
                        .execute()
                    )
                    st.success(f"✅ DB 쓰기 성공! 반환 데이터: {res.data}")
                except Exception as e:
                    st.error(f"❌ DB 통신 실패 에러 원문:\n{repr(e)}")


def render_academy_admin_section():
    """총괄 관리자 전용: 학원 만들기 + 학원별 선생님 계정 만들기/비밀번호 초기화/정지."""
    st.markdown("#### 학원·선생님 관리")
    if not academies_enabled():
        st.info("학원 기능이 아직 꺼져 있어요. Supabase에서 migrations/001_academies.sql을 먼저 실행해 주세요.")
        return

    with st.expander("새 학원 만들기", icon=":material/add_business:"):
        with st.form("create_academy_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            new_name = c1.text_input("학원 이름", placeholder="예: OO수학학원")
            new_code = c2.text_input("학원 코드 (학생이 입력)", placeholder="예: OOMATH")
            if st.form_submit_button("학원 만들기", icon=":material/add_business:", type="primary"):
                ok, msg = create_academy(new_name, new_code)
                (st.success if ok else st.error)(msg)
                if ok:
                    list_academies_clear()

    # 방금 만든 학원도 바로 아래 목록·선택지에 보이도록, 만들기 폼 다음에 불러온다.
    academies = list_academies()
    name_of = {a["id"]: a["name"] for a in academies}

    st.markdown("##### 등록된 학원")
    st.dataframe(
        [{"학원": a["name"], "학원 코드": a["join_code"]} for a in academies],
        use_container_width=True, hide_index=True,
    )

    teachers = list_teachers()
    if teachers is None:
        teachers = []
    with st.expander("선생님 계정 만들기", icon=":material/person_add:"):
        if not academies:
            st.info("먼저 학원을 만들어 주세요.")
        else:
            with st.form("create_teacher_form", clear_on_submit=True):
                academy_pick = st.selectbox(
                    "학원", [a["id"] for a in academies], format_func=lambda i: name_of.get(i, i)
                )
                c1, c2 = st.columns(2)
                login_id = c1.text_input("아이디", placeholder="예: kim.teacher")
                display_name = c2.text_input("선생님 이름", placeholder="예: 김OO")
                if st.form_submit_button("계정 만들기", icon=":material/person_add:", type="primary"):
                    ok, msg, temp_pw = create_teacher(academy_pick, login_id, display_name)
                    if ok:
                        st.success(msg)
                        st.warning(
                            f"임시 비밀번호: **{temp_pw}**  \n"
                            "이 화면을 벗어나면 다시 볼 수 없어요. 선생님께 전달하고, "
                            "첫 로그인 후 비밀번호를 바꾸라고 안내해 주세요."
                        )
                    else:
                        st.error(msg)

    st.markdown("##### 선생님 계정")
    if not teachers:
        st.caption("아직 만든 선생님 계정이 없어요.")
        return
    for t in teachers:
        c1, c2, c3 = st.columns([3, 1, 1])
        status = (" · 조교" if t.get("role") == "assistant" else "") + ("" if t.get("is_active") else " · ⛔ 정지됨")
        c1.markdown(
            f"**{t.get('display_name') or '-'}** (`{t['login_id']}`) · {name_of.get(t['academy_id'], '?')}{status}"
        )
        if c2.button("비번 초기화", key=f"reset_pw_{t['id']}"):
            ok, temp_pw = reset_teacher_password(t["id"])
            if ok:
                st.warning(f"`{t['login_id']}` 새 임시 비밀번호: **{temp_pw}** (지금만 보여요)")
            else:
                st.error("비밀번호를 초기화하지 못했어요.")
        label = "정지" if t.get("is_active") else "다시 허용"
        if c3.button(label, key=f"toggle_teacher_{t['id']}"):
            if set_teacher_active(t["id"], not t.get("is_active")):
                st.rerun()
            st.error("상태를 바꾸지 못했어요.")


def render_branding_settings_section():
    """🎨 지금 보고 있는 학원의 앱 이름·선생님 호칭·환영 문구·개념PASS 반 목록 설정."""
    academy_id = teacher_academy_id()
    if not academy_id:
        return
    brand = get_branding(academy_id)
    with st.expander(f"우리 학원 화면 설정 ({brand['academy_name']})", icon=":material/palette:"):
        st.caption("학생 화면의 앱 이름, AI 선생님 호칭(예: '○○T의 역질문 힌트'), 첫 화면 인사, "
                   "개념PASS 반 목록을 정해요. 비워 두면 기본값을 써요.")
        with st.form(f"branding_form_{academy_id}"):
            app_title = st.text_input("첫 화면 제목 (예: 다혜T의 수학)", value=brand["app_title"], max_chars=40,
                                      help="맨 위 'PROOV · 학원 이름'은 자동으로 붙어요.")
            tutor_name = st.text_input("AI 선생님 호칭", value=brand["tutor_name"], max_chars=20,
                                       help="예: 다혜T, 김쌤, 선생님")
            welcome_text = st.text_area("첫 화면 인사", value=brand["welcome_text"], max_chars=200, height=80)
            grades_text = st.text_area(
                "개념PASS 반 목록 (한 줄에 하나)", value="\n".join(brand["pass_grades"]), height=160,
                help="학생이 개념PASS에서 고르는 반 이름이에요. 예: 중2 A반",
            )
            if st.form_submit_button("저장", icon=":material/save:", type="primary"):
                ok, msg = update_academy_branding(
                    academy_id, app_title, tutor_name, welcome_text, grades_text.splitlines()
                )
                (st.success if ok else st.error)(msg)


def list_academies_clear():
    """학원을 새로 만들면 학원 코드 조회 캐시를 비워서 학생 화면에 바로 반영되게 한다."""
    from core.academy import academies_enabled as _enabled, find_academy_by_code, get_academy as _get
    for fn in (_enabled, find_academy_by_code, _get):
        fn.clear()
    clear_branding_cache()


def render_change_password_section():
    """학원 선생님 전용: 임시 비밀번호를 자기 비밀번호로 바꾸기."""
    with st.expander("🔑 내 비밀번호 바꾸기"):
        with st.form("change_own_pw_form", clear_on_submit=True):
            cur = st.text_input("지금 비밀번호", type="password")
            new = st.text_input("새 비밀번호 (8자 이상)", type="password")
            new2 = st.text_input("새 비밀번호 확인", type="password")
            if st.form_submit_button("바꾸기", icon=":material/key:", type="primary"):
                if new != new2:
                    st.error("새 비밀번호가 서로 달라요.")
                else:
                    ok, msg = change_own_password(st.session_state.get("teacher_id"), cur, new)
                    (st.success if ok else st.error)(msg)


def render_teacher_entry_point():
    """'👤 마이페이지' 화면 맨 아래의 은은한 선생님 모드 진입 지점.

    태블릿/모바일 현장 테스트에서 사이드바를 열어 비밀번호를 입력하는 게 너무
    불편하다는 피드백을 받아, 사이드바 대신 터치하기 쉬운 탭 화면 맨 아래로
    옮겼다. 접힌 expander 자체가 "버튼"이고, 펼치면 로그인 폼이 나온다.

    - 아이디를 적으면: 학원 선생님 계정(teachers 테이블)으로 로그인 → 자기 학원만 봄
    - 아이디를 비우면: 총괄 관리자 비밀번호(Secrets의 TEACHER_DASHBOARD_PASSWORD)로 로그인
    """
    st.markdown("---")
    with st.expander("선생님 모드 진입", icon=":material/badge:"):
        render_teacher_login_form()


def render_teacher_gate():
    """선생님·조교 전용 주소(?t)로 들어왔을 때: 학생 화면 없이 로그인만."""
    render_page_header("badge", "선생님 · 조교 로그인", f"{get_branding()['academy_name']} · PROOV")
    with st.container(border=True):
        render_teacher_login_form()
    st.caption("이 주소를 홈 화면에 추가해 두면 다음부터 바로 열려요. 한 번 로그인하면 이 기기에서는 유지돼요.")


def render_teacher_login_form(allow_assistant=False):
    """allow_assistant: 1to7 앱에서만 True. PROOV에서는 조교 계정 로그인을 막는다."""
    if True:
        # 같은 접속(세션)에서 연속으로 틀리면 잠시 잠근다 - 비밀번호 무작위 대입 방지.
        locked_until = st.session_state.get("teacher_login_locked_until", 0)
        if time.time() < locked_until:
            remain = int(locked_until - time.time()) // 60 + 1
            st.error(f"비밀번호를 여러 번 틀려서 잠겼어요. 약 {remain}분 뒤에 다시 시도해 주세요.")
            return

        login_id_input = st.text_input(
            "아이디", key="teacher_login_id_input", placeholder="학원 선생님 아이디 (총괄 관리자는 비워 두세요)"
        )
        teacher_pw_input = st.text_input("비밀번호", type="password", key="teacher_pw_input")
        if st.button("입장하기", icon=":material/login:", type="primary", key="teacher_mode_enter_btn", use_container_width=True):
            login_id_input = (login_id_input or "").strip()
            ok = False
            if login_id_input:
                teacher = authenticate_teacher(login_id_input, teacher_pw_input)
                if teacher and teacher.get("role") == "assistant" and not allow_assistant:
                    st.warning("조교 계정은 1to7 앱에서만 쓸 수 있어요. 1to7 주소로 들어가 주세요.")
                    return
                if teacher:
                    ok = True
                    st.session_state.staff_role = teacher.get("role") or "teacher"
                    st.session_state.teacher_role = "teacher"
                    st.session_state.teacher_id = teacher["id"]
                    st.session_state.teacher_name = teacher.get("display_name") or teacher.get("login_id")
                    st.session_state.teacher_academy_id = teacher["academy_id"]
            elif TEACHER_DASHBOARD_PASSWORD and teacher_pw_input and hmac.compare_digest(
                teacher_pw_input.encode("utf-8"), TEACHER_DASHBOARD_PASSWORD.encode("utf-8")
            ):
                ok = True
                st.session_state.teacher_role = "owner"
                st.session_state.teacher_name = "총괄 관리자"
                st.session_state.staff_role = "owner"
            elif not TEACHER_DASHBOARD_PASSWORD:
                st.info("총괄 관리자 비밀번호가 아직 설정되지 않았어요. Streamlit Secrets에 "
                        "TEACHER_DASHBOARD_PASSWORD를 넣어 주세요.")
                return

            if ok:
                st.session_state.teacher_login_fails = 0
                st.session_state.teacher_mode = True
                remember_teacher()  # 다음에 들어올 때 다시 로그인 안 하게
                st.rerun()
            else:
                fails = st.session_state.get("teacher_login_fails", 0) + 1
                st.session_state.teacher_login_fails = fails
                if fails >= TEACHER_LOGIN_MAX_FAILS:
                    st.session_state.teacher_login_fails = 0
                    st.session_state.teacher_login_locked_until = time.time() + TEACHER_LOGIN_LOCK_SECONDS
                    st.rerun()
                st.error(f"아이디 또는 비밀번호가 올바르지 않습니다. ({fails}/{TEACHER_LOGIN_MAX_FAILS})")
