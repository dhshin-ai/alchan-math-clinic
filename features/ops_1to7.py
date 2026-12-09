"""📋 1to7 운영 (조교·선생님 공용, 휴대폰 화면 기준).

시안(claude.ai '알찬 1to7 운영 앱 시안')의 네 화면을 그대로 옮겼다.
  현황   : 학생별 지금 상태(수업 중·자습·테스트 중·첨삭 대기…)를 한 화면에서, 눌러서 바꾸기
  대기열 : 테스트 중(경과 시간) → 조교 채점 대기 → 선생님 첨삭 대기 → 완료
  플래너 : 오늘 등원한 학생 플래너 확인률 + 한 줄 메모
  리포트 : 한 주 동안 쌓인 메모·테스트·플래너로 학부모 카톡 글 만들기 → 복사
  명단   : 1to7 학생 등록 (PROOV 학생 불러오기도 가능)
"""
import re
from datetime import datetime, timedelta, timezone

import anthropic
import streamlit as st

from core.academy import teacher_academy_id
from core.branding import get_branding
from core.config import KST, MODEL_NAME, api_key, supabase
from core.ops_db import (STATUSES, add_memo, add_students, day_rows, days_between, hide_student, list_students, set_grade,
                         memos_between, start_test, tests_between, tests_for_day, update_test, upsert_day)
from core.ui import get_response_text

COLOR = {"미등원": "gray", "등원": "blue", "수업 중": "blue", "자습": "green", "테스트 중": "orange",
         "채점 대기": "violet", "첨삭 대기": "red", "하원": "gray"}
TABS = ["현황", "대기열", "플래너", "리포트", "명단"]
WEEK = "월화수목금토일"


def _me():
    name = st.session_state.get("teacher_name") or ""
    return get_branding()["tutor_name"] if name in ("", "총괄 관리자") else name


def _today():
    return datetime.now(KST).date()


def _minutes_since(iso):
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return max(0, int((datetime.now(timezone.utc) - t).total_seconds() // 60))
    except Exception:
        return 0


def _pct(score):
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", str(score or ""))
    return round(float(m.group(1)) / float(m.group(2)) * 100) if m and float(m.group(2)) else None


def _header(students, days):
    stat = [days.get(s["id"], {}).get("status", "미등원") for s in students]
    present = sum(1 for x in stat if x not in ("미등원", "하원"))
    tiles = [(present, "등원"), (stat.count("수업 중"), "수업 중"), (stat.count("자습"), "자습"),
             (stat.count("테스트 중") + stat.count("채점 대기") + stat.count("첨삭 대기"), "테스트·첨삭")]
    now = datetime.now(KST)
    cells = "".join(
        f'<div class="ops-tile{" hot" if i == 3 and n else ""}"><b>{n}</b><span>{label}</span></div>'
        for i, (n, label) in enumerate(tiles))
    st.markdown(
        f'<div class="ops-band"><div class="ops-top"><div><small>{now.month}월 {now.day}일 ({WEEK[now.weekday()]}) · '
        f'{now:%H:%M}</small><h2>{get_branding()["academy_name"]} 1to7</h2></div><em>{_me()}</em></div>'
        f'<div class="ops-tiles">{cells}</div></div>', unsafe_allow_html=True)


OPS_CSS = """
<style>
.ops-band{background:#1B2A6E;color:#fff;border-radius:16px;padding:16px 16px 14px;margin-bottom:10px}
.ops-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}
.ops-top small{color:#C9D2F0;font-size:12px}
.ops-top h2{margin:0;font-size:22px;font-weight:900;color:#fff !important;padding:0}
.ops-top em{font-style:normal;font-size:12px;font-weight:700;background:rgba(255,255,255,.14);padding:5px 11px;border-radius:999px}
.ops-tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.ops-tile{background:rgba(255,255,255,.1);border-radius:12px;padding:8px 4px;display:flex;flex-direction:column;align-items:center}
.ops-tile b{font-size:21px;font-weight:900;line-height:1.2}
.ops-tile span{font-size:11px;color:#C9D2F0}
.ops-tile.hot{background:#fff;color:#B42318}.ops-tile.hot span{color:#B42318;font-weight:700}
[class*="st-key-ops_row_"] button{justify-content:flex-start;text-align:left;min-height:52px}
</style>
"""


def render_ops():
    aid = teacher_academy_id()
    st.markdown(OPS_CSS, unsafe_allow_html=True)
    students = list_students(aid)
    today = _today().isoformat()
    days = day_rows(aid, today)
    _header(students, days)
    tab = st.segmented_control("1to7 메뉴", TABS, default="현황" if students else "명단", key="ops_tab",
                               label_visibility="collapsed") or "현황"
    if not students and tab != "명단":
        st.info("먼저 '명단'에서 1to7 학생을 등록해 주세요.")
        return
    {"현황": _board, "대기열": _queue, "플래너": _planner, "리포트": _report, "명단": _roster}[tab](
        aid, students, days, today)


# ---------- ① 현황 ----------
def _board(aid, students, days, today):
    pick = st.pills("구분", ["전체", "중등", "고등"], default="전체", key="ops_filter",
                    label_visibility="collapsed") or "전체"
    shown = [s for s in students if pick == "전체" or s.get("grade", "").startswith(pick[0])]
    for s in shown:
        d = days.get(s["id"], {})
        status = d.get("status", "미등원")
        place = f" · {d['place']}" if d.get("place") else ""
        with st.popover(f"**{s['name']}** {s.get('grade', '')}{place}  :{COLOR[status]}[**{status}**]",
                        use_container_width=True, key=f"ops_row_{s['id']}"):
            choice = st.pills("지금 상태", STATUSES[1:], default=None if status == "미등원" else status,
                              key=f"ops_st_{s['id']}_{status}")
            if choice and choice != status:
                upsert_day(aid, s["id"], today, _me(), status=choice, place=d.get("place", ""))
                st.rerun()
            with st.form(f"ops_place_{s['id']}", border=False):
                place_v = st.text_input("어디서 · 무엇을", value=d.get("place", ""),
                                        placeholder="예: 자습실 · 개념원리 p.84")
                memo_v = st.text_input("한 줄 메모 (리포트에 모여요)", placeholder="예: 숙제 밀림, 자습 2시간 배정")
                if st.form_submit_button("저장", use_container_width=True):
                    upsert_day(aid, s["id"], today, _me(), status=status, place=place_v.strip())
                    add_memo(aid, s["id"], today, memo_v, _me())
                    st.rerun()


# ---------- ② 대기열 ----------
def _queue(aid, students, days, today):
    by_id = {s["id"]: s for s in students}
    tests = [t for t in tests_for_day(aid, today) if t.get("student_id") in by_id]
    groups = {k: [t for t in tests if t.get("status") == k] for k in ("testing", "grading", "review")}
    st.caption(f"테스트 중 {len(groups['testing'])} · 채점 대기 {len(groups['grading'])} · "
               f"첨삭 대기 {len(groups['review'])}")

    with st.expander("테스트 시작", icon=":material/timer:"):
        present = [s for s in students if days.get(s["id"], {}).get("status", "미등원") not in ("미등원", "하원")]
        pool = present or students
        with st.form("ops_new_test", border=False):
            sid = st.selectbox("학생", [s["id"] for s in pool],
                               format_func=lambda i: f"{by_id[i]['name']} {by_id[i].get('grade', '')}")
            title = st.text_input("테스트", placeholder="예: 나머지정리 미니테스트 · 10문항")
            if st.form_submit_button("시작", type="primary", use_container_width=True) and title.strip():
                start_test(aid, sid, today, title.strip(), _me())
                upsert_day(aid, sid, today, _me(), status="테스트 중", place=title.strip())
                st.rerun()

    def name(t):
        s = by_id[t["student_id"]]
        return f"**{s['name']}** {s.get('grade', '')}"

    if groups["testing"]:
        st.markdown(":orange[**테스트 중**]")
    for t in groups["testing"]:
        with st.container(border=True):
            st.markdown(f"{name(t)} · {t['title']}  \n:orange[**{_minutes_since(t.get('started_at'))}분째**]")
            if st.button("다 풀었어요 → 채점 대기", key=f"ops_done_{t['id']}", use_container_width=True):
                update_test(t["id"], status="grading")
                upsert_day(aid, t["student_id"], today, _me(), status="채점 대기", place=t["title"])
                st.rerun()

    if groups["grading"]:
        st.markdown(":violet[**채점 대기 · 조교**]")
    for t in groups["grading"]:
        with st.container(border=True):
            st.markdown(f"{name(t)} · {t['title']}")
            with st.form(f"ops_grade_{t['id']}", border=False):
                score = st.text_input("점수", placeholder="예: 14/20")
                wrong = st.text_input("틀린 문항", placeholder="예: 3, 7, 12")
                teacher = st.text_input("첨삭할 선생님", value=get_branding()["tutor_name"])
                a, b = st.columns(2)
                to_review = a.form_submit_button("선생님께 첨삭 요청", type="primary", use_container_width=True)
                all_ok = b.form_submit_button("다 맞음 → 완료", use_container_width=True)
            if to_review:
                update_test(t["id"], status="review", score=score.strip(), wrong=wrong.strip(), teacher=teacher.strip())
                upsert_day(aid, t["student_id"], today, _me(), status="첨삭 대기", place=t["title"])
                st.rerun()
            if all_ok:
                update_test(t["id"], status="done", score=score.strip(), wrong="")
                upsert_day(aid, t["student_id"], today, _me(), status="자습", place="")
                add_memo(aid, t["student_id"], today, f"{t['title']} {score.strip()} 다 맞음", _me())
                st.rerun()

    if groups["review"]:
        st.markdown(":red[**첨삭 대기 · 선생님**]")
    for t in groups["review"]:
        with st.container(border=True):
            st.markdown(f"{name(t)} · {t['title']}  **{t.get('score', '')}**  \n"
                        f":red[틀린 문항 {t.get('wrong') or '-'}] · {_minutes_since(t.get('updated_at'))}분 대기 · "
                        f"{t.get('teacher') or '담당 미정'}")
            a, b = st.columns(2)
            if a.button("첨삭 끝", icon=":material/check:", type="primary", key=f"ops_rev_{t['id']}",
                        use_container_width=True):
                update_test(t["id"], status="done")
                upsert_day(aid, t["student_id"], today, _me(), status="자습", place="")
                add_memo(aid, t["student_id"], today,
                         f"{t['title']} {t.get('score', '')}, {t.get('wrong') or ''}번 첨삭".replace(", 번", ""), _me())
                st.rerun()
            with b.popover("다른 선생님께", use_container_width=True):
                other = st.text_input("선생님 이름", key=f"ops_to_{t['id']}")
                if st.button("넘기기", key=f"ops_pass_{t['id']}") and other.strip():
                    update_test(t["id"], teacher=other.strip())
                    st.rerun()
    if not tests:
        st.caption("오늘 테스트가 아직 없어요.")


# ---------- ③ 플래너 ----------
def _planner(aid, students, days, today):
    present = [s for s in students if days.get(s["id"], {}).get("status", "미등원") != "미등원"]
    done = [s for s in present if days.get(s["id"], {}).get("planner_done")]
    if not present:
        st.info("오늘 등원한 학생이 아직 없어요. 현황에서 '등원'을 눌러 주세요.")
        return
    st.markdown(f"#### 오늘 플래너 확인 **{len(done)}** / {len(present)}명")
    st.progress(len(done) / len(present))
    for s in sorted(present, key=lambda s: bool(days.get(s["id"], {}).get("planner_done"))):
        d = days.get(s["id"], {})
        ok = d.get("planner_done")
        rate = f"{d['planner_rate']}%" if d.get("planner_rate") is not None else ""
        mark = ":material/check_circle:" if ok else ":material/radio_button_unchecked:"
        memo = f"  \n{d['planner_memo']}" if d.get("planner_memo") else ""
        with st.popover(f"{mark} **{s['name']}** {s.get('grade', '')}  {rate}{memo}", use_container_width=True,
                        key=f"ops_row_pl_{s['id']}"):
            with st.form(f"ops_pl_{s['id']}", border=False):
                r = st.select_slider("오늘 계획 달성", options=list(range(0, 101, 10)),
                                     value=d.get("planner_rate") if d.get("planner_rate") is not None else 100,
                                     format_func=lambda v: f"{v}%")
                m = st.text_input("한 줄 메모", value=d.get("planner_memo", ""),
                                  placeholder="예: 오답 정리까지 끝냄 / 숙제 밀림")
                if st.form_submit_button("확인 완료", type="primary", use_container_width=True):
                    upsert_day(aid, s["id"], today, _me(), status=d.get("status", "등원"), planner_done=True,
                               planner_rate=r, planner_memo=m.strip(), planner_by=_me())
                    st.rerun()
            if d.get("planner_by"):
                st.caption(f"확인: {d['planner_by']}")


# ---------- ④ 리포트 ----------
def _week_bounds(d):
    start = d - timedelta(days=d.weekday())
    return start, start + timedelta(days=6)


def _report(aid, students, days, today):
    by_id = {s["id"]: s for s in students}
    c1, c2 = st.columns(2)
    sid = c1.selectbox("학생", list(by_id), format_func=lambda i: f"{by_id[i]['name']} {by_id[i].get('grade', '')}",
                       key="ops_rep_student")
    default_day = _today() - timedelta(days=7) if _today().weekday() == 0 else _today()
    pick = c2.date_input("어느 주?", value=default_day, key="ops_rep_week")
    start, end = _week_bounds(pick)
    s_iso, e_iso = start.isoformat(), end.isoformat()
    st.caption(f"{start.month}/{start.day} ~ {end.month}/{end.day}")

    drows = days_between(aid, s_iso, e_iso, sid)
    trows = tests_between(aid, s_iso, e_iso, sid)
    mrows = memos_between(aid, s_iso, e_iso, sid)
    attend = sum(1 for r in drows if r.get("status") != "미등원")
    rates = [r["planner_rate"] for r in drows if r.get("planner_rate") is not None]
    pcts = [p for p in (_pct(t.get("score")) for t in trows) if p is not None]
    reviewed = sum(1 for t in trows if t.get("status") == "done" and t.get("wrong"))
    tiles = [(f"{attend}일", "출석"), (f"{round(sum(rates) / len(rates))}%" if rates else "-", "플래너"),
             (f"{round(sum(pcts) / len(pcts))}점" if pcts else "-", f"테스트 {len(trows)}회"), (f"{reviewed}건", "첨삭")]
    st.markdown('<div class="ops-tiles" style="margin-bottom:10px">' + "".join(
        f'<div class="ops-tile" style="background:#fff;color:#14172B;border:1px solid #E3E5EE"><b>{v}</b>'
        f'<span style="color:#6B7088">{k}</span></div>' for v, k in tiles) + "</div>", unsafe_allow_html=True)

    lines = []
    for r in drows:
        if r.get("planner_memo"):
            lines.append((r["day"], f"플래너 {r.get('planner_rate', '')}% · {r['planner_memo']}", r.get("planner_by", "")))
    for m in mrows:
        lines.append((m["day"], m["text"], m.get("author", "")))
    lines.sort(key=lambda x: x[0])
    st.markdown(f"**이번 주 쌓인 메모 {len(lines)}**")
    if not lines:
        st.caption("아직 메모가 없어요. 현황·플래너·대기열에서 남긴 메모가 여기에 모여요.")
    for day, text, who in lines:
        wd = WEEK[datetime.fromisoformat(str(day)).weekday()] if day else ""
        st.markdown(f"**{wd}** {text}  \n:gray[{who}]")

    key = f"ops_rep_text_{sid}_{s_iso}"
    if st.button("학부모님께 보낼 글 만들기", icon=":material/edit_note:", type="primary",
                 use_container_width=True, key="ops_rep_make"):
        st.session_state[key] = _make_report(by_id[sid], tiles, lines)
    if st.session_state.get(key):
        text = st.text_area("보낼 글 (고쳐도 돼요)", value=st.session_state[key], height=200, key=f"{key}_edit")
        st.caption("아래 칸 오른쪽 위 복사 버튼을 누르고 카톡에 붙여 넣으세요.")
        st.code(text, language=None, wrap_lines=True)


def _make_report(student, tiles, lines):
    b = get_branding()
    head = f"[{b['academy_name']} 1to7 · 주간 리포트]"
    sign = f"— {b['tutor_name']}"
    facts = ", ".join(f"{k} {v}" for v, k in tiles)
    memo_text = "\n".join(f"- {t}" for _, t, _ in lines) or "- (메모 없음)"
    if api_key:
        try:
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=MODEL_NAME, max_tokens=600,
                system=("너는 학원 선생님 대신 학부모님께 보낼 주간 리포트 카톡 글을 쓴다. 존댓말, 4~6문장, "
                        "사실만 쓰고 과장하지 마라. 잘한 점 → 아쉬운 점 → 다음 주 계획 순서. 이모지·해시태그 금지. "
                        "학생 이름은 성 없이 '~이는/~는' 형태로 부드럽게."),
                messages=[{"role": "user", "content": (
                    f"학생: {student['name']} ({student.get('grade', '')})\n이번 주 숫자: {facts}\n"
                    f"선생님·조교 메모:\n{memo_text}\n\n본문만 써 줘 (머리말·서명 없이).")}],
            )
            body = get_response_text(resp).strip()
            if body:
                return f"{head}\n{body}\n{sign}"
        except Exception as e:
            print(f"[1to7] 리포트 글 생성 실패: {e!r}")
    body = f"{student['name']} 학생 이번 주 기록이에요. {facts}.\n" + "\n".join(t for _, t, _ in lines)
    return f"{head}\n{body}\n{sign}"


# ---------- ⑤ 명단 ----------
GRADES = ["중1", "중2", "중3", "고1", "고2", "고3"]


def _roster(aid, students, days, today):
    """학년을 먼저 누르고 이름만 쭉 쓰면 끝. 학년 옮기기·빼기는 학년별로 한 번에."""
    st.markdown(f"**1to7 학생 {len(students)}명**")
    with st.container(border=True):
        grade = st.pills("학년", GRADES, default="중3", key="ops_add_grade") or "중3"
        with st.form("ops_add", border=False, clear_on_submit=True):
            text = st.text_area(f"{grade} 이름 (띄어쓰기·쉼표·줄바꿈 아무거나)", placeholder="서연 하은 시우 민준",
                                height=90)
            if st.form_submit_button(f"{grade}에 추가", type="primary", use_container_width=True):
                names = [n for n in re.split(r"[\s,·/]+", text) if n]
                n, err = add_students(aid, [(name, grade) for name in names])
                st.toast(f"{grade} {n}명 추가했어요" if not err else f"추가하지 못했어요: {err}")
                st.rerun()
    if supabase and st.button("PROOV에 가입한 우리 학원 학생 불러오기", icon=":material/group_add:",
                              use_container_width=True, key="ops_import"):
        try:
            q = supabase.table("users").select("nickname,pass_grade")
            rows = (q.eq("academy_id", aid) if aid else q).execute().data or []
            n, err = add_students(aid, [(r["nickname"], r.get("pass_grade") or "") for r in rows if r.get("nickname")])
            st.toast(f"{n}명 불러왔어요" if not err else f"불러오지 못했어요: {err}")
        except Exception as e:
            st.toast(f"불러오지 못했어요: {e}")
        st.rerun()

    by_grade = {}
    for s in students:
        by_grade.setdefault(s.get("grade") or "학년 없음", []).append(s)
    for g in GRADES + [k for k in by_grade if k not in GRADES]:
        group = by_grade.get(g)
        if not group:
            continue
        names = {x["id"]: x["name"] for x in group}
        with st.popover(f"**{g}** {len(group)}명 · {' '.join(names.values())}", use_container_width=True,
                        key=f"ops_row_grade_{g}"):
            picked = st.pills("이름을 눌러 고르세요 (여러 명 가능)", list(names), format_func=names.get,
                              selection_mode="multi", key=f"ops_pick_{g}") or []
            to = st.pills("옮길 학년", [x for x in GRADES if x != g], key=f"ops_move_{g}")
            a, b = st.columns(2)
            move = a.button("학년 옮기기", key=f"ops_mv_{g}", use_container_width=True)
            drop = b.button("명단에서 빼기", key=f"ops_rm_{g}", use_container_width=True)
            if (move or drop) and not picked:
                st.warning("먼저 위에서 이름을 눌러 골라 주세요.")
            elif move and not to:
                st.warning("옮길 학년을 골라 주세요.")
            elif move or drop:
                for sid in picked:
                    set_grade(sid, to) if move else hide_student(sid)
                st.toast(f"{len(picked)}명 {'옮겼어요' if move else '뺐어요'}")
                st.rerun()
