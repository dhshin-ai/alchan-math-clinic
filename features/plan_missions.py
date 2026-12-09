"""📅 진도표로 한 주 설명 미션 한 번에 만들기.

진도표 메이커의 '엑셀용 복사' 결과를 붙여 넣으면:
  반별 회차·날짜·단원·수업 내용을 읽고 → 고른 주(월~일)의 수업마다 AI가 그 진도에 맞는
  대표 문제 + 설명 훈련 세트를 만들고 → 선생님이 훑어본 뒤 '모두 내기'.
복습TEST·FINAL 회차는 건너뛴다. 이미 미션이 있는 반·날짜도 건너뛴다.
"""
import re
from datetime import date, datetime, timedelta

import streamlit as st

from core.academy import teacher_academy_id
from core.branding import get_branding
from core.config import KST, api_key
from core.explain_db import list_missions_for_date, save_mission
from core.ui import show_friendly_error
from features.explain import generate_explain_pack

STATE = "plm"
_DATE = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")


def parse_plan(text, today=None):
    """'엑셀용 복사' 글을 [{class, date, unit, topic, no}]로. 여러 반을 이어 붙여도 된다."""
    today = today or datetime.now(KST).date()
    rows, cls = [], ""
    for line in (text or "").splitlines():
        cells = [c.strip() for c in line.split("\t")]
        if not any(cells):
            continue
        if cells[0].endswith("진도표"):
            cls = cells[0][: -len("진도표")].strip()
            continue
        if cells[0] == "회차" or len(cells) < 5 or not cls:
            continue
        m = _DATE.search(cells[1])
        if not m:
            continue
        month, day = int(m.group(1)), int(m.group(2))
        year = today.year + (1 if month < today.month - 6 else 0) - (1 if month > today.month + 6 else 0)
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        topic = cells[4]
        if topic.startswith("복습TEST") or topic.startswith("FINAL") or not topic or topic.startswith("복습·보충"):
            continue
        topic = topic.replace(" + 복습TEST", "")
        rows.append({"class": cls, "date": d, "unit": cells[3], "topic": topic, "no": cells[0]})
    return rows


def _week_of(d):
    start = d - timedelta(days=d.weekday())
    return start, start + timedelta(days=6)


def render_plan_missions():
    render_plan_done_notice()
    st.markdown("#### 진도표로 한 주 미션 한 번에 만들기")
    st.caption("진도표 메이커에서 반마다 **엑셀용 복사**를 누르고 여기에 붙여 넣으세요. 여러 반을 이어서 붙여도 돼요.")

    text = st.text_area("진도표 붙여 넣기", key=f"{STATE}_text", height=140,
                        placeholder="예비고1 진도표\t알찬학원 …\n회차\t날짜\t시간\t단원\t수업 내용\t숙제\t완료\n1\t12/8 (화)\t…")
    rows = parse_plan(text)
    if not text.strip():
        return
    if not rows:
        st.warning("진도표를 못 읽었어요. 진도표 메이커의 '엑셀용 복사'로 복사한 글을 그대로 붙여 넣어 주세요.")
        return

    today = datetime.now(KST).date()
    c1, c2 = st.columns(2)
    week_pick = c1.date_input("어느 주?", value=today, key=f"{STATE}_week")
    book = c2.text_input("교재", value="개념원리", key=f"{STATE}_book")
    start, end = _week_of(week_pick)
    week = sorted((r for r in rows if start <= r["date"] <= end and r["date"] >= today), key=lambda r: (r["date"], r["class"]))

    # 진도표의 반 이름 → PROOV 반 이름 (학생이 고른 반과 같아야 미션이 뜬다)
    grades = get_branding()["pass_grades"]
    classes = sorted({r["class"] for r in week})
    mapping = {}
    if classes:
        st.markdown("**반 이름 맞추기** · 학생 화면의 반 이름과 같아야 미션이 떠요")
        cols = st.columns(min(3, len(classes)))
        for i, cls in enumerate(classes):
            opts = grades if cls in grades else [cls] + grades
            mapping[cls] = cols[i % len(cols)].selectbox(cls, opts, index=opts.index(cls) if cls in opts else 0,
                                                         key=f"{STATE}_map_{cls}")

    existing = set()
    for r in week:
        for m in list_missions_for_date(teacher_academy_id(), r["date"].isoformat()):
            existing.add((m.get("class_name"), m.get("mission_date")))
    todo = [r for r in week if (mapping.get(r["class"]), r["date"].isoformat()) not in existing]

    st.markdown(f"**{start.month}/{start.day} ~ {end.month}/{end.day}** · 오늘 이후 수업 {len(week)}회"
                + (f" · 이미 미션이 있는 {len(week) - len(todo)}회는 건너뛰어요" if len(week) != len(todo) else ""))
    for r in week:
        mark = "" if r in todo else " (이미 있음)"
        st.caption(f"{r['date'].month}/{r['date'].day} · {r['class']} · {r['unit']} · {r['topic']}{mark}")
    if not todo:
        st.info("이 주에 새로 낼 미션이 없어요.")
        return

    drafts = st.session_state.get(f"{STATE}_drafts")
    if not drafts:
        if st.button(f"미션 {len(todo)}개 만들기", icon=":material/auto_awesome:", type="primary",
                     use_container_width=True, key=f"{STATE}_go"):
            if not api_key:
                st.error("API 키가 설정되지 않았습니다.")
                return
            out, bar = [], st.progress(0.0, text="미션을 만드는 중...")
            for i, r in enumerate(todo):
                bar.progress(i / len(todo), text=f"{r['class']} {r['date'].month}/{r['date'].day} · {r['topic']}")
                try:
                    pack = generate_explain_pack(topic_text=(
                        f"{r['class']} · {book} · 단원: {r['unit']} · 이번 수업 주제: {r['topic']}"))
                    out.append({**r, "pack": pack})
                except Exception as e:
                    out.append({**r, "error": str(e)})
            bar.empty()
            st.session_state[f"{STATE}_drafts"] = out
            st.rerun()
        st.caption("한 개에 20~30초쯤 걸려요. 만든 다음 훑어보고 낼 수 있어요.")
        return

    st.markdown("##### 만든 미션 확인")
    keep = []
    for i, d in enumerate(drafts):
        head = f"{d['date'].month}/{d['date'].day} · {mapping.get(d['class'], d['class'])} · {d['topic']}"
        if d.get("error"):
            st.error(f"{head}: 만들지 못했어요 ({d['error'][:80]})")
            continue
        p = d["pack"]
        with st.container(border=True):
            on = st.checkbox(head, value=True, key=f"{STATE}_keep_{i}")
            st.markdown(p.get("problem_text", ""))
            st.caption(f"정답: {p.get('answer', '')}  ·  설명 질문: {p.get('question', '')}")
        if on:
            keep.append(d)

    b1, b2 = st.columns([2, 1])
    if b1.button(f"{len(keep)}개 모두 내기", icon=":material/send:", type="primary", use_container_width=True,
                 key=f"{STATE}_save", disabled=not keep):
        fails = []
        for d in keep:
            ok, err = save_mission(teacher_academy_id(), mapping.get(d["class"], d["class"]), d["date"].isoformat(),
                                   d["pack"].get("title") or d["topic"], book, "", d["pack"],
                                   created_by=st.session_state.get("teacher_name") or "")
            if not ok:
                fails.append(f"{d['class']} {d['date']}: {err}")
        st.session_state.pop(f"{STATE}_drafts", None)
        if fails:
            show_friendly_error("\n".join(fails), "일부 미션을 저장하지 못했어요.")
        else:
            st.session_state[f"{STATE}_done"] = len(keep)
        st.rerun()
    if b2.button("다시 만들기", icon=":material/refresh:", use_container_width=True, key=f"{STATE}_reset"):
        st.session_state.pop(f"{STATE}_drafts", None)
        st.rerun()


def render_plan_done_notice():
    n = st.session_state.pop(f"{STATE}_done", 0)
    if n:
        st.success(f"설명 미션 {n}개를 냈어요. 날짜가 되면 학생 화면에 떠요.")
