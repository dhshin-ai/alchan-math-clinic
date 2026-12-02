"""👨‍🏫 '설명 미션' 선생님 화면: 오늘의 설명 미션 내기 + 반 현황.

미션 만들기: 문제 사진(+선생님 자체 해설) → AI가 훈련 세트 초안 → 선생님이 확인·수정 → 반에 내기 → QR.
반 현황: 참여·통과·Lv3 평균, 반 전체가 약한 기준, 학생별 단계·점수·빠진 부분, 학생 설명 원문.
"""
from datetime import datetime

import anthropic
import streamlit as st

from core.academy import get_academy, teacher_academy_id
from core.branding import get_branding
from core.config import KAKAO_REDIRECT_URI, KST, MODEL_NAME, PASS_GRADE_CUSTOM_OPTION, api_key
from core.data import generate_qr_png_bytes
from core.explain_db import list_attempts_for_mission, list_missions_for_date, save_mission
from core.ui import get_response_text, show_friendly_error
from features.explain import generate_explain_pack, normalize_pack
from utils.solution_db import list_registered_problems

STATE = "exm"
NO_SOLUTION = "(해설 없이 - 문제 사진만 보고 만들기)"


def _split_options(text):
    return [o.strip() for o in str(text or "").replace("/", ",").split(",") if o.strip()]


def _solution_label(row):
    own = " · 내 풀이" if row.get("source") == "teacher_own" else ""
    chapter = f" ({row['chapter_name']})" if row.get("chapter_name") else ""
    return f"{row.get('book_title', '')} {row.get('problem_code', '')}{chapter}{own}"


def _render_qr(class_name):
    app_url = st.secrets.get("APP_URL", "") or KAKAO_REDIRECT_URI
    qr_url = app_url + ("&tab=explain" if "?" in app_url else "?tab=explain")
    academy = get_academy(teacher_academy_id()) if teacher_academy_id() else None
    if academy:
        qr_url += f"&academy={academy['join_code']}"
    qr_bytes = generate_qr_png_bytes(qr_url)
    if qr_bytes:
        c1, c2, c3 = st.columns([1, 2, 1])
        with c2:
            st.image(qr_bytes, use_container_width=True)
    st.caption(f"📱 {class_name} 학생들이 이 QR을 찍으면 바로 'PROOV 설명 미션' 화면으로 들어가요 → {qr_url}")


def _render_draft_editor(draft):
    """AI 초안을 선생님이 고치는 화면. 저장할 pack을 돌려준다."""
    pack = draft["pack"]
    k = draft["nonce"]
    st.markdown("##### ② 확인하고 고치기")
    st.caption("AI가 만든 초안이에요. 학생에게 나가기 전에 한 번 훑어보고, 이상한 곳만 고쳐 주세요.")

    title = st.text_input("단원·주제", value=pack["title"], key=f"{STATE}_title_{k}")
    problem_text = st.text_area("문제 (수식은 $ $로 감싸기)", value=pack["problem_text"], height=140,
                                key=f"{STATE}_problem_{k}")
    with st.container(border=True):
        st.caption("학생 화면 미리보기")
        st.markdown(problem_text)
    c1, c2 = st.columns([1, 3])
    answer = c1.text_input("정답", value=pack["answer"], key=f"{STATE}_answer_{k}")
    question = c2.text_input("Lv3 질문", value=pack["question"], key=f"{STATE}_question_{k}")

    st.markdown("**Lv1 빈칸** - 문장의 ___ 자리에 정답이 들어가요. 보기는 쉼표로 구분.")
    blanks_rows = st.data_editor(
        [{"문장": b["sentence"], "정답": b["answer"], "보기": ", ".join(b["options"])} for b in pack["blanks"]],
        num_rows="dynamic", use_container_width=True, key=f"{STATE}_blanks_{k}",
    )
    st.markdown("**Lv2 설명 순서** - 바른 순서대로 한 줄에 한 문장. (학생에게는 섞여서 나가요)")
    order_text = st.text_area("설명 순서", value="\n".join(pack["order_steps"]), height=150,
                              key=f"{STATE}_order_{k}", label_visibility="collapsed")
    st.markdown("**Lv3 채점 기준표**")
    rubric_rows = st.data_editor(
        [{"기준": r["name"], "만점": r["max"], "이 문제에서 볼 것": r["look_for"]} for r in pack["rubric"]],
        num_rows="dynamic", use_container_width=True, key=f"{STATE}_rubric_{k}",
    )
    total = sum(int(r.get("만점") or 0) for r in rubric_rows if str(r.get("기준") or "").strip())
    pass_score = st.number_input("통과 점수 (이 점수 이상이면 미션 완료)", min_value=1, max_value=max(1, total),
                                 value=min(pack["pass_score"], max(1, total)), key=f"{STATE}_pass_{k}")
    model = st.text_area(f"{get_branding()['tutor_name']}의 모범 설명", value=pack["model_explanation"], height=130,
                         key=f"{STATE}_model_{k}")
    starters = st.text_input("막힐 때 시작 문장 (쉼표로 구분)", value=", ".join(pack["starters"]),
                             key=f"{STATE}_starters_{k}")

    return normalize_pack({
        "title": title, "problem_text": problem_text, "answer": answer, "question": question,
        "blanks": [{"sentence": r.get("문장"), "answer": r.get("정답"), "options": _split_options(r.get("보기"))}
                   for r in blanks_rows],
        "order_steps": order_text.splitlines(),
        "rubric": [{"name": r.get("기준"), "max": r.get("만점"), "look_for": r.get("이 문제에서 볼 것")}
                   for r in rubric_rows],
        "pass_score": pass_score, "model_explanation": model,
        "starters": [s.strip() for s in starters.split(",") if s.strip()],
    })


def render_explain_mission_maker():
    st.markdown("#### 오늘의 PROOV 설명 미션 내기")
    st.caption("문제 사진을 올리면 AI가 빈칸·순서·채점 기준표를 만들어요. 확인하고 반에 내면 끝!")

    grades = get_branding()["pass_grades"]
    c1, c2 = st.columns(2)
    with c1:
        class_pick = st.selectbox("반", grades + [PASS_GRADE_CUSTOM_OPTION], key=f"{STATE}_class")
        if class_pick == PASS_GRADE_CUSTOM_OPTION:
            class_pick = st.text_input("반 이름 직접 입력", key=f"{STATE}_class_custom").strip()
    with c2:
        mission_date = st.date_input("날짜", value=datetime.now(KST).date(), key=f"{STATE}_date")

    draft = st.session_state.get(f"{STATE}_draft")
    if not draft:
        st.markdown("##### ① 문제 고르기")
        photo = st.file_uploader("문제 사진 (문제 하나만 보이게)", type=["jpg", "jpeg", "png"], key=f"{STATE}_photo")
        solutions = sorted(list_registered_problems(), key=lambda r: r.get("source") != "teacher_own")
        options = [NO_SOLUTION] + [_solution_label(r) for r in solutions]
        pick = st.selectbox("자체 해설 (있으면 그 풀이 흐름대로 만들어요)", options, key=f"{STATE}_solution")
        note = st.text_input("메모 (선택)", placeholder="예: 드모르간 법칙을 꼭 말로 하게", key=f"{STATE}_note")
        solution_row = solutions[options.index(pick) - 1] if pick != NO_SOLUTION else None
        if st.button("훈련 세트 만들기", icon=":material/auto_awesome:", type="primary", use_container_width=True,
                     key=f"{STATE}_generate", disabled=not (photo or solution_row)):
            if not api_key:
                st.error("API 키가 설정되지 않았습니다.")
            else:
                with st.spinner("빈칸·순서·채점 기준표를 만드는 중... (30초 정도)"):
                    try:
                        pack = generate_explain_pack(
                            photo.getvalue() if photo else None, photo.type if photo else None, solution_row, note
                        )
                    except Exception as e:
                        show_friendly_error(e, f"😥 훈련 세트를 만들지 못했어요: {e}")
                        return
                st.session_state[f"{STATE}_draft"] = {
                    "pack": pack, "nonce": datetime.now().strftime("%H%M%S%f"),
                    "book_title": (solution_row or {}).get("book_title", ""),
                    "problem_code": (solution_row or {}).get("problem_code", ""),
                }
                st.rerun()
        if not (photo or solution_row):
            st.caption("문제 사진을 올리거나 자체 해설을 골라 주세요. (사진이 있어야 학생 화면에 문제가 정확히 떠요)")
        just = st.session_state.get(f"{STATE}_just_saved")
        if just:
            st.success(f"✅ {just} 미션을 냈어요! 학생들에게 QR을 보여주세요.")
            _render_qr(just.split(" · ")[0])
        return

    final_pack = _render_draft_editor(draft)
    b1, b2 = st.columns([2, 1])
    if b1.button(f"{class_pick or '반'}에 내기", icon=":material/send:", type="primary", use_container_width=True,
                 key=f"{STATE}_save", disabled=not class_pick):
        problems = []
        if len(final_pack["blanks"]) < 2:
            problems.append("빈칸이 2개 이상 있어야 해요.")
        if len(final_pack["order_steps"]) < 3:
            problems.append("설명 순서 문장이 3개 이상 있어야 해요.")
        if not final_pack["problem_text"]:
            problems.append("문제를 적어 주세요.")
        if problems:
            st.warning(" ".join(problems))
        else:
            ok, err = save_mission(
                teacher_academy_id(), class_pick, mission_date.isoformat(), final_pack["title"],
                draft["book_title"], draft["problem_code"], final_pack,
                created_by=st.session_state.get("teacher_name") or "",
            )
            if ok:
                st.session_state.pop(f"{STATE}_draft", None)
                st.session_state[f"{STATE}_just_saved"] = f"{class_pick} · {final_pack['title']}"
                st.rerun()
            else:
                st.error(f"😥 저장하지 못했어요: {err}")
    if b2.button("처음부터", icon=":material/restart_alt:", use_container_width=True, key=f"{STATE}_discard"):
        st.session_state.pop(f"{STATE}_draft", None)
        st.rerun()


def summarize_attempts(attempts):
    """학생별 최신 상태 요약 + 반 전체 통계."""
    students = {}
    for a in attempts:
        key = a.get("kakao_id") or a.get("student_name")
        s = students.setdefault(key, {"name": a.get("student_name") or "익명", "level": 0, "best": None,
                                      "max": None, "passed": False, "missing": "", "explanation": "",
                                      "scores": [], "lv1_wrong": 0, "lv2_wrong": 0})
        lv = a.get("level") or 0
        if lv == 1 and not a.get("passed"):
            s["lv1_wrong"] += 1
        if lv == 2 and not a.get("passed"):
            s["lv2_wrong"] += 1
        if a.get("passed") or lv == 3:
            s["level"] = max(s["level"], lv + (1 if lv < 3 and a.get("passed") else 0))
        else:
            s["level"] = max(s["level"], lv)
        if lv == 3 and a.get("score") is not None and not (a.get("detail") or {}).get("finished"):
            if s["best"] is None or a["score"] >= s["best"]:
                s["best"], s["max"] = a["score"], a.get("max_score")
                s["missing"] = (a.get("detail") or {}).get("missing_point", "")
                s["explanation"] = a.get("explanation", "")
                s["scores"] = (a.get("detail") or {}).get("scores", [])
                s["voice"] = (a.get("detail") or {}).get("mode") == "voice"
        if lv == 3 and a.get("passed"):
            s["passed"] = True
    lv3 = [s for s in students.values() if s["best"] is not None]
    criteria = {}
    for s in lv3:
        for sc in s["scores"]:
            if sc.get("max"):
                c = criteria.setdefault(sc["name"], [0, 0])
                c[0] += sc.get("score", 0)
                c[1] += sc["max"]
    weakest = min(criteria.items(), key=lambda kv: kv[1][0] / kv[1][1])[0] if criteria else ""
    return {
        "students": list(students.values()),
        "avg": (sum(s["best"] for s in lv3) / len(lv3)) if lv3 else None,
        "max": lv3[0]["max"] if lv3 else None,
        "passed": sum(1 for s in students.values() if s["passed"]),
        "weakest": weakest,
    }


def _ai_class_summary(mission, summary):
    lines = [
        f"- {s['name']}: {s['best']}/{s['max']}점, 빠진 점: {s['missing'] or '-'}, 설명: {s['explanation'][:300]}"
        for s in summary["students"] if s["best"] is not None
    ]
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME, max_tokens=600,
        messages=[{"role": "user", "content": (
            f"[문제] {mission['pack'].get('problem_text', '')}\n[모범 설명] {mission['pack'].get('model_explanation', '')}\n"
            f"[학생 설명 채점 결과]\n" + "\n".join(lines) +
            "\n\n학원 선생님이 내일 수업에서 반 전체에게 짚어 주면 좋을 점을 3줄 이내로 정리해줘. "
            "몇 명 중 몇 명이 무엇을 빠뜨렸는지처럼 구체적으로, 학생 이름은 쓰지 말고."
        )}],
    )
    return get_response_text(response)


def render_explain_class_status():
    st.markdown("#### 설명 미션 반 현황")
    c1, c2 = st.columns(2)
    with c1:
        day = st.date_input("날짜", value=datetime.now(KST).date(), key="exs_date")
    missions = list_missions_for_date(teacher_academy_id(), day.isoformat())
    if not missions:
        st.info("이 날짜에 낸 설명 미션이 없어요.")
        return
    latest = {}
    for m in missions:  # 최근 것이 먼저 오므로 반마다 첫 번째가 최신
        latest.setdefault(m["class_name"], m)
    with c2:
        class_name = st.selectbox("반", list(latest.keys()), key="exs_class")
    mission = {**latest[class_name], "pack": normalize_pack(latest[class_name].get("pack"))}
    st.caption(f"{class_name} · {mission['pack'].get('title') or mission.get('title') or ''}")

    summary = summarize_attempts(list_attempts_for_mission(mission["id"]))
    if not summary["students"]:
        st.info("아직 참여한 학생이 없어요.")
        return
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("참여", f"{len(summary['students'])}명")
    m2.metric("통과", f"{summary['passed']}명")
    m3.metric("Lv3 평균", f"{summary['avg']:.1f} / {summary['max']}" if summary["avg"] is not None else "-")
    m4.metric("약한 기준", summary["weakest"] or "-")

    def _missing(s):
        if s["missing"]:
            return s["missing"]
        if s["level"] <= 1 and s["lv1_wrong"]:
            return f"빈칸 {s['lv1_wrong']}번 틀림"
        if s["level"] == 2 and s["lv2_wrong"]:
            return f"순서 {s['lv2_wrong']}번 틀림"
        return "-"

    st.dataframe(
        [{
            "학생": s["name"],
            "단계": f"Lv{min(3, max(1, s['level']))}",
            "점수": f"{s['best']}/{s['max']}" if s["best"] is not None else "-",
            "통과": "✅" if s["passed"] else "",
            "빠진 부분": _missing(s),
        } for s in sorted(summary["students"], key=lambda s: -(s["best"] if s["best"] is not None else -1))],
        use_container_width=True, hide_index=True,
    )

    if any(s["best"] is not None for s in summary["students"]):
        if st.button("내일 수업에서 짚을 점 (AI 정리)", icon=":material/auto_awesome:", key="exs_ai"):
            with st.spinner("학생 설명을 모아 보는 중..."):
                try:
                    st.session_state["exs_ai_text"] = (mission["id"], _ai_class_summary(mission, summary))
                except Exception as e:
                    show_friendly_error(e)
        saved = st.session_state.get("exs_ai_text")
        if saved and saved[0] == mission["id"]:
            st.info(saved[1])

    for s in summary["students"]:
        if s["best"] is None:
            continue
        how = " (말로 하기 · 받아 적음)" if s.get("voice") else ""
        with st.expander(f"{s['name']} · {s['best']}/{s['max']}점의 설명{how}"):
            st.write(s["explanation"])
            for sc in s["scores"]:
                st.caption(f"{sc.get('name')} {sc.get('score')}/{sc.get('max')} - {sc.get('comment', '')}")
