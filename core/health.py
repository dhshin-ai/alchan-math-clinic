"""🩺 DB 건강 점검 - 앱이 쓰는 테이블·칸·사진 저장소가 실제 Supabase에 다 있는지 확인한다.

이 앱은 DB 저장이 실패해도 학생 화면이 멈추지 않도록 오류를 조용히 넘기게 만들어져 있다.
그 덕에 학생은 편하지만, 테이블이 빠져 있거나 DB가 멈춰 있어도 아무도 모른다는 단점이
있었다(실제로 ocr_corrections 테이블이 없어서 OCR 교정 기록이 쌓이지 않았다).
그래서 선생님 대시보드 맨 위에서 이 점검 결과를 항상 보여준다.
"""
import streamlit as st

from core.config import supabase

# 앱 코드가 실제로 읽고 쓰는 칸 (core/data.py, utils/solution_db.py 기준)
REQUIRED = {
    "users": ["kakao_id", "nickname", "pass_grade", "updated_at", "academy_id"],
    "chat_history": ["id", "kakao_id", "feature", "messages", "updated_at", "academy_id"],
    "pass_records": ["kakao_id", "topic", "concept_summary", "created_at", "academy_id"],
    "daily_missions": ["grade", "concept_text", "created_at", "academy_id"],
    "ocr_corrections": ["kakao_id", "original_ocr_text", "user_edited_text", "image_url", "academy_id"],
    "student_questions": ["kakao_id", "student_name", "problem_code", "image_url", "ocr_text",
                          "ai_feedback", "created_at", "academy_id"],
    "problem_solutions": ["book_title", "problem_code", "chapter_name", "reference_steps", "pitfalls",
                          "updated_at"],
    "academies": ["id", "name", "join_code"],
    "teachers": ["login_id", "is_active", "role"],
    "explain_missions": ["id", "academy_id", "class_name", "mission_date", "pack"],
    "explain_attempts": ["mission_id", "kakao_id", "level", "score", "passed", "detail"],
    "unit_rules": ["academy_id", "grade", "unit", "rules"],
    "wrong_notes": ["kakao_id", "lines", "reflection", "retry_due", "status"],
    "parent_links": ["kakao_id", "revoked_at"],
    "student_comments": ["kakao_id", "text"],
    "ops_students": ["id", "academy_id", "name", "grade", "active"],
    "ops_days": ["student_id", "day", "status", "planner_done"],
    "ops_tests": ["student_id", "day", "status", "score"],
    "ops_memos": ["student_id", "day", "text"],
}
REQUIRED_BUCKETS = ["student_uploads", "ocr-corrections"]


def _buckets():
    """{버킷 이름: 공개 여부}"""
    out = {}
    for b in supabase.storage.list_buckets() or []:
        name = b.get("name") if isinstance(b, dict) else getattr(b, "name", None)
        public = b.get("public") if isinstance(b, dict) else getattr(b, "public", None)
        out[name] = bool(public)
    return out


@st.cache_data(ttl=300, show_spinner=False)
def check_db_health():
    """{"connected": bool, "problems": [사람이 읽는 문장, ...]}. 5분 캐시."""
    if not supabase:
        return {"connected": False, "problems": ["Supabase 연결 정보(SUPABASE_URL/SUPABASE_SERVICE_KEY)가 없어요."]}

    problems = []
    reachable = False
    for table, cols in REQUIRED.items():
        try:
            supabase.table(table).select(",".join(cols)).limit(1).execute()
            reachable = True
        except Exception as e:
            msg = str(e)
            table_missing = (
                "42P01" in msg or "PGRST205" in msg or "Could not find the table" in msg
                or ("relation" in msg and "does not exist" in msg)
            )
            if table_missing:
                problems.append(f"테이블 `{table}` 이(가) 없어요.")
                reachable = True
            elif "42703" in msg or "column" in msg:
                # 어떤 칸이 빠졌는지 하나씩 확인
                missing = []
                for col in cols:
                    try:
                        supabase.table(table).select(col).limit(1).execute()
                    except Exception:
                        missing.append(col)
                problems.append(f"`{table}` 에 칸이 빠져 있어요: {', '.join(missing) or '(확인 불가)'}")
                reachable = True
            else:
                problems.append(f"`{table}` 조회 실패: {msg[:120]}")

    if not reachable:
        return {
            "connected": False,
            "problems": [
                "DB에 연결할 수 없어요. Supabase 프로젝트가 일시정지(paused)됐는지 확인하고, "
                "그렇다면 대시보드에서 Resume project를 눌러 주세요.",
                f"(오류 예시: {problems[0][:150] if problems else '-'})",
            ],
        }

    try:
        have = _buckets()
        for b in REQUIRED_BUCKETS:
            if b not in have:
                problems.append(f"사진 저장소(버킷) `{b}` 이(가) 없어요.")
            elif have[b]:
                problems.append(
                    f"학생 사진 저장소 `{b}` 이(가) 공개 상태예요 (주소만 알면 누구나 볼 수 있음). "
                    "migrations/010_private_photos.sql 을 실행해 비공개로 바꿔 주세요."
                )
    except Exception as e:
        problems.append(f"사진 저장소 목록을 확인하지 못했어요: {str(e)[:120]}")

    return {"connected": True, "problems": problems}


def render_db_health_banner():
    """선생님 대시보드 맨 위: 문제가 없으면 한 줄, 있으면 무엇이 빠졌고 어떻게 고치는지."""
    result = check_db_health()
    if result["connected"] and not result["problems"]:
        st.caption("🩺 DB 상태: 정상 (테이블·칸·사진 저장소 모두 확인됨)")
        return
    lines = "\n".join(f"- {p}" for p in result["problems"])
    st.error(
        "🩺 **DB 상태 점검: 고칠 곳이 있어요.** 이대로 두면 일부 기록이 저장되지 않아요.\n\n"
        f"{lines}\n\n"
        "👉 Supabase → SQL Editor에서 `migrations/` 폴더의 SQL을 번호순으로 실행하면 대부분 해결돼요."
    )
    if st.button("다시 점검", icon=":material/refresh:", key="db_health_recheck_btn"):
        check_db_health.clear()
        st.rerun()
