"""🗣️ 설명 미션 - 설명하기 훈련 (개념 PASS를 대체).

학생: 오늘의 설명 미션(반별) → Lv1 빈칸 채우기 → Lv2 설명 순서 맞추기 → Lv3 내 말로 설명하기
      → 채점 기준표(개념·순서·용어)로 점수 + "이 문장만 넣으면 만점" → 통과하면 하원 허가증.
선생님: 문제 사진(+자체 해설)으로 훈련 세트를 AI가 만들고, 확인·수정해서 반에 낸다. 반 현황 확인.

훈련 세트(pack) 구조 (explain_missions.pack):
    title, problem_text, answer, question, starters[], model_explanation, pass_score,
    blanks[{sentence(___ 포함), answer, options[]}], order_steps[] (바른 순서),
    rubric[{name, max, look_for}]
"""
import base64
import html
import json
import random
import re

import anthropic
import streamlit as st
from core.unit_rules import method_notes_block
from utils.stt import is_stt_available, transcribe

from core.academy import student_academy_id
from core.branding import get_branding, josa
from core.config import MODEL_NAME, api_key, get_today_kst_label
from core.data import persist_current_student
from core.explain_db import insert_attempt, list_attempts_for_mission, load_mission_for, today_kst_iso
from core.ui import get_response_text, render_info_card, render_login_required_gate, render_page_header, show_friendly_error

FEATURE_NAME = "PROOV 설명 미션"
DEFAULT_RUBRIC = [
    {"name": "개념 정확성", "max": 3, "look_for": "핵심 개념·성질을 바르게 썼는지"},
    {"name": "논리적인 순서", "max": 3, "look_for": "왜 그런지 이유가 순서대로 이어지는지"},
    {"name": "수학 용어", "max": 2, "look_for": "정확한 수학 용어·기호를 썼는지"},
]


# ==========================================
# 🤖 AI: 훈련 세트 만들기 / 설명 채점
# ==========================================
PACK_TOOL = {
    "name": "save_explain_pack",
    "description": "설명하기 훈련 세트를 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "단원·주제를 짧게 (예: 집합의 연산)"},
            "problem_text": {"type": "string", "description": "문제 원문 그대로, 수식은 $...$ (선택지 포함)"},
            "answer": {"type": "string", "description": "최종 답 (예: 19, ②)"},
            "question": {"type": "string", "description": "Lv3에서 학생에게 던질 질문. '왜 ~인지 친구에게 설명해 보세요' 꼴"},
            "blanks": {
                "type": "array", "minItems": 4, "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "sentence": {"type": "string", "description": "모범 설명 속 문장, 핵심 용어 자리에 ___ 한 개"},
                        "answer": {"type": "string", "description": "___에 들어갈 핵심 용어 (짧게)"},
                        "options": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 4,
                                    "description": "answer를 포함한 보기, 헷갈리는 오답 포함"},
                    },
                    "required": ["sentence", "answer", "options"],
                },
            },
            "order_steps": {
                "type": "array", "minItems": 4, "maxItems": 5, "items": {"type": "string"},
                "description": "설명 문장들을 바른 순서대로. 한 문장씩 짧게",
            },
            "starters": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 3,
                         "description": "막힐 때 시작 문장 틀 (예: 먼저 ~를 찾으면)"},
            "rubric": {
                "type": "array", "minItems": 3, "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "max": {"type": "integer"},
                        "look_for": {"type": "string", "description": "이 문제에서 이 기준으로 꼭 봐야 할 것"},
                    },
                    "required": ["name", "max", "look_for"],
                },
            },
            "model_explanation": {"type": "string", "description": "선생님 말투의 모범 설명 (3~5문장)"},
        },
        "required": ["title", "problem_text", "answer", "question", "blanks", "order_steps", "starters",
                     "rubric", "model_explanation"],
    },
}

PACK_SYSTEM_PROMPT = """너는 학원 수학 선생님을 돕는 조교야. 학생이 '왜 그런지 말로 설명하는 힘'을 기르도록
서술형·구술형 수행평가 대비 '설명하기 훈련 세트'를 만든다.

- problem_text: 사진 속 문제를 빠짐없이 그대로 옮겨라 (수식은 $...$, 선택지 포함). 사진이 없으면 해설을 보고 문제를 복원하지 말고 해설 속 정보로 짧게 요약해라.
- 선생님 자체 해설이 있으면 그 풀이 흐름과 말투를 그대로 따른다. 없으면 교과서 표준 풀이로.
- blanks: 모범 설명에서 '이걸 모르면 설명이 안 되는' 핵심 용어 4개를 빈칸으로. 보기의 오답은 학생들이 실제로 헷갈리는 것으로.
- order_steps: 모범 설명을 4~5문장으로 쪼개 바른 순서대로. 문장만 봐도 순서를 추론할 수 있게(앞 문장의 결과를 다음 문장이 쓰도록).
- rubric: 반드시 '개념 정확성'(3점), '논리적인 순서'(3점), '수학 용어'(2점) 세 기준, 합계 8점. look_for에는 이 문제에서 각 기준으로 꼭 확인할 구체적인 내용을 써라.
- 중·고등학생이 읽는다. 짧고 쉬운 문장으로."""

GRADE_TOOL = {
    "name": "grade_explanation",
    "description": "학생 설명의 채점 결과를 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "scores": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "score": {"type": "integer"},
                        "max": {"type": "integer"},
                        "comment": {"type": "string", "description": "학생 말을 짚어서 1~2문장. 잘한 점 또는 빠진 이유"},
                    },
                    "required": ["name", "score", "max", "comment"],
                },
            },
            "headline": {"type": "string", "description": "한 줄 총평 (예: 거의 다 왔어!)"},
            "missing_sentence": {"type": "string", "description": "학생 설명에 이 한두 문장만 더하면 만점이 되는 문장. 만점이면 빈 문자열"},
            "missing_point": {"type": "string", "description": "선생님용: 빠진 핵심을 10자 안팎으로 (예: 왜 나머지가 B인지). 없으면 빈 문자열"},
        },
        "required": ["scores", "headline", "missing_sentence", "missing_point"],
    },
}

GRADE_SYSTEM_PROMPT = """너는 서술형·구술형 수행평가 채점자이자, 학생 편인 학원 선생님이야.
학생이 말이나 글로 한 '설명'을 채점 기준표대로 채점한다.

- 답만 맞고 이유가 없으면 '논리적인 순서'는 낮게. 말로 한 설명이라 문장이 매끄럽지 않은 건 감점하지 마라.
- 기준마다 0~max 정수. 학생이 실제로 한 말을 짚어서 comment를 써라 (따옴표로 학생 표현 인용 가능).
- missing_sentence는 학생 말투를 살려서, 학생 설명 뒤에 붙이기만 하면 되는 문장으로.
- 학생은 중·고등학생. 반말로 다정하게, 짧게."""


def _image_block(image_bytes, mime):
    return {"type": "image", "source": {
        "type": "base64", "media_type": mime or "image/jpeg",
        "data": base64.b64encode(image_bytes).decode("utf-8"),
    }}


def _call_tool(system, content, tool, max_tokens):
    """도구로 답을 받는다. 새 모델은 tool_choice 강제를 거부해서, 안 쓰고 한 번 재시도한다."""
    client = anthropic.Anthropic(api_key=api_key)
    messages = [{"role": "user", "content": content}]
    for _ in range(2):
        response = client.messages.create(
            model=MODEL_NAME, max_tokens=max_tokens, system=system, tools=[tool], messages=messages,
        )
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise ValueError("AI 답이 너무 길어서 잘렸어요. 사진에 문제 하나만 보이게 잘라서 다시 시도해 주세요.")
        block = next((b for b in response.content if getattr(b, "type", "") == "tool_use"), None)
        if block is not None:
            return dict(block.input)
        raw = get_response_text(response).strip()
        try:
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
            return json.loads(cleaned[cleaned.index("{"): cleaned.rindex("}") + 1])
        except Exception:
            messages = messages + [
                {"role": "assistant", "content": raw or "(빈 답)"},
                {"role": "user", "content": f"{tool['name']} 도구로 제출해줘."},
            ]
    raise ValueError("AI가 정해진 형식으로 답하지 않았어요. 한 번 더 시도해 주세요.")


def normalize_pack(data):
    """AI 결과/선생님 수정본을 화면이 믿고 쓸 수 있는 모양으로 정리한다."""
    pack = dict(data or {})
    blanks = []
    for b in pack.get("blanks") or []:
        sentence = str(b.get("sentence", "")).strip()
        answer = str(b.get("answer", "")).strip()
        options = [str(o).strip() for o in (b.get("options") or []) if str(o).strip()]
        if not sentence or not answer:
            continue
        if "___" not in sentence:
            sentence = sentence.replace(answer, "___", 1) if answer in sentence else sentence + " (___)"
        if answer not in options:
            options = [answer] + options
        blanks.append({"sentence": sentence, "answer": answer, "options": options[:4]})
    pack["blanks"] = blanks
    pack["order_steps"] = [str(s).strip() for s in (pack.get("order_steps") or []) if str(s).strip()]
    rubric = []
    for r in pack.get("rubric") or []:
        try:
            mx = max(1, int(r.get("max", 0)))
        except (TypeError, ValueError):
            continue
        if str(r.get("name", "")).strip():
            rubric.append({"name": str(r["name"]).strip(), "max": mx, "look_for": str(r.get("look_for", "")).strip()})
    pack["rubric"] = rubric or [dict(r) for r in DEFAULT_RUBRIC]
    total = sum(r["max"] for r in pack["rubric"])
    try:
        pass_score = int(pack.get("pass_score") or 0)
    except (TypeError, ValueError):
        pass_score = 0
    pack["pass_score"] = pass_score if 0 < pass_score <= total else max(1, total - 2)
    pack["starters"] = [str(s).strip() for s in (pack.get("starters") or []) if str(s).strip()] or [
        "먼저 ~를 찾으면", "왜냐하면 ~이기 때문에", "그래서 ~가 된다"]
    for key in ("title", "problem_text", "answer", "question", "model_explanation"):
        pack[key] = str(pack.get(key) or "").strip()
    if not pack["question"]:
        pack["question"] = "이 문제의 답이 왜 그렇게 나오는지 친구에게 설명해 보세요."
    return pack


def generate_explain_pack(problem_bytes=None, problem_mime=None, solution_row=None, teacher_note=""):
    content = []
    if problem_bytes:
        content.append({"type": "text", "text": "[문제 사진]"})
        content.append(_image_block(problem_bytes, problem_mime))
    if solution_row:
        steps = solution_row.get("reference_steps") or []
        steps_text = "\n".join(
            f"{s.get('step', i)}. {s.get('title', '')}: {s.get('content', '')}" for i, s in enumerate(steps, start=1)
        )
        pitfalls = "\n".join(f"- {p}" for p in (solution_row.get("pitfalls") or []))
        content.append({"type": "text", "text": (
            f"[선생님 자체 해설] {solution_row.get('book_title', '')} {solution_row.get('problem_code', '')} "
            f"({solution_row.get('chapter_name', '')})\n{steps_text}\n[자주 하는 실수]\n{pitfalls}"
        )})
    if teacher_note.strip():
        content.append({"type": "text", "text": f"[선생님 메모] {teacher_note.strip()}"})
    content.append({"type": "text", "text": "이 문제로 설명하기 훈련 세트를 만들어 save_explain_pack 도구로 제출해줘."})
    system = PACK_SYSTEM_PROMPT + method_notes_block(for_teacher=True)
    return normalize_pack(_call_tool(system, content, PACK_TOOL, max_tokens=4000))


def grade_explanation(pack, explanation):
    rubric_text = "\n".join(f"- {r['name']} ({r['max']}점): {r['look_for']}" for r in pack["rubric"])
    content = [{"type": "text", "text": (
        f"[문제]\n{pack['problem_text']}\n\n[정답] {pack['answer']}\n\n[질문] {pack['question']}\n\n"
        f"[선생님 모범 설명]\n{pack['model_explanation']}\n\n[채점 기준표]\n{rubric_text}\n\n"
        f"[학생 설명]\n{explanation.strip()}\n\ngrade_explanation 도구로 채점 결과를 제출해줘."
    )}]
    data = _call_tool(
        GRADE_SYSTEM_PROMPT + f"\n\n선생님 이름: {get_branding()['tutor_name']}" + method_notes_block(),
        content, GRADE_TOOL, max_tokens=1500
    )
    # 기준표와 이름/만점을 맞춰서 점수를 정리한다 (AI가 기준을 빼먹거나 만점을 바꿔도 안전하게)
    by_name = {str(s.get("name", "")).strip(): s for s in data.get("scores") or []}
    scores = []
    for i, r in enumerate(pack["rubric"]):
        s = by_name.get(r["name"]) or ((data.get("scores") or [])[i] if i < len(data.get("scores") or []) else {})
        try:
            sc = int(s.get("score", 0))
        except (TypeError, ValueError):
            sc = 0
        scores.append({"name": r["name"], "max": r["max"], "score": max(0, min(r["max"], sc)),
                       "comment": str(s.get("comment", "")).strip()})
    total = sum(s["score"] for s in scores)
    max_total = sum(s["max"] for s in scores)
    return {
        "scores": scores, "total": total, "max": max_total,
        "headline": str(data.get("headline", "")).strip(),
        "missing_sentence": "" if total >= max_total else str(data.get("missing_sentence", "")).strip(),
        "missing_point": str(data.get("missing_point", "")).strip(),
        "passed": total >= pack["pass_score"],
    }


# ==========================================
# 🎓 반 고르기 (개념 PASS에서 옮김 - 반 이름은 학원 설정의 pass_grades)
# ==========================================
def render_class_picker(key_suffix, button_label="선택 완료"):
    """반을 고르고 바로 세션+DB에 저장한다. 저장했으면 True."""
    chosen = st.selectbox("반 선택", get_branding()["pass_grades"], key=f"grade_picker_{key_suffix}")
    if st.button(button_label, icon=":material/check:", key=f"grade_picker_btn_{key_suffix}",
                 use_container_width=True, type="primary"):
        st.session_state.pass_grade = chosen
        persist_current_student()
        return True
    return False


# ==========================================
# 🧑‍🎓 학생 화면
# ==========================================
def _state(mission):
    """미션별 진행 상태 (미션이 바뀌면 새로 시작)."""
    ex = st.session_state.get("explain")
    if not ex or ex.get("mid") != mission["id"]:
        rng = random.Random(str(mission["id"]))
        n = len(mission["pack"]["order_steps"])
        pool = list(range(n))
        while n > 1 and pool == sorted(pool):
            rng.shuffle(pool)
        ex = {"mid": mission["id"], "view": "home", "lv1": False, "lv2": False, "passed": False,
              "best": None, "result": None, "stack": [], "pool": pool, "lv1_checked": None,
              "lv2_feedback": None, "loaded": False}
        st.session_state.explain = ex
    if not ex["loaded"]:
        # 새로고침해도 오늘 한 단계/통과 여부가 이어지게 DB 기록으로 복원한다
        for a in list_attempts_for_mission(mission["id"]):
            if a.get("kakao_id") != st.session_state.get("kakao_id"):
                continue
            lv = a.get("level")
            if lv == 1 and a.get("passed"):
                ex["lv1"] = True
            elif lv == 2 and a.get("passed"):
                ex["lv2"] = True
            elif lv == 3:
                ex["lv1"] = ex["lv2"] = True
                if a.get("score") is not None and (ex["best"] is None or a["score"] > ex["best"]):
                    ex["best"] = a["score"]
                if (a.get("detail") or {}).get("finished") and a.get("passed"):
                    ex["passed"] = True
        ex["loaded"] = True
    return ex


def _go(view):
    st.session_state.explain["view"] = view
    st.rerun()


def _back_button(key):
    if st.button("미션으로", icon=":material/arrow_back:", type="tertiary", key=key):
        _go("home")


def _render_problem(pack, compact=False):
    with st.container(border=True):
        st.caption(pack.get("title") or "오늘의 문제")
        st.markdown(pack["problem_text"] or "(문제 내용 없음)")


def _render_pass_permit(pack, score, max_score):
    st.markdown(
        f"""
        <div class="explain-permit">
            <div class="explain-permit-kicker">PROOV · {html.escape(get_branding()['academy_name'])} 하원 허가증</div>
            <div class="explain-permit-title">설명 미션 통과!</div>
            <div class="explain-permit-row"><span>미션</span><b>{html.escape(pack.get('title') or '')}</b></div>
            <div class="explain-permit-row"><span>점수</span><b>{score} / {max_score}</b></div>
            <div class="explain-permit-row"><span>날짜</span><b>{html.escape(get_today_kst_label())}</b></div>
            <div class="explain-permit-foot">선생님께 이 화면을 보여주고 하원하세요!</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _level_status(done, current):
    if done:
        return "완료했어요"
    return "지금 할 차례" if current else "앞 단계를 끝내면 열려요"


def _render_home(mission, ex):
    pack = mission["pack"]
    max_score = sum(r["max"] for r in pack["rubric"])
    if ex["passed"]:
        _render_pass_permit(pack, ex["best"] if ex["best"] is not None else pack["pass_score"], max_score)

    render_info_card(
        "flag", f"{mission['class_name']} · 오늘의 설명 미션", pack.get("title") or "설명 미션",
        text="답만 맞히는 게 아니라, 왜 그런지 말로 설명할 수 있으면 통과예요.", highlight=True,
    )
    _render_problem(pack)

    st.markdown("##### 3단계로 설명 실력 올리기")
    n_blanks = len(pack["blanks"])
    if st.button(
        f"**Lv1 빈칸 채우기**  \n핵심 용어 {n_blanks}개 · {_level_status(ex['lv1'], not ex['lv1'])}",
        icon=":material/check_circle:" if ex["lv1"] else ":material/edit_note:",
        use_container_width=True, key="card_ex_lv1",
    ):
        _go("lv1")
    if st.button(
        f"**Lv2 설명 순서 맞추기**  \n문장 {len(pack['order_steps'])}개를 순서대로 · "
        f"{_level_status(ex['lv2'], ex['lv1'] and not ex['lv2'])}",
        icon=":material/check_circle:" if ex["lv2"] else ":material/format_list_numbered:",
        use_container_width=True, key="card_ex_lv2_alt", disabled=not ex["lv1"],
    ):
        _go("lv2")
    best = f" · 최고 {ex['best']}/{max_score}점" if ex["best"] is not None else ""
    if st.button(
        f"**Lv3 내 말로 설명하기**  \n말이나 글로 · 채점 기준표로 점수{best}",
        icon=":material/record_voice_over:", use_container_width=True, key="card_ex_lv3_amber",
        disabled=not ex["lv2"],
    ):
        _go("lv3")


def _render_lv1(mission, ex):
    pack = mission["pack"]
    _back_button("ex_back_lv1")
    render_page_header("edit_note", "Lv1 빈칸 채우기", "설명에 꼭 들어가야 하는 핵심 용어를 골라 보세요.")
    _render_problem(pack, compact=True)
    checked = ex.get("lv1_checked")
    picks = []
    for i, b in enumerate(pack["blanks"]):
        shown = b["sentence"].replace("___", r"\_\_\_\_\_")
        st.markdown(f"**{i + 1}.** {shown}")
        # st.radio는 앱 CSS가 하단 탭바 모양으로 바꿔 버려서, 보기 고르기는 칩(pills)으로 한다
        pick = st.pills(
            f"{i + 1}번 빈칸", b["options"], selection_mode="single",
            key=f"ex_blank_{mission['id']}_{i}", label_visibility="collapsed",
        )
        picks.append(pick)
        if checked is not None:
            if checked[i]:
                st.caption(":green[맞았어요]")
            else:
                st.caption(":red[다시 생각해 봐요]")
    if st.button("확인하기", icon=":material/check:", type="primary", use_container_width=True, key="ex_lv1_check"):
        if any(p is None for p in picks):
            st.warning("빈칸을 모두 골라 주세요.")
        else:
            result = [p == b["answer"] for p, b in zip(picks, pack["blanks"])]
            ex["lv1_checked"] = result
            all_ok = all(result)
            insert_attempt(mission, 1, score=sum(result), max_score=len(result), passed=all_ok,
                           detail={"picks": picks})
            if all_ok:
                ex["lv1"] = True
            st.rerun()
    if ex["lv1"] and checked is not None and all(checked):
        st.success("전부 맞았어요! 이제 설명 순서를 맞춰 볼까요?")
        if st.button("Lv2 설명 순서 맞추기", icon=":material/arrow_forward:", use_container_width=True, key="ex_to_lv2"):
            _go("lv2")


def _render_lv2(mission, ex):
    pack = mission["pack"]
    steps = pack["order_steps"]
    _back_button("ex_back_lv2")
    render_page_header("format_list_numbered", "Lv2 설명 순서 맞추기",
                       "설명하는 순서대로 문장을 눌러 위 칸에 쌓아 보세요. 잘못 넣은 건 다시 누르면 빠져요.", tone="alt")

    stack = ex["stack"]
    st.markdown("##### 내 설명 순서")
    if not stack:
        st.caption("아래 문장을 첫 문장부터 눌러 보세요.")
    for pos, idx in enumerate(stack):
        if st.button(f"{pos + 1}. {steps[idx]}", key=f"exstack_{pos}_{idx}", use_container_width=True):
            stack.remove(idx)
            ex["lv2_feedback"] = None
            st.rerun()

    remaining = [i for i in ex["pool"] if i not in stack]
    if remaining:
        st.markdown("##### 남은 문장")
        for idx in remaining:
            if st.button(steps[idx], key=f"expool_{idx}", use_container_width=True):
                stack.append(idx)
                ex["lv2_feedback"] = None
                st.rerun()

    fb = ex.get("lv2_feedback")
    if fb == "ok":
        st.success("완벽한 순서예요! 이제 내 말로 설명해 볼 차례예요.")
        if st.button("Lv3 내 말로 설명하기", icon=":material/arrow_forward:", type="primary",
                     use_container_width=True, key="ex_to_lv3"):
            _go("lv3")
        return
    if fb:
        st.warning(fb)

    c1, c2 = st.columns([1, 2])
    with c1:
        if st.button("다시", icon=":material/restart_alt:", use_container_width=True, key="ex_lv2_reset"):
            ex["stack"] = []
            ex["lv2_feedback"] = None
            st.rerun()
    with c2:
        if st.button("순서 확인하기", icon=":material/check:", type="primary", use_container_width=True,
                     key="ex_lv2_check", disabled=len(stack) != len(steps)):
            correct = sum(1 for pos, idx in enumerate(stack) if pos == idx)
            ok = correct == len(steps)
            insert_attempt(mission, 2, score=correct, max_score=len(steps), passed=ok, detail={"order": list(stack)})
            if ok:
                ex["lv2"] = True
                ex["lv2_feedback"] = "ok"
            else:
                first_wrong = next(pos for pos, idx in enumerate(stack) if pos != idx)
                ex["lv2_feedback"] = (
                    f"{len(steps)}문장 중 {correct}문장이 제자리예요. {first_wrong + 1}번째 문장부터 다시 생각해 봐요 - "
                    "앞 문장에서 나온 결과를 다음 문장이 쓰고 있나요?"
                )
            st.rerun()


def _render_lv3(mission, ex):
    pack = mission["pack"]
    _back_button("ex_back_lv3")
    render_page_header("record_voice_over", "Lv3 내 말로 설명하기",
                       "친구에게 알려 준다고 생각하고 말하거나 써 보세요.", tone="amber")
    _render_problem(pack, compact=True)
    render_info_card("help", "질문", pack["question"], tone="amber")

    text_key = f"ex_lv3_text_{mission['id']}"
    # 받아 적은 글은 글 칸이 그려지기 전에 넣어야 한다 (Streamlit 제약)
    heard = st.session_state.pop("ex_heard_text", None)
    if heard is not None:
        st.session_state[text_key] = heard

    how = "글로 쓰기"
    if is_stt_available():
        # st.radio는 앱 CSS가 하단 탭바로 바꿔 버려서 segmented_control을 쓴다
        how = st.segmented_control(
            "설명 방법", ["말로 하기", "글로 쓰기"], default="말로 하기", key="ex_lv3_how",
            label_visibility="collapsed",
        ) or "말로 하기"

    if how == "말로 하기":
        st.caption("마이크를 눌러 말하고, 다 말하면 한 번 더 눌러요. 받아 적은 글은 아래에서 고칠 수 있어요.")
        audio = st.audio_input("내 설명 녹음", key=f"ex_lv3_audio_{mission['id']}", label_visibility="collapsed")
        if audio is not None:
            audio_bytes = audio.getvalue()
            audio_id = hash(audio_bytes)
            if st.session_state.get("ex_heard_id") != audio_id:
                with st.spinner("말한 내용을 받아 적는 중..."):
                    try:
                        heard_text = transcribe(audio_bytes, filename="explain.wav", mime=audio.type or "audio/wav")
                    except ValueError as e:
                        st.warning(str(e))
                        heard_text = None
                st.session_state["ex_heard_id"] = audio_id
                if heard_text:
                    st.session_state["ex_voice_used"] = True
                    st.session_state["ex_heard_text"] = heard_text
                    st.rerun()

    st.caption("막히면 이렇게 시작해 봐: " + " · ".join(f"“{s}”" for s in pack["starters"]))
    text = st.text_area(
        "받아 적은 내 설명 (고쳐도 돼요)" if how == "말로 하기" else "내 설명",
        key=text_key, height=180,
        placeholder="예: 먼저 ~를 찾으면 … 왜냐하면 … 그래서 답은 …",
        label_visibility="visible" if how == "말로 하기" else "collapsed",
    )
    st.caption("채점 기준: " + " · ".join(f"{r['name']} {r['max']}점" for r in pack["rubric"])
               + f" (총 {sum(r['max'] for r in pack['rubric'])}점, {pack['pass_score']}점 이상이면 통과)")
    if st.button("채점 받기", icon=":material/grading:", type="primary", use_container_width=True, key="ex_lv3_grade"):
        if len(text.strip()) < 10:
            st.warning("조금 더 길게 설명해 볼까요? 왜 그런지 이유까지 써 주세요.")
        elif not api_key:
            st.error("API 키가 설정되지 않았습니다.")
        else:
            with st.spinner(f"{get_branding()['tutor_name']}이 설명을 읽고 있어요..."):
                try:
                    result = grade_explanation(pack, text)
                except Exception as e:
                    show_friendly_error(e)
                    return
            result["explanation"] = text.strip()
            ex["result"] = result
            if ex["best"] is None or result["total"] > ex["best"]:
                ex["best"] = result["total"]
            insert_attempt(
                mission, 3, score=result["total"], max_score=result["max"], passed=result["passed"],
                explanation=text.strip(),
                detail={"scores": result["scores"], "missing_point": result["missing_point"],
                        "missing_sentence": result["missing_sentence"],
                        "mode": "voice" if st.session_state.get("ex_voice_used") else "text"},
            )
            _go("result")


def _render_result(mission, ex):
    pack = mission["pack"]
    r = ex.get("result")
    if not r:
        _go("home")
        return
    _back_button("ex_back_result")
    tone = "highlight" if r["passed"] else ""
    st.markdown(
        f'<div class="explain-score {tone}"><div class="explain-score-label">Lv3 설명 채점</div>'
        f'<div class="explain-score-num">{r["total"]} <span>/ {r["max"]}</span></div>'
        f'<div class="explain-score-head">{html.escape(r["headline"] or "")}</div></div>',
        unsafe_allow_html=True,
    )
    for s in r["scores"]:
        with st.container(border=True):
            c1, c2 = st.columns([3, 1])
            c1.markdown(f"**{s['name']}**")
            c2.markdown(f"<div style='text-align:right;font-weight:800'>{s['score']} / {s['max']}</div>",
                        unsafe_allow_html=True)
            st.progress(s["score"] / s["max"] if s["max"] else 0)
            if s["comment"]:
                st.caption(s["comment"])

    if r["missing_sentence"]:
        render_info_card("lightbulb", "이 문장만 넣으면 만점", r["missing_sentence"], tone="amber", highlight=True)
    with st.expander(f"{get_branding()['tutor_name']}의 모범 설명 보기"):
        st.markdown(pack["model_explanation"])
    with st.expander("내가 쓴 설명"):
        st.write(r.get("explanation", ""))

    if st.button("한 번 더 설명하기 (만점 도전)" if r["total"] < r["max"] else "다시 설명해 보기",
                 icon=":material/refresh:", use_container_width=True, key="ex_retry"):
        _go("lv3")
    if r["passed"] and not ex["passed"]:
        if st.button(f"오늘은 여기까지 ({r['total']}점으로 통과)", icon=":material/verified:", type="primary",
                     use_container_width=True, key="ex_finish"):
            insert_attempt(mission, 3, score=r["total"], max_score=r["max"], passed=True,
                           explanation=r.get("explanation", ""), detail={"finished": True, "scores": r["scores"]})
            ex["passed"] = True
            _go("home")
    elif not r["passed"]:
        st.caption(f"{pack['pass_score']}점 이상이면 하원 허가증이 나와요. 위 문장을 참고해서 한 번 더!")


def render_explain_tab():
    # 단계 화면(Lv1~3, 결과)에서는 그 단계 제목만 보이게 탭 제목을 숨긴다
    in_level = (st.session_state.get("explain") or {}).get("view", "home") != "home"
    if not in_level:
        render_page_header(
            "record_voice_over", FEATURE_NAME,
            "왜 그런지 말로 설명할 수 있어야 진짜 아는 거야. 서술형·구술형 수행평가 연습!",
            tone="amber",
        )
    if not st.session_state.authenticated:
        render_login_required_gate(FEATURE_NAME)
        return

    if not st.session_state.get("pass_grade"):
        st.markdown("##### 어느 반 미션을 볼까요?")
        st.caption("처음 한 번만 고르면 돼. 다음부터는 바로 그 반의 오늘 미션을 보여줄게.")
        if render_class_picker("explain_tab"):
            st.rerun()
        return

    class_name = st.session_state.pass_grade
    mission = load_mission_for(student_academy_id(), class_name, today_kst_iso())
    if not mission:
        render_info_card(
            "wb_sunny", f"{class_name} · 오늘의 설명 미션", "아직 오늘 미션이 없어요",
            text=f"{josa(get_branding()['tutor_name'], '이', '가')} 미션을 내면 여기에 떠요. 반을 바꾸려면 '마이' 탭에서!",
            tone="amber",
        )
        return
    mission = {**mission, "pack": normalize_pack(mission.get("pack"))}
    ex = _state(mission)
    view = ex["view"]
    if view == "lv1":
        _render_lv1(mission, ex)
    elif view == "lv2" and ex["lv1"]:
        _render_lv2(mission, ex)
    elif view == "lv3" and ex["lv2"]:
        _render_lv3(mission, ex)
    elif view == "result":
        _render_result(mission, ex)
    else:
        _render_home(mission, ex)
