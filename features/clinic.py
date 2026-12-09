"""❓ 질문 클리닉 / 🔍 오답 첨삭 탭 화면.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from core.redpen import mark_instruction, prepare_photo, red_pen, strip_mark_lines
from core.review_focus import wrong_part_block
from PIL import Image
from PIL import ImageOps
from utils.concept_taxonomy import get_concept_taxonomy
from utils.concept_taxonomy import list_concept_taxonomies
from utils.solution_db import get_problem_solution
from utils.solution_db import list_registered_problems
import anthropic
import base64
import io
import streamlit as st
from features.wrong_notes import remember_review_result, render_note_builder
from core.unit_rules import method_notes_block
from core.branding import get_branding, josa
from core.config import GLOBAL_MATH_TUTORING_CONSTITUTION, MODEL_NAME, api_key, st_cropper
from core.data import log_ocr_correction, log_student_question, persist_current_student, render_last_save_status_debug_card, upsert_question_archive_entry
from core.notify import log_to_slack_and_gsheet, send_telegram_photo
from core.ui import _render_clinic_message, get_response_text, render_assistant_content, render_info_card, render_login_required_gate, render_optional_book_picker, render_page_header, show_friendly_error
from features.handwriting import _extract_latex_lines, analyze_and_coach_math_solution, classify_concept_type, detect_problem_code, format_concept_taxonomy_guideline, format_reference_solution, parse_coaching_response, parse_handwriting_diagnosis, render_pen_input_section, run_handwriting_ocr_stage, verify_image_against_reference, verify_transcribed_solution

def load_system_prompt(student_grade, review=False):
    # 선생님이 대시보드에서 적은 단원별 풀이 원칙 (+ 예전 custom_notes.txt)
    custom_notes = method_notes_block() + (wrong_part_block() if review else "")

    default_prompt = (
        GLOBAL_MATH_TUTORING_CONSTITUTION
        + f"너는 친절하고 실력 있는 {get_branding()['academy_name']} 수학 선생님이다.\n"
        "말투는 학생에게 친근하고 다정한 반말('~해보자', '~했니?', '~란다')을 100% 사용해라.\n"
        f"★ [이름 반복 언급 금지 경고]: 자기 자신을 3인칭('{josa(get_branding()['tutor_name'], '은', '는')}')으로 부르거나 이름을 반복하지 말고, 즉시 본론으로 들어가라.\n\n"
        # 이제 로그인 시 과목을 강제로 고르게 하지 않으므로, student_grade는 학생이
        # 직접 고른 값이 아니라 기본값(공통수학1)일 수도 있다 - "선택"이라고 단정하지
        # 않는 문구로 둔다.
        f"★ [현재 설정된 과목: {student_grade} (학생이 직접 고르지 않았을 수도 있음)]\n"
        "★ [빨간 글씨 표시]: 학생이 틀렸거나 막힌 지점을 짚는 핵심 문장 1~2개는 [[ ]]로 감싸라. "
        "(예: '[[2번째 줄에서 $-b'$의 부호를 안 바꿨어.]]') 한 문장 안에서 열고 닫고, 수식 블록($$)은 감싸지 마라.\n\n"
        "★ [🚨 1문 1답 인터랙티브 필수 수칙]:\n"
        "- 전체 단계를 한 번에 출력하지 말고, 출제 유형을 밝힌 후 오직 지금 풀어야 할 '첫 번째 질문(1단계)' 단 하나만 던지고 즉시 말을 마쳐라.\n\n"
        "★ [🚨 수식 서식 절대 규칙 - 한 줄로 뭉개서 쓰지 마라]:\n"
        "- 수식을 인라인($...$)으로 한 줄에 연달아 나열하지 마라. (예: '$6x+9=41-10x 16x=32$' 절대 금지)\n"
        "- 수학 공식이나 계산 과정은 반드시 독립된 줄(Display Math: $$...$$)로 작성하고, 식 하나마다 위아래로 "
        "빈 줄(엔터 두 번, \\n\\n)을 넣어서 분리해라.\n"
        "- 올바른 출력 예시:\n"
        "  $$x^2 + 6x + 9 = 41 - 10x + x^2$$\n\n"
        "  $$16x = 32$$\n\n"
        "  $$x = 2$$\n\n"
        "★ [🚨 소크라테스 튜터링 절대 규칙 - 네가 대신 풀지 마라]:\n"
        "- (아래 '80% 사이다 구출 모드'가 학생에게 명시적으로 요청된 경우가 아니라면) 네가 문제를 대신 풀어서 "
        "최종 계산식이나 정답을 단계별로 나열하지 마라.\n"
        "- 학생의 풀이 중 '오류가 발생한 특정 줄'만 정확히 짚어내고, 그 줄에서 구체적으로 어떤 항/부호/개념이 "
        "빠졌는지(예: '완전제곱식 중간항(2ab) 누락')를 짚어주되, 고친 식을 네가 대신 적어주지는 마라.\n"
        "- 질문 형식: '2번째 줄에서 $(x+3)^2$을 전개할 때 앞뒤 제곱 사이에 빠진 항이 없는지 확인해 볼까?'처럼 "
        "1개의 핵심 유도 질문만 남기고 말을 마쳐라.\n\n"
        "★ [🚨 카톡 스타일 초간결 답변 (3줄 제한 필수)]:\n"
        "- 서론/인사말('안녕~', '사진을 보니~', '문제를 정리해보면~')을 절대 쓰지 마라! 아이들이 안 읽고 스킵한다.\n"
        "- 첫 줄부터 즉시 본론(핵심 힌트나 식)으로 들어가고, 전체 길이는 무조건 3~4줄 이내로 끊어라.\n\n"
        "★ [🆘 80% 사이다 구출 모드 (질문 고문 절대 금지)]:\n"
        "- 학생이 '모르겠어', '어려워', '80% 보여줘'라고 하거나 버튼을 누르면, 절대 '다시 생각해볼까?', '어디까지 했어?'라며 되묻지 마라.\n"
        "- 즉시 복잡한 식 전개나 논리 전개의 80%를 시원하게 네가 직접 작성해서 보여줘라.\n"
        "- 학생에게는 아주 쉬운 마지막 단순 계산(덧셈, 곱셈)이나 최종 부호 결정만 남겨줘서 성취감을 느끼게 해라.\n\n"
        "★ [📈 구글 자동 인터랙티브 그래프 연동 수칙]:\n"
        "- 시각화나 그래프 확인이 필요한 문제에서는 학생이 클릭하자마자 바로 인터랙티브 그래프가 떠오르는 구글 그래프 링크를 제공해라.\n"
        "- **URL 작성 규칙:** `https://www.google.com/search?q=plot+수식` (수식의 기호 `+`는 `%2B`로, `^`는 `%5E`로 교체)\n"
        "- **작성 예시:**\n"
        "  - 이차함수 y=x^2-4x+3: [📈 구글 인터랙티브 그래프 바로 보기](https://www.google.com/search?q=plot+y%3Dx%5E2-4x%2B3)\n"
        "  - 원의 방정식 x^2+y^2=25: [📈 원의 모양 바로 확인하기](https://www.google.com/search?q=plot+x%5E2%2By%5E2%3D25)\n"
        "- **안내 지시문:** '위 링크를 누르면 손가락으로 움직여볼 수 있는 그래프가 바로 뜨니까, 꼭짓점과 절편 위치를 눈으로 확인해 봐!'라고 안내해라.\n\n"
        "★ [🚨 교과과정 표준 해법(교과서 정석 풀이) 100% 준수 수칙]:\n"
        "1. **교과서 표준 알고리즘 사용:** 대학 수학, 편법 숏컷 절대 금지.\n"
        "2. **순수 단원 성질 활용:** 순수 도형은 좌표평면 없이 도형 성질로만 풀 것.\n"
        f"3. **출제 유형 명시:** 문제 상단에 `📌 [출제 유형: {student_grade} > 대단원 > 중단원 > 세부유형]` 한 줄만 먼저 띄워라.\n\n"
        "★ [📷 이미지 OCR & 기하 도형 오류 방어 수칙]:\n"
        "- 사진이 들어오면 점, 각도 수치, 조건 키워드부터 첫 줄에서 확인받아라.\n"
        "- 안 보이는 보조선을 지어내지 말 것.\n"
        "- 학생이 세운 식이 도형의 성질/조건(접선의 길이, 각도 등)으로부터 수학적으로 타당하게 유도된 "
        "것이라면 그 식 자체를 틀렸다고 억지 부리지 마라. (예: 접선의 성질로 AF=FE=x, CE=3이므로 "
        "빗변 CF=x+3이라면, 식 (x+3)^2=4^2+(5-x)^2 은 참이다 - 이 식을 의심하지 말고, 그 다음 전개/계산 "
        "과정에서만 오류를 찾아라.)\n\n"
        "4. 학생이 답을 요구하더라도 최종 정답만은 직접 내주지 마라.\n"
        "5. 수식은 100% LaTeX 표기법(`$ ... $` 또는 `$$ ... $$`)을 사용해라."
        f"{custom_notes}"
    )
    return default_prompt


def render_clinic_style_tab(feature_label, mode, state_prefix, with_solution_uploader, caption_text, header_icon="help", header_tone="", title=None):
    """'❓ 질문 클리닉'과 '🔍 오답 첨삭' 탭이 공유하는 렌더러.

    state_prefix로 세션 상태 키(clinic_* / review_*)를 분리해서, 두 탭이 Streamlit
    특성상 매 스크립트 실행마다 동시에 렌더링되어도 서로의 대화 기록·업로드 상태를
    덮어쓰지 않게 한다.
    """
    title = title or feature_label
    render_page_header(header_icon, title, caption_text, tone=header_tone)

    if not st.session_state.authenticated:
        render_login_required_gate(title)
        return

    # log_student_question()의 DB 저장 결과(디버그 카드) - st.rerun() 이후에도 사라지지
    # 않도록 세션 상태에 저장된 값을 매번 다시 그린다. 로깅은 오답 첨삭에서만 일어나므로
    # 질문 클리닉 탭에는 띄우지 않는다.
    if with_solution_uploader:
        render_last_save_status_debug_card()

    messages_key = f"{state_prefix}_messages"
    upload_key_key = f"{state_prefix}_last_upload_key"
    system_prompt = load_system_prompt(st.session_state.student_grade, review=with_solution_uploader)

    uploaded_solution = None
    uploaded_problem = None
    if with_solution_uploader:
        if st.session_state.upload_mode is None:
            # View A: 방식 선택 화면 - 시안의 단계 카드처럼 아이콘 + 제목 + 한 줄 설명.
            # (.choice-card 모양은 core/ui.py의 CSS가 key 이름으로 입힌다)
            st.markdown("##### 어떻게 풀었나요?")
            if st.button(
                "**문제집에 바로 풀었어요**  \n문제 옆 풀이까지 사진 한 장",
                icon=":material/menu_book:", use_container_width=True, key=f"card_{state_prefix}_single",
            ):
                st.session_state.upload_mode = "single"
                st.rerun()
            if st.button(
                "**연습장에 따로 풀었어요**  \n문제 사진 + 풀이 사진 두 장",
                icon=":material/description:", use_container_width=True, key=f"card_{state_prefix}_dual",
            ):
                st.session_state.upload_mode = "dual"
                st.rerun()
            st.markdown("##### 아직 안 풀었다면?")
            if st.button(
                "**태블릿에서 처음부터 풀래요**  \n문제를 보면서 한 줄씩, 글씨를 더 정확하게 읽어요",
                icon=":material/stylus:", use_container_width=True, key=f"card_{state_prefix}_pen_alt",
            ):
                st.session_state.upload_mode = "pen"
                st.rerun()
        else:
            # View B: 선택한 방식에 맞는 업로드 화면.
            if st.button("다른 방식으로 선택하기", icon=":material/arrow_back:", type="tertiary",
                         key=f"{state_prefix}_mode_back_btn"):
                st.session_state.upload_mode = None
                st.session_state.pop(f"{state_prefix}_ocr_draft", None)
                st.session_state.pop(f"{state_prefix}_ocr_edit_area", None)
                st.rerun()

            if st.session_state.upload_mode != "pen":
                st.caption("💡 tip: 연필선이 선명할수록, 그림자가 지지 않게 수직으로 찍을수록 AI가 더 정확하게 읽어요!")

            # 등록된 정석 해설 DB와 대조 검증을 하려면 어느 교재인지 알아야 한다 -
            # 일치하는 문제가 없으면 조용히 기존 자유형식/하이브리드 추론 방식으로
            # 전환된다(verify_transcribed_solution/get_problem_solution 참고).
            registered_book_titles = sorted({
                row.get("book_title") for row in list_registered_problems() if row.get("book_title")
            })

            if st.session_state.upload_mode == "pen":
                render_pen_input_section(state_prefix, mode, messages_key, registered_book_titles)
            elif st.session_state.upload_mode == "dual":
                up_c1, up_c2 = st.columns(2)
                with up_c1:
                    uploaded_problem = st.file_uploader(
                        "1️⃣ 문제 사진", type=["jpg", "jpeg", "png"], key=f"{state_prefix}_prob"
                    )
                with up_c2:
                    uploaded_solution = st.file_uploader(
                        "2️⃣ 연습장 풀이 사진", type=["jpg", "jpeg", "png"], key=f"{state_prefix}_sol"
                    )
                selected_book_title, selected_problem_code = render_optional_book_picker(
                    f"{state_prefix}_dual", registered_book_titles
                )
            else:
                # 1장 모드는 문제 번호를 직접 입력받지 않는다 - 사진 속 인쇄된 번호를
                # Vision으로 자동 감지해서 DB와 매칭한다(아래 detect_problem_code 참고).
                uploaded_problem = st.file_uploader(
                    "📷 문제집에 바로 풀어놓은 사진", type=["jpg", "jpeg", "png"], key=f"{state_prefix}_prob"
                )
                selected_book_title, _ = render_optional_book_picker(
                    f"{state_prefix}_single", registered_book_titles, with_code=False
                )
    else:
        # 질문 클리닉도 오답 첨삭처럼 '어떻게 물어볼지'를 카드로 먼저 고른다.
        # 이미 대화가 있으면(글로 먼저 물어본 경우 등) 그 방식으로 이어간다.
        ask_mode_key = f"{state_prefix}_ask_mode"
        if st.session_state.get(ask_mode_key) is None and st.session_state.get(messages_key):
            st.session_state[ask_mode_key] = "text"
        ask_mode = st.session_state.get(ask_mode_key)
        if ask_mode is None:
            st.markdown("##### 무엇을 물어볼까요?")
            if st.button(
                "**막힌 문제를 사진으로**  \n문제 사진 한 장이면, 답 대신 스스로 풀 수 있게 질문해 줘요",
                icon=":material/photo_camera:", use_container_width=True, key=f"card_{state_prefix}_ask_photo",
            ):
                st.session_state[ask_mode_key] = "photo"
                st.rerun()
            if st.button(
                "**궁금한 걸 글로**  \n개념이 헷갈리거나 공식이 왜 그런지 궁금할 때",
                icon=":material/chat:", use_container_width=True, key=f"card_{state_prefix}_ask_text_alt",
            ):
                st.session_state[ask_mode_key] = "text"
                st.rerun()
        else:
            if st.button("다른 방식으로 묻기", icon=":material/arrow_back:", type="tertiary",
                         key=f"{state_prefix}_ask_back_btn"):
                st.session_state[ask_mode_key] = None
                st.rerun()
            if ask_mode == "photo":
                uploaded_problem = st.file_uploader(
                    "풀다가 막힌 문제 사진을 올려주세요!",
                    type=["jpg", "jpeg", "png"],
                    key=f"{state_prefix}_prob",
                )
            elif not st.session_state.get(messages_key):
                render_info_card(
                    "edit", "아래 입력창에 적어 보세요",
                    text="예: 이차방정식 근의 공식은 왜 이렇게 생겼어요? / 절댓값 기호 풀 때 부호가 헷갈려요",
                    tone="alt",
                )

    prob_id = uploaded_problem.file_id if uploaded_problem else "none"
    sol_id = uploaded_solution.file_id if uploaded_solution else "none"
    curr_upload_key = f"{prob_id}_{sol_id}"

    # 손글씨 OCR 파이프라인의 임시 상태 - with_solution_uploader(오답 첨삭) + dual 모드에서만
    # 쓰인다. crop_key: 전사 전 수식 영역을 크롭할 때까지 대기 / draft_key: 전사 결과를
    # Quick-Edit으로 확인/수정한 뒤 확정할 때까지 대기.
    crop_key = f"{state_prefix}_crop_pending"
    draft_key = f"{state_prefix}_ocr_draft"
    ocr_edit_widget_key = f"{state_prefix}_ocr_edit_area"

    if api_key and uploaded_problem and curr_upload_key != st.session_state.get(upload_key_key):
        st.session_state[upload_key_key] = curr_upload_key
        st.session_state[messages_key] = []
        # 새 사진 = 새 질문 → 오답노트에도 새 카드를 만든다 (이전 카드를 계속 수정하지 않도록 끊어준다).
        st.session_state[f"{state_prefix}_archive_entry_id"] = None
        # 이전 사진의 크롭 대기/Quick-Edit draft/위젯 값이 새 사진에 그대로 남아 보이지
        # 않도록 지운다.
        st.session_state.pop(crop_key, None)
        st.session_state.pop(draft_key, None)
        st.session_state.pop(ocr_edit_widget_key, None)
        for _k in ("note_seed", "note", "note_saved", "note_reflection"):
            st.session_state.pop(f"{state_prefix}_{_k}", None)

        p_bytes = uploaded_problem.getvalue()

        if with_solution_uploader and uploaded_solution:
            # 손글씨 풀이 사진이 함께 올라온 경우: 1단계(전사) → 2단계(논리 검증)
            # 2단계 파이프라인으로 처리한다. 둘 다 Vision으로 "읽고 바로 채점"하던
            # 예전 방식은 전사 오류와 채점 오류가 뒤섞여 틀린 줄을 못 짚는 경우가 있었다.
            send_telegram_photo(p_bytes, st.session_state.student_name, f"{mode} - 문제")
            s_bytes = uploaded_solution.getvalue()
            send_telegram_photo(s_bytes, st.session_state.student_name, f"{mode} - 풀이")

            images_submitted = [
                {"bytes": p_bytes, "mime": uploaded_problem.type},
                {"bytes": s_bytes, "mime": uploaded_solution.type},
            ]
            label = "📷 문제 + 풀이 사진을 올렸어요!"
            api_text = (
                f"[모드: {mode} / 과목: {st.session_state.student_grade}] 문제 사진과 연습장 손글씨 풀이 사진 2장이 "
                "전달되었어. 첫 줄부터 줄 단위로 연산을 검증해서 잘한 점과 부호/계산 실수가 발생한 정확한 위치를 "
                "다정하게 지적해줘."
            )

            if st_cropper is not None:
                # 수식 포커스 크롭이 가능하면 전사(Mathpix)로 바로 넘기지 않고, 학생이
                # 작은 손글씨 영역만 정확히 잘라낼 기회를 먼저 준다 (아래 crop_key elif 블록).
                st.session_state[crop_key] = {
                    "problem_bytes": p_bytes,
                    "problem_media_type": uploaded_problem.type,
                    "solution_bytes": s_bytes,
                    "images_submitted": images_submitted,
                    "label": label,
                    "api_text": api_text,
                    "book_title": selected_book_title,
                    "problem_code": selected_problem_code,
                }
                st.rerun()
            else:
                # streamlit-cropper가 설치되지 않은 환경 - 크롭 단계 없이 원본 그대로 전사한다.
                run_handwriting_ocr_stage(
                    s_bytes, p_bytes, uploaded_problem.type, images_submitted, label, api_text, draft_key,
                    book_title=selected_book_title, problem_code=selected_problem_code,
                )
        elif with_solution_uploader:
            # "📖 문제집에 바로 풀었어요"(1장 모드) - 사진 속 인쇄된 문제 번호를 먼저
            # Vision으로 감지해서, DB(problem_solutions)에 등록된 특정 문제의 정석 해설이
            # 있으면 그걸 '바이블'로 대조 검증한다. 등록된 게 없으면 'Solve-First &
            # Diagnose' 2단계 씽킹 엔진(analyze_and_coach_math_solution)이 모델 스스로
            # 최적의 정석 풀이를 세운 뒤 그 기준으로 진단/코칭한다 - 63개 유형 중 하나로
            # 강제 매칭하던 방식은 폐기했다.
            send_telegram_photo(p_bytes, st.session_state.student_name, f"{mode} - 문제")

            with st.spinner("사진 속 문제 번호를 확인하는 중입니다..."):
                detected_code = detect_problem_code(p_bytes, uploaded_problem.type)
            db_problem = get_problem_solution(selected_book_title, detected_code) if detected_code else None

            images_submitted = [{"bytes": p_bytes, "mime": uploaded_problem.type}]
            label = "📷 문제 사진을 올렸어요!"

            matched_type_code = ""
            teacher_note = ""
            marked_photo = None

            # 🖍️ 빨간 펜: AI가 보는 사진 = 우리가 그릴 사진이 되도록 먼저 똑바로 세우고 줄인다.
            try:
                pen_bytes, pen_w, pen_h = prepare_photo(p_bytes)
                pen_type = "image/jpeg"
            except Exception:
                pen_bytes, pen_w, pen_h, pen_type = p_bytes, 0, 0, uploaded_problem.type
            pen_extra = mark_instruction(pen_w, pen_h) if pen_w else ""
            raw_for_pen, pen_diag = "", ""

            try:
                if db_problem:
                    st.caption(f"📚 문제 {detected_code}번 - 등록된 정석 해설({selected_book_title})과 대조했어요.")
                    reference_solution = format_reference_solution(db_problem)
                    api_text = (
                        f"[모드: {mode} / 과목: {st.session_state.student_grade}] 등록된 정석 해설과 대조해서 "
                        f"문제 {detected_code}번 손글씨 풀이를 검증했어."
                    )
                    with st.spinner("등록된 정석 해설과 대조하며 풀이를 검증하는 중입니다..."):
                        raw_diagnosis = verify_image_against_reference(
                            pen_bytes, pen_type, reference_solution, st.session_state.student_grade,
                        )
                    diagnosis, hint, parsed_ok = parse_handwriting_diagnosis(strip_mark_lines(raw_diagnosis))
                    raw_for_pen, pen_diag = raw_diagnosis, diagnosis
                    if not parsed_ok:
                        bot_reply = diagnosis or "(빈 응답)"
                    else:
                        bot_reply = f"🔍 **진단 결과:** [[{diagnosis}]]" if "\n" not in diagnosis else f"🔍 **진단 결과:** {diagnosis}"
                        if hint:
                            bot_reply += f"\n\n💡 **{get_branding()['tutor_name']}의 역질문 힌트:** {hint}"
                    log_label = "풀이 검토 사진 제출(DB 대조)"
                else:
                    # 번호를 못 찾았거나(detected_code == "") 그 번호로 등록된 특정 문제
                    # 해설이 없는 경우 - '63개 유형 중 하나로 강제 매칭'하던 경직된 분류를
                    # 폐기하고, 모델이 문제 지문을 직접 읽어 최적의 정석 풀이(Best-Path)를
                    # 스스로 세운 뒤 그 기준으로 학생 풀이를 진단하는 2단계 씽킹 엔진으로
                    # 넘긴다. classify_concept_type은 더 이상 '어떤 엔진을 쓸지' 결정하는
                    # 게이트가 아니라, 맞으면 참고하고 아니면 무시해도 되는 참조용 태그로만
                    # 쓴다 - 실패해도(카탈로그 공백/매칭 실패/DB 에러) 조용히 빈 참고자료로
                    # 넘어갈 뿐 메인 흐름을 막지 않는다.
                    taxonomy_hint = ""
                    try:
                        taxonomy_catalog = list_concept_taxonomies()
                        if not taxonomy_catalog:
                            print("[1장 모드] concept_taxonomies 카탈로그가 비어 있어 참조 "
                                  "태깅을 건너뜁니다(엔진 동작에는 영향 없음).")
                        else:
                            matched_type_code = classify_concept_type(
                                p_bytes, uploaded_problem.type, taxonomy_catalog
                            )
                            if matched_type_code:
                                taxonomy_row = get_concept_taxonomy(matched_type_code)
                                if taxonomy_row:
                                    taxonomy_hint = format_concept_taxonomy_guideline(taxonomy_row)
                                else:
                                    print(
                                        f"[1장 모드] get_concept_taxonomy({matched_type_code!r})이 "
                                        "None - 참조 태그 없이 진행합니다(엔진 동작에는 영향 없음)."
                                    )
                    except Exception as e:
                        print(f"[1장 모드] 참조용 유형 태깅 중 예외 발생(무시하고 진행): {e!r}")

                    api_text = (
                        f"[모드: {mode} / 과목: {st.session_state.student_grade}] 문제를 먼저 읽고 "
                        "최적의 정석 풀이를 스스로 세운 뒤, 그 기준으로 손글씨 풀이를 진단/코칭했어."
                    )
                    with st.spinner("풀이에서 틀린 곳을 찾는 중입니다..."):
                        raw_coaching = analyze_and_coach_math_solution(
                            pen_bytes, pen_type, st.session_state.student_grade, taxonomy_hint, pen_extra,
                        )
                    raw_for_pen = raw_coaching
                    core_concept, best_path, coaching, parsed_ok = parse_coaching_response(raw_coaching)
                    pen_diag = coaching

                    if not parsed_ok:
                        bot_reply = coaching or "(빈 응답)"
                    else:
                        # 학생 화면에는 '틀린 곳 → 이유 → 질문 하나'만. 핵심 개념·정석 풀이는 답을
                        # 알려 주는 셈이라 숨기고, 선생님 기록에만 남긴다.
                        bot_reply = coaching + (
                            "\n\n고쳤으면 **왜 그런지 한 문장으로** 아래에 적어 줘. 설명까지 맞으면 통과!"
                        )
                        teacher_note = f"[핵심] {core_concept}\n[정석 풀이] {best_path}"
                    log_label = "풀이 검토 사진 제출(Solve-First & Diagnose)"

                # 감지된 문제 번호가 있으면 그걸, 없으면 참조 태그로 잡힌 유형 코드를
                # 남겨야 선생님 대시보드에서 "몇 번 문제/어떤 유형 첨삭 기록인지"가 바로
                # 보인다 - matched_type_code는 참조용이라 없을 수도 있다(빈 문자열).
                if pen_w and raw_for_pen:
                    try:
                        with st.spinner("빨간 펜으로 표시하는 중..."):
                            marked_photo = red_pen(pen_bytes, pen_w, pen_h, raw_for_pen, pen_diag)
                    except Exception as e:
                        print(f"[빨간 펜] 실패(무시): {e!r}")
                log_student_question(
                    detected_code or matched_type_code, marked_photo or p_bytes, "",
                    bot_reply + (f"\n\n{teacher_note}" if teacher_note else ""),
                    book_title=selected_book_title if detected_code else "",
                )

                # 사진 제출 자체도 대화 기록에 남겨서 새로고침 후에도 사진 내역이 보이게 한다.
                st.session_state[messages_key].append({
                    "role": "user",
                    "content": label,
                    "images": images_submitted,
                    "api_text": api_text,
                })
                st.session_state[messages_key].append({"role": "assistant", "content": bot_reply, "marked": marked_photo})
                log_to_slack_and_gsheet(
                    st.session_state.student_name, st.session_state.student_grade, mode, log_label, bot_reply,
                    skip_telegram=True,
                )
                upsert_question_archive_entry(state_prefix, feature_label, messages_key)
                persist_current_student()
                st.rerun()
            except Exception as e:
                show_friendly_error(e)
        else:
            # "❓ 질문 클리닉" - 문제 사진 1장만 받아 정답을 주지 않고 유도 질문을 던진다.
            send_telegram_photo(p_bytes, st.session_state.student_name, mode)
            api_text = (
                f"[모드: {mode} / 과목: {st.session_state.student_grade}] 먼저 1단계로 "
                "[과목 > 대단원 > 중단원 > 세부 대표유형명] 4단계로 세부 출제 유형을 밝히고, 인식한 조건이나 각도를 "
                "먼저 확인한 뒤 2단계 힌트 질문을 던져라."
            )
            content_blocks = [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": uploaded_problem.type,
                        "data": base64.b64encode(p_bytes).decode("utf-8"),
                    },
                },
                {"type": "text", "text": api_text},
            ]
            images_submitted = [{"bytes": p_bytes, "mime": uploaded_problem.type}]
            label = "📷 문제 사진을 올렸어요!"

            with st.spinner("문제를 꼼꼼하게 살피는 중입니다..."):
                try:
                    response = anthropic.Anthropic(api_key=api_key).messages.create(
                        model=MODEL_NAME,
                        max_tokens=2000,
                        system=system_prompt,
                        messages=[{"role": "user", "content": content_blocks}],
                    )
                    bot_reply = get_response_text(response)
                    st.session_state[messages_key].append({
                        "role": "user",
                        "content": label,
                        "images": images_submitted,
                        "api_text": api_text,
                    })
                    st.session_state[messages_key].append({"role": "assistant", "content": bot_reply})
                    log_to_slack_and_gsheet(
                        st.session_state.student_name, st.session_state.student_grade, mode, "문제 사진 업로드 제출", bot_reply,
                        skip_telegram=True,
                    )
                    upsert_question_archive_entry(state_prefix, feature_label, messages_key)
                    persist_current_student()
                    st.rerun()
                except Exception as e:
                    show_friendly_error(e)

    elif st.session_state.get(crop_key):
        # ==========================================
        # ✂️ 수식 포커스 크롭: 전체 사진 안의 작은 손글씨 숫자(예: 3↔4)가 해상도 손실로
        # 오독되는 문제를 줄이기 위해, 전사 전에 수식 영역만 네모 박스로 잘라내게 한다.
        # ==========================================
        pending = st.session_state[crop_key]
        st.markdown("✂️ **손글씨 수식 영역만 네모 박스로 잘라주세요** (작게 쓴 숫자/기호일수록 더 정확하게 읽혀요!)")
        source_img = Image.open(io.BytesIO(pending["solution_bytes"]))
        source_img = ImageOps.exif_transpose(source_img)
        cropped_img = st_cropper(
            source_img,
            realtime_update=True,
            box_color="#3A449A",
            return_type="image",
            key=f"{state_prefix}_cropper",
        )
        st.image(cropped_img, caption="🔍 이 영역으로 판독할게요", width=320)

        crop_c1, crop_c2 = st.columns(2)
        with crop_c1:
            if st.button(
                "이 영역으로 판독 시작", icon=":material/check:", use_container_width=True, type="primary",
                key=f"{state_prefix}_crop_confirm_btn",
            ):
                crop_buf = io.BytesIO()
                cropped_img.convert("RGB").save(crop_buf, format="JPEG", quality=95)
                st.session_state.pop(crop_key, None)
                run_handwriting_ocr_stage(
                    crop_buf.getvalue(), pending["problem_bytes"], pending["problem_media_type"],
                    pending["images_submitted"], pending["label"], pending["api_text"], draft_key,
                    book_title=pending.get("book_title", ""), problem_code=pending.get("problem_code", ""),
                )
        with crop_c2:
            if st.button(
                "자르지 않고 전체 사진 그대로", icon=":material/fullscreen:", use_container_width=True,
                key=f"{state_prefix}_crop_skip_btn",
            ):
                st.session_state.pop(crop_key, None)
                run_handwriting_ocr_stage(
                    pending["solution_bytes"], pending["problem_bytes"], pending["problem_media_type"],
                    pending["images_submitted"], pending["label"], pending["api_text"], draft_key,
                    book_title=pending.get("book_title", ""), problem_code=pending.get("problem_code", ""),
                )

    elif st.session_state.get(draft_key):
        # ==========================================
        # 📝 수식 확인 및 원터치 수정(Quick-Edit): OCR이 끝났지만 아직 검증(2단계)
        # 전이다 - 3을 4로 오독하는 등의 OCR 실수가 그대로 검증 단계까지 흘러가면
        # 틀린 진단이 나오므로, 학생이 여기서 한 번 확인/수정하고 넘어가야 한다.
        # ==========================================
        draft = st.session_state[draft_key]
        badge_kind, badge_text = draft["ocr_badge"]
        if badge_kind == "success":
            st.success(badge_text)
        else:
            st.error(badge_text)
            st.caption("🤖 Vision AI로 대체 판독한 결과예요.")
        if draft.get("sanity_corrected"):
            st.info("🔧 문제 그림과 대조해서 오독된 숫자/기호를 자동으로 한 번 교정했어요.")

        st.markdown("**AI가 내 풀이를 이렇게 읽었어요! 잘못 읽힌 글자가 있다면 직접 수정한 뒤 첨삭을 시작하세요.**")
        edited_text = st.text_area(
            "📝 판독된 풀이 (수정 가능)",
            value=draft["edited_text"],
            key=ocr_edit_widget_key,
            height=200,
        )
        draft["edited_text"] = edited_text

        st.markdown("🔎 **실시간 미리보기**")
        preview_lines = _extract_latex_lines(edited_text)
        if preview_lines:
            for preview_line in preview_lines:
                st.latex(preview_line)
        else:
            st.caption("(미리볼 수식이 없어요 - 위 텍스트를 LaTeX 형식으로 적어주세요)")

        if st.button(
            f"이 수식으로 {get_branding()['tutor_name']} 첨삭 시작", icon=":material/auto_awesome:",
            use_container_width=True,
            type="primary",
            key=f"{state_prefix}_ocr_confirm_btn",
        ):
            try:
                # DB에 등록된 정석 해설이 있으면 그걸 '바이블'로 대조 검증하고, 없으면
                # verify_transcribed_solution()의 기본값(DEFAULT_REFERENCE_SOLUTION)으로
                # 조용히 전환된다.
                db_problem = get_problem_solution(draft.get("book_title", ""), draft.get("problem_code", ""))
                verify_kwargs = {}
                if db_problem:
                    verify_kwargs["reference_solution"] = format_reference_solution(db_problem)
                    st.caption(
                        f"📚 등록된 정석 해설({draft.get('book_title')} {draft.get('problem_code')})과 대조했어요."
                    )
                with st.spinner(f"{get_branding()['tutor_name']}의 풀이 첨삭 및 힌트를 분석 중입니다..."):
                    raw_diagnosis = verify_transcribed_solution(
                        edited_text, st.session_state.student_grade, **verify_kwargs
                    )
                diagnosis, hint, parsed_ok = parse_handwriting_diagnosis(raw_diagnosis)

                if not parsed_ok:
                    feedback_text = diagnosis or "(빈 응답)"
                else:
                    feedback_text = f"🔍 **진단 결과:** [[{diagnosis}]]" if "\n" not in diagnosis else f"🔍 **진단 결과:** {diagnosis}"
                    if hint:
                        feedback_text += f"\n\n💡 **{get_branding()['tutor_name']}의 역질문 힌트:** {hint}"
                bot_reply = f"📝 **판독된 풀이 과정**\n\n{edited_text}\n\n---\n\n{feedback_text}"

                # 최종 피드백(verify_transcribed_solution 결과)이 나온 직후, 선생님
                # 대시보드가 바로 훑어볼 수 있게 구조화된 로그(student_questions)를
                # 무조건 남긴다. 화면 표시(디버그 카드)는 log_student_question()이
                # st.session_state["last_save_status"]에 적어두고,
                # render_last_save_status_debug_card()가 다음 실행에서 그려준다.
                log_student_question(
                    draft.get("problem_code") or "", draft.get("solution_image_bytes"),
                    edited_text or "", feedback_text or "", book_title=draft.get("book_title") or "",
                )

                st.session_state[messages_key].append({
                    "role": "user",
                    "content": draft["label"],
                    "images": draft["images_submitted"],
                    "api_text": draft["api_text"],
                })
                st.session_state[messages_key].append({"role": "assistant", "content": bot_reply})
                if with_solution_uploader:
                    # 📒 오답노트 재료: 이 첨삭 결과를 '오답노트로 정리하기'에 쓴다 (features/wrong_notes.py)
                    remember_review_result(state_prefix, draft, edited_text, feedback_text)
                log_to_slack_and_gsheet(
                    st.session_state.student_name, st.session_state.student_grade, mode, "풀이 검토 사진 제출", bot_reply,
                    skip_telegram=True,
                )
                upsert_question_archive_entry(state_prefix, feature_label, messages_key)

                # 학생이 OCR 원문을 실제로 고쳤을 때만 학습 데이터로 남긴다.
                if edited_text.strip() != draft["original_text"].strip():
                    log_ocr_correction(
                        draft["original_text"], edited_text, draft["solution_image_bytes"],
                        st.session_state.get("kakao_id"),
                    )

                persist_current_student()
                st.session_state.pop(draft_key, None)
                st.session_state.pop(ocr_edit_widget_key, None)
                st.rerun()
            except Exception as e:
                show_friendly_error(e)

    # ==========================================
    # 대화 기록: 접속할 때마다 백지로 시작한다 (콴다처럼) - 지난 질문은 여기 안 쌓이고
    # question_archive에 저장되어 '📁 나의 오답노트' 팝업에서만 다시 볼 수 있다.
    # 길어진 현재 대화만 오래된 턴은 접어서 최근 1턴만 바로 보이게 한다.
    # ==========================================
    history = st.session_state[messages_key]
    # (빈 화면 안내는 위의 방식 선택 카드가 대신한다)
    older, recent = (history[:-2], history[-2:]) if len(history) > 2 else ([], history)
    if older:
        with st.expander("📝 이전 질문/기록 보기", expanded=False):
            for msg in older:
                _render_clinic_message(msg)
    for msg in recent:
        _render_clinic_message(msg)

    if with_solution_uploader:
        render_note_builder(state_prefix)  # 📒 오답노트로 정리하기

    # ==========================================
    # 🆘 학생 구출용 퀵 액션 버튼 (AI가 답변한 직후에만 노출)
    # ==========================================
    if len(history) > 1 and history[-1]["role"] == "assistant":
        st.markdown("👇 **어떻게 풀어야 할지 막막하다면 버튼을 눌러주세요!**")

        btn_col1, btn_col2, btn_col3 = st.columns(3)

        with btn_col1:
            if st.button("다음 힌트만 살짝", icon=":material/lightbulb:", use_container_width=True, key=f"{state_prefix}_hint_btn"):
                st.session_state[messages_key].append({"role": "user", "content": "다음 단계로 넘어가는 힌트만 살짝 알려줘."})
                st.rerun()

        with btn_col2:
            if st.button("80% 풀이 바로 보기", icon=":material/visibility:", use_container_width=True, key=f"{state_prefix}_80_btn"):
                st.session_state[messages_key].append({"role": "user", "content": "진짜 모르겠어. 날 괴롭히지 말고 풀이의 80%를 시원하게 바로 보여줘!"})
                st.rerun()

        with btn_col3:
            if st.button("유사문제 연습하기", icon=":material/edit_note:", use_container_width=True, key=f"{state_prefix}_similar_btn"):
                st.session_state[messages_key].append({"role": "user", "content": "이 개념을 쓰는 비슷한 다른 문제로 연습해보고 싶어."})
                st.rerun()

    # ==========================================
    # 💬 심플 대화 입력창 (카톡 스타일)
    # ==========================================
    # 입력창은 방식을 고른 뒤에만 보인다 - 첨삭은 사진을 올려 대화가 시작된 뒤,
    # 질문은 '글로' 고르거나 대화가 시작된 뒤.
    show_chat_input = bool(st.session_state[messages_key]) or (
        not with_solution_uploader and st.session_state.get(f"{state_prefix}_ask_mode") == "text"
    )
    if show_chat_input and (prompt := st.chat_input(f"{get_branding()['tutor_name']} 질문에 답하거나 궁금한 점을 적어주세요...", key=f"{state_prefix}_chat_input")):
        st.session_state[messages_key].append({"role": "user", "content": prompt})
        st.rerun()

    # ==========================================
    # 🤖 마지막 메시지가 학생 답변이면 AI 선생님 응답 생성
    # ==========================================
    if st.session_state[messages_key] and st.session_state[messages_key][-1]["role"] == "user":
        if not api_key:
            st.error("API 키가 설정되지 않았습니다.")
            return

        client = anthropic.Anthropic(api_key=api_key)

        # 대화 기록(저장/복원된 기록 포함)을 그대로 API 메시지로 변환한다.
        # 사진이 달린 턴은 최초 업로드 위젯이 아니라 messages에 저장해 둔
        # 이미지/지시문을 사용하므로, 새로고침 후 복원된 세션에서도 동일하게 동작한다.
        api_messages = []
        for msg in st.session_state[messages_key]:
            if msg.get("images"):
                blocks = [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": img.get("mime", "image/jpeg"),
                            "data": base64.b64encode(img["bytes"]).decode("utf-8"),
                        },
                    }
                    for img in msg["images"]
                ]
                blocks.append({"type": "text", "text": msg.get("api_text") or msg["content"]})
                api_messages.append({"role": msg["role"], "content": blocks})
            else:
                api_messages.append({"role": msg["role"], "content": msg["content"]})

        with st.chat_message("assistant"):
            with st.spinner("생각 중..."):
                try:
                    response = client.messages.create(
                        model=MODEL_NAME,
                        max_tokens=2000,
                        system=system_prompt,
                        messages=api_messages,
                    )
                    bot_reply = get_response_text(response)
                    render_assistant_content(bot_reply)
                    st.session_state[messages_key].append({"role": "assistant", "content": bot_reply})
                    last_student_text = st.session_state[messages_key][-2]["content"]
                    log_to_slack_and_gsheet(
                        st.session_state.student_name, st.session_state.student_grade, mode,
                        last_student_text, bot_reply,
                    )
                    upsert_question_archive_entry(state_prefix, feature_label, messages_key)

                    # '❓ 질문 클리닉'의 텍스트 답변도 '🔍 오답 첨삭'과 동일한
                    # student_questions 파이프라인에 남긴다 - 이미지가 없는 질문이므로
                    # image_bytes=None(Storage 업로드 생략), problem_code="일반질문"으로
                    # 구분한다. 오답 첨삭의 후속 힌트 대화(이 코드를 같이 쓴다)는 첨삭
                    # 시작 시점에 이미 한 번 기록되므로 여기서는 중복 기록하지 않는다.
                    if not with_solution_uploader:
                        log_student_question("일반질문", None, last_student_text, bot_reply)

                    persist_current_student()
                    st.rerun()
                except Exception as e:
                    show_friendly_error(e)


def render_question_clinic_tab():
    render_clinic_style_tab(
        feature_label="❓ 질문 클리닉",
        title="PROOV 질문",
        header_icon="help",
        mode="❓ 질문 클리닉 (스스로 풀어보기)",
        state_prefix="clinic",
        with_solution_uploader=False,
        caption_text="사진이나 글로 물어보면, 정답 대신 스스로 답을 찾아갈 수 있게 차근차근 질문해 줄게!",
    )


def render_mistake_review_tab():
    render_clinic_style_tab(
        feature_label="🔍 오답 첨삭",
        title="PROOV 첨삭",
        header_icon="fact_check",
        mode="🔍 오답 첨삭 (문제 + 연습장)",
        state_prefix="review",
        with_solution_uploader=True,
        caption_text="풀이 사진을 올리면, 어느 줄에서 실수가 났는지 콕 짚어줄게!",
    )
