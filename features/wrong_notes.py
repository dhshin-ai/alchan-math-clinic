"""📒 PROOV 오답노트 - 컴퓨터가 정리하고, 학생이 마지막 한 줄을 직접 쓰는 오답노트.

흐름:
  첨삭 결과가 나오면 '오답노트로 정리하기' 카드 →
  AI가 [어디서 틀렸나(줄) · 왜(개념/계산/조건) · 바른 한 줄 · 다음엔 이것부터 · 다시 풀 비슷한 문제]를 정리 →
  학생이 '내가 왜 틀렸는지' 한 줄을 써야 저장 →
  며칠 뒤 마이 탭에 '다시 확인할 문제'로 나오고, 맞히면 '고쳐진 실수'가 된다.
저장: wrong_notes (migrations/011_wrong_notes.sql)
"""
import base64
import json
import re
from core.review_focus import wrong_part_block
from datetime import datetime, timedelta, timezone

import anthropic
import streamlit as st

from core.academy import student_academy_id
from core.branding import get_branding
from core.config import KST, MODEL_NAME, api_key, supabase
from core.ui import get_response_text, render_info_card, show_friendly_error
from core.unit_rules import method_notes_block
from utils.line_check import check_equivalent
from utils.note_pdf import build_wrong_notes_pdf

TABLE = "wrong_notes"
RETRY_AFTER_DAYS = 3
ERROR_TYPES = ["개념", "계산", "조건"]
MIN_REFLECTION = 6

NOTE_TOOL = {
    "name": "save_wrong_note",
    "description": "학생 풀이를 오답노트로 정리해서 제출한다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "has_error": {"type": "boolean", "description": "학생 풀이에 틀린 줄이 있으면 true"},
            "problem_text": {"type": "string", "description": "문제를 짧게 그대로 옮김, 수식은 $...$"},
            "unit": {"type": "string", "description": "단원 (예: 집합의 연산)"},
            "lines": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "학생이 쓴 줄 그대로, 수식은 $...$"},
                        "status": {"type": "string", "enum": ["ok", "wrong", "after"],
                                   "description": "ok=맞음, wrong=처음 틀린 줄(하나만), after=그 뒤라서 따라 틀린 줄"},
                    },
                    "required": ["text", "status"],
                },
            },
            "error_type": {"type": "string", "enum": ERROR_TYPES,
                           "description": "개념=개념·성질을 잘못 앎, 계산=부호·연산 실수, 조건=문제 조건을 놓침"},
            "why": {"type": "string", "description": "학생 줄을 짚어서 왜 틀렸는지 2~3문장, 반말로 다정하게"},
            "correct_line": {"type": "string", "description": "틀린 줄을 바르게 고친 한 줄 (+ 최종 답), 수식은 $...$"},
            "next_check": {"type": "string", "description": "다음에 같은 문제를 만나면 제일 먼저 확인할 것 한 문장"},
            "retry_problem": {"type": "string", "description": "같은 실수를 하기 쉬운 새 문제 하나 (숫자만 바꾼 수준, 같은 학년), 수식은 $...$"},
            "retry_answer": {"type": "string", "description": "retry_problem의 최종 답만 짧게 (예: 19, x=3, {2,4,6})"},
        },
        "required": ["has_error", "problem_text", "unit", "lines", "error_type", "why",
                     "correct_line", "next_check", "retry_problem", "retry_answer"],
    },
}

NOTE_SYSTEM_PROMPT = """너는 학원 수학 선생님 대신 학생의 오답노트를 정리해 주는 조교야.
학생이 손으로 쓴 풀이(줄 단위 글자)와 선생님 AI의 첨삭 결과, 문제 사진을 받는다.

- lines는 학생이 쓴 줄을 순서 그대로 옮긴다. 처음 틀린 줄 하나만 wrong, 그 뒤 그 실수 때문에 따라 틀린 줄은 after.
- 틀린 줄이 없으면 has_error=false (다른 칸은 빈 값이어도 된다).
- why는 학생이 실제로 쓴 줄을 짚어서 "2번 줄에서 ~라고 해 놓고 3번 줄에서 ~"처럼 구체적으로.
- 학년 밖 방법을 쓰지 마라. 아래 선생님 원칙이 있으면 그대로 따른다."""


# ---------------- DB ----------------
def _today():
    return datetime.now(KST).date()


def save_note(seed, note, reflection):
    if not supabase:
        return False, "Supabase 연결 정보가 없어요."
    row = {
        "kakao_id": st.session_state.get("kakao_id"),
        "student_name": st.session_state.get("student_name") or "",
        "source": "review",
        "book_title": seed.get("book_title") or "",
        "problem_code": seed.get("problem_code") or "",
        "unit": note.get("unit", ""), "problem_text": note.get("problem_text", ""),
        "lines": note.get("lines", []), "error_type": note.get("error_type", ""),
        "why": note.get("why", ""), "correct_line": note.get("correct_line", ""),
        "next_check": note.get("next_check", ""), "reflection": reflection.strip(),
        "retry_problem": note.get("retry_problem", ""), "retry_answer": note.get("retry_answer", ""),
        "retry_due": (_today() + timedelta(days=RETRY_AFTER_DAYS)).isoformat(),
        "status": "open",
    }
    academy_id = student_academy_id()
    if academy_id:
        row["academy_id"] = academy_id
    try:
        supabase.table(TABLE).insert(row).execute()
        list_my_notes.clear()
        return True, ""
    except Exception as e:
        msg = str(e)
        if TABLE in msg and ("does not exist" in msg or "42P01" in msg or "PGRST205" in msg):
            msg = "오답노트 테이블이 아직 없어요. 선생님께 migrations/011_wrong_notes.sql 실행을 부탁해 주세요."
        return False, msg


@st.cache_data(ttl=30, show_spinner=False)
def list_my_notes(kakao_id):
    if not supabase or not kakao_id:
        return []
    try:
        return (
            supabase.table(TABLE).select("*").eq("kakao_id", kakao_id)
            .order("created_at", desc=True).limit(60).execute().data or []
        )
    except Exception:
        return []


def _update_note(note_id, values):
    try:
        supabase.table(TABLE).update(values).eq("id", note_id).execute()
        list_my_notes.clear()
        return True
    except Exception:
        return False


# ---------------- AI ----------------
def _clean_lines(raw):
    out = []
    for item in raw or []:
        text = str((item or {}).get("text", "")).strip()
        status = (item or {}).get("status")
        if text:
            out.append({"text": text, "status": status if status in ("ok", "wrong", "after") else "ok"})
    wrong = [i for i, x in enumerate(out) if x["status"] == "wrong"]
    for i in wrong[1:]:  # 처음 틀린 줄은 하나만
        out[i]["status"] = "after"
    return out


def build_note(seed):
    """첨삭 결과(seed) → 오답노트 초안 dict. has_error가 False면 저장할 오답이 없는 것."""
    content = []
    for img in seed.get("images") or []:
        if img.get("bytes"):
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": img.get("mime") or "image/jpeg",
                "data": base64.b64encode(img["bytes"]).decode("utf-8"),
            }})
    content.append({"type": "text", "text": (
        f"[학생 풀이 - 줄 단위]\n{seed.get('student_text', '')}\n\n"
        f"[선생님 AI 첨삭 결과]\n{seed.get('feedback', '')}\n\n"
        "save_wrong_note 도구로 오답노트를 제출해줘."
    )})
    client = anthropic.Anthropic(api_key=api_key)
    system = NOTE_SYSTEM_PROMPT + f"\n\n선생님 호칭: {get_branding()['tutor_name']}" + method_notes_block() + wrong_part_block()
    messages = [{"role": "user", "content": content}]
    for _ in range(2):  # 새 모델은 tool_choice 강제를 거부해서, 안 쓰고 한 번 재시도한다
        res = client.messages.create(model=MODEL_NAME, max_tokens=2500, system=system,
                                     tools=[NOTE_TOOL], messages=messages)
        block = next((b for b in res.content if getattr(b, "type", "") == "tool_use"), None)
        if block is not None:
            data = dict(block.input)
            break
        raw = get_response_text(res).strip()
        try:
            data = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
            break
        except Exception:
            messages = messages + [{"role": "assistant", "content": raw or "(빈 답)"},
                                   {"role": "user", "content": "save_wrong_note 도구로 제출해줘."}]
    else:
        raise ValueError("오답노트를 정리하지 못했어요. 한 번 더 눌러 주세요.")
    data["lines"] = _clean_lines(data.get("lines"))
    if data.get("error_type") not in ERROR_TYPES:
        data["error_type"] = "개념"
    if not any(x["status"] == "wrong" for x in data["lines"]):
        data["has_error"] = bool(data.get("has_error")) and bool(data["lines"])
    return data


# ---------------- 화면: 첨삭 결과 아래 ----------------
def remember_review_result(state_prefix, draft, student_text, feedback_text):
    """첨삭 결과가 나온 직후 호출 - 오답노트 정리에 쓸 재료를 세션에 둔다."""
    st.session_state[f"{state_prefix}_note_seed"] = {
        "images": [i for i in (draft.get("images_submitted") or []) if i.get("bytes")],
        "student_text": student_text, "feedback": feedback_text,
        "book_title": draft.get("book_title") or "", "problem_code": draft.get("problem_code") or "",
    }
    st.session_state.pop(f"{state_prefix}_note", None)
    st.session_state.pop(f"{state_prefix}_note_saved", None)


def render_note_card(note):
    """정리된 오답노트 내용 (저장 전 미리보기 / 저장 후 다시 보기 공용)."""
    with st.container(border=True):
        st.caption("① 어디서 틀렸나 - 내 풀이")
        for i, line in enumerate(note.get("lines") or [], start=1):
            tag = {"ok": "맞음", "wrong": ":red[**여기!**]", "after": "이어서 틀림"}[line["status"]]
            text = f":red[**{line['text']}**]" if line["status"] == "wrong" else line["text"]
            st.markdown(f"**{i}.** {text} &nbsp; · {tag}")
    with st.container(border=True):
        st.caption(f"② 왜 틀렸나 · **{note.get('error_type', '')}**")
        st.markdown(note.get("why", ""))
    with st.container(border=True, key=f"wn_correct_{abs(hash(note.get('correct_line', ''))) % 10**8}"):
        st.caption("③ 바른 한 줄")
        st.markdown(f"**{note.get('correct_line', '')}**")
    with st.container(border=True):
        st.caption("④ 다음엔 이것부터 확인")
        st.markdown(note.get("next_check", ""))


def render_note_builder(state_prefix):
    """첨삭 결과 아래: '오답노트로 정리하기' 카드 → 정리된 노트 + 내 한 줄 → 저장."""
    seed = st.session_state.get(f"{state_prefix}_note_seed")
    if not seed:
        return
    if st.session_state.get(f"{state_prefix}_note_saved"):
        render_info_card("bookmark_added", "오답노트에 저장했어요",
                         f"{st.session_state[f'{state_prefix}_note_saved']}에 다시 확인할게요",
                         text="마이 탭 '내 오답노트'에서 언제든 다시 볼 수 있어요.", highlight=True)
        return

    note = st.session_state.get(f"{state_prefix}_note")
    if note is None:
        if st.button("**오답노트로 정리하기**  \n틀린 줄 · 이유 · 바른 한 줄을 PROOV가 정리해 줘요",
                     icon=":material/bookmark_add:", use_container_width=True, key=f"card_{state_prefix}_note_build"):
            if not api_key:
                st.error("API 키가 설정되지 않았습니다.")
                return
            with st.spinner("오답노트를 정리하는 중..."):
                try:
                    st.session_state[f"{state_prefix}_note"] = build_note(seed)
                except Exception as e:
                    show_friendly_error(e)
                    return
            st.rerun()
        return

    if not note.get("has_error"):
        render_info_card("verified", "틀린 줄이 없어요", "저장할 오답이 없어요",
                         text="이 문제는 맞게 풀었어요. 다음 문제로 가 볼까요?", highlight=True)
        return

    st.markdown("##### 오늘의 오답노트")
    st.caption(f"{note.get('unit', '')} · PROOV가 정리했어요. 마지막 한 줄만 직접 써 주세요.")
    render_note_card(note)

    with st.container(border=True):
        st.markdown("**내가 왜 틀렸는지, 내 말로 한 줄**")
        st.caption("이걸 써야 오답노트에 저장돼요. 위 문장을 베끼지 말고 생각해서!")
        reflection = st.text_area("내가 왜 틀렸는지", key=f"{state_prefix}_note_reflection", height=80,
                                  placeholder="예: 둘 다 없다고 해 놓고 8을 B에 넣었다",
                                  label_visibility="collapsed")
        too_short = len(reflection.strip()) < MIN_REFLECTION
        copied = reflection.strip() and reflection.strip() in (note.get("why", "") + note.get("next_check", ""))
        if copied:
            st.warning("위 문장을 그대로 옮겼어요. 내 말로 바꿔서 써 볼까요?")
        if st.button("오답노트에 저장", icon=":material/bookmark_added:", type="primary", use_container_width=True,
                     key=f"{state_prefix}_note_save", disabled=too_short or bool(copied)):
            ok, err = save_note(seed, note, reflection)
            if ok:
                due = _today() + timedelta(days=RETRY_AFTER_DAYS)
                st.session_state[f"{state_prefix}_note_saved"] = f"{due.month}월 {due.day}일"
                st.session_state.pop(f"{state_prefix}_note", None)
                st.rerun()
            else:
                st.error(f"😥 저장하지 못했어요: {err}")


# ---------------- 화면: 마이 탭 ----------------
def _kst_day(iso):
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        d = dt.astimezone(KST)
        return f"{d.month}월 {d.day}일"
    except Exception:
        return str(iso or "")[:10]


def _answers_match(given, expected):
    a, b = (given or "").strip(), (expected or "").strip()
    if not a or not b:
        return False
    norm = lambda s: re.sub(r"[\s$\\{}]", "", s).replace("x=", "").lower()
    if norm(a) == norm(b):
        return True
    try:
        return check_equivalent(a.split("=")[-1], b.split("=")[-1]) == "same"
    except Exception:
        return False


PDF_RANGES = ["아직 안 고친 것", "최근 7일", "전체"]


def _pick_for_pdf(notes, which):
    if which == "아직 안 고친 것":
        return [n for n in notes if (n.get("status") or "open") != "fixed"]
    if which == "최근 7일":
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        return [n for n in notes if str(n.get("created_at") or "") >= since]
    return list(notes)


def _render_pdf_export(notes):
    """오답노트를 PDF로 - 아이패드에 모아 두거나 출력해서 바인더에."""
    c1, c2 = st.columns([3, 2])
    which = c1.selectbox("PDF로 저장할 범위", PDF_RANGES, key="wn_pdf_range", label_visibility="collapsed")
    if c2.button("PDF 만들기", icon=":material/picture_as_pdf:", use_container_width=True, key="wn_pdf_make"):
        picked = list(reversed(_pick_for_pdf(notes, which)))  # 오래된 것부터 차례대로
        if not picked:
            st.info("이 범위에는 오답노트가 없어요.")
        else:
            brand = get_branding()
            with st.spinner(f"오답노트 {len(picked)}개를 PDF로 만드는 중..."):
                try:
                    pdf = build_wrong_notes_pdf(picked, st.session_state.get("student_name") or "",
                                                brand["academy_name"], brand["tutor_name"], f" · {which}")
                except Exception as e:
                    show_friendly_error(e)
                    return
            st.session_state["wn_pdf"] = {"range": which, "bytes": pdf, "count": len(picked)}
    made = st.session_state.get("wn_pdf")
    if made and made["range"] == which:
        day = datetime.now(KST).strftime("%Y%m%d")
        st.download_button(
            f"PDF 내려받기 ({made['count']}문제)", data=made["bytes"], mime="application/pdf",
            file_name=f"PROOV_오답노트_{st.session_state.get('student_name') or ''}_{day}.pdf",
            icon=":material/download:", type="primary", use_container_width=True, key="wn_pdf_download",
        )
        st.caption("아이패드: 내려받은 PDF를 '파일' 앱이나 굿노트에 모아 두세요. 출력해서 바인더에 꽂아도 좋아요.")


def render_my_wrong_notes():
    notes = list_my_notes(st.session_state.get("kakao_id"))
    st.markdown("##### 내 오답노트")
    if not notes:
        st.caption("첨삭에서 틀린 문제를 '오답노트로 정리하기'로 저장하면 여기에 모여요.")
        return

    today = _today()
    due = [n for n in notes if (n.get("status") or "open") == "open"
           and n.get("retry_due") and str(n["retry_due"])[:10] <= today.isoformat()]
    fixed = sum(1 for n in notes if n.get("status") == "fixed")
    st.caption(f"모두 {len(notes)}개 · 고쳐진 실수 {fixed}개 · 오늘 다시 확인할 문제 {len(due)}개")
    _render_pdf_export(notes)

    for n in due[:3]:
        with st.container(border=True):
            st.markdown(f"**다시 확인할 문제** · {n.get('unit', '')}")
            st.caption(f"지난번 실수: {n.get('reflection') or n.get('why', '')}")
            st.markdown(n.get("retry_problem", ""))
            ans = st.text_input("답", key=f"wn_retry_{n['id']}", placeholder="답만 적어 주세요")
            if st.button("확인", icon=":material/check:", key=f"wn_retry_btn_{n['id']}"):
                if _answers_match(ans, n.get("retry_answer")):
                    _update_note(n["id"], {"status": "fixed", "fixed_at": datetime.now(timezone.utc).isoformat(),
                                           "retry_tries": (n.get("retry_tries") or 0) + 1})
                    st.success("맞았어요! 이 실수는 '고쳐진 실수'로 바뀌었어요.")
                    st.rerun()
                else:
                    later = (today + timedelta(days=2)).isoformat()
                    _update_note(n["id"], {"retry_due": later, "retry_tries": (n.get("retry_tries") or 0) + 1})
                    st.warning(f"아직이에요. 다음엔 이것부터: {n.get('next_check', '')} (이틀 뒤 다시 나와요)")

    for n in notes[:20]:
        badge = "고쳐진 실수" if n.get("status") == "fixed" else (n.get("error_type") or "오답")
        when = _kst_day(n.get("created_at"))
        with st.expander(f"{when} · {n.get('unit') or '오답'} · {badge}"):
            if n.get("problem_text"):
                st.markdown(n["problem_text"])
            render_note_card(n)
            if n.get("reflection"):
                st.caption(f"내가 쓴 한 줄: {n['reflection']}")
