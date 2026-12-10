"""1to7 운영 데이터 (migrations/013_ops_1to7.sql).

모든 함수는 실패해도 앱이 멈추지 않게 빈 값/(False, 에러)를 돌려준다.
"""
from datetime import datetime, timezone

from core.config import supabase

STATUSES = ["미등원", "등원", "수업 중", "자습", "테스트 중", "채점 대기", "첨삭 대기", "하원"]


def _now():
    return datetime.now(timezone.utc).isoformat()


def _acad(q, academy_id):
    return q.eq("academy_id", academy_id) if academy_id else q


# ---------- 명단 ----------
def list_students(academy_id):
    if not supabase:
        return []
    try:
        q = supabase.table("ops_students").select("*").eq("active", True)
        rows = _acad(q, academy_id).execute().data or []
        order = {"중1": 1, "중2": 2, "중3": 3, "고1": 4, "고2": 5, "고3": 6}
        return sorted(rows, key=lambda r: (order.get(r.get("grade"), 9), r.get("name", "")))
    except Exception:
        return []


def add_students(academy_id, pairs):
    """pairs = [(이름, 학년)]. (추가한 수, 에러)"""
    if not supabase:
        return 0, "DB 연결이 없어요."
    have = {(s["name"], s.get("grade", "")) for s in list_students(academy_id)}
    rows = [{"academy_id": academy_id, "name": n, "grade": g, "active": True} for n, g in pairs if (n, g) not in have]
    if not rows:
        return 0, ""
    try:
        supabase.table("ops_students").insert(rows).execute()
        return len(rows), ""
    except Exception as e:
        return 0, str(e)


def set_grade(student_id, grade):
    try:
        supabase.table("ops_students").update({"grade": grade}).eq("id", student_id).execute()
        return True
    except Exception:
        return False


def hide_student(student_id):
    try:
        supabase.table("ops_students").update({"active": False}).eq("id", student_id).execute()
        return True
    except Exception:
        return False


# ---------- 그날 상태 · 플래너 ----------
def day_rows(academy_id, day_iso):
    """{student_id: ops_days row}"""
    if not supabase:
        return {}
    try:
        q = supabase.table("ops_days").select("*").eq("day", day_iso)
        return {r["student_id"]: r for r in (_acad(q, academy_id).execute().data or [])}
    except Exception:
        return {}


def upsert_day(academy_id, student_id, day_iso, by, **fields):
    if not supabase:
        return False
    row = {"academy_id": academy_id, "student_id": student_id, "day": day_iso, "updated_by": by,
           "updated_at": _now(), **fields}
    try:
        supabase.table("ops_days").upsert(row, on_conflict="student_id,day").execute()
        return True
    except Exception as e:
        print(f"[1to7] 상태 저장 실패: {e!r}")
        return False


def days_between(academy_id, start_iso, end_iso, student_id=None):
    if not supabase:
        return []
    try:
        q = supabase.table("ops_days").select("*").gte("day", start_iso).lte("day", end_iso)
        if student_id:
            q = q.eq("student_id", student_id)
        return _acad(q, academy_id).execute().data or []
    except Exception:
        return []


# ---------- 테스트 · 첨삭 ----------
def tests_for_day(academy_id, day_iso):
    if not supabase:
        return []
    try:
        q = supabase.table("ops_tests").select("*").eq("day", day_iso)
        return _acad(q, academy_id).order("started_at").execute().data or []
    except Exception:
        return []


def tests_between(academy_id, start_iso, end_iso, student_id=None):
    if not supabase:
        return []
    try:
        q = supabase.table("ops_tests").select("*").gte("day", start_iso).lte("day", end_iso)
        if student_id:
            q = q.eq("student_id", student_id)
        return _acad(q, academy_id).execute().data or []
    except Exception:
        return []


def start_test(academy_id, student_id, day_iso, title, by):
    try:
        supabase.table("ops_tests").insert({
            "academy_id": academy_id, "student_id": student_id, "day": day_iso, "title": title,
            "status": "testing", "created_by": by, "started_at": _now(), "updated_at": _now(),
        }).execute()
        return True
    except Exception as e:
        print(f"[1to7] 테스트 시작 실패: {e!r}")
        return False


def update_test(test_id, **fields):
    try:
        supabase.table("ops_tests").update({**fields, "updated_at": _now()}).eq("id", test_id).execute()
        return True
    except Exception as e:
        print(f"[1to7] 테스트 저장 실패: {e!r}")
        return False


# ---------- 메모 ----------
def add_memo(academy_id, student_id, day_iso, text, by):
    if not supabase or not str(text).strip():
        return False
    try:
        # 학생 한 명당 하루에 메모 하나: 이미 있으면 새로 넣지 않고 그 메모를 고친다
        same = supabase.table("ops_memos").select("id").eq("student_id", student_id).eq("day", day_iso) \
            .order("created_at", desc=True).execute().data
        if same:
            supabase.table("ops_memos").update({"text": str(text).strip(), "author": by}) \
                .eq("id", same[0]["id"]).execute()
            return True
        supabase.table("ops_memos").insert({
            "academy_id": academy_id, "student_id": student_id, "day": day_iso,
            "text": str(text).strip(), "author": by,
        }).execute()
        return True
    except Exception as e:
        print(f"[1to7] 메모 저장 실패: {e!r}")
        return False


def memos_between(academy_id, start_iso, end_iso, student_id):
    if not supabase:
        return []
    try:
        q = supabase.table("ops_memos").select("*").eq("student_id", student_id) \
            .gte("day", start_iso).lte("day", end_iso)
        return _acad(q, academy_id).order("created_at").execute().data or []
    except Exception:
        return []


def add_test(academy_id, student_id, day_iso, title, score, wrong, teacher, status, by, test_id=None):
    """기록 화면에서 바로 넣는 테스트 결과. status: 'review'(선생님 첨삭 필요) / 'done'.
    teacher: 첨삭 담당 선생님 이름 ('' = 담당 미정, 모두에게 보임).
    test_id를 주면 그 기록을 고친다 (담당 선생님을 바꿀 때도). 아니면 학생+날짜+담당 선생님마다 하나 (016)."""
    teacher = (teacher or "").strip()
    try:
        if not test_id:
            same = supabase.table("ops_tests").select("id").eq("student_id", student_id).eq("day", day_iso) \
                .eq("teacher", teacher).order("started_at", desc=True).execute().data
            test_id = same[0]["id"] if same else None
        if test_id:
            supabase.table("ops_tests").update({"title": title, "score": score, "wrong": wrong, "status": status,
                                                "teacher": teacher, "updated_at": _now()}) \
                .eq("id", test_id).execute()
            return True
        supabase.table("ops_tests").insert({
            "academy_id": academy_id, "student_id": student_id, "day": day_iso, "title": title,
            "score": score, "wrong": wrong, "teacher": teacher, "status": status, "created_by": by,
            "started_at": _now(), "updated_at": _now(),
        }).execute()
        return True
    except Exception as e:
        print(f"[1to7] 테스트 기록 실패: {e!r}")
        return False


def tests_waiting(academy_id):
    """날짜와 상관없이 아직 첨삭이 안 끝난 것 (오래 기다린 순)."""
    if not supabase:
        return []
    try:
        q = supabase.table("ops_tests").select("*").eq("status", "review")
        return _acad(q, academy_id).order("updated_at").execute().data or []
    except Exception:
        return []


def memos_on_day(academy_id, day_iso):
    """{student_id: [memo, ...]} 그날 메모 한 번에."""
    if not supabase:
        return {}
    try:
        q = supabase.table("ops_memos").select("*").eq("day", day_iso)
        out = {}
        for m in _acad(q, academy_id).execute().data or []:
            out.setdefault(m["student_id"], []).append(m)
        return out
    except Exception:
        return {}


# ---------- 잘못 넣은 기록 고치기 · 지우기 ----------
def update_memo(memo_id, text):
    try:
        supabase.table("ops_memos").update({"text": str(text).strip()}).eq("id", memo_id).execute()
        return True
    except Exception as e:
        print(f"[1to7] 메모 고치기 실패: {e!r}")
        return False


def delete_memo(memo_id):
    try:
        supabase.table("ops_memos").delete().eq("id", memo_id).execute()
        return True
    except Exception as e:
        print(f"[1to7] 메모 지우기 실패: {e!r}")
        return False


def delete_test(test_id):
    try:
        supabase.table("ops_tests").delete().eq("id", test_id).execute()
        return True
    except Exception as e:
        print(f"[1to7] 테스트 지우기 실패: {e!r}")
        return False


def clear_day(student_id, day_iso):
    """그날 출결·플래너 기록을 지워서 '출결 확인 전'으로 되돌린다 (테스트·메모는 그대로)."""
    try:
        supabase.table("ops_days").delete().eq("student_id", student_id).eq("day", day_iso).execute()
        return True
    except Exception as e:
        print(f"[1to7] 출결 지우기 실패: {e!r}")
        return False


# ---------- 학년별 지금 (017) ----------
def grade_status_all(academy_id):
    """{학년: row}. 테이블이 없으면(017 실행 전) None."""
    if not supabase:
        return {}
    try:
        rows = _acad(supabase.table("ops_grade_status").select("*"), academy_id).execute().data or []
        return {r["grade"]: r for r in rows}
    except Exception:
        return None


def set_grade_status(academy_id, grades, activity, room, note, by):
    """여러 학년을 한 번에 같은 상태로."""
    ok = True
    for g in grades:
        row = {"activity": activity, "room": room, "note": note, "updated_by": by, "updated_at": _now()}
        try:
            same = _acad(supabase.table("ops_grade_status").select("id"), academy_id).eq("grade", g).execute().data
            if same:
                supabase.table("ops_grade_status").update(row).eq("id", same[0]["id"]).execute()
            else:
                supabase.table("ops_grade_status").insert({"academy_id": academy_id, "grade": g, **row}).execute()
        except Exception as e:
            print(f"[1to7] 학년 상태 저장 실패: {e!r}")
            ok = False
    return ok

