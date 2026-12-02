"""Supabase 읽기/쓰기, 카카오 로그인, 학생 데이터 저장/불러오기.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from urllib.parse import quote
import base64
import io
import requests
import streamlit as st
import uuid
from core.branding import get_branding
from core.academy import insert_with_academy, student_academy_id, teacher_academy_id
from core.config import KAKAO_CLIENT_ID, KAKAO_REDIRECT_URI, KST, qrcode, supabase

@st.cache_data(ttl=600)
def load_daily_pass_scope(academy_id=None):
    """선생님이 학년별로 지정해 둔 '오늘의 개념 범위'를 daily_missions 테이블에서 불러온다.

    실제 Supabase 테이블은 (id, grade, concept_text, created_at)만 있고 날짜/유니크
    제약이 없는 단순 로그성 테이블이다 - 출제할 때마다 새 행이 쌓이므로, 오늘 KST 기준
    하루 범위의 행 중 학년별로 가장 최근(created_at 내림차순 첫 번째) 것만 골라 '오늘의
    미션'으로 삼는다. 없는 학년이나 Supabase 미설정 시에는 빈 문자열로 채운 기본값을
    돌려준다. 선생님이 '✍️ 직접 입력'으로 PASS_GRADE_LEVELS에 없는 학년명을 등록했을
    수도 있으므로, 그런 키도 걸러내지 않고 그대로 담아 돌려준다(학생 화면의 학년 버튼
    목록이 이 값으로 결정됨).

    수업이 끝나는 순간 학생 전원이 QR로 동시 접속하면서 DB를 반복 조회해 생기는
    병목을 막기 위해 st.cache_data(ttl=600)로 10분간 캐시한다 - 선생님이 새 미션을
    출제하면 upsert_daily_mission()이 이 캐시를 즉시 비워 다음 조회부터 바로 반영된다.
    """
    result = {grade: "" for grade in get_branding(academy_id)["pass_grades"]}
    if not supabase:
        return result
    try:
        day_start = datetime.now(KST).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)
        query = (
            supabase.table("daily_missions")
            .select("grade, concept_text, created_at")
            .gte("created_at", day_start.isoformat())
            .lt("created_at", day_end.isoformat())
        )
        if academy_id:  # 🏫 우리 학원 선생님이 낸 미션만
            query = query.eq("academy_id", academy_id)
        res = query.order("created_at", desc=True).execute()
        seen_grades = set()
        for row in (res.data or []):
            grade = row.get("grade")
            if grade and grade not in seen_grades:
                result[grade] = row.get("concept_text") or ""
                seen_grades.add(grade)
    except Exception:
        pass
    return result


def upsert_daily_mission(grade, mission_text):
    """선생님 대시보드의 단일 '🚀 오늘의 개념 PASS 출제' 카드에서 학년 1개의 미션을
    daily_missions에 저장한다.

    실제 테이블 컬럼은 grade/concept_text뿐이고(id/created_at는 테이블 기본값으로
    자동 채워짐) grade에 대한 유니크 제약이 없으므로 upsert가 아니라 매번 새 행을
    INSERT한다 - 같은 학년을 오늘 여러 번 출제하면 여러 행이 쌓이고, 그중 가장 최근
    것을 load_daily_pass_scope()가 '오늘의 미션'으로 골라 보여준다.
    """
    if not supabase:
        return False, "Supabase 연결 정보(SUPABASE_URL/SUPABASE_SERVICE_KEY)가 설정되지 않았습니다."
    try:
        insert_with_academy(
            "daily_missions", {"grade": grade, "concept_text": mission_text.strip()}, teacher_academy_id()
        )
        load_daily_pass_scope.clear()
        return True, ""
    except Exception as e:
        return False, str(e)


def generate_qr_png_bytes(url):
    """학생들이 폰 카메라로 찍으면 바로 접속되는 큰 QR코드 PNG를 만든다.

    qrcode 라이브러리가 아직 설치/배포되지 않은 환경(requirements.txt 반영 전)을
    대비해 qrcode가 없으면 None을 돌려주고, 호출하는 쪽에서 안내 문구로 대체한다.
    """
    if qrcode is None or not url:
        return None
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def fetch_pass_records_for_date(date_str, grade="전체"):
    """선생님 대시보드 '📊 개념 PASS 실시간 현황'용: 특정 날짜(KST 기준 하루)의
    pass_records를 users와 조인해서 최신순으로 가져온다. grade가 '전체'가 아니면
    그 학년(PASS 학년 = users.pass_grade)만 남긴다.

    '데이터 0건'과 '조회 실패'를 구분해야 하므로 (성공 여부, 행 목록, 에러 메시지)
    튜플로 돌려준다.

    users.pass_grade 컬럼이 라이브 환경에 아직 없는 경우(42703)를 대비해, 먼저
    pass_grade까지 포함한 조인을 시도하고 실패하면 nickname만 조인해서 한 번 더
    시도한다 - 그러면 목록 자체는 깨지지 않고 나오되, 학년 필터/학년 칼럼은
    컬럼이 생기기 전까지만 비어 보인다. users.student_grade는 '질문/첨삭' 탭의
    과목명(예: 공통수학1)이라 PASS 학년(중2, 고1(원종) 등)과 값 자체가 다르므로
    대체값으로 쓰지 않는다 - 그 컬럼은 이전 작업에서 이미 users 테이블에 없는
    것으로 확인되어 제거했다.
    """
    if not supabase:
        return False, [], "Supabase 연결 정보(SUPABASE_URL/SUPABASE_SERVICE_KEY)가 설정되지 않았습니다."
    try:
        day_start = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=KST)
        day_end = day_start + timedelta(days=1)

        academy_id = teacher_academy_id()

        def _query(select_str):
            query = (
                supabase.table("pass_records")
                .select(select_str)
                .gte("created_at", day_start.isoformat())
                .lt("created_at", day_end.isoformat())
            )
            if academy_id:  # 🏫 우리 학원 학생 기록만
                query = query.eq("academy_id", academy_id)
            return query.order("created_at", desc=True).execute()

        try:
            res = _query("*, users(nickname, pass_grade)")
        except Exception:
            res = _query("*, users(nickname)")

        rows = res.data or []
        if grade and grade != "전체":
            rows = [r for r in rows if _embedded_user(r).get("pass_grade") == grade]
        return True, rows, ""
    except Exception as e:
        return False, [], str(e)


def get_kakao_login_url(state=None):
    """카카오 로그인 동의 화면으로 이동하는 인가 URL을 만든다.

    state에 현재 선택된 모드(selected_mode)를 실어 보내면, 카카오가 리다이렉트로
    그대로 돌려주는 state 파라미터를 통해 로그인 후에도 원래 보고 있던 모드로
    복귀할 수 있다 (세션 상태가 리다이렉트 왕복 중 끊겨도 안전하게 동작).
    """
    url = (
        "https://kauth.kakao.com/oauth/authorize"
        f"?client_id={KAKAO_CLIENT_ID}"
        f"&redirect_uri={quote(KAKAO_REDIRECT_URI, safe='')}"
        "&response_type=code"
    )
    if state:
        url += f"&state={quote(state, safe='')}"
    return url


def exchange_kakao_code(code):
    """인가 코드를 액세스 토큰으로 교환한 뒤, 카카오 닉네임과 고유 회원번호를 가져온다."""
    token_res = requests.post(
        "https://kauth.kakao.com/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": KAKAO_CLIENT_ID,
            "redirect_uri": KAKAO_REDIRECT_URI,
            "code": code,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8"},
        timeout=5,
    )
    token_res.raise_for_status()
    access_token = token_res.json()["access_token"]

    user_res = requests.get(
        "https://kapi.kakao.com/v2/user/me",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=5,
    )
    user_res.raise_for_status()
    user_json = user_res.json()

    kakao_id = str(user_json.get("id"))
    account = user_json.get("kakao_account", {}) or {}
    profile = account.get("profile", {}) or {}
    nickname = (
        profile.get("nickname")
        or (user_json.get("properties") or {}).get("nickname")
        or "익명 학생"
    )
    return kakao_id, nickname


def _serialize_messages(messages):
    """메시지 리스트(clinic/review 공용)를 JSON/JSONB로 저장 가능한 형태로 변환한다 (이미지는 base64)."""
    out = []
    for msg in messages:
        m = {"role": msg["role"], "content": msg["content"]}
        if msg.get("api_text"):
            m["api_text"] = msg["api_text"]
        if msg.get("images"):
            m["images"] = [
                {"data": base64.b64encode(img["bytes"]).decode("utf-8"), "mime": img.get("mime", "image/jpeg")}
                for img in msg["images"]
            ]
        out.append(m)
    return out


def _deserialize_messages(raw_messages):
    """Supabase JSONB에서 읽은 메시지 리스트를 다시 앱 형태(이미지는 bytes)로 복원한다."""
    out = []
    for msg in raw_messages or []:
        m = {"role": msg["role"], "content": msg["content"]}
        if msg.get("api_text"):
            m["api_text"] = msg["api_text"]
        if msg.get("images"):
            m["images"] = [
                {"bytes": base64.b64decode(img["data"]), "mime": img.get("mime", "image/jpeg")}
                for img in msg["images"]
            ]
        out.append(m)
    return out


def _iso_to_kst_label(iso_str, fmt="%Y-%m-%d %H:%M"):
    """Supabase가 돌려주는 UTC ISO 타임스탬프를, 앱 전체가 기대해 온 'KST 포맷 문자열'로 바꾼다.

    question_archive의 created_at / pass_records의 completed_at은 기존 코드 곳곳에서
    문자열 슬라이싱([:10] 등)으로 날짜를 뽑아 쓰므로, DB로 바꾼 뒤에도 이 포맷 계약을
    그대로 지켜야 나머지 코드(스트릭 계산, 날짜별 그룹핑 등)를 건드릴 필요가 없다.
    """
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST).strftime(fmt)
    except Exception:
        return str(iso_str)[:16].replace("T", " ")


def load_student_data(kakao_id):
    """카카오 고유 회원번호로 Supabase에 저장된 학생의 과목/오답노트/PASS 기록을 불러온다."""
    if not supabase:
        return None
    try:
        user_res = supabase.table("users").select("*").eq("kakao_id", kakao_id).execute()
        user_rows = user_res.data or []
        if not user_rows:
            return None
        user_row = user_rows[0]

        chat_res = (
            supabase.table("chat_history")
            .select("*")
            .eq("kakao_id", kakao_id)
            .order("created_at", desc=False)
            .execute()
        )
        archive = [
            {
                "id": row["id"],
                "feature": row.get("feature", ""),
                "created_at": _iso_to_kst_label(row.get("created_at")),
                "messages": _deserialize_messages(row.get("messages")),
            }
            for row in (chat_res.data or [])
        ]

        pass_res = (
            supabase.table("pass_records")
            .select("*")
            .eq("kakao_id", kakao_id)
            .order("created_at", desc=False)
            .execute()
        )
        pass_records = [
            {
                "topic": row.get("topic", ""),
                "concept_summary": row.get("concept_summary") or row.get("topic", ""),
                "completed_at": _iso_to_kst_label(row.get("created_at")),
            }
            for row in (pass_res.data or [])
        ]

        return {
            "kakao_id": kakao_id,
            "nickname": user_row.get("nickname", ""),
            # 실제 users 테이블에 student_grade 컬럼이 없어 늘 None - select("*")라
            # 에러는 안 나지만, persist_current_student()가 더는 이 값을 쓰지 않으므로
            # 다음 로그인 때 과목을 다시 선택해야 한다(의도된 동작).
            "student_grade": user_row.get("student_grade"),
            "pass_grade": user_row.get("pass_grade", ""),
            "academy_id": user_row.get("academy_id"),
            "question_archive": archive,
            "pass_records": pass_records,
            "updated_at": user_row.get("updated_at", ""),
        }
    except Exception:
        return None


def persist_current_student():
    """로그인한 학생의 users 행(닉네임/PASS용 학년)을 upsert한다.

    대화 기록(chat_history)과 PASS 기록(pass_records)은 발생하는 그 순간
    upsert_question_archive_entry() / insert_pass_record()가 각각 자기 테이블에
    바로 써 넣으므로, 여기서는 users 한 줄만 최신 상태로 맞추면 된다.

    student_grade('질문/첨삭' 과목)는 넣지 않는다 - 실제 Supabase users 테이블에 그
    컬럼이 없어서(42703) 포함시키면 이 upsert 전체가 매번 조용히 실패했다. pass_grade도
    같은 문제가 확인됐다 - 컬럼이 없는 환경에서는 pass_grade를 포함한 upsert 전체가
    매번 실패해 nickname/updated_at조차 저장되지 않는다. 그래서 먼저 pass_grade까지
    포함해서 시도하고, 그 한 번이 실패하면 pass_grade를 뺀 payload로 즉시 재시도한다 -
    컬럼이 없어도 최소한 nickname/updated_at은 저장되고, 컬럼이 생기면(아래 ALTER TABLE)
    코드를 안 고쳐도 pass_grade도 다시 저장되기 시작한다.
    """
    kakao_id = st.session_state.get("kakao_id")
    if not (supabase and kakao_id):
        return
    payload = {
        "kakao_id": kakao_id,
        "nickname": st.session_state.student_name,
        "pass_grade": st.session_state.get("pass_grade", ""),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        supabase.table("users").upsert(payload).execute()
    except Exception:
        try:
            payload.pop("pass_grade", None)
            supabase.table("users").upsert(payload).execute()
        except Exception:
            pass


def upsert_question_archive_entry(state_prefix, feature_label, messages_key):
    """현재 살아있는 대화(messages_key)를 question_archive 카드 + chat_history 행에 생성/갱신한다.

    사진을 새로 올리면 새 카드(= 새 chat_history 행)를 만들고, 그 뒤 같은 문제로
    이어지는 후속 대화(힌트 요청 등)는 같은 행을 계속 UPDATE한다 - 카드 1개 = 질문 1건
    = chat_history 행 1개. 세션의 question_archive 리스트도 함께 갱신해서, 이번
    DB 쓰기가 끝나기 전에도(또는 실패하더라도) 화면에는 바로 반영되게 한다.
    """
    entry_id_key = f"{state_prefix}_archive_entry_id"
    entry_id = st.session_state.get(entry_id_key)
    messages_snapshot = list(st.session_state[messages_key])
    kakao_id = st.session_state.get("kakao_id")

    if entry_id:
        for entry in st.session_state.question_archive:
            if entry["id"] == entry_id:
                entry["messages"] = messages_snapshot
                break
        if supabase and kakao_id:
            try:
                supabase.table("chat_history").update({
                    "messages": _serialize_messages(messages_snapshot),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }).eq("id", entry_id).execute()
            except Exception:
                pass
        return

    new_id = str(uuid.uuid4())
    st.session_state[entry_id_key] = new_id
    st.session_state.question_archive.append({
        "id": new_id,
        "feature": feature_label,
        "created_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "messages": messages_snapshot,
    })
    if supabase and kakao_id:
        try:
            insert_with_academy("chat_history", {
                "id": new_id,
                "kakao_id": kakao_id,
                "feature": feature_label,
                "messages": _serialize_messages(messages_snapshot),
            }, student_academy_id())
        except Exception:
            pass


def insert_pass_record(topic, concept_summary):
    """PASS 통과 1건을 pass_records 테이블에 즉시 저장한다.

    pass_records 테이블에는 completed_at 컬럼이 없다(42703) - 통과 시각은
    Supabase 기본값으로 자동 채워지는 created_at을 그대로 쓴다.
    """
    kakao_id = st.session_state.get("kakao_id")
    if not (supabase and kakao_id):
        return
    try:
        insert_with_academy("pass_records", {
            "kakao_id": kakao_id,
            "topic": topic,
            "concept_summary": concept_summary,
        }, student_academy_id())
    except Exception:
        pass


OCR_CORRECTION_BUCKET = "ocr-corrections"


def log_ocr_correction(original_text, edited_text, image_bytes, kakao_id):
    """학생이 'Quick-Edit' 화면에서 OCR 판독 결과를 실제로 고쳤을 때만 호출한다 -
    original_ocr_text/user_edited_text를 나란히 ocr_corrections 테이블에 남겨서
    추후 자체 수식 OCR 모델을 학습시킬 데이터셋으로 쓴다.

    이미지는 Supabase Storage 버킷(OCR_CORRECTION_BUCKET)에 올려 공개 URL을 같이
    저장한다 - 버킷이 아직 없으면 한 번 만들어보고, 그래도 업로드가 안 되면
    image_url을 빈 문자열로 둔 채 텍스트 비교만이라도 남긴다. ocr_corrections
    테이블 자체가 아직 없는 환경(42P01)이어도 이 로깅 실패가 첨삭 기능을 막으면
    안 되므로 예외를 전부 조용히 삼킨다.
    """
    if not (supabase and kakao_id):
        return
    image_url = ""
    try:
        try:
            supabase.storage.create_bucket(OCR_CORRECTION_BUCKET, options={"public": False})
        except Exception:
            pass  # 이미 존재하거나 권한이 없으면 업로드 시도에서 자연히 드러난다
        path = f"{kakao_id}/{uuid.uuid4()}.jpg"
        supabase.storage.from_(OCR_CORRECTION_BUCKET).upload(
            path, image_bytes, file_options={"content-type": "image/jpeg"}
        )
        image_url = supabase.storage.from_(OCR_CORRECTION_BUCKET).get_public_url(path)
    except Exception:
        image_url = ""

    try:
        insert_with_academy("ocr_corrections", {
            "kakao_id": kakao_id,
            "original_ocr_text": original_text,
            "user_edited_text": edited_text,
            "image_url": image_url,
        }, student_academy_id())
    except Exception:
        pass


STUDENT_UPLOADS_BUCKET = "student_uploads"


def log_student_question(problem_code, image_bytes, ocr_text, ai_feedback, book_title=""):
    """학생과의 질문/첨삭 왕복이 끝날 때마다 student_questions에 1건을 남긴다 - '🔍 오답
    첨삭'의 Quick-Edit 확정/1장짜리 단일 호출뿐 아니라, '❓ 질문 클리닉'의 텍스트
    채팅 답변(이미지 없음, problem_code="일반질문")도 같은 파이프라인을 그대로 쓴다.
    선생님 대시보드가 문제번호/질문 내용/AI 피드백을 구조화된 형태로 바로 훑어볼 수
    있게 chat_history(대화 전체를 messages jsonb로 담는 범용 로그)와는 별도로 두는
    전용 로그다. image_bytes가 없으면(텍스트만 있는 질문) Storage 업로드를 건너뛴다.

    st.toast처럼 rerun 타이밍에 사라질 수 있는 위젯에 의존하지 않는다 - 단계별 진행
    상황을 st.session_state["last_save_status"]에 전부 적어 두고, 호출부가 rerun을
    하더라도 render_last_save_status_debug_card()가 다음 스크립트 실행에서 그 기록을
    그대로 다시 그린다. Supabase 클라이언트가 없으면 조용히 return하지 않고 그
    자리에서 바로 st.error()를 띄운다.

    돌려주는 값: (성공 여부, 에러 메시지) - 호출부가 추가로 분기하고 싶을 때를 위해
    남겨 두지만, 화면 표시는 이 함수가 전부 책임진다.
    """
    steps = []

    def _step(ok, text):
        steps.append({"ok": ok, "text": text})

    if not supabase:
        error_msg = "SUPABASE_URL/SUPABASE_SERVICE_KEY가 설정되지 않았거나 클라이언트 생성에 실패했습니다."
        _step(False, "Supabase 클라이언트 연결 실패")
        st.session_state["last_save_status"] = {"ok": False, "steps": steps, "error": error_msg, "row_id": None}
        st.error("🚨 Supabase 클라이언트 연결 실패! Secrets에 SUPABASE_URL과 키가 올바른지 확인하세요.")
        return False, error_msg

    _step(True, "Supabase 클라이언트 확인 완료")
    kakao_id = st.session_state.get("kakao_id")

    image_url = ""
    if not image_bytes:
        # '❓ 질문 클리닉'의 텍스트 전용 대화처럼 사진이 없는 기록도 있다 - Storage
        # 업로드를 시도할 대상이 없으므로 조용히 건너뛴다(에러 아님).
        _step(True, "이미지 없음 - Storage 업로드 생략")
    else:
        try:
            try:
                supabase.storage.create_bucket(STUDENT_UPLOADS_BUCKET, options={"public": False})
            except Exception:
                pass  # 이미 존재하거나 권한이 없으면 업로드 시도에서 자연히 드러난다
            path = f"{kakao_id or 'anonymous'}/{uuid.uuid4()}.jpg"
            supabase.storage.from_(STUDENT_UPLOADS_BUCKET).upload(
                path, image_bytes, file_options={"content-type": "image/jpeg"}
            )
            image_url = supabase.storage.from_(STUDENT_UPLOADS_BUCKET).get_public_url(path)
            _step(True, f"풀이 사진 Storage 업로드 성공 ({path})")
        except Exception as e:
            image_url = ""  # 이미지 업로드는 부가 기능 - 실패해도 텍스트 기록은 계속 남긴다
            _step(False, f"풀이 사진 Storage 업로드 실패(텍스트 기록은 계속 진행): {e}")

    try:
        question_row = {
            "kakao_id": kakao_id,
            "student_name": st.session_state.get("student_name") or "",
            "problem_code": problem_code or "",
            "image_url": image_url,
            "ocr_text": ocr_text or "",
            "ai_feedback": ai_feedback or "",
        }
        try:
            # 교재명(migrations/007). 칸이 아직 없는 DB면 빼고 한 번 더 저장한다.
            insert_res = insert_with_academy(
                "student_questions", {**question_row, "book_title": (book_title or "").strip()}, student_academy_id()
            )
        except Exception:
            insert_res = insert_with_academy("student_questions", question_row, student_academy_id())
        row_id = None
        try:
            row_id = (insert_res.data or [{}])[0].get("id")
        except Exception:
            row_id = None
        _step(True, f"student_questions Insert 성공 (Row ID: {row_id})")
        st.session_state["last_save_status"] = {"ok": True, "steps": steps, "error": "", "row_id": row_id}
        return True, ""
    except Exception as e:
        _step(False, f"student_questions Insert 실패: {e}")
        st.session_state["last_save_status"] = {"ok": False, "steps": steps, "error": str(e), "row_id": None}
        return False, str(e)


def render_last_save_status_debug_card():
    """log_student_question()이 st.session_state['last_save_status']에 남긴 단계별
    진행 기록을 st.status 박스로 보여준다.

    st.status/st.toast 같은 위젯 자체는 st.rerun() 한 번으로도 사라질 수 있어서,
    위젯을 그대로 들고 있지 않고 세션 상태에 저장된 데이터를 매 스크립트 실행마다
    새로 그린다 - 그래서 Quick-Edit 확정 버튼이 st.rerun()을 호출한 '다음' 실행에서도
    같은 내용이 그대로 남아 있다.
    """
    status_data = st.session_state.get("last_save_status")
    if not status_data:
        return
    final_ok = status_data.get("ok")
    label = "📡 데이터베이스 기록 처리 완료" if final_ok else "📡 데이터베이스 기록 처리 실패"
    with st.status(label, expanded=not final_ok, state=("complete" if final_ok else "error")):
        for step in status_data.get("steps", []):
            st.write(("✅ " if step["ok"] else "❌ ") + step["text"])
        if final_ok:
            st.success(f"✅ DB 저장 성공! (Row ID: {status_data.get('row_id')})")
        else:
            st.error(f"❌ Insert 실패 상세 원인: {status_data.get('error')}")


def _embedded_user(row):
    """PostgREST 조인(embed)으로 함께 온 users 중첩 객체를 꺼낸다.

    FK 관계상 보통 dict 하나로 오지만, 혹시 리스트로 오는 경우까지 방어적으로 처리한다.
    """
    nested = row.get("users")
    if isinstance(nested, list):
        return (nested[0] if nested else {}) or {}
    return nested or {}


def fetch_student_questions():
    """선생님 대시보드용: student_questions(손글씨 풀이 첨삭 전용 구조화 로그)를
    최신순으로 불러온다.

    '데이터 0건'과 '조회 자체가 실패함'을 구분해야 하므로(테이블이 아직 없는 환경
    42P01 포함) (성공 여부, 행 목록, 에러 메시지) 튜플로 돌려준다 - 실패를 조용히
    빈 리스트로 뭉개면 실제 오류가 나도 '기록이 0건'인 것처럼 보인다.
    """
    if not supabase:
        return False, [], "Supabase 연결 정보(SUPABASE_URL/SUPABASE_SERVICE_KEY)가 설정되지 않았습니다."
    try:
        query = supabase.table("student_questions").select("*")
        academy_id = teacher_academy_id()
        if academy_id:  # 🏫 우리 학원 학생 기록만
            query = query.eq("academy_id", academy_id)
        res = query.order("created_at", desc=True).execute()
        return True, (res.data or []), ""
    except Exception as e:
        return False, [], str(e)


STUDENT_SESSION_KEYS = [
    "authenticated", "student_name", "kakao_id",
    "clinic_messages", "review_messages", "clinic_last_upload_key", "review_last_upload_key",
    "clinic_archive_entry_id", "review_archive_entry_id", "question_archive",
    "slack_thread_ts", "pass_topic", "pass_messages", "pass_completed", "pass_failed",
    "pass_records", "pass_concept_summary", "pass_completed_date", "pass_completed_time",
    "pass_card_bytes", "pass_grade", "pass_fail_archive_entry_id", "upload_mode", "clinic_ask_mode",
    "academy_id",
]


def logout_student():
    """학생 로그아웃: 진행 상태를 저장한 뒤 세션에서 학생 정보를 지운다."""
    persist_current_student()
    from core.remember import forget_student  # 로그인 유지 토큰도 지운다
    forget_student()
    for key in STUDENT_SESSION_KEYS:
        st.session_state.pop(key, None)
