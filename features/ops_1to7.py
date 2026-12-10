"""📋 1to7 운영 (조교·선생님 공용, 휴대폰 화면 기준).

누가 어디 있는지는 눈에 보이니까, 눈에 안 보이는 것만 남겼다.
  기록     : 학생 누르고 플래너 달성·테스트 점수·한 줄 메모 중 필요한 것만 (이번 주 흐름도 같이 보임)
             학생 카드에 오늘 기록한 사람 이름도 같이 보임
  첨삭 대기 : 조교가 틀린 문항까지 적어 넘긴 것 → 선생님이 '첨삭 끝'
  리포트   : 한 주 기록으로 학부모 카톡 글 만들기 → 복사
  명단     : 학년 누르고 이름만 쭉
  지금     : 학년별로 수업·특강·자습·테스트… + 교실, 오늘 시간표 (메뉴 하나, 여러 학년 한 번에)
  계정     : 선생님·조교 아이디 만들기 (선생님·총괄, 조교는 X) — features/ops_accounts.py
조교 계정은 기록·첨삭 대기·명단 보기만.
"""
import html
import re
from datetime import datetime, timedelta, timezone

import anthropic
import streamlit as st

from core.academy import teacher_academy_id
from core.branding import get_branding
from core.config import KST, MODEL_NAME, api_key, supabase
from core.ops_db import (add_memo, add_students, add_test, clear_day, day_rows, days_between, delete_memo, delete_test,
                         grade_status_all, hide_student, list_students, memos_between, memos_on_day, set_grade,
                         set_grade_status, tests_between, tests_waiting, update_test, upsert_day)
from core.teachers import is_assistant, is_owner, list_teachers
from features.ops_timetable import TIMETABLE, clock, label, now_slot, plan_name
from core.ui import get_response_text, render_page_header
from features.ops_accounts import render_accounts

TABS = ["기록", "첨삭 대기", "리포트", "명단"]
# 바쁠 때 누르기만 하면 되는 메모 (리포트 글 재료). 부족하면 아래 칸에 직접.
MEMO_TAGS = ["숙제 완료", "숙제 밀림", "집중 잘함", "집중 부족", "질문 많이 함", "오답 정리 완료",
             "자습 시간 추가", "휴대폰 주의", "지각", "일찍 하원"]
WEEK = "월화수목금토일"


def _me():
    name = st.session_state.get("teacher_name") or ""
    return get_branding()["tutor_name"] if name in ("", "총괄 관리자") else name


@st.cache_data(ttl=60, show_spinner=False)
def _teachers(aid):
    """첨삭 담당으로 고를 수 있는 사람: 이 학원의 '선생님' 계정 (조교·정지 계정 빼고) 이름."""
    return [t.get("display_name") or t["login_id"] for t in list_teachers(aid)
            if t.get("is_active") and (t.get("role") or "teacher") == "teacher"]


def _sees_only_mine():
    """선생님 계정은 첨삭 대기를 기본으로 '내 첨삭'만. 조교·총괄은 전체."""
    return not is_assistant() and not is_owner()


def _is_mine(t, me, names):
    """내 담당이거나 담당이 정해지지 않은 것 (담당 미정 = 모두에게)."""
    who = (t.get("teacher") or "").strip()
    return who == me or who not in names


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
    """앱 공통 카드 느낌의 숫자 칸 (흰 카드 · 얇은 테두리 · 청록 숫자)."""
    cells = "".join(f'<div class="ops-stat{" hot" if hot else ""}"><b>{html.escape(str(v))}</b>'
                    f'<span>{html.escape(k)}</span></div>' for v, k, hot in items)
    st.markdown(f'<div class="ops-stats" style="grid-template-columns:repeat({len(items)},minmax(0,1fr))">'
                f'{cells}</div>', unsafe_allow_html=True)


OPS_CSS = """
<style>
.ops-stats{display:grid;gap:0.5rem;margin:0.2rem 0 0.9rem}
.ops-stat{background:#FFFFFF;border:1px solid var(--c-line);border-radius:16px;padding:0.7rem 0.3rem;
  display:flex;flex-direction:column;align-items:center;gap:0.1rem}
.ops-stat b{font-size:1.4rem;font-weight:900;color:var(--c-teal-dark);line-height:1.2}
.ops-stat span{font-size:0.78rem;color:var(--c-muted)}
.ops-stat.hot{border-color:var(--c-amber);background:var(--c-amber-soft)}
.ops-stat.hot b{color:var(--c-amber-ink)}
[class*="st-key-card_opsnav"] button{min-height:3.6rem !important}
[class*="st-key-ops_theme_pick"]{align-items:flex-end;margin-bottom:-0.4rem}
[class*="st-key-ops_theme_pick"] [data-testid="stButtonGroup"]{justify-content:flex-end}
</style>
"""

# 1to7 색: 화면 구성은 그대로, 진도표 메이커 블루 테마처럼 짙은 파란 바탕 + 흰 글씨,
# 판·고른 칸은 흰색 대신 연한 파랑으로 톤을 맞춤 (글꼴도 진도표와 같은 IBM Plex Sans KR)
OPS_BLUE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;700&display=swap');
:root{--ops-bg:#18256E;--ops-soft:#E6ECFD;--ops-soft2:#D3DDFB;--ops-ink:#121A4A;--ops-mut:#4A5480;
  --ops-blue:#3556E0;--ops-coral:#E5483D;
  --c-teal:#3556E0;--c-teal-dark:#2346D8;--c-teal-soft:#E6ECFD;--c-navy:#121A4A}
body *:not(.page-head-icon):not(.info-card-icon):not([data-testid*="Icon"]):not([data-testid*="icon"]):not([class*="material"]):not([class*="Icon"]){font-family:"IBM Plex Sans KR",system-ui,sans-serif !important}
.stApp,header[data-testid="stHeader"]{background:var(--ops-bg) !important}
/* 파란 바탕 위 글씨는 흰색 */
.stApp p,.stApp label,.stApp span,.stApp li,.stApp strong,.stApp h1,.stApp h2,.stApp h3,.stApp h4,
.stApp .page-head-title,.stApp .page-head-sub,.stApp [data-testid="stCaptionContainer"]{color:#FFFFFF !important}
.stApp .page-head-sub,.stApp [data-testid="stCaptionContainer"]{opacity:.8}
.stApp .page-head-icon{background:var(--ops-soft) !important;color:var(--ops-blue) !important}
/* 숫자 칸 */
.stApp .ops-stat{background:rgba(255,255,255,.10) !important;border:1px solid rgba(255,255,255,.14) !important}
.stApp .ops-stat b{color:#FFFFFF !important}
.stApp .ops-stat span{color:#FFFFFF !important;opacity:.8}
.stApp .ops-stat.hot{background:var(--ops-soft) !important;border-color:var(--ops-soft) !important}
.stApp .ops-stat.hot b,.stApp .ops-stat.hot span{color:var(--ops-ink) !important;opacity:1}
/* 카드(메뉴·학생) */
.stApp [class*="st-key-card_"] button{background:rgba(255,255,255,.10) !important;border:1px solid rgba(255,255,255,.18) !important}
.stApp [class*="st-key-card_"] button:hover{border-color:var(--ops-soft2) !important}
.stApp [class*="st-key-card_"] p,.stApp [class*="st-key-card_"] p strong{color:#FFFFFF !important}
.stApp [class*="st-key-card_"] p{opacity:.95}
.stApp [class*="st-key-card_"] [data-testid="stIconMaterial"]{background:var(--ops-soft) !important;color:var(--ops-blue) !important}
.stApp [class*="st-key-card_"][class*="_amber"] [data-testid="stIconMaterial"]{background:var(--ops-soft2) !important;color:var(--ops-ink) !important}
.stApp [class*="st-key-card_"] [data-testid="stPopoverButton"] > div > div[aria-hidden="true"] [data-testid="stIconMaterial"]{background:transparent !important;color:#FFFFFF !important}
.stApp [class*="st-key-card_"][class*="_on"] button{background:var(--ops-soft) !important;border-color:var(--ops-soft) !important}
.stApp [class*="st-key-card_"][class*="_on"] p,.stApp [class*="st-key-card_"][class*="_on"] p strong{color:var(--ops-ink) !important}
.stApp [class*="st-key-card_"][class*="_on"] [data-testid="stIconMaterial"]{background:var(--ops-soft2) !important}
/* 파란 바탕 위 버튼·알약 */
.stApp [data-testid^="stBaseButton-secondary"],.stApp button[data-variant]{background:rgba(255,255,255,.08) !important;border:1px solid rgba(255,255,255,.28) !important}
.stApp button[data-variant][data-selected="true"],.stApp [data-testid^="stBaseButton-primary"]{background:var(--ops-soft) !important;border-color:var(--ops-soft) !important}
.stApp button[data-variant][data-selected="true"] *,.stApp [data-testid^="stBaseButton-primary"] *{color:var(--ops-ink) !important}
/* 바탕 위 입력 칸(리포트 학생·주 고르기, 로그인)도 연한 파랑 */
.stApp [data-testid*="RootElement"],.stApp [data-testid="stSelectbox"] > div > div,.stApp [data-testid="stDateInputField"]{background:var(--ops-soft) !important;border-color:var(--ops-soft) !important}
/* 연한 파랑 판(펼침·팝업·알림·명단 입력·첨삭 카드): 남색 글씨 */
[data-testid="stExpander"] details,[data-testid="stPopoverBody"],[class*="st-key-ops_surface"],.stApp [data-testid="stAlert"] > div{background:var(--ops-soft) !important;border:0 !important}
[data-testid="stExpander"] p,[data-testid="stPopoverBody"] p,[data-testid="stAlert"] p,[class*="st-key-ops_surface"] p,[data-testid="stExpander"] label,[data-testid="stPopoverBody"] label,[data-testid="stAlert"] label,[class*="st-key-ops_surface"] label,[data-testid="stExpander"] span,[data-testid="stPopoverBody"] span,[data-testid="stAlert"] span,[class*="st-key-ops_surface"] span,[data-testid="stExpander"] li,[data-testid="stPopoverBody"] li,[data-testid="stAlert"] li,[class*="st-key-ops_surface"] li,[data-testid="stExpander"] strong,[data-testid="stPopoverBody"] strong,[data-testid="stAlert"] strong,[class*="st-key-ops_surface"] strong,[data-testid="stExpander"] [data-testid="stCaptionContainer"],[data-testid="stPopoverBody"] [data-testid="stCaptionContainer"],[data-testid="stAlert"] [data-testid="stCaptionContainer"],[class*="st-key-ops_surface"] [data-testid="stCaptionContainer"]{color:var(--ops-ink) !important}
[data-testid="stExpander"] [data-testid="stCaptionContainer"],[data-testid="stPopoverBody"] [data-testid="stCaptionContainer"],[data-testid="stAlert"] [data-testid="stCaptionContainer"],[class*="st-key-ops_surface"] [data-testid="stCaptionContainer"]{color:var(--ops-mut) !important;opacity:1}
[data-testid="stExpander"] [data-testid^="stBaseButton-secondary"],[data-testid="stPopoverBody"] [data-testid^="stBaseButton-secondary"],[data-testid="stAlert"] [data-testid^="stBaseButton-secondary"],[class*="st-key-ops_surface"] [data-testid^="stBaseButton-secondary"],[data-testid="stExpander"] button[data-variant],[data-testid="stPopoverBody"] button[data-variant],[data-testid="stAlert"] button[data-variant],[class*="st-key-ops_surface"] button[data-variant]{background:#F7F9FF !important;border:1px solid #C5D1F5 !important}
[data-testid="stExpander"] [data-testid^="stBaseButton-primary"],[data-testid="stPopoverBody"] [data-testid^="stBaseButton-primary"],[data-testid="stAlert"] [data-testid^="stBaseButton-primary"],[class*="st-key-ops_surface"] [data-testid^="stBaseButton-primary"],[data-testid="stExpander"] button[data-variant][data-selected="true"],[data-testid="stPopoverBody"] button[data-variant][data-selected="true"],[data-testid="stAlert"] button[data-variant][data-selected="true"],[class*="st-key-ops_surface"] button[data-variant][data-selected="true"]{background:var(--ops-blue) !important;border-color:var(--ops-blue) !important}
[data-testid="stExpander"] [data-testid^="stBaseButton-primary"] *,[data-testid="stPopoverBody"] [data-testid^="stBaseButton-primary"] *,[data-testid="stAlert"] [data-testid^="stBaseButton-primary"] *,[class*="st-key-ops_surface"] [data-testid^="stBaseButton-primary"] *,[data-testid="stExpander"] button[data-variant][data-selected="true"] *,[data-testid="stPopoverBody"] button[data-variant][data-selected="true"] *,[data-testid="stAlert"] button[data-variant][data-selected="true"] *,[class*="st-key-ops_surface"] button[data-variant][data-selected="true"] *{color:#FFFFFF !important}
[data-testid="stExpander"] [data-testid*="RootElement"],[data-testid="stPopoverBody"] [data-testid*="RootElement"],[data-testid="stAlert"] [data-testid*="RootElement"],[class*="st-key-ops_surface"] [data-testid*="RootElement"],[data-testid="stExpander"] [data-testid="stSelectbox"] > div > div,[data-testid="stPopoverBody"] [data-testid="stSelectbox"] > div > div,[data-testid="stAlert"] [data-testid="stSelectbox"] > div > div,[class*="st-key-ops_surface"] [data-testid="stSelectbox"] > div > div,[data-testid="stExpander"] [data-testid="stDateInputField"],[data-testid="stPopoverBody"] [data-testid="stDateInputField"],[data-testid="stAlert"] [data-testid="stDateInputField"],[class*="st-key-ops_surface"] [data-testid="stDateInputField"]{background:#F7F9FF !important;border:1px solid #C5D1F5 !important}
[data-testid="stExpander"] [data-testid="stIconMaterial"],[class*="st-key-ops_surface"] [data-testid="stIconMaterial"]{color:var(--ops-blue) !important}
.stApp input,.stApp textarea{color:var(--ops-ink) !important;-webkit-text-fill-color:var(--ops-ink)}
.stApp input::placeholder,.stApp textarea::placeholder{color:#6B76A8 !important;-webkit-text-fill-color:#6B76A8}
span.ops-red,.stApp span.ops-red{color:var(--ops-coral) !important;font-weight:700}
</style>
"""

# 화이트 모드: 원래 흰 화면 그대로, 포인트 색만 진도표 메이커 코발트 + 같은 글꼴
OPS_WHITE = """
<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;500;700&display=swap');
:root{--c-teal:#2346D8;--c-teal-dark:#1A36B0;--c-teal-soft:#E8EDFC;--c-navy:#2346D8}
body *:not(.page-head-icon):not(.info-card-icon):not([data-testid*="Icon"]):not([data-testid*="icon"]):not([class*="material"]):not([class*="Icon"]){font-family:"IBM Plex Sans KR",system-ui,sans-serif !important}
button[data-variant][data-selected="true"]{background:#E8EDFC !important;border-color:#2346D8 !important}
button[data-variant][data-selected="true"] *{color:#2346D8 !important}
.ops-stat.hot{border-color:#2346D8 !important;background:#E8EDFC !important}
.ops-stat.hot b{color:#2346D8 !important}
[class*="st-key-card_"][class*="_amber"] [data-testid="stIconMaterial"]{background:#E8EDFC !important;color:#2346D8 !important}
span.ops-red{color:#D92D20 !important;font-weight:700}
</style>
"""
THEMES = {"블루": OPS_BLUE, "화이트": OPS_WHITE}


def ops_theme_css():
    return THEMES.get(st.session_state.get("ops_theme"), OPS_BLUE)


def theme_picker():
    """진도표 메이커처럼 블루 / 화이트 고르기 (이 기기에 기억)."""
    from core.remember import remember_ops_theme
    cur = st.session_state.get("ops_theme") if st.session_state.get("ops_theme") in THEMES else "블루"
    with st.container(key="ops_theme_pick"):
        pick = st.segmented_control("화면 색", list(THEMES), default=cur, key=f"ops_theme_seg_{cur}",
                                    label_visibility="collapsed")
    if pick and pick != cur:
        st.session_state["ops_theme"] = pick
        remember_ops_theme(pick)
        st.rerun()


NAV = [("지금", "schedule", "학년별 어디서 뭐 하는지"), ("기록", "edit_note", "플래너 · 테스트 · 메모"), ("첨삭 대기", "rate_review", ""),
       ("리포트", "forum", "학부모 카톡 글"), ("명단", "groups", ""), ("계정", "badge", "선생님 · 조교 아이디")]


def _nav():
    """역할별 메뉴: 조교는 리포트·계정 없음. 선생님·총괄은 전부."""
    if is_assistant():
        return [n for n in NAV if n[0] not in ("리포트", "계정")]
    return NAV


def render_ops():
    aid = teacher_academy_id()
    st.markdown(OPS_CSS + ops_theme_css(), unsafe_allow_html=True)
    theme_picker()
    students = list_students(aid)
    today = _today().isoformat()
    days = day_rows(aid, today)
    waiting = [t for t in tests_waiting(aid) if t.get("student_id") in {s["id"] for s in students}]
    names = _teachers(aid)
    mine_n = len([t for t in waiting if _is_mine(t, _me(), names)]) if _sees_only_mine() else len(waiting)
    now = datetime.now(KST)
    render_page_header("dashboard", f"{get_branding()['academy_name']} 1to7", f"{now.month}월 {now.day}일 ({WEEK[now.weekday()]}) · {_me()}")
    att = [_att(days.get(s["id"])) for s in students]
    _stats([(att.count("출석"), "출석", False), (att.count("결석"), "결석", False),
            (att.count("미확인"), "출결 확인 전", bool(att.count("미확인"))), (mine_n, "내 첨삭 대기" if _sees_only_mine() else "첨삭 대기", bool(mine_n))])

    nav = _nav()
    if st.session_state.get("ops_tab") not in [n[0] for n in nav]:
        st.session_state["ops_tab"] = "기록" if students else "명단"
    tab = st.session_state["ops_tab"]
    subs = {"첨삭 대기": (f"내 것 {mine_n}건" if _sees_only_mine() else f"{mine_n}건 기다리는 중")
                      if mine_n else ("내 것 없음" if _sees_only_mine() else "기다리는 것 없음"),
            "명단": f"{len(students)}명"}
    grid = [c for _ in range((len(nav) + 1) // 2) for c in st.columns(2)]
    for col, (name, icon, sub) in zip(grid, nav):
        on = "_on" if name == tab else ""
        if col.button(f"**{name}**  \n{sub or subs.get(name, '')}", icon=f":material/{icon}:",
                      key=f"card_opsnav_{NAV.index((name, icon, sub))}{on}", use_container_width=True):
            st.session_state["ops_tab"] = name
            st.rerun()

    flash = st.session_state.pop("ops_flash", None)
    if flash:
        (st.success if flash[0] == "ok" else st.error)(flash[1])
    if tab == "계정":
        render_accounts(aid)
        return
    if not students and tab != "명단":
        st.info("명단에 학생이 아직 없어요. " + ("선생님께 명단 등록을 부탁해 주세요." if is_assistant()
                                           else "먼저 '명단'에서 1to7 학생을 등록해 주세요."))
        return
    if tab == "지금":
        _grade_board(aid, students, today)
        return
    if tab == "첨삭 대기":
        _waiting(aid, students, waiting, today)
    else:
        {"기록": _record, "리포트": _report, "명단": _roster}[tab](aid, students, days, today)


# ---------- 지금: 학년별로 어디서 뭐 하는지 ----------
ACTIVITIES = {"수업": "school", "특강": "auto_awesome", "자습": "menu_book", "테스트": "quiz",
              "쉬는 시간": "coffee", "식사": "restaurant", "하원": "home"}
ROOMS = ["큰 수학교실", "영어 교실", "작은 자습실", "잉글루 교실", "변선생님 교실", "한국사·고등국어 교실", "과학교실"]


def _grade_board(aid, students, today):
    """학년 카드 하나에 '수업 · 큰 수학교실 · 14:30부터'. 누르면 바꾸기 (여러 학년 한 번에도)."""
    grades = [g for g in GRADES if any(s.get("grade") == g for s in students)] + \
        sorted({s.get("grade") for s in students if s.get("grade") and s.get("grade") not in GRADES})
    if not grades:
        return
    status = grade_status_all(aid)
    if status is None:
        st.caption("학년별 '지금' 판을 쓰려면 Supabase에서 migrations/017_ops_grade_status.sql을 한 번 실행해 주세요.")
        return
    now = datetime.now(KST)
    st.markdown(f"**지금** · {now.hour - 12 if now.hour > 12 else now.hour}:{now.minute:02d} 기준")
    cols = [c for _ in range((len(grades) + 1) // 2) for c in st.columns(2)]
    for col, g in zip(cols, grades):
        r = status.get(g) or {}
        try:
            at = datetime.fromisoformat(str(r.get("updated_at")).replace("Z", "+00:00")).astimezone(KST)
        except Exception:
            at = None
        live = bool(at and at.date().isoformat() == today and r.get("activity"))
        n = sum(1 for s in students if s.get("grade") == g)
        plan = plan_name(g)
        slot = now_slot(g, now)
        # 손으로 바꾼 게 있으면 다음 시간표 칸이 시작될 때까지 그게 우선
        manual = live and (not slot or not slot["start"] or f"{at.hour:02d}:{at.minute:02d}" >= slot["start"])
        if manual:
            bits = [r["activity"], r.get("room"), r.get("note"), f"{at.hour}:{at.minute:02d}부터 · 직접"]
            line = " · ".join(b for b in bits if b)
            act = r["activity"]
        elif slot and slot["activity"]:
            act = slot["activity"]
            if act == "하원":
                line = f"하원 · {clock(slot['start'])}"
            else:
                line = f"{label(act, slot['subj'])} · ~{clock(slot['end'])}" if slot["end"] else label(act, slot["subj"])
                if slot["next"] and slot["next"] != "하원":
                    line += f" → {slot['next']}"
        elif slot:
            act = ""
            line = f"{clock(slot['end'])}부터 {slot['next']}"
        else:
            act = ""
            line = "아직 안 정함"
        icon = ACTIVITIES.get(act, "schedule")
        tone = "_amber" if act == "테스트" else "_alt" if act in ("", "하원") else ""
        pop_key = f"card_opsgrade_{GRADES.index(g) if g in GRADES else g}{tone}"
        if st.session_state.get("ops_close_grade") == g:
            st.session_state.pop("ops_close_grade")
            st.session_state[pop_key] = False
        with col.popover(f"**{g}** {n}명{f' · {plan}' if plan and plan != g else ''}  \n{line}", icon=f":material/{icon}:", use_container_width=True,
                         key=pop_key, on_change="rerun"):
            st.button("닫기", icon=":material/close:", key=f"ops_gclose_{g}", type="tertiary",
                      on_click=_close_card, args=(pop_key,))
            if manual and slot:
                if st.button("시간표대로 돌리기", icon=":material/event_repeat:", key=f"ops_gauto_{g}",
                             use_container_width=True):
                    set_grade_status(aid, [g], "", "", "", _me())
                    st.session_state["ops_flash"] = ("ok", f"{g}: 시간표대로 돌렸어요")
                    st.session_state["ops_close_grade"] = g
                    st.rerun()
            elif slot:
                st.caption(f"{plan} 시간표대로 바뀌는 중이에요. 바꾸면 다음 시간표 칸까지 직접 바꾼 게 보여요.")
            with st.form(f"ops_grade_{g}", border=False):
                a = st.pills("지금 하는 것", list(ACTIVITIES), default=r["activity"] if manual else None,
                             key=f"ops_gact_{g}")
                room = st.pills("어디서", ROOMS, default=r.get("room") if manual and r.get("room") in ROOMS else None,
                                key=f"ops_groom_{g}")
                room_etc = st.text_input("교실이 목록에 없으면", value=r.get("room") if manual and r.get("room")
                                         and r.get("room") not in ROOMS else "", key=f"ops_groom_etc_{g}")
                note = st.text_input("한 줄 (선택)", value=r.get("note") if manual else "",
                                     placeholder="예: 영어 단비T, 고2랑 같이", key=f"ops_gnote_{g}")
                also = st.pills("같이 옮길 학년", [x for x in grades if x != g], selection_mode="multi",
                                key=f"ops_galso_{g}")
                if st.form_submit_button("바꾸기", type="primary", use_container_width=True):
                    if not a:
                        st.session_state["ops_flash"] = ("error", "지금 하는 것을 골라 주세요.")
                    else:
                        targets = [g] + list(also or [])
                        where = room_etc.strip() or room or ""
                        if set_grade_status(aid, targets, a, "" if a == "하원" else where, note.strip(), _me()):
                            st.session_state["ops_flash"] = ("ok", f"{', '.join(targets)}: {a}"
                                                             + (f" · {where}" if where and a != "하원" else ""))
                            st.session_state["ops_close_grade"] = g
                        else:
                            st.session_state["ops_flash"] = ("error", "저장하지 못했어요. 잠시 후 다시 눌러 주세요.")
                    st.rerun()

    _today_tables(grades, now)


TT_CSS = """
<style>
.stApp table.ops-tt{border-collapse:separate !important;border-spacing:3px !important;width:100%;font-size:0.72rem;line-height:1.25;
  table-layout:fixed;border:0 !important;margin:0 !important;background:transparent !important}
.stApp table.ops-tt tr,.stApp table.ops-tt thead,.stApp table.ops-tt tbody{background:transparent !important;border:0 !important}
.stApp table.ops-tt th{border:0 !important;background:transparent !important}
.stApp table.ops-tt col.tc{width:2.4rem}
.stApp table.ops-tt th{font-weight:700;color:var(--ops-ink,var(--c-ink)) !important;padding:0.15rem 0 0.35rem;text-align:center}
.stApp table.ops-tt th small{display:block;font-weight:400;color:var(--ops-mut,var(--c-muted)) !important;font-size:0.66rem}
.stApp table.ops-tt td{border-radius:10px;padding:0.32rem 0.05rem;text-align:center;vertical-align:middle;word-break:keep-all;
  background:#F7F9FF !important;border:1px solid #C5D1F5 !important;color:var(--ops-ink,var(--c-ink)) !important}
.stApp table.ops-tt td.t{background:transparent !important;border:0 !important;color:var(--ops-mut,var(--c-muted)) !important;text-align:right;padding-right:0.3rem;font-weight:500}
.stApp table.ops-tt td.k-수업{font-weight:700}
.stApp table.ops-tt td.k-특강{font-weight:700;color:var(--c-teal) !important}
.stApp table.ops-tt td.k-테스트{font-weight:700;color:var(--ops-coral,#D92D20) !important}
.stApp table.ops-tt td.k-자습{color:var(--ops-mut,var(--c-muted)) !important}
.stApp table.ops-tt td.k-쉬는,.stApp table.ops-tt td.k-하원,.stApp table.ops-tt td.e{background:transparent !important;border:1px dashed #C5D1F5 !important;color:#8A93B8 !important}
.stApp table.ops-tt td.now{background:var(--c-teal) !important;border-color:var(--c-teal) !important;color:#FFFFFF !important}
.stApp table.ops-tt tr.now td.t{color:var(--c-teal) !important;font-weight:700}
</style>
"""


def _short(act, subj):
    """표 칸용 짧은 이름: 수학 / 영어특강 / 테스트 / 영어평가 / 휴식."""
    if act == "수업":
        return subj or "수업"
    if act == "특강":
        return f"{subj}특강"
    if act == "테스트":
        return subj.replace(" 주간평가", "평가") if "주간평가" in subj else "테스트"
    return {"쉬는 시간": "휴식"}.get(act, act)


def _today_tables(grades, now):
    """오늘 전체 학년 시간표를 한 표로 (가로: 학년, 세로: 시각). 기존 연한 파랑 판·알약 칸 스타일, 지금 칸은 파랑."""
    wd = now.weekday()
    cols = []
    for g in grades:
        p = plan_name(g)
        if p and wd in TIMETABLE.get(p, {}) and all(c[1] != p for c in cols):
            cols.append((g, p))
    if not cols:
        st.caption("오늘은 시간표가 없는 날이에요.")
        return
    days = {p: TIMETABLE[p][wd] for _, p in cols}
    marks = sorted({start for d in days.values() for start, _ in d})
    hhmm = f"{now.hour:02d}:{now.minute:02d}"

    def slot_at(d, t):
        k = max((i for i, (start, _) in enumerate(d) if start <= t), default=None)
        return k

    # 줄마다 학년별 칸 번호 → 같은 칸이 이어지면 rowspan으로 합침
    grid = [[slot_at(days[p], t) for _, p in cols] for t in marks]
    now_row = max((r for r, t in enumerate(marks) if t <= hhmm), default=None)
    if now_row is not None and marks[now_row] == marks[-1] and hhmm >= marks[-1]:
        now_row = len(marks) - 1
    head = "".join(f"<th>{html.escape(p)}<small>{html.escape(g)}</small></th>" for g, p in cols)
    body = []
    for r, t in enumerate(marks):
        tds = [f'<td class="t">{clock(t)}</td>']
        for c, (_, p) in enumerate(cols):
            k = grid[r][c]
            if r > 0 and grid[r - 1][c] == k:
                continue  # 위 칸과 합쳐짐
            span = 1
            while r + span < len(marks) and grid[r + span][c] == k:
                span += 1
            if k is None:
                tds.append(f'<td rowspan="{span}" class="e"></td>')
                continue
            act, subj = days[p][k][1]
            is_now = now_row is not None and r <= now_row < r + span
            cls = f"k-{act.split()[0]}" + (" now" if is_now else "")
            tds.append(f'<td rowspan="{span}" class="{cls}">{html.escape(_short(act, subj))}</td>')
        body.append(f'<tr class="{"now" if r == now_row else ""}">' + "".join(tds) + "</tr>")
    st.markdown(f"**오늘 시간표** ({WEEK[wd]})")
    with st.container(border=True, key="ops_surface_tt"):
        st.caption("파란 칸이 지금 · 굵은 글씨 수업 · 파란 글씨 특강")
        st.markdown(TT_CSS + '<table class="ops-tt"><colgroup><col class="tc"></colgroup><thead><tr><th></th>' + head +
                    "</tr></thead><tbody>" + "".join(body) + "</tbody></table>", unsafe_allow_html=True)


# ---------- ① 기록: 학생 누르고 플래너·테스트·메모 중 필요한 것만 ----------
def _summary(d, tests, memos):
    bits = []
    if d.get("planner_done"):
        bits.append(f"플래너 {d.get('planner_rate', '')}%")
    bits += [f"{t.get('title') or '테스트'} {t.get('score', '')}".strip() for t in tests]
    if memos:
        bits.append(f"메모 {len(memos)}")
    return " · ".join(bits)


def _close_card(pop_key):
    """학생 카드(팝업) 닫기: 잘못 눌러 열었을 때."""
    st.session_state[pop_key] = False


def _who(d, tests, memos):
    """오늘 이 학생 기록을 남긴 사람들 (출결·플래너·테스트·메모, 겹치면 한 번만). 예: '김민지, 다혜T'"""
    names = [d.get("updated_by"), d.get("planner_by")] + [t.get("created_by") for t in tests] + \
        [m.get("author") for m in memos]
    return ", ".join(dict.fromkeys(n for n in names if n))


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
    today_memos = memos_on_day(aid, today)
    for s in students:
        if pick in ("중등", "고등") and not s.get("grade", "").startswith(pick[0]):
            continue
        d = days.get(s["id"], {})
        # 여러 개 쌓여 있던 날은 가장 최근 것이 '오늘 기록' (저장하면 그걸 고침)
        t_today = sorted((t for t in week_tests if t["student_id"] == s["id"] and str(t.get("day")) == today),
                         key=lambda t: str(t.get("started_at") or ""), reverse=True)
        m_today = sorted(today_memos.get(s["id"], []), key=lambda m: str(m.get("created_at") or ""), reverse=True)
        att = _att(d)
        if (pick == "출결 확인 전" and att != "미확인") or (pick == "결석" and att != "결석"):
            continue
        summ = _summary(d, t_today, m_today)
        done = bool(summ)
        line = {"결석": "결석", "미확인": "출결 확인 전"}.get(att) or (summ if done else "출석 · 아직 기록 없음")
        who = _who(d, t_today, m_today)
        if who and att != "미확인":
            line += f" · {who}"
        icon = {"결석": "person_off", "미확인": "pending"}.get(att, "task_alt" if done else "how_to_reg")
        tone = {"결석": "_alt", "미확인": "_amber"}.get(att, "")
        pop_key = f"card_opsrow_{s['id']}{tone}"
        if st.session_state.get("ops_close_card") == s["id"]:  # 저장하고 나면 닫힌 채로
            st.session_state.pop("ops_close_card")
            st.session_state[pop_key] = False
        with st.popover(f"**{s['name']}** {s.get('grade', '')}  \n{line}", icon=f":material/{icon}:",
                        use_container_width=True, key=pop_key, on_change="rerun"):
            st.button("닫기", icon=":material/close:", key=f"ops_close_{s['id']}", type="tertiary",
                      on_click=_close_card, args=(pop_key,))
            hist = []
            for r in sorted((r for r in week_days if r["student_id"] == s["id"] and r.get("planner_done")),
                            key=lambda r: r["day"]):
                hist.append(f"{WEEK[datetime.fromisoformat(str(r['day'])).weekday()]} 플래너 {r.get('planner_rate', '')}%")
            for t in (t for t in week_tests if t["student_id"] == s["id"]):
                hist.append(f"{WEEK[datetime.fromisoformat(str(t['day'])).weekday()]} {t.get('title', '')} {t.get('score', '')}")
            if hist:
                st.caption("이번 주: " + " · ".join(hist))
            # 하루에 한 기록: 오늘 저장한 게 있으면 그 값이 채워진 채로 열리고, 저장하면 그 기록을 고친다
            t0 = t_today[0] if t_today else {}
            names = _teachers(aid)
            past = [t.get("teacher") for t in sorted((t for t in week_tests if t["student_id"] == s["id"]),
                                                       key=lambda t: str(t.get("day")), reverse=True)]
            t_def = next((n for n in [t0.get("teacher")] + past if n in names), None) or \
                (names[0] if len(names) == 1 else None)
            m_parts = [p.strip() for p in (m_today[0].get("text") or "").split("·")] if m_today else []
            m_tags = [p for p in m_parts if p in MEMO_TAGS]
            m_extra = " · ".join(p for p in m_parts if p and p not in MEMO_TAGS)
            ver = abs(hash((str(d.get("planner_rate")), t0.get("id"), t0.get("score"), t0.get("wrong"),
                            m_today[0].get("text") if m_today else ""))) % 10**8
            if d or t_today or m_today:
                st.caption("오늘 기록이 이미 있어요. 바꿀 것만 고치고 저장하면 오늘 기록이 바뀌어요 (새로 쌓이지 않아요).")
            if len(t_today) > 1:
                st.caption(f"오늘 첨삭 기록이 {len(t_today)}개예요 (선생님별). 여기서는 첫 번째만 고치고, "
                           "나머지는 '첨삭 대기'나 리포트의 기록 고치기에서 고쳐요.")
            with st.form(f"ops_rec_{s['id']}", border=False):
                att_pick = st.pills("출결", ["출석", "결석"], default=None if att == "미확인" else att,
                                    key=f"ops_att_{s['id']}_{att}")
                rate = st.pills("플래너 달성 (확인했으면)", [100, 80, 60, 40, 20, 0], format_func=lambda v: f"{v}%",
                                default=d.get("planner_rate") if d.get("planner_done") else None,
                                key=f"ops_rate_{s['id']}_{ver}")
                c1, c2 = st.columns(2)
                title = c1.text_input("테스트", value=t0.get("title") or "", placeholder="예: 나머지정리 미니",
                                      key=f"ops_title_{s['id']}_{ver}")
                score = c2.text_input("점수", value=t0.get("score") or "", placeholder="예: 7/10",
                                      key=f"ops_score_{s['id']}_{ver}")
                wrong = st.text_input("틀린 문항 (선생님 첨삭이 필요하면)", value=t0.get("wrong") or "",
                                      placeholder="예: 3, 7, 9", key=f"ops_wrong_{s['id']}_{ver}")
                pick = st.pills("누구에게 첨삭 (틀린 문항이 있으면)", names, default=t_def,
                                key=f"ops_tch_{s['id']}_{ver}") if names else None
                tags = st.pills("메모 (눌러서 여러 개)", MEMO_TAGS, selection_mode="multi", default=m_tags,
                                key=f"ops_tags_{s['id']}_{ver}")
                extra = st.text_input("더 적을 게 있으면", value=m_extra, placeholder="예: 다음 주 인수분해 보충",
                                      key=f"ops_extra_{s['id']}_{ver}")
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
                    for extra_row in m_today[1:]:
                        results.append(delete_memo(extra_row["id"]))
                    # 틀린 문항만 적어도 첨삭 대기로 넘어가게 (테스트 이름·점수는 없어도 됨)
                    if title.strip() or score.strip() or wrong.strip():
                        need = bool(wrong.strip())
                        # 이미 첨삭 끝낸 기록을 틀린 문항 그대로 다시 저장하면 첨삭 끝 상태 유지
                        keep_done = t0 and t0.get("status") == "done" and (t0.get("wrong") or "") == wrong.strip()
                        tch = (pick or "") if need else (t0.get("teacher") or "")
                        keep_done = keep_done and (t0.get("teacher") or "") == tch
                        changed = not t0 or (t0.get("title"), t0.get("score"), t0.get("wrong"), t0.get("teacher") or "") \
                            != (title.strip() or "테스트", score.strip(), wrong.strip(), tch)
                        results.append(add_test(aid, s["id"], today, title.strip() or "테스트", score.strip(),
                                                wrong.strip(), tch, "review" if need and not keep_done else "done", me,
                                                test_id=t0.get("id")))
                        if changed:
                            done.append("테스트 고침" if t0 else (f"{tch} 첨삭 대기로 넘김" if tch else
                                                              "첨삭 대기로 넘김 (담당 미정)") if need else "테스트")
                    elif t0:
                        results.append(delete_test(t0["id"]))
                        done.append("테스트 지움")
                    memo_text = " · ".join(list(tags or []) + ([extra.strip()] if extra.strip() else []))
                    if memo_text:
                        if not m_today or (m_today[0].get("text") or "") != memo_text:
                            results.append(add_memo(aid, s["id"], today, memo_text, me))
                            done.append("메모 고침" if m_today else "메모")
                    elif m_today:
                        results.append(delete_memo(m_today[0]["id"]))
                        done.append("메모 지움")
                    if not results or all(results):
                        st.session_state["ops_close_card"] = s["id"]
                    if results and not all(results):
                        st.session_state["ops_flash"] = ("error", f"{s['name']} 저장 중 일부가 실패했어요. "
                                                         "잠시 후 다시 눌러 주세요.")
                    elif done:
                        st.session_state["ops_flash"] = ("ok", f"{s['name']}: " + " · ".join(done) + " 저장했어요")
                    elif d or t_today or m_today:
                        st.session_state["ops_flash"] = ("ok", f"{s['name']}: 바뀐 게 없어요 (오늘 기록 그대로)")
                    else:
                        st.session_state["ops_flash"] = ("error", "저장할 내용이 없어요. 플래너·테스트·틀린 문항·메모 중 "
                                                         "하나는 넣어 주세요.")
                    st.rerun()
            if d or t_today or m_today:
                _delete_buttons(f"r{s['id']}", f"r{s['id']}_all", lambda: _wipe_day(s["id"], today, t_today, m_today),
                                "오늘 기록을", label="오늘 기록 지우기")


# ---------- 잘못 넣은 기록 고치기 · 지우기 (기록 팝업·첨삭 대기·리포트에서 같이 씀) ----------
def _fix_done(msg, scope):
    st.session_state["ops_flash"] = ("ok", msg)
    st.session_state[f"ops_fix_ver_{scope}"] = st.session_state.get(f"ops_fix_ver_{scope}", 0) + 1
    st.session_state.pop(f"ops_fix_confirm_{scope}", None)
    st.rerun()


def _fix_fail(msg="저장하지 못했어요. 잠시 후 다시 눌러 주세요."):
    st.session_state["ops_flash"] = ("error", msg)
    st.rerun()


def _delete_buttons(scope, uid, do_delete, what, label="지우기"):
    """지우기는 한 번 더 확인하고 지운다 (잘못 눌러도 바로 사라지지 않게)."""
    ck = f"ops_fix_confirm_{scope}"
    if st.session_state.get(ck) != uid:
        if st.button(label, icon=":material/delete:", key=f"ops_fix_del_{uid}", use_container_width=True):
            st.session_state[ck] = uid
            st.rerun()
        return
    st.warning(f"{what} 지울까요? 지우면 되돌릴 수 없어요.")
    if st.button("네, 지울게요", icon=":material/delete:", type="primary", key=f"ops_fix_yes_{uid}",
                 use_container_width=True):
        if do_delete():
            _fix_done(f"{what} 지웠어요", scope)
        _fix_fail("지우지 못했어요. 잠시 후 다시 눌러 주세요.")
    if st.button("취소", key=f"ops_fix_no_{uid}", use_container_width=True):
        st.session_state.pop(ck, None)
        st.rerun()


def _edit_test(t, scope, uid, names=None):
    c1, c2 = st.columns(2)
    title = c1.text_input("테스트", value=t.get("title") or "", key=f"ops_fix_title_{uid}")
    score = c2.text_input("점수", value=t.get("score") or "", key=f"ops_fix_score_{uid}")
    wrong = st.text_input("틀린 문항", value=t.get("wrong") or "", key=f"ops_fix_wrong_{uid}")
    state = st.pills("첨삭", ["첨삭 대기", "첨삭 끝"], default="첨삭 대기" if t.get("status") == "review" else "첨삭 끝",
                     key=f"ops_fix_state_{uid}") if wrong.strip() else "첨삭 끝"
    names = names if names is not None else _teachers(t.get("academy_id"))
    cur = t.get("teacher") if t.get("teacher") in names else None
    tch = st.pills("누구에게 첨삭", names, default=cur, key=f"ops_fix_tch_{uid}") if names and wrong.strip() else cur
    if st.button("고친 대로 저장", type="primary", key=f"ops_fix_save_{uid}", use_container_width=True):
        ok = update_test(t["id"], title=title.strip() or "테스트", score=score.strip(), wrong=wrong.strip(),
                         teacher=tch or (t.get("teacher") or ""),
                         status="review" if state == "첨삭 대기" and wrong.strip() else "done")
        _fix_done("테스트 기록을 고쳤어요", scope) if ok else _fix_fail()
    _delete_buttons(scope, uid, lambda: delete_test(t["id"]), "이 테스트 기록을")


def _wipe_day(sid, day, tlist, mlist):
    """그날 이 학생 기록(출결·플래너·테스트·메모)을 모두 지운다."""
    ok = clear_day(sid, day)
    for t in tlist:
        ok = delete_test(t["id"]) and ok
    for m in mlist:
        ok = delete_memo(m["id"]) and ok
    return ok


def _day_label(drow, tlist, mlist):
    parts = []
    if drow and _att(drow) != "미확인":
        parts.append(_att(drow))
    if drow and drow.get("planner_done"):
        parts.append(f"플래너 {drow.get('planner_rate')}%")
    if tlist:
        t = tlist[0]
        parts.append(f"{t.get('title') or '테스트'} {t.get('score') or ''}".strip())
    if mlist:
        parts.append(mlist[0].get("text") or "")
    return " · ".join(p for p in parts if p) or "기록 없음"


def _edit_whole_day(aid, sid, day, drow, tlist, mlist, scope, uid):
    """그날 기록 하나를 통째로 고친다 (출결·플래너·테스트·메모가 한 기록)."""
    drow = drow or {}
    t0 = tlist[0] if tlist else {}
    m0 = mlist[0] if mlist else {}
    att = _att(drow) if drow else "미확인"
    c_att = st.pills("출결", ["출석", "결석", "출결 확인 전"], default=att if att != "미확인" else "출결 확인 전",
                     key=f"ops_fix_att_{uid}")
    rate = st.pills("플래너 달성", [100, 80, 60, 40, 20, 0], format_func=lambda v: f"{v}%",
                    default=drow.get("planner_rate") if drow.get("planner_done") else None, key=f"ops_fix_rate_{uid}")
    c1, c2 = st.columns(2)
    title = c1.text_input("테스트", value=t0.get("title") or "", key=f"ops_fix_title_{uid}")
    score = c2.text_input("점수", value=t0.get("score") or "", key=f"ops_fix_score_{uid}")
    wrong = st.text_input("틀린 문항", value=t0.get("wrong") or "", key=f"ops_fix_wrong_{uid}")
    memo = st.text_input("메모", value=m0.get("text") or "", key=f"ops_fix_memo_{uid}")
    if st.button("고친 대로 저장", type="primary", key=f"ops_fix_save_{uid}", use_container_width=True):
        me = _me()
        if c_att in (None, "출결 확인 전") and rate is None:
            ok = clear_day(sid, day)
        else:
            ok = upsert_day(aid, sid, day, me, status="결석" if c_att == "결석" else "등원",
                            planner_done=rate is not None, planner_rate=rate, planner_by=me if rate is not None else "")
        # 예전에 여러 개 쌓인 것은 하나만 남기고 정리
        for extra in tlist[1:]:
            ok = delete_test(extra["id"]) and ok
        for extra in mlist[1:]:
            ok = delete_memo(extra["id"]) and ok
        if title.strip() or score.strip() or wrong.strip():
            keep_done = t0 and t0.get("status") == "done" and (t0.get("wrong") or "") == wrong.strip()
            ok = add_test(aid, sid, day, title.strip() or "테스트", score.strip(), wrong.strip(),
                          get_branding()["tutor_name"], "review" if wrong.strip() and not keep_done else "done",
                          me) and ok
        elif t0:
            ok = delete_test(t0["id"]) and ok
        if memo.strip():
            ok = add_memo(aid, sid, day, memo, me) and ok
        elif m0:
            ok = delete_memo(m0["id"]) and ok
        _fix_done("그날 기록을 고쳤어요", scope) if ok else _fix_fail()
    _delete_buttons(scope, uid, lambda: _wipe_day(sid, day, tlist, mlist), "그날 기록을", label="그날 기록 지우기")


def _fix_records(aid, drows, trows, mrows, scope, show_day=True):
    """한 학생의 기록을 날짜별로 하나씩 보여 주고, 눌러서 통째로 고치거나 지운다."""
    def newest(rows, col):
        return sorted(rows, key=lambda r: str(r.get(col) or ""), reverse=True)
    days = sorted({str(r["day"]) for r in list(drows) + list(trows) + list(mrows)})
    items = []
    for day in days:
        drow = next((r for r in drows if str(r["day"]) == day), None)
        tl = newest([t for t in trows if str(t["day"]) == day], "started_at")
        ml = newest([m for m in mrows if str(m["day"]) == day], "created_at")
        if not tl and not ml and (not drow or (_att(drow) == "미확인" and not drow.get("planner_done"))):
            continue
        sid = (drow or (tl[0] if tl else ml[0]))["student_id"]
        items.append((day, sid, drow, tl, ml))
    if not items:
        st.caption("고칠 기록이 없어요.")
        return

    def name(i):
        day, _, drow, tl, ml = items[i]
        txt = _day_label(drow, tl, ml)
        txt = txt if len(txt) <= 26 else txt[:25] + "…"
        return f"{WEEK[datetime.fromisoformat(day).weekday()]} · {txt}" if show_day else txt
    pick = st.pills("고칠 날을 누르세요", list(range(len(items))), format_func=name,
                    key=f"ops_fix_pick_{scope}_{st.session_state.get(f'ops_fix_ver_{scope}', 0)}")
    if pick is None:
        return
    day, sid, drow, tl, ml = items[pick]
    _edit_whole_day(aid, sid, day, drow, tl, ml, scope, f"{scope}_{day}")

# ---------- ② 첨삭 대기: 조교가 넘긴 것 (날짜 상관없이 안 끝난 것) ----------
def _waiting(aid, students, waiting, today):
    by_id = {s["id"]: s for s in students}
    names, me = _teachers(aid), _me()
    with st.expander("첨삭할 학생 넘기기", icon=":material/person_add:", expanded=not waiting):
        with st.form("ops_send_review", border=False, clear_on_submit=True):
            sid = st.selectbox("학생", list(by_id), format_func=lambda i: f"{by_id[i]['name']} {by_id[i].get('grade', '')}")
            c1, c2 = st.columns(2)
            title = c1.text_input("테스트·숙제", placeholder="예: 개념원리 p.84")
            score = c2.text_input("점수 (있으면)", placeholder="예: 7/10")
            wrong = st.text_input("틀린 문항", placeholder="예: 3, 7, 9")
            pick = st.pills("누구에게", names, default=names[0] if len(names) == 1 else None) if names else None
            if st.form_submit_button("첨삭 대기로 넘기기", type="primary", use_container_width=True):
                if not wrong.strip():
                    st.session_state["ops_flash"] = ("error", "틀린 문항을 적어 주세요.")
                elif names and not pick:
                    st.session_state["ops_flash"] = ("error", "누구에게 첨삭 받을지 골라 주세요.")
                elif add_test(aid, sid, today, title.strip() or "테스트", score.strip(), wrong.strip(),
                              pick or "", "review", me):
                    st.session_state["ops_flash"] = ("ok", f"{by_id[sid]['name']} → {pick or '담당 미정'} 첨삭 대기로 넘겼어요")
                else:
                    st.session_state["ops_flash"] = ("error", "저장하지 못했어요. 같은 날 같은 선생님 첨삭이 이미 있으면 "
                                                              "그 기록을 고쳐 주세요.")
                st.rerun()
    if _sees_only_mine():
        view = st.segmented_control("보기", ["내 첨삭", "전체"], default="내 첨삭", key="ops_wait_view",
                                    label_visibility="collapsed") or "내 첨삭"
    else:
        view = st.segmented_control("보기", ["전체"] + names, default="전체", key="ops_wait_view_all",
                                    label_visibility="collapsed") or "전체"
    if view == "내 첨삭":
        shown = [t for t in waiting if _is_mine(t, me, names)]
    elif view == "전체":
        shown = waiting
    else:
        shown = [t for t in waiting if (t.get("teacher") or "") == view]
    if not shown:
        st.success("첨삭 기다리는 학생이 없어요." if view != "내 첨삭" else
                   "내 첨삭 대기가 없어요." + (f" (다른 선생님 것 {len(waiting)}건은 '전체'에서)" if waiting else ""))
        return
    for t in shown:
        s = by_id[t["student_id"]]
        who = (t.get("teacher") or "").strip()
        to = f"→ {who}" if who in names else "담당 미정"
        with st.container(border=True, key=f"ops_surface_w{t['id']}"):
            st.markdown(f"**{html.escape(s['name'])}** {html.escape(s.get('grade', ''))} · {html.escape(t.get('title') or '')}"
                        f"  **{html.escape(t.get('score') or '')}**  \n"
                        f"<span class='ops-red'>틀린 문항 {html.escape(t.get('wrong') or '-')}</span> · {_wait_text(t)} · "
                        f"{html.escape(t.get('created_by') or '')} 채점 · **{html.escape(to)}**", unsafe_allow_html=True)
            if st.button("첨삭 끝", icon=":material/check:", type="primary", key=f"ops_rev_{t['id']}",
                         use_container_width=True):
                update_test(t["id"], status="done")
                rm = _review_memo(t)
                prev = (memos_on_day(aid, today).get(t["student_id"]) or [{}])[0].get("text") or ""
                add_memo(aid, t["student_id"], today, prev if rm in prev else " · ".join(x for x in (prev, rm) if x),
                         _me())
                st.rerun()
            fk = f"ops_wfix_{t['id']}"
            if st.session_state.get(fk):
                _edit_test(t, f"w{t['id']}", f"w{t['id']}", names)
            elif st.button("고치기 · 다른 선생님께 · 지우기", icon=":material/edit:", key=f"{fk}_btn",
                           use_container_width=True):
                st.session_state[fk] = True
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

    with st.expander("이 주 기록 고치기 · 지우기 (하루에 기록 하나)", icon=":material/edit:"):
        _fix_records(aid, drows, trows, mrows, f"p{sid}{s_iso}")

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
    if is_assistant():  # 조교는 보기만
        by_grade = {}
        for s in students:
            by_grade.setdefault(s.get("grade") or "학년 없음", []).append(s["name"])
        for g in GRADES + [k for k in by_grade if k not in GRADES]:
            if by_grade.get(g):
                st.markdown(f"**{g}** {len(by_grade[g])}명  \n{' '.join(by_grade[g])}")
        st.caption("명단 추가·학년 옮기기는 선생님이 해요.")
        return
    with st.container(border=True, key="ops_surface_roster"):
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
