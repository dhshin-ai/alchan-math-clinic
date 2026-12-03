"""🗺️ 이해도 지도 화면 + 👪 학부모 확인 화면 + 선생님용 학생별 관리.

- 학생 마이 탭: render_unit_map(..., "student")
- 학부모: ?parent=<토큰> 링크로 로그인 없이 render_parent_page() (선생님이 언제든 끊을 수 있음)
- 선생님 대시보드 > 학생 기록 > 학생별 이해도·학부모: 지도, 학부모 링크 만들기/끊기, 선생님 한마디(AI 초안)
저장: parent_links, student_comments (migrations/012_parent_links.sql)
"""
import base64
import hashlib
import hmac
import html
from datetime import datetime, timedelta, timezone

import anthropic
import streamlit as st

from core.academy import teacher_academy_id
from core.branding import PRODUCT_NAME, get_branding
from core.config import KAKAO_REDIRECT_URI, KST, MODEL_NAME, api_key, supabase
from core.remember import _secret
from core.ui import get_response_text, show_friendly_error
from core.understanding import (STATUS, build_unit_map, explanation_progress, fetch_student_activity,
                                latest_explanation, today_activity)

CHIP = {
    "explain": ("#E0F5F4", "#00756F"),
    "calc": ("#FFF7ED", "#92400E"),
    "gap": ("#FEF2F2", "#B91C1C"),
    "practice": ("#EEF0FB", "#2B3380"),
}
COMMENT_DAYS = 14


def _chip(status, text):
    bg, fg = CHIP[status]
    return (f'<span style="background:{bg};color:{fg};font-weight:700;font-size:0.78rem;'
            f'border-radius:999px;padding:0.18rem 0.65rem;white-space:nowrap">{html.escape(text)}</span>')


# ---------------- 이해도 지도 ----------------
def render_unit_map(units, audience="student"):
    """audience: student | teacher | parent"""
    if not units:
        st.caption("아직 근거가 쌓이지 않았어요. 설명 미션과 오답노트를 하면 단원별로 채워져요.")
        return
    key = "parent_label" if audience == "parent" else "label"
    legend = " ".join(_chip(s, STATUS[s]["parent" if audience == "parent" else "student"])
                      for s in ("explain", "practice", "calc", "gap"))
    st.markdown(f'<div style="display:flex;flex-wrap:wrap;gap:0.35rem;margin-bottom:0.4rem">{legend}</div>',
                unsafe_allow_html=True)
    for u in units:
        with st.container(border=True):
            st.markdown(
                f'<div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem">'
                f'<b style="font-size:1.02rem">{html.escape(u["unit"])}</b>{_chip(u["status"], u[key])}</div>',
                unsafe_allow_html=True)
            if u["evidence"]:
                st.caption("근거 · " + " · ".join(u["evidence"]))
            if u["quote"]:
                st.markdown(f"> “{u['quote']}”")
            if u["wrong_line"] and audience != "parent":
                st.markdown(f"틀린 줄: {u['wrong_line']}")
            if u["note"]:
                st.caption(u["note"])


# ---------------- 학부모 링크 ----------------
def _sig(link_id):
    mac = hmac.new(_secret(), f"parent|{link_id}".encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")[:24]


def link_token(link_id):
    return f"{link_id}.{_sig(link_id)}"


def parent_url(link_id):
    base = str(st.secrets.get("APP_URL", "") or KAKAO_REDIRECT_URI or "").split("?")[0]
    return f"{base}?parent={link_token(link_id)}"


def resolve_parent_token(token):
    """토큰 → 살아 있는 parent_links 행, 아니면 None."""
    try:
        link_id, sig = str(token or "").split(".", 1)
    except ValueError:
        return None
    if not link_id or not hmac.compare_digest(sig, _sig(link_id)) or not supabase:
        return None
    try:
        rows = supabase.table("parent_links").select("*").eq("id", link_id).limit(1).execute().data or []
    except Exception:
        return None
    if not rows or rows[0].get("revoked_at"):
        return None
    return rows[0]


def active_link(kakao_id):
    if not supabase:
        return None
    try:
        rows = (supabase.table("parent_links").select("*").eq("kakao_id", kakao_id)
                .order("created_at", desc=True).limit(5).execute().data or [])
    except Exception:
        return None
    alive = [r for r in rows if not r.get("revoked_at")]
    return alive[0] if alive else None


def _missing_table_msg(e, table, migration):
    msg = str(e)
    if table in msg and ("does not exist" in msg or "42P01" in msg or "PGRST205" in msg):
        return f"{table} 테이블이 아직 없어요. migrations/{migration}을 Supabase에서 한 번 실행해 주세요."
    return msg


def create_link(kakao_id, student_name, academy_id):
    row = {"kakao_id": kakao_id, "student_name": student_name or "",
           "created_by": st.session_state.get("teacher_name") or ""}
    if academy_id:
        row["academy_id"] = academy_id
    try:
        res = supabase.table("parent_links").insert(row).execute()
        return (res.data or [{}])[0], ""
    except Exception as e:
        return None, _missing_table_msg(e, "parent_links", "012_parent_links.sql")


def revoke_link(link_id):
    try:
        supabase.table("parent_links").update(
            {"revoked_at": datetime.now(timezone.utc).isoformat()}).eq("id", link_id).execute()
        return True
    except Exception:
        return False


# ---------------- 선생님 한마디 ----------------
def latest_comment(kakao_id, days=COMMENT_DAYS):
    if not supabase:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        rows = (supabase.table("student_comments").select("*").eq("kakao_id", kakao_id).gte("created_at", since)
                .order("created_at", desc=True).limit(1).execute().data or [])
    except Exception:
        return None
    return rows[0] if rows else None


def save_comment(kakao_id, academy_id, text):
    row = {"kakao_id": kakao_id, "text": text.strip(), "author": st.session_state.get("teacher_name") or ""}
    if academy_id:
        row["academy_id"] = academy_id
    try:
        supabase.table("student_comments").insert(row).execute()
        return True, ""
    except Exception as e:
        return False, _missing_table_msg(e, "student_comments", "012_parent_links.sql")


def draft_comment(student_name, tutor_name, units, items, progress):
    lines = [f"- {u['unit']}: {u['label']} ({' · '.join(u['evidence'])}) {u['note']}" for u in units[:6]]
    acts = [f"- {t} {a} ({b})" for t, a, b in items]
    prog = f"3주 전 설명: {progress['old']} / 최근 설명: {progress['new']}" if progress else ""
    client = anthropic.Anthropic(api_key=api_key)
    res = client.messages.create(
        model=MODEL_NAME, max_tokens=400,
        messages=[{"role": "user", "content": (
            f"학원 수학 선생님({tutor_name})이 학부모님께 보내는 짧은 한마디를 써줘. "
            f"학생: {student_name}.\n[단원별 이해도]\n" + "\n".join(lines) +
            "\n[오늘 한 것]\n" + ("\n".join(acts) or "- 없음") + f"\n{prog}\n\n"
            "규칙: 2~3문장, 존댓말, 점수 대신 아이가 무엇을 설명할 수 있게 됐는지와 이번 주에 같이 볼 단원 하나. "
            "과장하지 말고 위 근거에 있는 것만. 인사말·서명 없이 본문만."
        )}],
    )
    return get_response_text(res).strip()


# ---------------- 학부모 화면 ----------------
def render_parent_content(kakao_id, student_name, academy_id, data=None, units=None):
    brand = get_branding(academy_id)
    data = data if data is not None else fetch_student_activity(kakao_id)
    units = units if units is not None else build_unit_map(data)
    now = datetime.now(KST)
    weekday = "월화수목금토일"[now.weekday()]
    st.markdown(
        f'<p class="app-hero-kicker"><span class="proov-mark">{PRODUCT_NAME}</span>'
        f'<span class="app-hero-academy">{html.escape(brand["academy_name"])} 학부모 확인</span></p>'
        f'<h1 style="margin:0.4rem 0 0;font-size:1.5rem;font-weight:900;color:#2B3380">'
        f'{html.escape(student_name)} 학생의 오늘</h1>'
        f'<p style="margin:0.2rem 0 0.8rem;color:#4B5563;font-size:0.9rem">{now.month}월 {now.day}일 ({weekday}) · '
        f'수학 {html.escape(brand["tutor_name"])}</p>', unsafe_allow_html=True)

    with st.container(border=True):
        st.caption("오늘 한 것")
        items = today_activity(data)
        if items:
            for t, title, sub in items:
                st.markdown(f"**{t}** &nbsp; {title}  \n<span style='color:#4B5563;font-size:0.88rem'>{sub}</span>",
                            unsafe_allow_html=True)
        else:
            st.markdown("오늘은 아직 기록이 없어요. 아래에서 최근 모습을 확인하실 수 있어요.")

    progress = explanation_progress(data)
    with st.container(border=True):
        st.caption("아이가 직접 한 설명")
        if progress:
            st.markdown(f"<span style='color:#6B7280;font-size:0.8rem;font-weight:700'>{progress['old_when']}</span>",
                        unsafe_allow_html=True)
            st.markdown(f"> “{progress['old']}”")
            st.markdown(f"<span style='color:#00756F;font-size:0.8rem;font-weight:700'>{progress['new_when']}</span>",
                        unsafe_allow_html=True)
            st.markdown(f"> **“{progress['new']}”**")
        else:
            last = latest_explanation(data)
            if last:
                st.markdown(f"<span style='color:#00756F;font-size:0.8rem;font-weight:700'>{last['when']}</span>",
                            unsafe_allow_html=True)
                st.markdown(f"> “{last['text']}”")
            else:
                st.markdown("아직 설명 기록이 없어요. 설명 미션을 하면 아이가 직접 한 설명이 여기에 쌓여요.")

    with st.container(border=True):
        st.caption("최근 이해도")
        if units:
            for u in units[:5]:
                st.markdown(
                    f'<div style="display:flex;justify-content:space-between;align-items:center;padding:0.2rem 0">'
                    f'<span>{html.escape(u["unit"])}</span>{_chip(u["status"], u["parent_label"])}</div>',
                    unsafe_allow_html=True)
            with st.expander("단원별 자세히 보기 (근거 포함)"):
                render_unit_map(units, "parent")
        else:
            st.markdown("아직 단원별 기록이 없어요.")

    comment = latest_comment(kakao_id)
    if comment:
        st.markdown(
            f'<div style="background:#2B3380;border-radius:16px;padding:1rem 1.1rem;color:#fff;margin:0.4rem 0">'
            f'<div style="font-size:0.8rem;font-weight:700;color:#BFE8E5">{html.escape(brand["tutor_name"])} 한마디</div>'
            f'<div style="margin-top:0.35rem;line-height:1.65">{html.escape(comment.get("text", ""))}</div></div>',
            unsafe_allow_html=True)

    st.caption(f"이 화면은 {student_name} 학생 학부모님께만 보내 드린 링크예요. 로그인 없이 언제든 확인하실 수 있어요.")


def render_parent_page(token):
    """?parent=<토큰>으로 들어온 학부모 화면 (로그인 없음, 학생 화면·하단 탭 없음)."""
    link = resolve_parent_token(token)
    if not link:
        st.markdown(f'<p class="app-hero-kicker"><span class="proov-mark">{PRODUCT_NAME}</span></p>',
                    unsafe_allow_html=True)
        st.warning("링크가 끊겼거나 잘못된 링크예요. 선생님께 새 링크를 받아 주세요.")
        return
    render_parent_content(link["kakao_id"], link.get("student_name") or "", link.get("academy_id"))


# ---------------- 선생님: 학생별 이해도·학부모 ----------------
def _academy_students(academy_id):
    if not supabase:
        return []
    try:
        q = supabase.table("users").select("kakao_id, nickname, pass_grade")
        if academy_id:
            q = q.eq("academy_id", academy_id)
        rows = q.execute().data or []
    except Exception:
        return []
    return sorted([r for r in rows if r.get("kakao_id")], key=lambda r: (r.get("pass_grade") or "", r.get("nickname") or ""))


def render_student_insight_section():
    academy_id = teacher_academy_id()
    students = _academy_students(academy_id)
    if not students:
        st.info("아직 학원에 등록된 학생이 없어요.")
        return
    labels = [f"{s.get('nickname') or '이름 없음'}" + (f" ({s['pass_grade']})" if s.get("pass_grade") else "")
              for s in students]
    pick = st.selectbox("학생", range(len(students)), format_func=lambda i: labels[i], key="si_student")
    s = students[pick]
    kakao_id, name = s["kakao_id"], s.get("nickname") or ""
    data = fetch_student_activity(kakao_id)
    units = build_unit_map(data)

    st.markdown(f"##### {html.escape(name)} 이해도 지도")
    render_unit_map(units, "teacher")

    st.markdown("##### 학부모 확인 링크")
    link = active_link(kakao_id)
    if link:
        st.caption("이 주소를 카카오톡으로 학부모님께 보내 주세요. 로그인 없이 열려요.")
        st.code(parent_url(link["id"]), language=None)
        c1, c2 = st.columns([1, 1])
        sure = c1.checkbox("이 링크 끊기", key=f"si_revoke_sure_{kakao_id}")
        if sure and c2.button("끊기", icon=":material/link_off:", key=f"si_revoke_{kakao_id}", use_container_width=True):
            if revoke_link(link["id"]):
                st.success("링크를 끊었어요. 이제 이 주소로는 열리지 않아요.")
                st.rerun()
            else:
                st.error("끊지 못했어요. 잠시 후 다시 해 주세요.")
    else:
        if st.button("학부모 링크 만들기", icon=":material/add_link:", type="primary", key=f"si_make_{kakao_id}"):
            row, err = create_link(kakao_id, name, academy_id)
            if row:
                st.rerun()
            else:
                st.error(f"😥 만들지 못했어요: {err}")

    st.markdown(f"##### {html.escape(get_branding(academy_id)['tutor_name'])} 한마디 (학부모 화면 맨 아래)")
    comment = latest_comment(kakao_id)
    box_key = f"si_comment_{kakao_id}"
    pending = st.session_state.pop(f"{box_key}_draft", None)
    if pending is not None:
        st.session_state[box_key] = pending
    elif box_key not in st.session_state:
        st.session_state[box_key] = (comment or {}).get("text", "")
    if comment:
        st.caption(f"지금 학부모 화면에 나오는 한마디: {comment.get('created_at', '')[:10]}에 저장")
    st.text_area("한마디", key=box_key, height=110, label_visibility="collapsed",
                 placeholder="예: 오늘 집합 설명이 정말 좋아졌어요. 명제는 이번 주에 한 번 더 잡을게요.")
    c1, c2 = st.columns(2)
    if c1.button("AI 초안 쓰기", icon=":material/auto_awesome:", use_container_width=True, key=f"si_draft_{kakao_id}"):
        with st.spinner("이번 주 기록을 보고 초안을 쓰는 중..."):
            try:
                st.session_state[f"{box_key}_draft"] = draft_comment(
                    name, get_branding(academy_id)["tutor_name"], units, today_activity(data), explanation_progress(data))
            except Exception as e:
                show_friendly_error(e)
        st.rerun()
    if c2.button("저장", icon=":material/save:", type="primary", use_container_width=True, key=f"si_save_{kakao_id}"):
        text = st.session_state.get(box_key, "").strip()
        if not text:
            st.warning("한마디를 적어 주세요.")
        else:
            ok, err = save_comment(kakao_id, academy_id, text)
            st.success("저장했어요. 학부모 화면에 바로 보여요.") if ok else st.error(f"😥 저장하지 못했어요: {err}")

    with st.expander("학부모 화면 미리보기", icon=":material/visibility:"):
        render_parent_content(kakao_id, name, academy_id, data=data, units=units)
