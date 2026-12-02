"""✏️ 내 풀이로 자체 해설 만들기 (총괄 관리자 전용).

선생님이 글로 길게 쓰지 않아도 되게:
  1) 문제 사진 + 내 풀이(손글씨 사진 또는 태블릿 펜)를 올리면
  2) 풀이를 줄별로 읽고(Mathpix), AI가 '내 풀이 흐름 그대로' 단계·설명·함정·힌트 질문으로 정리하고
  3) 선생님은 표에서 고칠 곳만 고친 뒤 '검수 완료'를 누르면 해설 DB에 자체 해설로 저장된다.

AI는 선생님 풀이의 수학을 바꾸지 않고 말로 풀어 쓰기만 한다. 출판사 해설은 쓰지 않는다.
"""
import base64
import json
import re

import anthropic
import streamlit as st

from core.config import MODEL_NAME, api_key
from core.ui import get_response_text, show_friendly_error
from features.handwriting import (
    _extract_latex_lines, _stitch_pen_rows_jpeg, preprocess_handwriting_photo, transcribe_handwriting,
)
from utils.math_ocr import recognize_handwriting_latex, recognize_strokes_latex
from utils.pen_canvas import pen_canvas
from utils.solution_db import get_problem_solution, save_problem_solution

STATE = "own_sol"  # session_state 키 접두어


def _load_teacher_notes():
    try:
        with open("custom_notes.txt", "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


OWN_SOLUTION_SYSTEM_PROMPT = (
    "너는 수학 선생님의 손풀이를 '해설 DB'용으로 정리하는 조교다.\n"
    "입력: 문제 사진 + 선생님 풀이 사진 + 그 풀이를 글자로 읽은 줄별 LaTeX(손글씨라 오독이 있을 수 있음).\n"
    "선생님 풀이에는 벤 다이어그램·그래프·표 같은 그림이 있을 수 있다. 글자로 읽은 줄에는 그림이 빠져 있으니, "
    "풀이 사진을 직접 보고 그림으로 푼 과정(예: 벤 다이어그램의 각 영역에 원소를 채운 순서)도 단계에 넣어라.\n"
    "문제 사진에 문제가 여러 개 있으면, 선생님이 알려준 문제 번호이거나 선생님 풀이와 맞는 문제 '하나만' 다룬다.\n\n"
    "★ 절대 규칙\n"
    "1. 선생님 풀이의 흐름과 방법을 그대로 따른다. 다른 풀이법으로 바꾸거나 단계를 새로 지어내지 마라.\n"
    "2. 손글씨 오독이 분명한 곳(예: 앞뒤 식과 맞지 않는 숫자)만 문제와 앞뒤 맥락으로 바로잡고, "
    "바로잡은 곳은 notes에 적어라.\n"
    "3. 출판사 해설이나 다른 자료의 문장을 쓰지 마라. 설명은 선생님 말투(아래 노하우 참고)로 새로 쓴다.\n"
    "4. 단계는 선생님 풀이를 의미 있는 덩어리로 묶어 2~6개로 만든다. 각 단계 content에는 그 단계의 핵심 식을 "
    "$...$로 넣고, 학생에게 말하듯 1~2문장으로 왜 그렇게 하는지 설명한다.\n"
    "5. pitfalls: 이 문제에서 학생이 실제로 자주 틀릴 만한 지점 2~4개를 짧게.\n"
    "6. hint_questions: 학생이 막혔을 때 단계마다 던질 소크라테스식 질문 (정답을 말하지 않음).\n\n"
    "결과는 반드시 save_solution 도구로 제출하라. 설명은 간결하게: 단계 content는 2문장 이내."
)

# JSON을 글로 쓰게 하면 수식의 역슬래시(\frac 등)나 길이 초과로 형식이 깨지기 쉬워서,
# 도구(tool) 입력으로 받는다 - API가 형식을 보장해 준다.
SAVE_SOLUTION_TOOL = {
    "name": "save_solution",
    "description": "선생님 풀이를 정리한 해설 DB 항목을 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "reference_steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "step": {"type": "integer"},
                        "title": {"type": "string", "description": "짧은 단계 제목"},
                        "content": {"type": "string", "description": "학생에게 말하듯 설명 + $핵심식$"},
                    },
                    "required": ["step", "title", "content"],
                },
            },
            "pitfalls": {"type": "array", "items": {"type": "string"}},
            "hint_questions": {"type": "array", "items": {"type": "string"}},
            "notes": {"type": "string", "description": "오독을 바로잡은 곳 등 선생님께 알릴 점, 없으면 빈 문자열"},
        },
        "required": ["reference_steps", "pitfalls", "hint_questions", "notes"],
    },
}


def structure_own_solution(problem_bytes, problem_mime, solution_lines, chapter_name="", problem_code="",
                           solution_bytes=None, solution_mime=None):
    notes = _load_teacher_notes()
    system = OWN_SOLUTION_SYSTEM_PROMPT + (f"\n\n[선생님 풀이 노하우·말투 참고]\n{notes}" if notes else "")
    content = []
    if problem_bytes:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": problem_mime or "image/jpeg",
            "data": base64.b64encode(problem_bytes).decode("utf-8"),
        }})
    if solution_bytes:  # 그림 풀이(벤 다이어그램 등)를 AI가 직접 보도록 풀이 사진도 함께 보낸다
        content.append({"type": "text", "text": "[선생님 풀이 사진]"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": solution_mime or "image/jpeg",
            "data": base64.b64encode(solution_bytes).decode("utf-8"),
        }})
    lines_text = "\n".join(f"{i}. {line}" for i, line in enumerate(solution_lines, start=1)) or "(글자로 읽힌 줄 없음 - 사진을 보고 정리)"
    content.append({"type": "text", "text": (
        f"[문제 번호] {problem_code or '(미입력)'}\n[단원] {chapter_name or '(미입력)'}\n"
        f"[선생님 풀이 (줄별)]\n{lines_text}\n\n"
        "위 규칙대로 정리해서 save_solution 도구로 제출해줘."
    )})
    client = anthropic.Anthropic(api_key=api_key)
    # 일부 최신 모델은 특정 도구를 강제하는 tool_choice("tool"/"any")를 지원하지 않는다(400 오류).
    # 그래서 기본값(auto)으로 두고 프롬프트로 도구 사용을 요청한 뒤, 도구 대신 글로 답하면
    # 한 번 더 "도구로 제출해"라고 되묻는다.
    messages = [{"role": "user", "content": content}]
    data = None
    for _attempt in range(2):
        response = client.messages.create(
            model=MODEL_NAME, max_tokens=4000, system=system,
            tools=[SAVE_SOLUTION_TOOL], messages=messages,
        )
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise ValueError("AI 답이 너무 길어서 잘렸어요. 문제 사진에 문제 하나만 보이게 잘라서 다시 시도해 주세요.")
        tool_block = next((b for b in response.content if getattr(b, "type", "") == "tool_use"), None)
        if tool_block is not None:
            data = dict(tool_block.input)
            break
        raw = get_response_text(response).strip()
        try:  # 도구 대신 글(JSON)로 답한 경우
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
            data = json.loads(cleaned[cleaned.index("{"): cleaned.rindex("}") + 1])
            break
        except Exception:
            messages = messages + [
                {"role": "assistant", "content": raw or "(빈 답)"},
                {"role": "user", "content": "정리한 내용을 반드시 save_solution 도구로 제출해줘."},
            ]
    if data is None:
        raise ValueError("AI가 정리 결과를 형식에 맞게 주지 않았어요. 잠시 후 다시 시도해 주세요.")
    data.setdefault("reference_steps", [])
    data.setdefault("pitfalls", [])
    data.setdefault("hint_questions", [])
    data.setdefault("notes", "")
    return data


def _read_photo_lines(image_bytes):
    """손글씨 풀이 사진 → 줄별 LaTeX. Mathpix 우선, 안 되면 Vision."""
    pre = preprocess_handwriting_photo(image_bytes)
    ok, result, _err = recognize_handwriting_latex(pre)
    if ok:
        text = result.get("text") or "\n".join(result.get("latex_items", []))
    else:
        text = transcribe_handwriting(pre, "image/jpeg")
    return _extract_latex_lines(text)


def _read_pen_lines(rows):
    """펜 칸들 → 줄별 LaTeX. 칸마다 Mathpix 획 인식, 안 되면 그 칸 이미지만 Vision."""
    lines = []
    for row in rows:
        ok, result, _err = recognize_strokes_latex(row.get("strokes") or [])
        if ok:
            lines.append(result["latex"])
        else:
            fallback = transcribe_handwriting(base64.b64decode(row["png"]), "image/png")
            lines.append(" ".join(_extract_latex_lines(fallback)) or fallback.strip())
    return [line for line in lines if line.strip()]


def _reset():
    for k in list(st.session_state.keys()):
        if k.startswith(f"{STATE}_"):
            st.session_state.pop(k, None)


def render_own_solution_maker():
    st.caption(
        "글로 쓰지 않아도 돼요. **문제 사진**과 **내 풀이**(손글씨 사진 또는 태블릿 펜)만 주면, "
        "AI가 내 풀이 흐름 그대로 단계·설명·함정·힌트 질문으로 정리해요. 고칠 곳만 고치고 "
        "**검수 완료**를 누르면 자체 해설로 저장돼요."
    )
    draft = st.session_state.get(f"{STATE}_draft")

    # '🧩 해설이 필요한 문제'에서 '만들기'를 눌렀으면 교재명/번호를 채워 둔다 (위젯 생성 전에).
    prefill = st.session_state.pop(f"{STATE}_prefill", None)
    if prefill:
        st.session_state[f"{STATE}_book"] = prefill.get("book", "")
        st.session_state[f"{STATE}_code"] = prefill.get("code", "")
        st.session_state.pop(f"{STATE}_draft", None)
        draft = None
        st.info(f"🧩 {prefill.get('book') or '(교재명 입력 필요)'} {prefill.get('code')} 해설을 만들어요. "
                "문제 사진과 내 풀이를 올려 주세요.")

    c1, c2, c3 = st.columns(3)
    book = c1.text_input("교재명", key=f"{STATE}_book", placeholder="예: 쎈 중3-2")
    code = c2.text_input("문제 번호", key=f"{STATE}_code", placeholder="예: 0353")
    chapter = c3.text_input("단원명", key=f"{STATE}_chapter", placeholder="예: 원과 직선")

    existing = get_problem_solution(book, code) if book.strip() and code.strip() else None
    if existing:
        label = "자체 해설(검수 완료)" if existing.get("source") == "teacher_own" and existing.get("reviewed") \
            else "기존 해설 (출판사 해설 기반일 수 있음)"
        st.info(f"이 문제는 이미 **{label}**이 등록돼 있어요. 저장하면 내 풀이로 바뀌어요.")

    if not draft:
        problem_file = st.file_uploader("1️⃣ 문제 사진", type=["jpg", "jpeg", "png"], key=f"{STATE}_prob")
        if problem_file:
            st.image(problem_file, width=360)
        # st.radio는 앱 CSS에서 하단 탭바로 꾸며져 있어서(core/ui.py) 여기서는 선택 상자를 쓴다.
        method = st.selectbox(
            "2️⃣ 내 풀이를 어떻게 줄까요?", ["📷 손글씨 풀이 사진", "✏️ 태블릿에 펜으로 풀기"],
            key=f"{STATE}_method",
        )
        solution_lines = None
        solution_img = None
        if method.startswith("📷"):
            sol_file = st.file_uploader(
                "내 손글씨 풀이 사진 (단계별 풀이 노트 그대로 찍어도 돼요)",
                type=["jpg", "jpeg", "png"], key=f"{STATE}_sol",
            )
            if sol_file and st.button("해설 초안 만들기", icon=":material/auto_awesome:", type="primary", key=f"{STATE}_go_photo"):
                with st.spinner("내 풀이를 읽는 중..."):
                    solution_img = (preprocess_handwriting_photo(sol_file.getvalue()), "image/jpeg")
                    solution_lines = _read_photo_lines(sol_file.getvalue())
        else:
            st.caption("한 칸에 한 줄씩 풀어 주세요.")
            result = pen_canvas(rows=8, key=f"{STATE}_pen")
            if result and result.get("rows") and result.get("submittedAt") != st.session_state.get(f"{STATE}_pen_done"):
                st.session_state[f"{STATE}_pen_done"] = result["submittedAt"]
                with st.spinner("내 풀이를 읽는 중..."):
                    solution_img = (_stitch_pen_rows_jpeg(result["rows"]), "image/jpeg")
                    solution_lines = _read_pen_lines(result["rows"])

        if solution_lines is not None:
            if not (book.strip() and code.strip()):
                st.warning("교재명과 문제 번호를 먼저 적어 주세요.")
            elif not solution_lines and not (solution_img and solution_img[0]):
                st.error("풀이를 읽지 못했어요. 더 선명한 사진으로 다시 해 주세요.")
            elif not api_key:
                st.error("AI 연결 설정(ANTHROPIC_API_KEY)이 없어요.")
            else:
                try:
                    with st.spinner("내 풀이 흐름 그대로 해설 초안을 만드는 중..."):
                        data = structure_own_solution(
                            problem_file.getvalue() if problem_file else None,
                            problem_file.type if problem_file else None,
                            solution_lines, chapter, code,
                            solution_bytes=solution_img[0] if solution_img else None,
                            solution_mime=solution_img[1] if solution_img else None,
                        )
                    data["solution_lines"] = solution_lines
                    st.session_state[f"{STATE}_draft"] = data
                    st.rerun()
                except ValueError as e:
                    st.error(f"😥 {e}")
                except Exception as e:
                    show_friendly_error(e, "😥 해설 초안을 만들지 못했어요. 다시 시도해 주세요.")
        return

    # ---------- 검수 화면 ----------
    st.markdown("##### 3️⃣ 검수: 고칠 곳만 고치고 '검수 완료'")
    with st.expander("AI가 읽은 내 풀이 (줄별)"):
        for i, line in enumerate(draft.get("solution_lines", []), start=1):
            st.markdown(f"{i}. ${line}$")
    if draft.get("notes"):
        st.warning(f"🔎 AI 메모: {draft['notes']}")

    steps = st.data_editor(
        [{"단계": s.get("step", i + 1), "제목": s.get("title", ""), "설명": s.get("content", "")}
         for i, s in enumerate(draft.get("reference_steps", []))] or [{"단계": 1, "제목": "", "설명": ""}],
        num_rows="dynamic", use_container_width=True, key=f"{STATE}_steps_editor",
        column_config={"설명": st.column_config.TextColumn(width="large")},
    )
    pitfalls = st.data_editor(
        [{"자주 틀리는 함정": p} for p in draft.get("pitfalls", [])] or [{"자주 틀리는 함정": ""}],
        num_rows="dynamic", use_container_width=True, key=f"{STATE}_pitfalls_editor",
    )
    hints = st.data_editor(
        [{"막혔을 때 던질 질문": q} for q in draft.get("hint_questions", [])] or [{"막혔을 때 던질 질문": ""}],
        num_rows="dynamic", use_container_width=True, key=f"{STATE}_hints_editor",
    )

    with st.expander("👀 학생에게 보일 모습 미리보기", expanded=True):
        for row in steps:
            if (row.get("설명") or "").strip():
                st.markdown(f"**{row.get('단계')}단계 · {row.get('제목') or ''}**  \n{row.get('설명')}")

    b1, b2 = st.columns([2, 1])
    if b1.button("검수 완료 · 자체 해설로 저장", icon=":material/check:", type="primary", use_container_width=True, key=f"{STATE}_save"):
        reference_steps = [
            {"step": i + 1, "title": (r.get("제목") or "").strip(), "content": (r.get("설명") or "").strip()}
            for i, r in enumerate(row for row in steps if (row.get("설명") or "").strip())
        ]
        pitfall_list = [(r.get("자주 틀리는 함정") or "").strip() for r in pitfalls if (r.get("자주 틀리는 함정") or "").strip()]
        hint_list = [(r.get("막혔을 때 던질 질문") or "").strip() for r in hints if (r.get("막혔을 때 던질 질문") or "").strip()]
        if not (book.strip() and code.strip()):
            st.warning("교재명과 문제 번호를 적어 주세요.")
        elif not reference_steps:
            st.warning("단계가 하나도 없어요.")
        else:
            # 힌트 질문은 기존 첨삭 검증이 읽는 pitfalls 목록 뒤에 '힌트 질문:'으로 붙여 함께 쓴다.
            all_pitfalls = pitfall_list + [f"힌트 질문: {q}" for q in hint_list]
            ok, err = save_problem_solution(
                book, code, chapter, reference_steps, all_pitfalls, source="teacher_own", reviewed=True
            )
            if ok:
                st.success(f"✅ {book} {code} 자체 해설을 저장했어요! 이제 이 문제 첨삭은 내 풀이를 기준으로 해요.")
                st.session_state.pop(f"{STATE}_draft", None)
            else:
                st.error(f"😥 저장하지 못했어요: {err}")
    if b2.button("처음부터 다시", icon=":material/restart_alt:", use_container_width=True, key=f"{STATE}_reset"):
        _reset()
        st.rerun()
