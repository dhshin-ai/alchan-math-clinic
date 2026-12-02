"""🧩 해설이 필요한 문제 - 학생들이 많이 질문했는데 아직 자체 해설이 없는 문제 목록.

student_questions(학생 질문/첨삭 기록)를 '교재 + 문제 번호'로 묶어 질문 수를 세고,
해설 DB(problem_solutions)에 자체 해설(검수 완료)이 있는지 붙여서 보여준다.
선생님 본인 테스트 계정은 Secrets의 EXCLUDE_STUDENT_NAMES(없으면 '신다혜')로 빼고 센다.
목록에서 고른 문제는 '✏️ 내 풀이로 만들기'의 교재명/문제 번호 칸에 바로 채워진다.
"""
from collections import defaultdict

import streamlit as st

from core.config import supabase
from utils.solution_db import list_registered_problems

NOT_A_PROBLEM = {"", "일반질문"}
NO_BOOK = "(교재 미기록)"


def _excluded_names_default():
    raw = st.secrets.get("EXCLUDE_STUDENT_NAMES", None)
    if raw is None:
        return ["신다혜"]
    if isinstance(raw, str):
        return [n.strip() for n in raw.split(",") if n.strip()]
    return [str(n).strip() for n in raw if str(n).strip()]


@st.cache_data(ttl=120, show_spinner=False)
def _fetch_questions():
    """전 학원의 질문 기록 (해설 DB는 모든 학원 공통 자산이라 합쳐서 센다)."""
    if not supabase:
        return []
    try:
        res = supabase.table("student_questions").select("*").order("created_at", desc=True).limit(5000).execute()
        return res.data or []
    except Exception:
        return []


def build_needed_list(questions, registered, excluded_names):
    """[{book, code, questions, students, last, status}] - 자체 해설 없는 것 먼저, 질문 많은 순."""
    status_of = {}
    for r in registered:
        key = ((r.get("book_title") or "").strip(), (r.get("problem_code") or "").strip())
        own = r.get("source") == "teacher_own" and r.get("reviewed")
        status_of[key] = "✅ 자체 해설" if own else "📄 기존 해설만"

    groups = defaultdict(lambda: {"questions": 0, "students": set(), "last": ""})
    for q in questions:
        code = (q.get("problem_code") or "").strip()
        if code in NOT_A_PROBLEM or (q.get("student_name") or "").strip() in excluded_names:
            continue
        book = (q.get("book_title") or "").strip() or NO_BOOK
        g = groups[(book, code)]
        g["questions"] += 1
        g["students"].add(q.get("kakao_id") or q.get("student_name") or "?")
        g["last"] = max(g["last"], str(q.get("created_at") or ""))

    rows = []
    for (book, code), g in groups.items():
        rows.append({
            "book": book, "code": code, "questions": g["questions"], "students": len(g["students"]),
            "last": g["last"][:10], "status": status_of.get((book, code), "❗ 해설 없음"),
        })
    order = {"❗ 해설 없음": 0, "📄 기존 해설만": 1, "✅ 자체 해설": 2}
    rows.sort(key=lambda r: (order[r["status"]], -r["questions"], -r["students"]))
    return rows


def render_needed_solutions_section():
    st.markdown("##### 해설이 필요한 문제")
    st.caption("학생들이 질문한 문제 중 아직 자체 해설이 없는 것부터, 질문이 많은 순으로 보여요. "
               "'만들기'를 누르면 아래 '✏️ 내 풀이로 만들기'에 교재명과 번호가 채워져요.")
    questions = _fetch_questions()
    names = sorted({(q.get("student_name") or "").strip() for q in questions if (q.get("student_name") or "").strip()})
    default_ex = [n for n in _excluded_names_default() if n in names]
    excluded = st.multiselect("빼고 셀 계정 (선생님 테스트용)", names, default=default_ex, key="needed_excluded")

    rows = build_needed_list(questions, list_registered_problems(), set(excluded))
    todo = [r for r in rows if r["status"] != "✅ 자체 해설"]
    if not rows:
        st.info("아직 문제 번호가 남은 학생 질문이 없어요.")
        return
    st.caption(f"자체 해설이 필요한 문제 {len(todo)}개 / 학생이 질문한 문제 {len(rows)}개")

    show_done = st.toggle("자체 해설 완료한 문제도 보기", value=False, key="needed_show_done")
    for i, r in enumerate(rows if show_done else todo[:30]):
        c1, c2 = st.columns([5, 1])
        c1.markdown(
            f"{r['status']} · **{r['book']} {r['code']}** — 질문 {r['questions']}회 · 학생 {r['students']}명"
            f" · 최근 {r['last']}"
        )
        if r["status"] != "✅ 자체 해설" and c2.button("만들기", icon=":material/edit:", key=f"needed_make_{i}"):
            st.session_state["own_sol_prefill"] = {
                "book": "" if r["book"] == NO_BOOK else r["book"], "code": r["code"],
            }
            st.rerun()
