"""📅 진도에 맞춰 설명 미션 여러 개를 한 번에 만들기.

두 가지 방법:
  ① 단원 골라서: 반 → 과목(2022 개정 표준 목차) → 날짜별로 단원 고르기.
     지난번에 낸 미션의 다음 단원이 자동으로 골라져 있다.
  ② 진도표 붙여 넣기: 진도표 메이커의 '엑셀용 복사' 결과를 붙여 넣으면 고른 주의 수업을 읽는다.
그다음은 같다: 수업마다 AI가 진도에 맞는 대표 문제 + 설명 훈련 세트 → 훑어보고 '모두 내기'.
미션의 problem_code에 '과목|주제'를 남겨서 다음번 '다음 단원' 추천에 쓴다.
"""
import re
from datetime import date, datetime, timedelta

import streamlit as st

from core.academy import teacher_academy_id
from core.branding import get_branding
from core.config import KST, api_key
from core.curriculum import SUBJECTS, grade_of, topics
from core.explain_db import latest_mission_for_class, list_missions_for_date, save_mission
from core.ui import show_friendly_error
from features.explain import generate_explain_pack

STATE = "plm"
_DATE = re.compile(r"(\d{1,2})\s*/\s*(\d{1,2})")
WEEKDAY = "월화수목금토일"


# ---------- ② 진도표 붙여 넣기 ----------
def parse_plan(text, today=None):
    """'엑셀용 복사' 글을 [{class, date, unit, topic}]로. 여러 반을 이어 붙여도 된다."""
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
        if not topic or topic.startswith(("복습TEST", "FINAL", "복습·보충")):
            continue
        rows.append({"class": cls, "date": d, "unit": cells[3], "topic": topic.replace(" + 복습TEST", "")})
    return rows


def _week_of(d):
    start = d - timedelta(days=d.weekday())
    return start, start + timedelta(days=6)


def _from_paste(today):
    text = st.text_area("진도표 붙여 넣기", key=f"{STATE}_text", height=140,
                        placeholder="예비고1 진도표\t알찬학원 …\n회차\t날짜\t시간\t단원\t수업 내용\t숙제\t완료\n1\t12/8 (화)\t…")
    if not text.strip():
        st.caption("진도표 메이커에서 반마다 **엑셀용 복사**를 누르고 붙여 넣으세요. 여러 반을 이어 붙여도 돼요.")
        return []
    rows = parse_plan(text, today)
    if not rows:
        st.warning("진도표를 못 읽었어요. 진도표 메이커의 '엑셀용 복사'로 복사한 글을 그대로 붙여 넣어 주세요.")
        return []
    week_pick = st.date_input("어느 주?", value=today, key=f"{STATE}_week")
    start, end = _week_of(week_pick)
    week = sorted((r for r in rows if start <= r["date"] <= end and r["date"] >= today),
                  key=lambda r: (r["date"], r["class"]))
    grades = get_branding()["pass_grades"]
    classes = sorted({r["class"] for r in week})
    if classes:
        st.markdown("**반 이름 맞추기** · 학생 화면의 반 이름과 같아야 미션이 떠요")
        cols = st.columns(min(3, len(classes)))
        for i, cls in enumerate(classes):
            want = cls.replace("예비", "")  # 예비고1 → 고1 (문제집 학년)
            opts = grades if want in grades else [want] + grades
            proov = cols[i % len(cols)].selectbox(cls, opts, index=opts.index(want), key=f"{STATE}_map_{cls}")
            for r in week:
                if r["class"] == cls:
                    r["class"] = proov
    st.caption(f"{start.month}/{start.day} ~ {end.month}/{end.day} · 오늘 이후 수업 {len(week)}회")
    return week


# ---------- ① 단원 골라서 ----------
def _topic_label(t):
    return f"{t['mid']} · {t['topic']}"


def _from_picker(today):
    # 과목(문제집)을 고르면 반은 그 문제집 학년으로 (공통수학1 → 고1, 중3-1 → 중3)
    grades = get_branding()["pass_grades"]
    c1, c2 = st.columns(2)
    subject = c1.selectbox("과목 (문제집)", SUBJECTS, index=SUBJECTS.index("공통수학1"), key=f"{STATE}_subj")
    g = grade_of(subject)
    opts = grades if g in grades else [g] + grades
    cls = c2.selectbox("반 (학생이 고른 학년)", opts, index=opts.index(g), key=f"{STATE}_cls_{subject}")
    last = latest_mission_for_class(teacher_academy_id(), cls)
    last_subject, last_topic = "", ""
    if last and "|" in str(last.get("problem_code") or ""):
        last_subject, last_topic = str(last["problem_code"]).split("|", 1)
    if last_subject != subject:
        last, last_topic = None, ""
    items = topics(subject)
    labels = [_topic_label(t) for t in items]

    # 처음 열 때: 지난 미션의 다음 단원부터, 날짜는 오늘
    key = f"{STATE}_rows_{cls}_{subject}_{st.session_state.get(f'{STATE}_ver', 0)}"
    if key not in st.session_state:
        idx = next((i + 1 for i, t in enumerate(items) if t["topic"] == last_topic and last_subject == subject), 0)
        start = today
        try:  # 지난 미션이 오늘 이후 날짜면 그다음 날부터
            start = max(today, date.fromisoformat(str(last.get("mission_date"))) + timedelta(days=1)) if last else today
        except ValueError:
            pass
        st.session_state[key] = [{"date": start, "i": min(idx, len(items) - 1)}]
    rows = st.session_state[key]
    if last and last_topic:
        st.caption(f"지난 미션: {last.get('mission_date')} · {last_topic} → 다음 단원부터 골라 뒀어요")

    for n, r in enumerate(rows):
        a, b, c = st.columns([1.2, 2.6, 0.5], vertical_alignment="bottom")
        vis = "collapsed" if n else "visible"
        r["date"] = a.date_input("날짜", value=r["date"], key=f"{key}_d{n}", label_visibility=vis)
        r["i"] = labels.index(b.selectbox("단원", labels, index=r["i"], key=f"{key}_t{n}", label_visibility=vis))
        if len(rows) > 1 and c.button("", icon=":material/close:", key=f"{key}_x{n}", help="이 수업 빼기"):
            rows.pop(n)
            for k in [k for k in st.session_state if k.startswith((f"{key}_d", f"{key}_t"))]:
                st.session_state.pop(k, None)
            st.rerun()
    if st.button("수업 하나 더", icon=":material/add:", key=f"{key}_add"):
        prev = rows[-1]
        rows.append({"date": prev["date"] + timedelta(days=1), "i": min(prev["i"] + 1, len(items) - 1)})
        st.rerun()
    return [{"class": cls, "date": r["date"], "unit": items[r["i"]]["mid"], "topic": items[r["i"]]["topic"],
             "subject": subject} for r in rows if r["date"] >= today]


# ---------- 공통: 만들기 → 확인 → 내기 ----------
def render_plan_missions():
    done = st.session_state.pop(f"{STATE}_done", 0)
    if done:
        st.success(f"설명 미션 {done}개를 냈어요. 날짜가 되면 학생 화면에 떠요.")
    st.markdown("#### 진도에 맞춰 미션 여러 개 만들기")
    today = datetime.now(KST).date()
    how = st.segmented_control("방법", ["단원 골라서", "진도표 붙여 넣기"], default="단원 골라서",
                               key=f"{STATE}_how", label_visibility="collapsed") or "단원 골라서"
    book = st.text_input("교재", value="개념원리", key=f"{STATE}_book")
    todo = _from_picker(today) if how == "단원 골라서" else _from_paste(today)
    if not todo:
        return

    existing = set()
    for d in {r["date"] for r in todo}:
        for m in list_missions_for_date(teacher_academy_id(), d.isoformat()):
            existing.add((m.get("class_name"), m.get("mission_date")))
    skipped = [r for r in todo if (r["class"], r["date"].isoformat()) in existing]
    todo = [r for r in todo if r not in skipped]
    for r in skipped:
        st.caption(f"{r['date'].month}/{r['date'].day} {r['class']}은 이미 미션이 있어서 건너뛰어요")
    if how == "진도표 붙여 넣기":
        for r in todo:
            st.caption(f"{r['date'].month}/{r['date'].day} ({WEEKDAY[r['date'].weekday()]}) · {r['class']} · "
                       f"{r['unit']} · {r['topic']}")
    if not todo:
        st.info("새로 낼 미션이 없어요.")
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
                        f"{r['class']} · {book} {r.get('subject', '')} · 단원: {r['unit']} · 이번 수업 주제: {r['topic']}"))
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
        head = f"{d['date'].month}/{d['date'].day} ({WEEKDAY[d['date'].weekday()]}) · {d['class']} · {d['topic']}"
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
            code = f"{d['subject']}|{d['topic']}" if d.get("subject") else ""
            ok, err = save_mission(teacher_academy_id(), d["class"], d["date"].isoformat(),
                                   d["pack"].get("title") or d["topic"], book, code, d["pack"],
                                   created_by=st.session_state.get("teacher_name") or "")
            if not ok:
                fails.append(f"{d['class']} {d['date']}: {err}")
        st.session_state.pop(f"{STATE}_drafts", None)
        # 다음에 열면 '다음 단원'부터 다시 (위젯 키를 새로 바꿔야 예전 선택이 안 남는다)
        st.session_state[f"{STATE}_ver"] = st.session_state.get(f"{STATE}_ver", 0) + 1
        if fails:
            show_friendly_error("\n".join(fails), "일부 미션을 저장하지 못했어요.")
        else:
            st.session_state[f"{STATE}_done"] = len(keep)
        st.rerun()
    if b2.button("다시 만들기", icon=":material/refresh:", use_container_width=True, key=f"{STATE}_reset"):
        st.session_state.pop(f"{STATE}_drafts", None)
        st.rerun()
