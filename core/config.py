"""설정값·비밀키·공용 상수·Supabase 클라이언트 (모든 모듈의 맨 아래층).

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from datetime import datetime
from zoneinfo import ZoneInfo
import streamlit as st

try:
    api_key = st.secrets["ANTHROPIC_API_KEY"]
except Exception:
    api_key = None

# 이 프로젝트는 전부 Anthropic Claude(비전 포함) 하나로 통일되어 있다 - Gemini 등 다른
# 모델/SDK는 쓰지 않는다. 사진 분석(질문 클리닉/오답 첨삭/칠판 판서 추출) 전부 이 모델을 쓴다.
# 기본은 최신 Sonnet. 새 모델이 이상하면 코드 수정 없이 Streamlit Secrets에
# ANTHROPIC_MODEL = "claude-sonnet-4-5" 처럼 넣어 바로 되돌릴 수 있다.
MODEL_NAME = str(st.secrets.get("ANTHROPIC_MODEL", "") or "").strip() or "claude-sonnet-5-5"

# ==========================================
# 📐 수학 튜터링 3대 메타 헌법
# 문제 유형마다 "이런 우회는 금지" 규칙을 하나씩 등록하는 건 63개 유형, 수백 개 문제로
# 갈수록 끝이 없다 - 그래서 특정 유형/문제에 매달지 않고 모든 채점·분류·힌트 프롬프트
# 최상단에 공통으로 강제하는 전역 원칙 3개를 여기 한 곳에만 정의해 둔다. 참조용 유형
# 태깅(CONCEPT_TYPE_CLASSIFY_SYSTEM_PROMPT), 'Solve-First & Diagnose' 2단계 씽킹
# 엔진(ANALYZE_AND_COACH_SYSTEM_PROMPT), 등록된 특정 문제 대조 검증
# (verify_image_against_reference의 인라인 프롬프트), 텍스트 전사 대조 검증
# (HANDWRITING_VERIFY_SYSTEM_PROMPT), 일반 채팅(load_system_prompt)에 전부 이 블록을
# 맨 앞에 끼워 넣는다. '💮 개념 PASS'는 사진 속 학생 풀이를 대조/분류하는 게 아니라
# 선생님이 정한 주제로 구술 테스트를 보는 별개의 기능이라 여기 포함하지 않았다.
# ==========================================
GLOBAL_MATH_TUTORING_CONSTITUTION = (
    "★★★ [수학 튜터링 3대 메타 헌법 - 아래 3가지를 다른 모든 지시보다 최우선으로 지켜라] ★★★\n"
    "1. 타겟 중심 분류(Target-First): 지문 중간에 나오는 조건 키워드(내분점, 직선 등)에 "
    "현혹되지 말고, 문제가 최종적으로 구하고자 하는 '궁극적 목표'를 기준으로 유형/풀이 "
    "방향을 판정하라.\n"
    "2. 성질 우선의 원칙(Theorem over Brute-force): 도형의 기하학적 성질(대칭성, 내분 "
    "삼각형의 무게중심 불변, 원과 직선의 d=r 등)로 즉시 해결 가능한 문제를, 중간 좌표(P, "
    "Q, R 등)를 일일이 구하거나 무식한 연립방정식/판별식으로 우회시키는 '노가다 계산"
    "(Brute-force)' 유도를 엄격히 금지한다.\n"
    "3. 표준 3단계 레일 준수: 정석 해설/유형 가이드라인에 표준 풀이 단계(standard_steps)가 "
    "있으면 반드시 그 단계 순서를 기준으로 학생 풀이를 점검하고, 거기에 없는 임의의 불필요한 "
    "중간 계산 단계를 추가로 요구하지 마라.\n\n"
)

# Streamlit Cloud 서버 시간이 UTC일 수 있으므로, 날짜/요일 표시는 항상 zoneinfo로
# 'Asia/Seoul' 기준 시각을 명시적으로 가져온다 (고정 오프셋이 아니라 이름 있는 시간대).
KST = ZoneInfo("Asia/Seoul")
WEEKDAY_KO = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]


def get_today_kst_label():
    """'2026년 10월 13일 화요일'처럼 한국 시간 기준 오늘 날짜+요일 문자열을 만든다."""
    now = datetime.now(KST)
    return f"{now.year}년 {now.month}월 {now.day}일 {WEEKDAY_KO[now.weekday()]}"

KAKAO_CLIENT_ID = st.secrets.get("KAKAO_CLIENT_ID", "")
KAKAO_REDIRECT_URI = st.secrets.get("KAKAO_REDIRECT_URI", "https://math.studyground123.com/")
# 🔒 기본값을 두지 않는다 - 저장소가 공개되면 코드 속 기본 비밀번호도 같이 공개되기 때문.
# Secrets에 값이 없으면 선생님 모드 진입 자체를 막는다(render_teacher_entry_point 참고).
TEACHER_DASHBOARD_PASSWORD = str(st.secrets.get("TEACHER_DASHBOARD_PASSWORD", "") or "").strip()
TEACHER_LOGIN_MAX_FAILS = 5
TEACHER_LOGIN_LOCK_SECONDS = 300

PASS_GRADE_LEVELS = ["중1", "중2", "중3", "고1(원종)", "고1(수주,덕산)", "고2", "고3"]
PASS_GRADE_CUSTOM_OPTION = "✍️ 직접 입력"
MODE_OPTIONS = ["❓ 질문", "🔍 첨삭", "💮 개념PASS", "👤 마이"]

try:
    from supabase import create_client, Client  # noqa: F401 (Client는 타입 표기용)
except ImportError:
    create_client = None
    Client = None

try:
    import qrcode
except ImportError:
    qrcode = None

try:
    from streamlit_cropper import st_cropper
except ImportError:
    st_cropper = None


@st.cache_resource
def get_supabase_client():
    """Supabase 클라이언트를 프로세스당 한 번만 만들어 재사용한다 (st.cache_resource).

    SUPABASE_SERVICE_KEY는 RLS(행 단위 보안)를 우회하는 service_role 키다. 이 앱은
    Streamlit 서버에서만 실행되고 이 키가 학생의 브라우저로 전달될 일이 없으므로
    (카카오 로그인은 이 앱과 별개의 OAuth라 Supabase Auth/RLS 정책을 쓰지 않는다),
    서버 프로세스 안에서만 쓰는 이 키 하나로 충분하다. secrets.toml 또는 Streamlit
    Cloud의 Secrets에만 넣고 절대 코드/Git에 커밋하지 않는다.
    """
    if create_client is None:
        return None
    # 끝에 슬래시('/')가 붙은 URL을 PostgREST에 그대로 넘기면 모든 요청이
    # "Invalid path specified in request URL"(PGRST125)로 실패한다 - Supabase
    # 대시보드에서 URL을 복사할 때 슬래시가 같이 붙는 실수가 흔해서 여기서 안전하게
    # 제거한다.
    url = st.secrets.get("SUPABASE_URL", "").strip().rstrip("/")
    key = st.secrets.get("SUPABASE_SERVICE_KEY", "").strip()
    if not url or not key:
        return None
    try:
        return create_client(url, key)
    except Exception:
        return None


supabase = get_supabase_client()
