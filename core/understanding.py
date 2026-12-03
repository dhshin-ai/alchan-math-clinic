"""🗺️ 이해도 지도 - 점수가 아니라 '근거'로 단원별 이해 상태를 정한다.

근거:
- 설명 미션 기록(explain_attempts): Lv3 점수와 학생이 실제로 한 설명, Lv1·Lv2 통과 여부
- 오답노트(wrong_notes): 틀린 줄, 실수 종류(개념/계산/조건), 고쳐졌는지
- 첨삭·질문 기록(student_questions): 오늘 한 것

단원 상태 (위에서부터 먼저 맞는 것):
- gap      개념이 비어 있음: 최근 설명 점수가 절반 미만, 또는 아직 안 고친 '개념' 오답이 있음
- calc     계산 실수가 잦음: 아직 안 고친 '계산' 오답이 2개 이상
- explain  말로 설명할 수 있음: 최근 설명 점수가 75% 이상
- practice 연습 중: 그 밖에 기록이 있는 단원
"""
from datetime import datetime, timedelta, timezone

from core.config import KST, supabase

WINDOW_DAYS = 60

STATUS = {
    "gap": {"student": "개념이 비어 있음", "parent": "다시 배우는 중", "order": 0},
    "calc": {"student": "계산 실수가 잦음", "parent": "계산 실수 연습 중", "order": 1},
    "practice": {"student": "연습 중", "parent": "연습 중", "order": 2},
    "explain": {"student": "말로 설명할 수 있음", "parent": "설명할 수 있어요", "order": 3},
}


def _since(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


def _rows(table, kakao_id, days=WINDOW_DAYS, extra=None):
    if not supabase or not kakao_id:
        return []
    try:
        q = supabase.table(table).select("*").eq("kakao_id", kakao_id).gte("created_at", _since(days))
        if extra:
            q = extra(q)
        return q.order("created_at", desc=False).execute().data or []
    except Exception:
        return []


def _missions(ids):
    ids = [i for i in dict.fromkeys(ids) if i]
    if not supabase or not ids:
        return {}
    try:
        rows = supabase.table("explain_missions").select("id, title, pack, mission_date").in_("id", ids).execute().data or []
    except Exception:
        rows = []
    return {r["id"]: r for r in rows}


def fetch_student_activity(kakao_id):
    attempts = _rows("explain_attempts", kakao_id)
    return {
        "attempts": attempts,
        "missions": _missions([a.get("mission_id") for a in attempts]),
        "notes": _rows("wrong_notes", kakao_id),
        "questions": _rows("student_questions", kakao_id, days=7),
    }


def _unit_key(name):
    return "".join(str(name or "").split())


def _mission_unit(mission):
    if not mission:
        return ""
    pack = mission.get("pack") or {}
    return (pack.get("title") if isinstance(pack, dict) else "") or mission.get("title") or ""


def _short(text, n=140):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def kst_label(iso, with_time=False):
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        d = dt.astimezone(KST)
        return f"{d.month}월 {d.day}일" + (f" {d:%H:%M}" if with_time else "")
    except Exception:
        return str(iso or "")[:10]


def build_unit_map(data):
    """[{unit, status, label, evidence[], quote, wrong_line, note}] - 같이 볼 단원이 먼저."""
    units = {}

    def unit(name):
        key = _unit_key(name)
        if not key:
            return None
        return units.setdefault(key, {"unit": str(name).strip(), "lv3": [], "lv12_passed": set(),
                                      "notes": []})

    for a in data.get("attempts") or []:
        u = unit(_mission_unit(data.get("missions", {}).get(a.get("mission_id"))))
        if not u:
            continue
        if a.get("level") == 3 and a.get("score") is not None and not (a.get("detail") or {}).get("finished"):
            u["lv3"].append(a)
        elif a.get("level") in (1, 2) and a.get("passed"):
            u["lv12_passed"].add(a["level"])
    for n in data.get("notes") or []:
        u = unit(n.get("unit"))
        if u:
            u["notes"].append(n)

    out = []
    for u in units.values():
        latest = u["lv3"][-1] if u["lv3"] else None
        ratio = (latest["score"] / latest["max_score"]) if latest and latest.get("max_score") else None
        open_notes = [n for n in u["notes"] if (n.get("status") or "open") != "fixed"]
        fixed = len(u["notes"]) - len(open_notes)
        concept_open = [n for n in open_notes if n.get("error_type") == "개념"]
        calc_open = [n for n in open_notes if n.get("error_type") == "계산"]

        if (ratio is not None and ratio < 0.5) or concept_open:
            status = "gap"
        elif len(calc_open) >= 2:
            status = "calc"
        elif ratio is not None and ratio >= 0.75:
            status = "explain"
        else:
            status = "practice"

        evidence, note = [], ""
        if latest:
            evidence.append(f"{kst_label(latest.get('created_at'))} 설명 미션 {latest['score']} / {latest.get('max_score')}점")
        if calc_open:
            evidence.append(f"아직 안 고친 계산 실수 {len(calc_open)}개")
        if concept_open:
            evidence.append(f"아직 안 고친 개념 오답 {len(concept_open)}개")
        if fixed:
            evidence.append(f"고쳐진 실수 {fixed}개")
        if status == "gap" and ratio is not None and ratio < 0.5 and {1, 2} <= u["lv12_passed"]:
            note = "빈칸과 순서는 맞혔지만 왜 그런지 말로는 아직 설명하지 못해요. 고르는 건 되는데 이해는 아직일 수 있어요."
        elif status == "calc":
            note = "개념은 알고 있어요. 같은 계산 실수만 확인하면 돼요."

        wrong_line = ""
        source_notes = concept_open or calc_open or open_notes
        if source_notes:
            last = source_notes[-1]
            wrong = [x for x in (last.get("lines") or []) if x.get("status") == "wrong"]
            if wrong:
                wrong_line = wrong[0].get("text", "")
            note = note or (last.get("next_check") or "")

        out.append({
            "unit": u["unit"], "status": status,
            "label": STATUS[status]["student"], "parent_label": STATUS[status]["parent"],
            "evidence": evidence, "quote": _short(latest.get("explanation")) if latest else "",
            "wrong_line": wrong_line, "note": note,
        })
    return sorted(out, key=lambda x: (STATUS[x["status"]]["order"], x["unit"]))


def today_activity(data):
    """오늘(한국 시간) 한 것 [(시각, 제목, 설명)]."""
    today = datetime.now(KST).date()
    items = []

    def is_today(iso):
        try:
            dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(KST).date() == today, dt.astimezone(KST)
        except Exception:
            return False, None

    reviews = [q for q in data.get("questions") or [] if is_today(q.get("created_at"))[0]]
    if reviews:
        first = is_today(reviews[0].get("created_at"))[1]
        items.append((f"{first:%H:%M}", f"질문·첨삭 {len(reviews)}번", "막힌 문제를 사진으로 올려 스스로 풀어 봤어요"))
    notes = [n for n in data.get("notes") or [] if is_today(n.get("created_at"))[0]]
    if notes:
        first = is_today(notes[0].get("created_at"))[1]
        items.append((f"{first:%H:%M}", f"오답노트 {len(notes)}개 작성", "틀린 이유를 자기 말로 한 줄씩 적었어요"))
    by_mission = {}
    for a in data.get("attempts") or []:
        ok, when = is_today(a.get("created_at"))
        if ok:
            by_mission.setdefault(a.get("mission_id"), []).append((when, a))
    for mid, rows in by_mission.items():
        when = rows[0][0]
        top = max((a.get("level") or 0) for _, a in rows)
        passed = any(a.get("level") == 3 and a.get("passed") for _, a in rows)
        unit = _mission_unit(data.get("missions", {}).get(mid)) or "설명 미션"
        sub = "말로 설명하기까지 완료" if passed else f"Lv{top}까지 했어요"
        items.append((f"{when:%H:%M}", f"설명 미션 · {unit}", sub))
    return sorted(items)


def explanation_progress(data):
    """기간 안의 첫 설명과 가장 최근 설명 (둘 다 있고 서로 다를 때만)."""
    lv3 = [a for a in data.get("attempts") or []
           if a.get("level") == 3 and (a.get("explanation") or "").strip() and not (a.get("detail") or {}).get("finished")]
    if len(lv3) < 2:
        return None
    first, last = lv3[0], lv3[-1]
    if first.get("id") == last.get("id") or first.get("explanation") == last.get("explanation"):
        return None
    return {"old": _short(first["explanation"]), "old_when": kst_label(first.get("created_at")),
            "new": _short(last["explanation"]), "new_when": kst_label(last.get("created_at"))}


def latest_explanation(data):
    lv3 = [a for a in data.get("attempts") or [] if a.get("level") == 3 and (a.get("explanation") or "").strip()]
    if not lv3:
        return None
    a = lv3[-1]
    return {"text": _short(a["explanation"]), "when": kst_label(a.get("created_at"))}
