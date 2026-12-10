"""👥 1to7 계정 — 선생님·조교 아이디를 1to7 안에서 바로 만들고, 카톡으로 보낼 안내 글까지.

  계정     : 선생님·총괄 관리자 (조교는 X). 자기 학원 계정만. 이름·아이디·역할(선생님/조교) → 임시 비밀번호 + 카톡 안내 글 복사
  내 비밀번호 : 선생님·조교가 임시 비밀번호를 자기 것으로 바꾸기
  사용법    : 처음 쓰는 사람용 짧은 설명 (역할마다 다르게)

조교(assistant)는 기록·첨삭 대기·명단 보기만 한다. 리포트(학부모 글)·명단 고치기·PROOV 선생님 화면은 못 들어감.
"""
from datetime import datetime

import streamlit as st

from core.config import KST
from core.teachers import (ROLES, change_own_password, create_teacher, is_assistant, is_owner, list_teachers,
                           reset_teacher_password, roles_enabled, set_teacher_active, set_teacher_role)

OPS_APP_URL = str(st.secrets.get("OPS_APP_URL", "") or "").strip() or "https://alchan-1to7.streamlit.app"

ROLE_DESC = {
    "assistant": "기록 · 첨삭 대기 · 명단 보기 (리포트·명단 고치기 X)",
    "teacher": "1to7 전부 + PROOV 선생님 화면",
}

HELP = {
    "assistant": [
        ("지금", "학년별로 어디서 뭐 하는지와 오늘 전체 시간표. 시간표대로 저절로 바뀌고, 일정이 바뀌면 학년 카드를 눌러 [바꾸기]."),
        ("출결", "맨 위 '출결 한 번에 체크'에서 온 학생 이름을 누르고 [출석]. 안 온 학생은 [결석]."),
        ("플래너 확인", "'기록'에서 학생 이름 누르기 → 플래너 달성 % 누르기 → [저장]."),
        ("테스트 채점", "같은 창에 테스트 이름·점수, 틀린 문항(예: 3, 7, 9)을 적고 '누구에게 첨삭'에서 선생님을 고른 뒤 [저장]. "
                    "그 선생님 '첨삭 대기'로 넘어가요. 같은 날 다른 과목도 필요하면 '첨삭 대기 → 첨삭할 학생 넘기기'에서 하나 더."),
        ("메모", "숙제 완료·집중 부족 같은 버튼을 누르거나 한 줄 적기. 학부모 리포트 재료가 돼요."),
        ("잘못 넣었을 때", "학생을 다시 눌러 고치고 [저장]하면 오늘 기록이 바뀌어요 (새로 쌓이지 않아요)."),
    ],
    "teacher": [
        ("지금", "학년별로 어디서 뭐 하는지와 오늘 전체 시간표. 시간표대로 저절로 바뀌고, 일정이 바뀌면 학년 카드를 눌러 [바꾸기]."),
        ("기록", "학생 이름 누르기 → 출결·플래너·테스트·메모 중 필요한 것만 → [저장]. 하루에 학생당 기록 하나."),
        ("첨삭 대기", "나에게 넘어온 학생만 보여요 ('전체'를 누르면 다 보여요). 첨삭하고 [첨삭 끝]을 누르면 메모에 남아요. "
                    "다른 선생님 과목이면 [고치기 · 다른 선생님께]에서 바꿔 넘겨요."),
        ("리포트", "학생·주를 고르면 한 주 기록이 모여요. [학부모님께 보낼 글 만들기] → 고치고 복사 → 카톡."),
        ("명단", "학년 누르고 이름만 쭉 쓰면 추가. 학년 옮기기·빼기는 학년 카드 안에서."),
    ],
}


def invite_text(name, login_id, temp_pw, role):
    """카톡으로 그대로 보낼 안내 글."""
    who = f"{name} 선생님" if role == "teacher" else f"{name} 조교님" if name else "조교님"
    steps = "\n".join(f"- {t}: {d}" for t, d in HELP[role][:5])
    return (
        f"[알찬 1to7 계정 안내] {who}\n\n"
        f"주소: {OPS_APP_URL}\n"
        f"아이디: {login_id}\n"
        f"임시 비밀번호: {temp_pw}\n\n"
        "처음 한 번만\n"
        "1. 휴대폰으로 위 주소를 열고 아이디·비밀번호로 로그인\n"
        "2. 홈 화면에 추가 (아이폰 Safari: 공유 버튼 → 홈 화면에 추가 / 갤럭시 Chrome: ⋮ → 홈 화면에 추가)\n"
        "3. 맨 아래 '내 비밀번호 바꾸기'에서 비밀번호 바꾸기\n"
        "한 번 로그인하면 그 휴대폰에서는 30일 동안 유지돼요.\n\n"
        f"이렇게 써요\n{steps}\n\n"
        "자세한 사용법은 앱 맨 아래 '사용법'에 있어요."
    )


def _show_invite(inv):
    st.success(f"{inv['name'] or inv['login_id']} {ROLES[inv['role']]} 계정 준비 완료")
    st.warning("임시 비밀번호는 지금만 보여요. 아래 글을 복사해서 카톡으로 보내 주세요.")
    st.caption("칸 오른쪽 위 복사 버튼 → 카톡에 붙여 넣기")
    st.code(invite_text(inv["name"], inv["login_id"], inv["pw"], inv["role"]), language=None, wrap_lines=True)
    if st.button("다 보냈어요 (닫기)", key="ops_acc_invite_close", use_container_width=True):
        st.session_state.pop("ops_invite", None)
        st.rerun()


def _last_login(t):
    iso = t.get("last_login_at")
    if not iso:
        return "아직 로그인 안 함"
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(KST)
        return f"마지막 로그인 {d.month}/{d.day}"
    except Exception:
        return ""


def render_accounts(aid):
    """선생님·총괄 관리자: 우리 학원 선생님·조교 계정 만들기 / 비밀번호 새로 / 역할 바꾸기 / 정지. 조교는 못 들어옴."""
    if is_assistant():
        st.info("계정은 선생님만 관리할 수 있어요.")
        return
    if not aid:
        st.error("학원 정보를 찾지 못했어요. PROOV 설정에서 학원을 먼저 만들어 주세요.")
        return
    if not roles_enabled():
        st.warning("조교 역할을 쓰려면 Supabase SQL Editor에서 migrations/015_staff_roles.sql을 한 번 실행해 주세요. "
                   "그 전에는 선생님 계정만 만들 수 있어요.")

    inv = st.session_state.get("ops_invite")
    if inv:
        with st.container(border=True, key="ops_surface_invite"):
            _show_invite(inv)

    with st.container(border=True, key="ops_surface_acc_new"):
        st.markdown("**새 계정 만들기**")
        with st.form("ops_acc_new", border=False, clear_on_submit=True):
            role = st.pills("역할", list(ROLES), format_func=ROLES.get, default="assistant") or "assistant"
            c1, c2 = st.columns(2)
            name = c1.text_input("이름", placeholder="예: 김민지")
            login_id = c2.text_input("아이디 (영문·숫자)", placeholder="예: minji")
            st.caption("조교: " + ROLE_DESC["assistant"] + "  \n선생님: " + ROLE_DESC["teacher"])
            if st.form_submit_button("계정 만들기", icon=":material/person_add:", type="primary",
                                     use_container_width=True):
                ok, msg, pw = create_teacher(aid, login_id, name, role)
                if ok:
                    st.session_state["ops_invite"] = {"name": name.strip(), "login_id": login_id.strip().lower(),
                                                      "pw": pw, "role": role}
                else:
                    st.session_state["ops_flash"] = ("error", msg)
                st.rerun()

    people = list_teachers(aid)
    st.markdown(f"**계정 {len(people)}개**")
    if not people:
        st.caption("아직 만든 계정이 없어요.")
    for t in people:
        role = t.get("role") or "teacher"
        on = t.get("is_active")
        head = f"**{t.get('display_name') or t['login_id']}** {ROLES[role]}{'' if on else ' · 정지됨'}"
        with st.popover(f"{head}  \n{t['login_id']} · {_last_login(t)}",
                        icon=":material/badge:" if on else ":material/block:",
                        use_container_width=True, key=f"card_opsacc_{t['id']}{'' if on else '_alt'}"):
            st.caption(ROLE_DESC[role])
            if st.button("비밀번호 새로 만들기 (안내 글 다시)", icon=":material/key:", key=f"ops_acc_pw_{t['id']}",
                         use_container_width=True):
                ok, pw = reset_teacher_password(t["id"])
                if ok:
                    st.session_state["ops_invite"] = {"name": t.get("display_name") or "", "login_id": t["login_id"],
                                                      "pw": pw, "role": role}
                else:
                    st.session_state["ops_flash"] = ("error", "비밀번호를 새로 만들지 못했어요.")
                st.rerun()
            if str(t["id"]) == str(st.session_state.get("teacher_id")):
                st.caption("내 계정이에요. 비밀번호는 맨 아래 '내 비밀번호 바꾸기'에서 바꿔요.")
                continue
            other = "teacher" if role == "assistant" else "assistant"
            if roles_enabled() and st.button(f"{ROLES[other]}(으)로 바꾸기", icon=":material/swap_horiz:",
                                             key=f"ops_acc_role_{t['id']}", use_container_width=True):
                ok = set_teacher_role(t["id"], other)
                st.session_state["ops_flash"] = ("ok", f"{t['login_id']}: {ROLES[other]}(으)로 바꿨어요") if ok \
                    else ("error", "역할을 바꾸지 못했어요.")
                st.rerun()
            label = "정지 (방학 끝난 조교 등)" if on else "다시 쓰게 하기"
            if st.button(label, icon=":material/block:" if on else ":material/check_circle:",
                         key=f"ops_acc_act_{t['id']}", use_container_width=True):
                ok = set_teacher_active(t["id"], not on)
                st.session_state["ops_flash"] = ("ok", f"{t['login_id']}: {'정지했어요' if on else '다시 쓸 수 있어요'}") \
                    if ok else ("error", "상태를 바꾸지 못했어요.")
                st.rerun()
    st.caption("정지하면 그 사람 휴대폰에 남아 있던 로그인도 다음에 열 때 풀려요. 남긴 기록은 그대로 있어요.")


def render_my_password():
    """선생님·조교: 임시 비밀번호를 내 비밀번호로."""
    if is_owner() or not st.session_state.get("teacher_id"):
        return
    with st.expander("내 비밀번호 바꾸기", icon=":material/key:"):
        with st.form("ops_my_pw", border=False, clear_on_submit=True):
            cur = st.text_input("지금 비밀번호 (받은 임시 비밀번호)", type="password")
            new = st.text_input("새 비밀번호 (8자 이상)", type="password")
            new2 = st.text_input("새 비밀번호 한 번 더", type="password")
            if st.form_submit_button("바꾸기", type="primary", use_container_width=True):
                if new != new2:
                    st.error("새 비밀번호 두 칸이 달라요.")
                else:
                    ok, msg = change_own_password(st.session_state["teacher_id"], cur, new)
                    (st.success if ok else st.error)(msg)


def render_help():
    role = "assistant" if is_assistant() else "teacher"
    with st.expander("사용법", icon=":material/help:"):
        for title, desc in HELP[role]:
            st.markdown(f"**{title}**  \n{desc}")
        st.markdown("**홈 화면에 추가**  \n아이폰 Safari: 공유 버튼 → 홈 화면에 추가 · 갤럭시 Chrome: ⋮ → 홈 화면에 추가")
        if role == "assistant":
            st.caption("리포트(학부모 글)와 명단 고치기는 선생님이 해요. 명단에 학생이 없으면 선생님께 말해 주세요.")
