"""👨‍🏫 선생님 대시보드: 📏 단원별 풀이 원칙 적기.

여기 적은 원칙은 질문·첨삭·자체 해설·설명 미션의 AI가 모든 문제에서 따른다 (core/unit_rules.py).
"""
import streamlit as st

from core.academy import teacher_academy_id
from core.unit_rules import GRADE_OPTIONS, delete_unit_rule, list_unit_rules, save_unit_rule

STATE = "ur"
EXAMPLE = (
    "예)\n"
    "- 근의 공식보다 인수분해를 먼저 시도하게 할 것\n"
    "- 판별식은 고1 내용이라 중3에게는 쓰지 말 것\n"
    "- 막히면 \"양변을 0으로 만들고 묶을 수 있는 게 있는지 볼까?\"로 힌트 시작"
)


def _load_into_form(rule):
    st.session_state[f"{STATE}_pending"] = {
        "id": rule.get("id"), "grade": rule.get("grade") or GRADE_OPTIONS[0],
        "unit": rule.get("unit", ""), "rules": rule.get("rules", ""),
    }


def render_unit_rules_section():
    st.markdown("#### 📏 단원별 풀이 원칙")
    st.caption(
        "문제마다 해설을 만들지 않아도, 단원마다 '이렇게 풀게 / 이건 쓰지 마'를 적어 두면 "
        "질문·첨삭·설명 미션의 AI가 모든 문제에서 이 원칙을 따라요. 짧게 몇 줄이면 충분해요."
    )
    academy_id = teacher_academy_id()

    # 수정 버튼으로 불러온 값은 위젯이 그려지기 전에 넣어야 한다 (Streamlit 제약)
    pending = st.session_state.pop(f"{STATE}_pending", None)
    if pending is not None:
        st.session_state[f"{STATE}_id"] = pending["id"]
        st.session_state[f"{STATE}_grade"] = pending["grade"] if pending["grade"] in GRADE_OPTIONS else GRADE_OPTIONS[0]
        st.session_state[f"{STATE}_unit"] = pending["unit"]
        st.session_state[f"{STATE}_rules"] = pending["rules"]

    editing_id = st.session_state.get(f"{STATE}_id")
    with st.container(border=True):
        st.markdown("**원칙 고치기**" if editing_id else "**새 원칙 적기**")
        c1, c2 = st.columns([1, 2])
        grade = c1.selectbox("학년·과목", GRADE_OPTIONS, key=f"{STATE}_grade")
        unit = c2.text_input("단원", placeholder="예: 이차방정식의 풀이", key=f"{STATE}_unit")
        rules = st.text_area("원칙", height=140, placeholder=EXAMPLE, key=f"{STATE}_rules")
        b1, b2 = st.columns([2, 1])
        if b1.button("저장", icon=":material/save:", type="primary", use_container_width=True, key=f"{STATE}_save"):
            ok, err = save_unit_rule(academy_id, grade, unit, rules, rule_id=editing_id)
            if ok:
                st.session_state[f"{STATE}_pending"] = {"id": None, "grade": grade, "unit": "", "rules": ""}
                st.session_state[f"{STATE}_saved"] = f"{grade} · {unit.strip()}"
                st.rerun()
            else:
                st.error(err)
        if editing_id and b2.button("새로 적기", icon=":material/add:", use_container_width=True, key=f"{STATE}_new"):
            st.session_state[f"{STATE}_pending"] = {"id": None, "grade": grade, "unit": "", "rules": ""}
            st.rerun()
    saved = st.session_state.pop(f"{STATE}_saved", None)
    if saved:
        st.success(f"{saved} 원칙을 저장했어요. 이제부터 AI가 이 원칙대로 풀어요.")

    rows = list_unit_rules(academy_id)
    if not rows:
        st.caption("아직 적은 원칙이 없어요. 학생들이 자주 막히는 단원부터 하나씩 적어 보세요.")
        return
    st.caption(f"적어 둔 원칙 {len(rows)}개")
    for r in rows:
        with st.expander(f"{r.get('grade') or '공통'} · {r.get('unit')}"):
            st.text(r.get("rules", ""))
            c1, c2 = st.columns(2)
            if c1.button("고치기", icon=":material/edit:", use_container_width=True, key=f"{STATE}_edit_{r['id']}"):
                _load_into_form(r)
                st.rerun()
            sure = c2.checkbox("지울게요", key=f"{STATE}_sure_{r['id']}")
            if sure and c2.button("삭제", icon=":material/delete:", use_container_width=True, key=f"{STATE}_del_{r['id']}"):
                if delete_unit_rule(r["id"]):
                    st.rerun()
                else:
                    st.error("지우지 못했어요. 잠시 후 다시 시도해 주세요.")
