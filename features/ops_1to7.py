"""📋 1to7 운영 (조교·선생님 공용, 휴대폰 화면 기준).

누가 어디 있는지는 눈에 보이니까, 눈에 안 보이는 것만 남겼다.
  기록     : 학생 누르고 플래너 달성·테스트 점수·한 줄 메모 중 필요한 것만 (이번 주 흐름도 같이 보임)
  첨삭 대기 : 조교가 틀린 문항까지 적어 넘긴 것 → 선생님이 '첨삭 끝'
  리포트   : 한 주 기록으로 학부모 카톡 글 만들기 → 복사
  명단     : 학년 누르고 이름만 쭉
"""
import html
import re
from datetime import datetime, timedelta, timezone

import anthropic
import streamlit as st

from core.academy import teacher_academy_id
from core.branding import get_branding
from core.config import KST, MODEL_NAME, api_key, supabase
from core.ops_db import (add_memo, add_students, add_test, day_rows, days_between, hide_student, list_students,
                         memos_between, memos_on_day, set_grade, tests_between, tests_waiting, update_test, upsert_day)
from core.ui import get_response_text

TABS = ["기록", "첨삭 대기", "리포트", "명단"]
# 바쁠 때 누르기만 하면 되는 메모 (리포트 글 재료). 부족하면 아래 칸에 직접.
MEMO_TAGS = ["숙제 완료", "숙제 밀림", "집중 잘함", "집중 부족", "질문 많이 함", "오답 정리 완료",
             "자습 시간 추가", "휴대폰 주의", "지각", "일찍 하원"]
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


def _stats(items):
    """파란 띠 안의 큰 숫자 (진도표 메이커처럼 칸 없이 숫자만). hot이면 노란 형광펜."""
    cells = "".join(f'<div class="ops-fig{" hot" if hot else ""}"><b>{html.escape(str(v))}</b>'
                    f'<span>{html.escape(k)}</span></div>' for v, k, hot in items)
    st.markdown(f'<div class="ops-figs">{cells}</div>', unsafe_allow_html=True)


# 1to7 전용 화면: 진도표 메이커와 같은 코발트 띠 + 흰 바탕 + 코랄·형광펜 포인트
OPS_THEME = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;700&display=swap');
:root{--ops-blue:#2346D8;--ops-ink:#121726;--ops-mut:#596178;--ops-line:#E2E5EE;--ops-panel:#F4F6FC;
  --ops-coral:#FF5A4E;--ops-hl:#FFF3A8;
  --c-teal:#2346D8;--c-teal-dark:#1A36B0;--c-teal-soft:#F4F6FC;--c-navy:#121726;--c-bg:#FFFFFF;
  --c-ink:#121726;--c-muted:#596178;--c-line:#E2E5EE;--c-amber:#FF5A4E;--c-amber-soft:#FFF3A8;--c-amber-ink:#121726}
.stApp,.stApp *:not([data-testid*="Icon"]):not([data-testid*="icon"]):not([class*="material"]):not([class*="Icon"]){font-family:"IBM Plex Sans KR",system-ui,sans-serif}
.stApp{background:#FFFFFF !important}
header[data-testid="stHeader"]{background:var(--ops-blue) !important}
/* 위쪽 코발트 띠: 화면 폭 끝까지 */
.st-key-opsband{background:var(--ops-blue);color:#fff;width:100vw !important;max-width:100vw;
  margin-left:calc(50% - 50vw);margin-top:-6rem;padding:4.4rem max(4vw,16px) 0;gap:0.4rem}
.st-key-opsband > div{max-width:704px;margin:0 auto;width:100%}
.st-key-opsband p.ops-title{margin:0 !important;font-size:2.1rem !important;line-height:1.1 !important;font-weight:700 !important;letter-spacing:-0.02em;color:#fff !important}
.st-key-opsband p.ops-sub{margin:0.4rem 0 0 !important;font-size:0.95rem !important;color:#fff !important;opacity:.85}
.ops-figs{display:flex;flex-wrap:wrap;gap:0.4rem 1.5rem;margin:1rem 0 0.7rem}
.ops-fig{display:flex;flex-direction:column;align-items:flex-start}
.ops-fig b{display:block;font-size:1.9rem;line-height:1.1;font-weight:700;color:#fff}
.ops-fig span{font-size:0.8rem;color:#fff;opacity:.85;margin-top:0.15rem}
.ops-fig.hot b{color:#121726;background:var(--ops-hl);border-radius:6px;padding:0 0.4rem;margin-left:-0.4rem}
/* 메뉴 = 띠에 붙은 탭 */
.st-key-opsband [data-testid="stHorizontalBlock"]{flex-wrap:nowrap !important;gap:6px !important}
.st-key-opsband [data-testid="stColumn"]{min-width:0 !important;width:auto !important;flex:1 1 0 !important}
[class*="st-key-opstab_"] button{background:rgba(255,255,255,.14) !important;border:0 !important;color:#fff !important;
  border-radius:10px 10px 0 0 !important;min-height:2.9rem !important;padding:0.3rem 0.2rem !important;box-shadow:none !important}
[class*="st-key-opstab_"] button p{color:#fff !important;font-size:0.9rem !important;font-weight:500 !important;white-space:nowrap}
[class*="st-key-opstab_"][class*="_on"] button{background:#FFFFFF !important}
[class*="st-key-opstab_"][class*="_on"] button p{color:var(--ops-ink) !important;font-weight:700 !important}
/* 아래 내용: 흰 바탕, 납작한 카드 */
[class*="st-key-card_"] button{border:1px solid var(--ops-line) !important;border-radius:10px !important;background:#fff !important}
[class*="st-key-card_"] button:hover{border-color:var(--ops-blue) !important}
[class*="st-key-card_"] [data-testid="stIconMaterial"]{background:var(--ops-panel) !important;color:var(--ops-blue) !important;border-radius:10px !important}
[data-testid="stExpander"] details,[data-testid="stVerticalBlockBorderWrapper"]{border-radius:10px !important}
[data-testid^="stBaseButton-primary"]{background:var(--ops-blue) !important;border-radius:10px !important}
[data-testid^="stBaseButton-secondary"]{border-radius:10px !important}
button[data-variant][data-selected="true"]{background:var(--ops-blue) !important;border-color:var(--ops-blue) !important}
button[data-variant][data-selected="true"] *{color:#FFFFFF !important}
[data-testid="stAlert"]{border-radius:10px !important}
h1,h2,h3,h4{color:var(--ops-ink) !important}
</style>
"""


def render_ops():
    aid = teacher_academy_id()
    st.markdown(OPS_THEME, unsafe_allow_html=True)
    students = list_students(aid)
    today = _today().isoformat()
    days = day_rows(aid, today)
    waiting = [t for t in tests_waiting(aid) if t.get("student_id") in {s["id"] for s in students}]
    now = datetime.now(KST)
    if "ops_tab" not in st.session_state:
        st.session_state["ops_tab"] = "기록" if students else "명단"
    tab = st.session_state["ops_tab"]
    att = [_att(days.get(s["id"])) for s in students]
    with st.container(key="opsband"):
        st.markdown(f'<p class="ops-title">{html.escape(get_branding()["academy_name"])} 1to7</p>'
                    f'<p class="ops-sub">{now.month}월 {now.day}일 ({WEEK[now.weekday()]}) · {html.escape(_me())}</p>',
                    unsafe_allow_html=True)
        _stats([(att.count("출석"), "출석", False), (att.count("결석"), "결석", False),
                (att.count("미확인"), "출결 확인 전", bool(att.count("미확인"))), (len(waiting), "첨삭 대기", bool(waiting))])
        for i, (col, name) in enumerate(zip(st.columns(len(TABS)), TABS)):
            on = "_on" if name == tab else ""
            label = f"{name} {len(waiting)}" if name == "첨삭 대기" and waiting else name
            if col.button(label, key=f"opstab_{i}{on}", use_container_width=True):
                st.session_state["ops_tab"] = name
                st.rerun()
    st.write("")

    flash = st.session_state.pop("ops_flash", None)
    if flash:
        (st.success if flash[0] == "ok" else st.error)(flash[1])
    if not students and tab != "명단":
        st.info("먼저 '명단'에서 1to7 학생을 등록해 주세요.")
        return
    if tab == "첨삭 대기":
        _waiting(aid, students, waiting, today)
    else:
        {"기록": _record, "리포트": _report, "명단": _roster}[tab](aid, students, days, today)


# ---------- ① 기록: 학생 누르고 플래너·테스트·메모 중 필요한 것만 ----------
def _summary(d, tests, memos):
    bits = []
    if d.get("planner_done"):
        bits.append(f"플래너 {d.get('planner_rate', '')}%")
    bits += [f"{t.get('title') or '테스트'} {t.get('score', '')}".strip() for t in tests]
    if memos:
        bits.append(f"메모 {len(memos)}")
    return " · ".join(bits)


def _att(d):
    """그날 출결: 출석 / 결석 / 미확인 (기록을 하나라도 남기면 출석으로 본다)."""
    if not d or d.get("status") in (None, "", "미등원"):
        return "미확인"
    return "결석" if d.get("status") == "결석" else "출석"


def _quick_attendance(aid, students, days, today):
    """출결 확인 전인 학생들을 이름만 눌러 한 번에 출석/결석."""
    todo = [s for s in students if _att(days.get(s["id"])) == "미확인"]
    if not todo:
        return
    names = {s["id"]: s["name"] for s in todo}
    with st.expander(f"출결 한 번에 체크 · 확인 전 {len(todo)}명", icon=":material/how_to_reg:", expanded=True):
        picked = st.pills("이름을 눌러 고르세요", list(names), format_func=names.get, selection_mode="multi",
                          key=f"ops_att_pick_{len(todo)}") or []
        a, b, c = st.columns(3)
        if a.button("출석", key="ops_att_in", type="primary", use_container_width=True, disabled=not picked):
            for sid in picked:
                upsert_day(aid, sid, today, _me(), status="등원")
            st.rerun()
        if b.button("결석", key="ops_att_out", use_container_width=True, disabled=not picked):
            for sid in picked:
                upsert_day(aid, sid, today, _me(), status="결석")
            st.rerun()
        if c.button("남은 사람 모두 출석", key="ops_att_all", use_container_width=True):
            for sid in names:
                upsert_day(aid, sid, today, _me(), status="등원")
            st.rerun()


def _record(aid, students, days, today):
    _quick_attendance(aid, students, days, today)
    pick = st.pills("구분", ["전체", "중등", "고등", "출결 확인 전", "결석"], default="전체", key="ops_filter",
                    label_visibility="collapsed") or "전체"
    start = (_today() - timedelta(days=_today().weekday())).isoformat()
    week_tests = tests_between(aid, start, today)
    week_days = days_between(aid, start, today)
    tutor = get_branding()["tutor_name"]
    today_memos = memos_on_day(aid, today)
    for s in students:
        if pick in ("중등", "고등") and not s.get("grade", "").startswith(pick[0]):
            continue
        d = days.get(s["id"], {})
        t_today = [t for t in week_tests if t["student_id"] == s["id"] and str(t.get("day")) == today]
        m_today = today_memos.get(s["id"], [])
        att = _att(d)
        if (pick == "출결 확인 전" and att != "미확인") or (pick == "결석" and att != "결석"):
            continue
        summ = _summary(d, t_today, m_today)
        done = bool(summ)
        line = {"결석": "결석", "미확인": "출결 확인 전"}.get(att) or (summ if done else "출석 · 아직 기록 없음")
        icon = {"결석": "person_off", "미확인": "pending"}.get(att, "task_alt" if done else "how_to_reg")
        tone = {"결석": "_alt", "미확인": "_amber"}.get(att, "")
        with st.popover(f"**{s['name']}** {s.get('grade', '')}  \n{line}", icon=f":material/{icon}:",
                        use_container_width=True, key=f"card_opsrow_{s['id']}{tone}"):
            hist = []
            for r in sorted((r for r in week_days if r["student_id"] == s["id"] and r.get("planner_done")),
                            key=lambda r: r["day"]):
                hist.append(f"{WEEK[datetime.fromisoformat(str(r['day'])).weekday()]} 플래너 {r.get('planner_rate', '')}%")
            for t in (t for t in week_tests if t["student_id"] == s["id"]):
                hist.append(f"{WEEK[datetime.fromisoformat(str(t['day'])).weekday()]} {t.get('title', '')} {t.get('score', '')}")
            if hist:
                st.caption("이번 주: " + " · ".join(hist))
            with st.form(f"ops_rec_{s['id']}", border=False, clear_on_submit=True):
                att_pick = st.pills("출결", ["출석", "결석"], default=None if att == "미확인" else att,
                                    key=f"ops_att_{s['id']}_{att}")
                rate = st.pills("플래너 달성 (확인했으면)", [100, 80, 60, 40, 20, 0], format_func=lambda v: f"{v}%",
                                key=f"ops_rate_{s['id']}")
                c1, c2 = st.columns(2)
                title = c1.text_input("테스트", placeholder="예: 나머지정리 미니")
                score = c2.text_input("점수", placeholder="예: 7/10")
                wrong = st.text_input("틀린 문항 (선생님 첨삭이 필요하면)", placeholder="예: 3, 7, 9")
                tags = st.pills("메모 (눌러서 여러 개)", MEMO_TAGS, selection_mode="multi", key=f"ops_tags_{s['id']}")
                extra = st.text_input("더 적을 게 있으면", placeholder="예: 다음 주 인수분해 보충")
                if st.form_submit_button("저장", type="primary", use_container_width=True):
                    me = _me()
                    results, done = [], []
                    if att_pick == "결석":
                        results.append(upsert_day(aid, s["id"], today, me, status="결석"))
                        done.append("결석")
                    elif att_pick == "출석" and att != "출석" and rate is None:
                        results.append(upsert_day(aid, s["id"], today, me, status="등원"))
                        done.append("출석")
                    if rate is not None:
                        results.append(upsert_day(aid, s["id"], today, me, status="등원", planner_done=True,
                                                  planner_rate=rate, planner_by=me))
                        done.append(f"플래너 {rate}%")
                    elif not d and att_pick != "결석" and (title.strip() or score.strip() or wrong.strip()
                                                         or tags or extra.strip()):
                        results.append(upsert_day(aid, s["id"], today, me, status="등원"))  # 기록이 있으면 출석
                    # 틀린 문항만 적어도 첨삭 대기로 넘어가게 (테스트 이름·점수는 없어도 됨)
                    if title.strip() or score.strip() or wrong.strip():
                        need = bool(wrong.strip())
                        results.append(add_test(aid, s["id"], today, title.strip() or "테스트", score.strip(),
                                                wrong.strip(), tutor, "review" if need else "done", me))
                        done.append("첨삭 대기로 넘김" if need else "테스트")
                    memo_text = " · ".join(list(tags or []) + ([extra.strip()] if extra.strip() else []))
                    if memo_text:
                        results.append(add_memo(aid, s["id"], today, memo_text, me))
                        done.append("메모")
                    if results and not all(results):
                        st.session_state["ops_flash"] = ("error", f"{s['name']} 저장 중 일부가 실패했어요. "
                                                         "잠시 후 다시 눌러 주세요.")
                    elif done:
                        st.session_state["ops_flash"] = ("ok", f"{s['name']}: " + " · ".join(done) + " 저장했어요")
                    else:
                        st.session_state["ops_flash"] = ("error", "저장할 내용이 없어요. 플래너·테스트·틀린 문항·메모 중 "
                                                         "하나는 넣어 주세요.")
                    st.rerun()


# ---------- ② 첨삭 대기: 조교가 넘긴 것 (날짜 상관없이 안 끝난 것) ----------
def _waiting(aid, students, waiting, today):
    by_id = {s["id"]: s for s in students}
    with st.expander("첨삭할 학생 넘기기", icon=":material/person_add:", expanded=not waiting):
        with st.form("ops_send_review", border=False, clear_on_submit=True):
            sid = st.selectbox("학생", list(by_id), format_func=lambda i: f"{by_id[i]['name']} {by_id[i].get('grade', '')}")
            c1, c2 = st.columns(2)
            title = c1.text_input("테스트·숙제", placeholder="예: 개념원리 p.84")
            score = c2.text_input("점수 (있으면)", placeholder="예: 7/10")
            wrong = st.text_input("틀린 문항", placeholder="예: 3, 7, 9")
            if st.form_submit_button("첨삭 대기로 넘기기", type="primary", use_container_width=True):
                if not wrong.strip():
                    st.session_state["ops_flash"] = ("error", "틀린 문항을 적어 주세요.")
                elif add_test(aid, sid, today, title.strip() or "테스트", score.strip(), wrong.strip(),
                              get_branding()["tutor_name"], "review", _me()):
                    st.session_state["ops_flash"] = ("ok", f"{by_id[sid]['name']} 첨삭 대기로 넘겼어요")
                else:
                    st.session_state["ops_flash"] = ("error", "저장하지 못했어요. 잠시 후 다시 눌러 주세요.")
                st.rerun()
    if not waiting:
        st.success("첨삭 기다리는 학생이 없어요.")
        return
    for t in waiting:
        s = by_id[t["student_id"]]
        with st.container(border=True):
            st.markdown(f"**{s['name']}** {s.get('grade', '')} · {t.get('title', '')}  **{t.get('score', '')}**  \n"
                        f":red[틀린 문항 {t.get('wrong') or '-'}] · {_wait_text(t)} · {t.get('created_by') or ''} 채점")
            if st.button("첨삭 끝", icon=":material/check:", type="primary", key=f"ops_rev_{t['id']}",
                         use_container_width=True):
                update_test(t["id"], status="done")
                add_memo(aid, t["student_id"], today, _review_memo(t), _me())
                st.rerun()


def _review_memo(t):
    """'나머지정리 7/10 · 3, 7번 첨삭' (빈 값은 빼고 깔끔하게)."""
    head = " ".join(x for x in [t.get("title") if t.get("title") != "테스트" else "", t.get("score")] if x)
    wrong = (t.get("wrong") or "").strip()
    tail = f"{wrong}번 첨삭" if wrong else "첨삭"
    return f"{head} · {tail}" if head else tail


def _wait_text(t):
    m = _minutes_since(t.get("updated_at"))
    return f"{m}분 대기" if m < 120 else f"{m // 60}시간 대기" if m < 60 * 24 else f"{m // (60 * 24)}일째 대기"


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
    attend = sum(1 for r in drows if r.get("status") not in ("미등원", "결석"))
    rates = [r["planner_rate"] for r in drows if r.get("planner_rate") is not None]
    pcts = [p for p in (_pct(t.get("score")) for t in trows) if p is not None]
    reviewed = sum(1 for t in trows if t.get("status") == "done" and t.get("wrong"))
    tiles = [(f"{attend}일", "출석"), (f"{round(sum(rates) / len(rates))}%" if rates else "-", "플래너"),
             (f"{round(sum(pcts) / len(pcts))}점" if pcts else "-", f"테스트 {len(trows)}회"), (f"{reviewed}건", "첨삭")]
    _stats([(v, k, False) for v, k in tiles])

    lines = []
    for r in drows:
        if r.get("planner_memo"):
            lines.append((r["day"], f"플래너 {r.get('planner_rate', '')}% · {r['planner_memo']}", r.get("planner_by", "")))
    for m in mrows:
        lines.append((m["day"], m["text"], m.get("author", "")))
    lines.sort(key=lambda x: x[0])
    st.markdown(f"**이번 주 쌓인 메모 {len(lines)}**")
    if not lines:
        st.caption("아직 메모가 없어요. 기록·첨삭 대기에서 남긴 메모가 여기에 모여요.")
    for day, text, who in lines:
        wd = WEEK[datetime.fromisoformat(str(day)).weekday()] if day else ""
        st.markdown(f"**{wd}** {text}  \n:gray[{who}]")

    key = f"ops_rep_text_{sid}_{s_iso}"
    if st.button("학부모님께 보낼 글 만들기", icon=":material/edit_note:", type="primary",
                 use_container_width=True, key="ops_rep_make"):
        st.session_state.pop("ops_report_note", None)
        with st.spinner("이번 주 기록을 읽고 글을 쓰는 중..."):
            st.session_state[key] = _make_report(by_id[sid], start, drows, trows, lines, tiles)
        st.session_state["ops_rep_n"] = st.session_state.get("ops_rep_n", 0) + 1
    if st.session_state.get(key):
        text = st.text_area("보낼 글 (고쳐도 돼요)", value=st.session_state[key], height=260,
                            key=f"{key}_edit_{st.session_state.get('ops_rep_n', 0)}")
        if st.session_state.get("ops_report_note"):
            st.warning(st.session_state["ops_report_note"])
        st.caption("아래 칸 오른쪽 위 복사 버튼을 누르고 카톡에 붙여 넣으세요.")
        st.code(text, language=None, wrap_lines=True)


def _call_name(name):
    """김채원 → 채원이 (받침 있으면 '이'), 두 글자 이름은 그대로."""
    given = name[1:] if len(name) == 3 else name
    last = given[-1] if given else ""
    has_batchim = "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 != 0
    return given + ("이" if has_batchim else "")


def _week_facts(start, drows, trows, lines):
    """요일별로 무슨 일이 있었는지 (AI에 넘길 재료)."""
    out = []
    for i in range(7):
        d = (start + timedelta(days=i)).isoformat()
        bits = []
        r = next((x for x in drows if str(x.get("day")) == d), None)
        if r:
            bits.append("결석" if r.get("status") == "결석" else "출석")
            if r.get("planner_rate") is not None:
                bits.append(f"플래너 {r['planner_rate']}% 달성")
        for t in (x for x in trows if str(x.get("day")) == d):
            bits.append(f"{t.get('title') or '테스트'} {t.get('score') or ''}".strip()
                        + (f" (틀린 문항 {t['wrong']}, " + ("첨삭 완료)" if t.get("status") == "done" else "첨삭 전)")
                           if t.get("wrong") else ""))
        bits += [t for day, t, _ in lines if str(day) == d]
        if bits:
            out.append(f"{WEEK[i]}: " + " / ".join(bits))
    return out


REPORT_EXAMPLE = (
    "도윤이는 이번 주 5일 모두 출석했고, 나머지정리 단원 테스트 평균 78점이에요. 화요일 테스트에서 틀린 3·7·12번은 "
    "그날 바로 첨삭했는데, 부호 실수가 반복돼서 풀이를 한 줄씩 쓰는 연습을 같이 하고 있어요. 월요일에 밀렸던 개념원리 "
    "숙제는 자습 시간을 늘려서 목요일까지 다 따라잡았어요. 다음 주에는 인수분해 진도와 오답 다시 풀기에 집중할게요."
)


def _make_report(student, start, drows, trows, lines, tiles):
    b = get_branding()
    head = f"[{b['academy_name']} 1to7 · 주간 리포트]"
    sign = f"— {b['tutor_name']}"
    call = _call_name(student["name"])
    facts = _week_facts(start, drows, trows, lines)
    if api_key and facts:
        try:
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=MODEL_NAME, max_tokens=900,
                system=(
                    "너는 학원 수학 선생님이다. 학부모님께 카톡으로 보낼 주간 리포트 본문을 선생님 말투로 쓴다.\n"
                    "- 아래 '요일별 기록'에 있는 사실만 쓴다. 없는 일·숫자·과목·단원을 지어내지 마라.\n"
                    "- 구체적으로: 어느 요일에 무엇을 했고 몇 점이었는지, 어떤 습관이 보였는지 기록에서 골라 쓴다.\n"
                    "- '열심히 했어요', '성실해요' 같은 누구에게나 쓰는 칭찬은 쓰지 마라. 기록에 근거한 말만.\n"
                    "- 순서: 출결과 한 주 요약 → 잘한 점(근거) → 아쉬운 점과 선생님이 한 조치 → 다음 주 계획 한 문장.\n"
                    "- 4~6문장, 존댓말(~했어요/~할게요), 부드럽지만 담백하게. 이모지·해시태그·머리말·서명 없이 본문만.\n"
                    f"- 학생은 '{call}는/{call}가'처럼 부른다.\n\n"
                    f"[말투 예시]\n{REPORT_EXAMPLE}"),
                messages=[{"role": "user", "content": (
                    f"학생: {student['name']} ({student.get('grade', '')}), 호칭: {call}\n"
                    f"이번 주 숫자: " + ", ".join(f"{k} {v}" for v, k in tiles) + "\n"
                    "요일별 기록:\n" + "\n".join(facts))}],
            )
            body = get_response_text(resp).strip()
            if body:
                return f"{head}\n{body}\n{sign}"
            st.session_state["ops_report_note"] = "AI가 빈 글을 돌려줘서 기본 글로 만들었어요. 한 번 더 눌러 보세요."
        except Exception as e:
            print(f"[1to7] 리포트 글 생성 실패: {e!r}")
            st.session_state["ops_report_note"] = f"AI 글 만들기가 실패해서 기본 글로 만들었어요 ({type(e).__name__})."
    elif not api_key:
        st.session_state["ops_report_note"] = "AI 키가 없어서 기본 글로 만들었어요. 이 앱의 Secrets에 ANTHROPIC_API_KEY를 넣어 주세요."
    return f"{head}\n{_plain_report(call, drows, trows, lines)}\n{sign}"


_TAG_SENTENCE = {
    "숙제 완료": "숙제는 빠짐없이 해 왔어요", "숙제 밀림": "숙제가 밀린 날이 있었어요",
    "집중 잘함": "수업과 자습 모두 집중을 잘했어요", "집중 부족": "집중이 흐트러지는 날이 있었어요",
    "질문 많이 함": "모르는 걸 그냥 넘기지 않고 질문을 많이 했어요", "오답 정리 완료": "오답 정리까지 스스로 마무리했어요",
    "자습 시간 추가": "자습 시간을 늘려서 부족한 부분을 보충했어요", "휴대폰 주의": "자습 중 휴대폰 사용은 한 번 주의를 줬어요",
    "지각": "늦게 온 날이 있었어요", "일찍 하원": "일찍 하원한 날이 있었어요",
}


def _plain_report(call, drows, trows, lines):
    """AI 없이도 읽히는 기본 글."""
    came = sum(1 for r in drows if r.get("status") not in ("미등원", "결석"))
    absent = sum(1 for r in drows if r.get("status") == "결석")
    out = [f"{call}는 이번 주 {came}일 출석했어요" + (f"(결석 {absent}일)." if absent else ".")]
    rates = [r["planner_rate"] for r in drows if r.get("planner_rate") is not None]
    if rates:
        out.append(f"플래너는 평균 {round(sum(rates) / len(rates))}% 지켰어요.")
    scored = [t for t in trows if t.get("score")]
    if scored:
        out.append("테스트는 " + ", ".join(f"{t.get('title') if t.get('title') != '테스트' else ''} {t['score']}".strip()
                                         for t in scored) + "이었어요.")
    seen = []
    for _, text, _ in lines:
        for tag, sentence in _TAG_SENTENCE.items():
            if tag in text and sentence not in seen:
                seen.append(sentence)
    out += [x + "." for x in seen[:3]]
    out.append("다음 주에도 매일 기록 보면서 챙길게요.")
    return " ".join(out)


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
        with st.popover(f"**{g}** {len(group)}명  \n{' '.join(names.values())}", icon=":material/groups:",
                        use_container_width=True, key=f"card_opsgrade_{g}_alt"):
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
