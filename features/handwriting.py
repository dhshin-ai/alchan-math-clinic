"""손글씨 풀이 판독(OCR)·검증 파이프라인 + ✏️ 펜 입력.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from core.review_focus import wrong_part_block
from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont
from PIL import ImageOps
from utils.line_check import check_lines
from utils.line_check import format_machine_check
from utils.math_ocr import recognize_handwriting_latex
from utils.math_ocr import recognize_strokes_latex
from utils.pen_canvas import pen_canvas
import anthropic
import base64
import io
import re
import streamlit as st
from core.unit_rules import method_notes_block
from core.branding import get_branding
from core.config import GLOBAL_MATH_TUTORING_CONSTITUTION, MODEL_NAME, api_key
from core.notify import send_telegram_photo
from core.ui import get_response_text, render_optional_book_picker, show_friendly_error

def preprocess_handwriting_photo(image_bytes, max_width=1600):
    """스마트폰으로 찍은 손글씨 풀이 사진을 AI가 더 또렷하게 읽을 수 있게 전처리한다.

    - ImageOps.exif_transpose로 EXIF Orientation 태그를 읽어 회전을 자동 보정한다
      (세로로 찍은 사진이 가로로 눕혀져 업로드되는 흔한 문제 방지).
    - 흑백 변환 + ImageOps.autocontrast(cutoff=2)로 연필선은 진하게, 종이 바탕(그림자 포함)은
      밝게 끌어올려 대비를 극대화한다.
    - 가로가 max_width(기본 1600px)를 넘으면 비율을 유지한 채 줄여 API 응답 지연을 줄인다.
    """
    img = Image.open(io.BytesIO(image_bytes))
    img = ImageOps.exif_transpose(img)
    img = img.convert("L")
    img = ImageOps.autocontrast(img, cutoff=2)
    if img.width > max_width:
        ratio = max_width / img.width
        img = img.resize((max_width, max(1, round(img.height * ratio))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


HANDWRITING_TRANSCRIBE_SYSTEM_PROMPT = (
    "너는 손글씨 수식 전사 전문가다. 문제를 절대 풀거나 평가하지 마라. 사진 속 손글씨 풀이 "
    "과정을 위에서부터 아래로 순서대로 읽고, 각 줄을 순수한 LaTeX 수식 텍스트로만 변환해라. "
    "각 수식은 Streamlit 마크다운에서 바로 렌더링되도록 '$'로 감싸라. "
    "(형식: [1줄] $수식$\n[2줄] $수식$\n...)"
)


def transcribe_handwriting(image_bytes, media_type):
    """1단계(전사): 전처리된 손글씨 풀이 사진을 줄별 LaTeX 텍스트로만 전사한다 - 풀이/채점은 하지 않는다."""
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=1500,
        system=HANDWRITING_TRANSCRIBE_SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.b64encode(image_bytes).decode("utf-8"),
                    },
                },
                {"type": "text", "text": "이 사진 속 손글씨 풀이를 위에서부터 줄별로 LaTeX로만 전사해줘."},
            ],
        }],
    )
    return get_response_text(response)


OCR_SANITY_CHECK_SYSTEM_PROMPT = (
    "너는 수학 수식 교정 전문가다. Mathpix OCR로 인식된 수식(LaTeX)과 문제 그림을 대조하여 오독된 "
    "기호나 숫자를 교정하라.\n"
    "- 직사각형/원 접선 그림에서 CE=3, FE=x 로 표시되어 있다면, 빗변 CF는 x+3 이어야 한다.\n"
    "- 만약 OCR 결과에 (x+4)^2 처럼 주변 숫자 '4'의 간섭으로 3이 4로 잘못 인식된 패턴이 보인다면, "
    "기하학적 참값인 (x+3)^2 으로 즉각 정정하라.\n"
    "- 문제 그림에 나온 조건(길이, 각도 등)과 명백히 모순되는 숫자/기호만 교정하고, 확신이 없는 "
    "부분은 원문 그대로 둬라.\n"
    "- 오독 교정된 최종 LaTeX 텍스트만 출력하라. 그 외 설명이나 머리말을 절대 덧붙이지 마라."
)


def sanity_check_ocr_text(transcribed_text, problem_image_bytes, problem_media_type):
    """2단계 검증 전 '기하 맥락 기반 OCR 사후 교정' - Mathpix/Vision이 전사한 텍스트를 문제
    사진(도형 조건 등)과 대조해 숫자/기호 오독을 1회 바로잡는다.

    이 단계는 보정 보너스일 뿐이다 - 실패하면 교정 없이 원문을 그대로 돌려줘서, 이 호출 하나가
    실패했다고 핵심 파이프라인(전사 → Quick-Edit → 검증) 전체가 막히면 안 된다.
    """
    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=MODEL_NAME,
            max_tokens=1200,
            system=OCR_SANITY_CHECK_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": problem_media_type,
                            "data": base64.b64encode(problem_image_bytes).decode("utf-8"),
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            "다음은 OCR로 인식된 손글씨 풀이(줄별 LaTeX)다:\n\n"
                            f"{transcribed_text}\n\n"
                            "위 문제 그림과 대조해서 오독된 숫자/기호가 있다면 교정한 최종 LaTeX 텍스트만 출력해줘."
                        ),
                    },
                ],
            }],
        )
        corrected = get_response_text(response)
        return corrected or transcribed_text
    except Exception:
        return transcribed_text


def _extract_latex_lines(transcribed_text):
    """전사 결과 문자열에서 줄마다 LaTeX 알짹이만 뽑아 st.latex 렌더링용 리스트로 돌려준다.

    Vision LLM 전사는 "[1줄] $수식$" 형식이고 Mathpix 전사는 줄마다 "$수식$"/"$$수식$$"만
    오므로, 두 형식 모두에서 '[n줄]' 라벨과 '$' 구분자를 벗겨낸다.
    """
    lines = []
    for raw_line in (transcribed_text or "").splitlines():
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        raw_line = re.sub(r"^\[\d+\s*줄\]\s*", "", raw_line)
        raw_line = raw_line.strip("$").strip()
        if raw_line:
            lines.append(raw_line)
    return lines


HANDWRITING_VERIFY_SYSTEM_PROMPT = (
    GLOBAL_MATH_TUTORING_CONSTITUTION
    + "너는 계산을 수행하는 모델이 아니라, 주어진 '정석 해설'을 기준으로 학생의 풀이를 채점하는 "
    "대조(Diff) 알고리즘이다. 절대 네 스스로 문제를 풀거나 식을 새로 계산하지 마라.\n\n"
    "★ [검증 규칙]:\n"
    "1. 학생의 각 줄(Line)이 정석 해설의 어느 단계에 해당하는지 매칭하라.\n"
    "2. 정석 해설의 단계별 수식과 학생 풀이 간에 차이점(누락된 항, 부호 오류)이 발견된 최초의 줄을 "
    "특정하라.\n"
    "3. 정석 해설을 그대로 노출하지 말고, 학생이 오류를 범한 단계의 '핵심 개념'을 떠올리도록 1줄짜리 "
    "소크라테스 역질문을 작성하라.\n"
    "4. 절대 네가 대신 식을 전개하거나 계산한 결과를 적어서 보여주지 마라 - 오류가 발생한 줄과 개념만 "
    "짚어라.\n"
    "5. 위 2번 원칙(성질 우선)에 따라, 정석 해설이 기하학적 성질로 바로 넘어가는 줄을 '노가다 "
    "계산(중간 좌표를 일일이 구하는 등)을 안 했다'며 지적하지 마라 - 그건 오류가 아니라 더 "
    "효율적인 풀이다.\n\n"
    "★ [🚨 식의 '전제'와 '전개 과정'을 구분해라 - 맞는 식을 틀렸다고 억지 부리지 마라]:\n"
    "- 학생의 어떤 줄이 정석 해설의 한 단계와 수학적으로 동등하다면(표현이 다르더라도) 그 줄 자체를 "
    "의심하지 마라. 차이는 '그 줄에서 다음 줄로 넘어가는 전개/계산 과정'에서만 찾아라.\n\n"
    "★ [🚨 수식 서식 - 한 줄로 뭉개서 쓰지 마라]:\n"
    "- 수식을 인라인($...$)으로 한 줄에 연달아 나열하지 마라. 짧게 하나만 인용할 때만 인라인 $...$를 써라.\n\n"
    "★ [출력 형식 - 반드시 이 2줄 형식 그대로, 다른 설명 없이]:\n"
    "DIAGNOSIS: (정석 해설의 몇 번째 단계에 해당하는 줄에서 어떤 차이가 발견됐는지 1줄로 요약. 차이가 "
    "없으면 어디까지 정석 해설과 일치하는지 1줄로 요약)\n"
    "HINT: (정석 해설/정답을 그대로 노출하지 않는 소크라테스식 역질문 1줄. 예: '2번째 줄에서 $(x+3)^2$을 "
    "전개할 때 앞뒤 제곱 사이에 빠진 항이 없는지 확인해 볼까?'처럼 1개의 핵심 유도 질문만. 수식은 "
    "'$...$'로 표기)"
)

# verify_transcribed_solution()의 reference_solution 기본값 - 아직 문제 은행 DB가 없어 임시로
# 박아둔 하드코딩 참조값이다. 추후에는 문제 사진을 DB의 문제 은행과 매칭해 그 문제의 정식
# 해설로 교체하면 된다(이 상수 대신 매칭된 해설 문자열을 reference_solution으로 넘기면 됨).
DEFAULT_REFERENCE_SOLUTION = (
    "1단계: 기하/접선의 성질 도출 (CE=3, FE=x)\n"
    "2단계: 피타고라스 식 수립 ((x+3)^2 = 4^2 + (5-x)^2)\n"
    "3단계: 완전제곱식 전개 (x^2+6x+9 = 16+25-10x+x^2)\n"
    "4단계: 동류항 정리 및 해답 도출 (16x=32, x=2)"
)


def verify_transcribed_solution(transcribed_text, student_grade, reference_solution=DEFAULT_REFERENCE_SOLUTION):
    """2단계(검증): 전사 결과(줄별 LaTeX)를 '정석 해설(reference_solution)' 기준으로 대조(Diff)해서
    학생이 처음 벗어난 줄을 찾아낸다.

    모델이 스스로 문제를 계산해서 교육과정을 벗어나거나 환각(틀린 전개)을 일으키는 것을 막기 위해,
    역할을 "스스로 풀기"가 아니라 "주어진 해설과 다른 점 찾기"로 제한한다. reference_solution은
    지금은 DEFAULT_REFERENCE_SOLUTION 하드코딩 값이지만, 추후 문제 은행 DB와 매칭한 해설 문자열을
    그대로 넘기도록 확장할 수 있게 파라미터로 분리해 뒀다.
    """
    # 🧮 줄별 기계 검사(숫자 대입) - 앞줄과 값이 같은지 계산기로 확인한 결과를 '확실한 근거'로
    # 함께 넘긴다. 판단할 수 있는 줄이 없으면(기하 기호/한글 설명 등) 빈 문자열이라 기존과 똑같다.
    machine_check_text = ""
    try:
        machine_check_text = format_machine_check(check_lines(_extract_latex_lines(transcribed_text)))
    except Exception as e:
        print(f"[line_check] 기계 검사 건너뜀: {e}")
    machine_check_block = (
        f"[🧮 기계 검사 결과 (숫자 대입으로 확인 - 100% 정확하니 그대로 믿어라)]\n{machine_check_text}\n"
        "- '값이 같음 ✓'인 줄로 넘어오는 변형은 절대 오류로 지적하지 마라.\n"
        "- '값이 달라짐 ✗'인 첫 줄이 있으면, 그 줄로 넘어오는 과정을 처음 벗어난 줄로 우선 의심하라.\n"
        "- 이 기계 검사 결과 자체를 학생에게 언급하지 마라.\n\n"
        if machine_check_text else ""
    )

    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=1200,
        system=HANDWRITING_VERIFY_SYSTEM_PROMPT + method_notes_block() + wrong_part_block(),
        messages=[{
            "role": "user",
            "content": (
                f"[과목: {student_grade}]\n\n"
                f"[정석 해설 (Reference Solution)]\n{reference_solution}\n\n"
                f"[학생 풀이 (Transcribed LaTeX)]\n{transcribed_text}\n\n"
                f"{machine_check_block}"
                "학생의 각 줄이 정석 해설의 어느 단계에 해당하는지 매칭하고, 처음 벗어난 줄을 찾아줘."
            ),
        }],
    )
    return get_response_text(response)


def format_reference_solution(problem_row):
    """problem_solutions 테이블 행(reference_steps/pitfalls, jsonb)을 verify_transcribed_solution()의
    reference_solution 문자열 형식(DEFAULT_REFERENCE_SOLUTION과 동일한 'N단계: 제목 (내용)' 줄글)으로
    펼친다."""
    lines = []
    for step in (problem_row.get("reference_steps") or []):
        if isinstance(step, dict):
            step_no = step.get("step", "")
            title = step.get("title", "")
            content = step.get("content", "")
            lines.append(f"{step_no}단계: {title} ({content})" if title else f"{step_no}단계: {content}")
        else:
            lines.append(str(step))

    pitfalls = problem_row.get("pitfalls") or []
    if pitfalls:
        lines.append("")
        lines.append("[자주 틀리는 함정]")
        for pitfall in pitfalls:
            lines.append(f"- {pitfall}")

    return "\n".join(lines)


PROBLEM_CODE_DETECT_SYSTEM_PROMPT = (
    "너는 문제집 사진에서 인쇄된 문제 번호만 정확히 읽어내는 전문가다. 사진 속에서 이 문제의 "
    "번호(보통 3~4자리 숫자, 예: 0353)를 찾아 숫자만 출력하라. 번호를 찾을 수 없으면 'NONE'이라고만 "
    "출력하라. 다른 설명은 절대 덧붙이지 마라."
)


def detect_problem_code(image_bytes, media_type):
    """'문제집에 바로 풀었어요'(1장 모드)에서 사진 속 인쇄된 문제 번호를 Vision으로 감지한다.

    실패하거나 번호를 못 찾으면 빈 문자열을 돌려준다 - 호출하는 쪽이 DB 매칭 없이
    기존 자유형식 첨삭으로 조용히 전환해야 한다. 이 감지 자체가 핵심 첨삭 기능을
    막으면 안 되므로 예외를 전부 삼킨다.
    """
    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=MODEL_NAME,
            max_tokens=50,
            system=PROBLEM_CODE_DETECT_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": base64.b64encode(image_bytes).decode("utf-8"),
                        },
                    },
                    {"type": "text", "text": "이 사진 속 인쇄된 문제 번호를 찾아줘."},
                ],
            }],
        )
        raw_code = get_response_text(response).strip()
        return re.sub(r"[^0-9]", "", raw_code)  # 'NONE'/잡음을 지우고 숫자만 남긴다
    except Exception:
        return ""


def verify_image_against_reference(image_bytes, media_type, reference_solution, student_grade):
    """1장 모드 전용 대조(Diff) 검증: 별도 OCR 단계 없이 사진 속 손글씨 풀이를 Vision이
    직접 읽으면서 동시에 '정석 해설(reference_solution)'과 대조한다.

    HANDWRITING_VERIFY_SYSTEM_PROMPT(텍스트 전용)와 같은 채점 규칙/출력 형식을 쓰지만,
    입력이 OCR된 텍스트가 아니라 이미지라는 점만 다르다 - 그래서 시스템 프롬프트 맨 앞에
    "사진 속 손글씨를 먼저 읽어라"는 지시만 추가한 변형판을 쓴다.
    """
    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=1200,
        system=(
            GLOBAL_MATH_TUTORING_CONSTITUTION
            + "너는 계산을 수행하는 모델이 아니라, 주어진 '정석 해설'을 기준으로 사진 속 학생의 "
            "손글씨 풀이를 채점하는 대조(Diff) 알고리즘이다. 절대 네 스스로 문제를 풀거나 식을 "
            "새로 계산하지 마라.\n\n"
            "★ [검증 규칙]:\n"
            "1. 사진 속 학생의 풀이를 위에서부터 줄 단위로 읽어라.\n"
            "2. 학생의 각 줄이 정석 해설의 어느 단계에 해당하는지 매칭하라.\n"
            "3. 정석 해설의 단계별 수식과 학생 풀이 간에 차이점(누락된 항, 부호 오류)이 발견된 "
            "최초의 줄을 특정하라.\n"
            "4. 정석 해설을 그대로 노출하지 말고, 학생이 오류를 범한 단계의 '핵심 개념'을 "
            "떠올리도록 1줄짜리 소크라테스 역질문을 작성하라.\n"
            "5. 절대 네가 대신 식을 전개하거나 계산한 결과를 적어서 보여주지 마라 - 오류가 발생한 "
            "줄과 개념만 짚어라.\n"
            "6. 위 2번 원칙(성질 우선)에 따라, 정석 해설이 기하학적 성질로 바로 넘어가는 줄을 "
            "'노가다 계산을 안 했다'며 지적하지 마라 - 그건 오류가 아니라 더 효율적인 풀이다.\n\n"
            "★ [🚨 식의 '전제'와 '전개 과정'을 구분해라 - 맞는 식을 틀렸다고 억지 부리지 마라]:\n"
            "- 학생의 어떤 줄이 정석 해설의 한 단계와 수학적으로 동등하다면(표현이 다르더라도) "
            "그 줄 자체를 의심하지 마라. 차이는 '그 줄에서 다음 줄로 넘어가는 전개/계산 과정'에서만 "
            "찾아라.\n\n"
            "★ [🚨 수식 서식 - 한 줄로 뭉개서 쓰지 마라]:\n"
            "- 수식을 인라인($...$)으로 한 줄에 연달아 나열하지 마라. 짧게 하나만 인용할 때만 "
            "인라인 $...$를 써라.\n\n"
            "★ [출력 형식 - 반드시 이 2줄 형식 그대로, 다른 설명 없이]:\n"
            "DIAGNOSIS: (정석 해설의 몇 번째 단계에 해당하는 줄에서 어떤 차이가 발견됐는지 1줄로 "
            "요약. 차이가 없으면 어디까지 정석 해설과 일치하는지 1줄로 요약)\n"
            "HINT: (정석 해설/정답을 그대로 노출하지 않는 소크라테스식 역질문 1줄. 수식은 "
            "'$...$'로 표기)"
        ) + method_notes_block() + wrong_part_block(),
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.b64encode(image_bytes).decode("utf-8"),
                    },
                },
                {
                    "type": "text",
                    "text": (
                        f"[과목: {student_grade}]\n\n"
                        f"[정석 해설 (Reference Solution)]\n{reference_solution}\n\n"
                        "위 정석 해설을 기준으로 사진 속 학생 풀이를 처음부터 대조 검증해줘."
                    ),
                },
            ],
        }],
    )
    return get_response_text(response)


CONCEPT_TYPE_CLASSIFY_SYSTEM_PROMPT = (
    GLOBAL_MATH_TUTORING_CONSTITUTION
    + "너는 수학 문제를 미리 정의된 유형 목록과 대조해 분류하는 분류기다. 주어진 문제 사진이 "
    "아래 유형 목록 중 어떤 type_code에 해당하는지 판별하라.\n"
    "- 위 1번 원칙(타겟 중심 분류)에 따라, 지문 중간의 조건 키워드가 아니라 문제가 최종적으로 "
    "구하는 목표를 기준으로 판별하라.\n"
    "- 반드시 목록에 있는 type_code 중 하나만 그대로 출력하라.\n"
    "- 목록의 어떤 유형과도 명확히 일치하지 않으면 'NONE'이라고만 출력하라.\n"
    "- 다른 설명은 절대 덧붙이지 마라."
)


def classify_concept_type(image_bytes, media_type, taxonomy_rows):
    """1장 모드에서 문제 사진이 concept_taxonomies의 어떤 type_code에 해당하는지 Vision으로
    판별한다. taxonomy_rows는 list_concept_taxonomies()가 돌려준 전체 유형 목록(63개) -
    이 함수가 직접 format_taxonomy_catalog()로 펼쳐 프롬프트에 그대로 공급한다.

    실패하거나(API 에러) 일치하는 유형이 없으면 빈 문자열을 돌려준다 - 호출하는 쪽이
    유형 매칭 없이 기존 자유형식 첨삭으로 전환해야 한다. 어느 경우든(카탈로그 공백,
    'NONE' 응답, 카탈로그에 없는 코드 응답, API 에러) print()로 정확한 사유를 콘솔에
    남겨서, "왜 매칭에 실패해서 레거시 자유형식으로 샜는지"가 로그에 바로 보이게 한다.
    """
    valid_codes = {row.get("type_code") for row in taxonomy_rows if row.get("type_code")}
    if not valid_codes:
        print("[classify_concept_type] 유형 카탈로그가 비어 있어 분류를 건너뜁니다 "
              "(list_concept_taxonomies()가 0건을 반환함).")
        return ""

    catalog_text = format_taxonomy_catalog(taxonomy_rows)
    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=MODEL_NAME,
            max_tokens=50,
            system=CONCEPT_TYPE_CLASSIFY_SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": base64.b64encode(image_bytes).decode("utf-8"),
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            f"[유형 목록]\n{catalog_text}\n\n"
                            "이 문제 사진이 위 목록 중 어떤 type_code에 해당하는지 판별해줘."
                        ),
                    },
                ],
            }],
        )
    except Exception as e:
        print(f"[classify_concept_type] Vision 호출 실패: {e!r}")
        return ""

    raw_code = get_response_text(response).strip()
    if not raw_code or raw_code.upper() == "NONE":
        print(f"[classify_concept_type] Vision이 매칭 유형 없음으로 응답함: {raw_code!r}")
        return ""
    if raw_code in valid_codes:
        return raw_code
    # 모델이 지시를 어기고 설명을 덧붙여도, 카탈로그에 있는 코드가 응답 문자열
    # 안에 그대로 들어 있으면 거기서 추출해 구제한다 - 완전히 다른 분류로 새는
    # 가장 흔한 원인이 바로 이 포맷 이탈이었다.
    for code in valid_codes:
        if code in raw_code:
            print(f"[classify_concept_type] 모델 응답에서 코드를 추출함: {raw_code!r} -> {code!r}")
            return code
    print(f"[classify_concept_type] 모델이 카탈로그에 없는 코드를 반환함: {raw_code!r}")
    return ""


def _format_string_array(value):
    """core_formula/standard_steps/forbidden_approaches(JSONB 문자열 배열)를 안전하게
    문자열 리스트로 정규화한다. dict 리스트로 온 과거 형태({"title","content"})도
    "title: content" 한 줄 문자열로 펴서 받아들인다."""
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    items = []
    for item in value:
        if isinstance(item, dict):
            title = item.get("title", "")
            content = item.get("content", "")
            items.append(f"{title}: {content}" if title else content)
        else:
            items.append(str(item))
    return items


def format_taxonomy_catalog(rows):
    """list_concept_taxonomies()가 돌려준 유형 목록을 classify_concept_type()에 넘길
    '[대단원 > 중단원] type_code - 유형명 (핵심 공식)' 줄글 목록으로 펼친다. 대단원/
    중단원 맥락까지 같이 줘야 분류가 더 정확해진다."""
    lines = []
    for row in rows:
        code = row.get("type_code", "")
        if not code:
            continue
        name = row.get("type_name") or ""
        major_chapter = row.get("major_chapter") or ""
        sub_chapter = row.get("sub_chapter") or ""
        chapter_prefix = f"[{major_chapter} > {sub_chapter}] " if (major_chapter or sub_chapter) else ""
        label = f"{chapter_prefix}{code}" + (f" - {name}" if name else "")
        formula_items = _format_string_array(row.get("core_formula"))
        if formula_items:
            label += f" ({'; '.join(formula_items)})"
        lines.append(label)
    return "\n".join(lines)


def format_concept_taxonomy_guideline(taxonomy_row):
    """concept_taxonomies 행(core_formula/standard_steps/forbidden_approaches, 모두
    JSONB 문자열 배열)을 analyze_and_coach_math_solution()의 참고용 taxonomy_hint로
    주입할 '유형별 채점 가이드라인' 텍스트로 펼친다."""
    lines = []
    type_name = taxonomy_row.get("type_name") or taxonomy_row.get("type_code") or ""
    major_chapter = taxonomy_row.get("major_chapter") or ""
    sub_chapter = taxonomy_row.get("sub_chapter") or ""
    if major_chapter or sub_chapter:
        lines.append(f"[단원] {major_chapter} > {sub_chapter}")
    if type_name:
        lines.append(f"[유형] {type_name}")

    core_formula_items = _format_string_array(taxonomy_row.get("core_formula"))
    if core_formula_items:
        lines.append("[핵심 공식]")
        for formula in core_formula_items:
            lines.append(f"- {formula}")

    standard_steps = _format_string_array(taxonomy_row.get("standard_steps"))
    if standard_steps:
        lines.append("[표준 풀이 단계]")
        for step in standard_steps:
            lines.append(f"- {step}")

    forbidden_approaches = _format_string_array(taxonomy_row.get("forbidden_approaches"))
    if forbidden_approaches:
        lines.append("[금지된 우회/오답 패턴]")
        for item in forbidden_approaches:
            lines.append(f"- {item}")

    return "\n".join(lines)


ANALYZE_AND_COACH_SYSTEM_PROMPT = (
    GLOBAL_MATH_TUTORING_CONSTITUTION
    + "너는 {ACADEMY}의 수석 수학 강사다. 63개 유형 중 하나로 문제를 억지로 분류하는 고정표가 "
    "아니라, 매 문제마다 네가 직접 읽고 판단해서 최적의 정석 풀이를 세우는 2단계 씽킹 "
    "엔진이다.\n\n"
    "★ [1단계 - Best-Path 자체 수립 (머릿속에서 먼저 끝내고, 결과만 CORE_CONCEPT/"
    "BEST_PATH로 보고하라)]:\n"
    "1. 문제가 최종적으로 구하라고 요구하는 미지수/목표(Target)가 정확히 무엇인지 먼저 "
    "추출하라 - 지문 중간에 나오는 조건 키워드(내분점, 2:1, 직선 등)에 낚여서 그 키워드만 "
    "보고 유형을 넘겨짚지 마라.\n"
    "2. 그 목표를 가장 적은 계산으로 해결할 수 있는 교과서 핵심 성질/정리가 있는지 점검하라 "
    "(예: 대칭성, 내분 삼각형의 무게중심이 원래 삼각형과 일치하는 불변 성질, 원과 직선이 "
    "접할 때 d=r 등). 위 메타 헌법 2번 원칙에 따라, 이런 성질로 바로 끝낼 수 있는 문제를 "
    "좌표를 전부 구하는 대수적 노가다로 풀 필요는 없다.\n"
    "3. 그 성질을 적용한 가장 빠른 정석 풀이 로드맵(Best-Path)을 세워라.\n\n"
    "★ [2단계 - 학생 풀이 진단 및 코칭]:\n"
    "4. 사진 속 학생의 손글씨 풀이를 읽고, 1단계에서 세운 Best-Path와 비교하라.\n"
    "5. 학생이 무식한 노가다(예: 중간 점들의 좌표를 하나하나 전부 구하기)로 풀고 있다면 - "
    "답을 낼 수는 있지만 비효율적이라는 것과, 어떤 교과서 성질/정리를 쓰면 훨씬 빠르게 "
    "풀리는지 '방향'만 제시하라. 그 성질을 적용한 최종 수치 계산까지 네가 대신 해주지는 "
    "마라.\n"
    "6. 학생이 이미 정석 성질/Best-Path를 올바르게 쓰고 있다면, 그 다음 전개·계산 과정에서 "
    "부호/연산 오류가 난 정확한 지점만 짚어라 - 맞게 쓴 줄을 의심하지 마라.\n"
    "7. 두 경우 모두 최종 정답 수치를 직접 알려주지 말고, 소크라테스식 유도 질문/코멘트로 "
    "마무리하라.\n\n"
    "★ [PROOV 첨삭 원칙 - 풀이를 설명해 주는 앱이 아니다]:\n"
    "- 학생이 '어디서, 왜' 틀렸는지만 정확히 짚고, 고치는 건 학생이 하게 한다.\n"
    "- 맞게 한 부분은 칭찬도 설명도 하지 마라. 풀이 전체를 다시 설명하지 마라.\n"
    "- 객관식이면 네가 구한 정답 번호와 학생이 고른 번호를 비교하라. 보기(ㄱ·ㄴ·ㄷ) 문제면 정답 조합과 "
    "학생이 고른 조합에서 '다른 보기'가 학생이 틀린 보기다.\n"
    "- 학생의 손글씨·그림에서 그 판단의 근거가 된 부분(식 한 줄, 그래프 개형, 표시)을 찾아 그게 왜 "
    "어긋났는지 짚어라. 근거를 안 썼으면 '근거가 없다'고 말하라.\n"
    "- 정답, 고친 식, 최종 수치는 말하지 마라.\n"
    "- VERDICT와 WHERE에서 학생이 틀린 '핵심 단어·숫자·기호' 한두 개만 [[ ]]로 감싸라. 문장 전체를 감싸지 마라. "
    "(예: '[[ㄴ]] 판단에서 틀렸어.', '[[x<3]] 쪽 곡선을 3사분면으로 그렸어.')\n\n"
    "★ [출력 형식 - 반드시 이 라벨 그대로, 다른 설명 없이]:\n"
    "VERDICT: (한 줄. 학생이 틀린 곳. 예: '고른 답 ①은 정답이 아니야. ㄴ 판단에서 틀렸어.' / "
    "'3번째 줄에서 틀렸어.' / 다 맞았으면 '다 맞았어!')\n"
    "WHERE: (1~2줄. 학생 풀이의 어느 부분이 왜 어긋났는지. 예: 'ㄴ 그래프에서 x<3 쪽 곡선을 원점 아래로 "
    "그렸는데, 그 곡선이 y축과 어디서 만나는지 확인 안 했어.')\n"
    "QUESTION: (학생이 스스로 고칠 수 있게 하는 질문 딱 1개)\n"
    "CORE_CONCEPT: (선생님용 기록 - 이 문제의 핵심 개념 1줄)\n"
    "BEST_PATH: (선생님용 기록 - 정석 풀이 로드맵 1~2줄)\n"
    "수식은 인라인 $...$로 짧게만 쓸 것."
)


# 우선순위: 틀린 보기(ㄴ) > n번째 줄 > 소문항 (1) > 고른 번호 ① > 숫자
_RED_FALLBACK = [re.compile(p) for p in (
    r"(?<![가-힣])[ㄱㄴㄷㄹ](?![가-힣])", r"\d+\s*번째\s*줄", r"\(\d\)", r"[①②③④⑤]", r"\d+")]


def auto_red(text):
    """[[ ]] 표시가 없으면 '①, 3번째 줄, ㄴ, 숫자' 중 처음 나오는 것 하나만 빨간 글씨로."""
    if not text or "[[" in text:
        return text or ""
    m = next((m for m in (p.search(text) for p in _RED_FALLBACK) if m), None)
    return text if not m else f"{text[:m.start()]}[[{m.group(0)}]]{text[m.end():]}"


def parse_coaching_response(raw_text):
    """analyze_and_coach_math_solution()의 'CORE_CONCEPT:/BEST_PATH:/COACHING:' 3줄 라벨
    출력을 분리한다. COACHING은 마지막 라벨이라 그 이후 모든 줄(여러 줄 가능)을 통째로
    담는다.

    돌려주는 값: (core_concept, best_path, coaching, parsed_ok). 모델이 형식을 못 지켜
    라벨을 하나도 못 찾으면 parsed_ok=False를 돌려주고, coaching에 원문 전체를 담아줘서
    화면이 빈칸으로 끝나지 않게 한다(parse_handwriting_diagnosis와 동일한 방어 패턴).
    """
    core_concept, best_path = "", ""
    coaching_lines = []
    in_coaching = False
    short = {}
    for line in (raw_text or "").splitlines():
        stripped = line.strip()
        upper = stripped.upper()
        if upper.startswith("MARK:"):  # 빨간 펜 위치 (core/redpen.py가 따로 읽는다)
            in_coaching = False
            continue
        hit = next((k for k in ("VERDICT", "WHERE", "QUESTION") if upper.startswith(k + ":")), None)
        if hit:
            short[hit] = stripped.split(":", 1)[1].strip()
            in_coaching = False
            continue
        if upper.startswith("CORE_CONCEPT:"):
            core_concept = stripped.split(":", 1)[1].strip()
            in_coaching = False
        elif upper.startswith("BEST_PATH:"):
            best_path = stripped.split(":", 1)[1].strip()
            in_coaching = False
        elif upper.startswith("COACHING:"):
            coaching_lines.append(stripped.split(":", 1)[1].strip())
            in_coaching = True
        elif in_coaching:
            coaching_lines.append(line)

    coaching = "\n".join(coaching_lines).strip()
    if short:  # 새 형식: 틀린 곳 → 이유 → 질문 하나
        parts = []
        if short.get("VERDICT"):
            parts.append(auto_red(short["VERDICT"]))  # 핵심 단어·숫자만 진한 빨간 글씨 (core/ui.py)
        if short.get("WHERE"):
            parts.append(short["WHERE"])
        if short.get("QUESTION"):
            parts.append(f"👉 {short['QUESTION']}")
        coaching = "\n\n".join(parts)
    parsed_ok = bool(core_concept or best_path or coaching)
    if not parsed_ok:
        coaching = (raw_text or "").strip()
    return core_concept, best_path, coaching, parsed_ok


def analyze_and_coach_math_solution(image_bytes, media_type, student_grade, taxonomy_hint="", extra_text=""):
    """'Solve-First & Diagnose' 2단계 씽킹 엔진 - 63개 유형 중 하나로 사진을 억지로 묶는
    고정 분류 없이, 모델이 문제 지문을 직접 읽고 최적의 정석 풀이(Best-Path)를 스스로
    세운 뒤 그 기준으로 학생의 손글씨 풀이를 진단/코칭한다.

    taxonomy_hint(선택)는 classify_concept_type()으로 참조용으로 느슨하게 태깅된 유형의
    가이드라인 텍스트다 - 있으면 '참고 자료'로만 건네고, 최종 판단은 모델이 문제 지문을
    직접 읽고 스스로 내리게 한다(단일 유형에 강제로 맞추지 않음).
    """
    client = anthropic.Anthropic(api_key=api_key)
    user_text = f"[과목: {student_grade}]\n\n"
    if taxonomy_hint:
        user_text += (
            "[참고용 유형 가이드라인 - 참고만 하고, 이 문제에 안 맞으면 무시하고 네가 직접 "
            f"판단해라]\n{taxonomy_hint}\n\n"
        )
    user_text += (
        "이 사진 속 문제를 읽고 1단계(Best-Path 수립)부터 끝낸 뒤, 2단계(학생 풀이 진단/"
        "코칭)까지 진행해줘."
    ) + extra_text
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=1200,
        system=ANALYZE_AND_COACH_SYSTEM_PROMPT.replace("{ACADEMY}", get_branding()["academy_name"]) + method_notes_block() + wrong_part_block(),
        messages=[{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": base64.b64encode(image_bytes).decode("utf-8"),
                    },
                },
                {"type": "text", "text": user_text},
            ],
        }],
    )
    return get_response_text(response)


def parse_handwriting_diagnosis(raw_text):
    """verify_transcribed_solution()의 'DIAGNOSIS: .../HINT: ...' 2줄 출력을 분리한다.

    돌려주는 값: (diagnosis, hint, parsed_ok). 모델이 형식을 못 지켜 두 라벨을 전혀
    못 찾으면 parsed_ok=False를 돌려주고, 호출하는 쪽이 원문 전체를 그대로 화면에
    보여줄 수 있도록 diagnosis에 원문 전체를 담아준다 - 화면이 빈칸으로 끝나지 않게.
    """
    diagnosis, hint = "", ""
    for line in (raw_text or "").splitlines():
        line = line.strip()
        if line.upper().startswith("DIAGNOSIS:"):
            diagnosis = line.split(":", 1)[1].strip()
        elif line.upper().startswith("HINT:"):
            hint = line.split(":", 1)[1].strip()
    parsed_ok = bool(diagnosis or hint)
    if not parsed_ok:
        diagnosis = (raw_text or "").strip()
    return diagnosis, hint, parsed_ok


def run_handwriting_ocr_stage(
    solution_bytes, problem_bytes, problem_media_type, images_submitted, label, api_text, draft_key,
    book_title="", problem_code="",
):
    """1단계(전사) + 기하 맥락 사후 교정을 수행하고, 결과를 Quick-Edit 화면용 draft_key에
    스테이시한다 - 2단계(검증)는 학생이 Quick-Edit에서 확인/수정 후 확정해야 진행된다.

    전사(Mathpix 우선 → Vision LLM 폴백) 자체가 실패하면(예외) 화면에 에러만 띄우고
    draft를 만들지 않는다 - 호출한 쪽(크롭 화면 또는 업로드 직후)이 그대로 유지된다.
    """
    try:
        with st.spinner("전문 수식 엔진이 손글씨를 LaTeX로 판독 중입니다..."):
            preprocessed_bytes = preprocess_handwriting_photo(solution_bytes)
            mathpix_ok, mathpix_result, mathpix_err = recognize_handwriting_latex(preprocessed_bytes)

        # Mathpix 호출 결과는 성공/실패 어느 쪽이든 조용히 넘기지 않고 뱃지로 띄운다
        # (디버깅 목적 - 왜 Vision LLM 폴백으로 넘어갔는지 바로 보여야 한다).
        if mathpix_ok:
            confidence = mathpix_result.get("confidence")
            confidence_label = (
                f" (신뢰도: {round(confidence * 100)}%)" if isinstance(confidence, (int, float)) else ""
            )
            ocr_badge = ("success", f"✅ Mathpix 수식 엔진 작동 완료{confidence_label}")
            raw_transcribed = mathpix_result.get("text") or "\n".join(mathpix_result.get("latex_items", []))
        else:
            ocr_badge = ("error", f"❌ Mathpix 호출 실패: {mathpix_err}")
            raw_transcribed = transcribe_handwriting(preprocessed_bytes, "image/jpeg")

        # 기하 맥락 기반 OCR 사후 교정(Sanity Check) - 문제 그림과 대조해 숫자/기호
        # 오독(예: 3→4)을 2단계 검증으로 넘어가기 전에 한 번 바로잡는다.
        with st.spinner("기하 맥락으로 숫자/기호 오독을 교정하는 중입니다..."):
            sanity_checked = sanity_check_ocr_text(raw_transcribed, problem_bytes, problem_media_type)

        st.session_state[draft_key] = {
            "images_submitted": images_submitted,
            "label": label,
            "api_text": api_text,
            "original_text": raw_transcribed,
            "edited_text": sanity_checked,
            "ocr_badge": ocr_badge,
            "sanity_corrected": sanity_checked.strip() != raw_transcribed.strip(),
            "solution_image_bytes": solution_bytes,
            "book_title": book_title,
            "problem_code": problem_code,
        }
        st.rerun()
    except Exception as e:
        show_friendly_error(e)


def _stitch_pen_rows_jpeg(rows, gap=16):
    """펜 입력 칸 이미지(png base64)들을 위에서 아래로 이어 붙여 JPEG 1장으로 만든다 -
    기존 사진 풀이와 똑같이 대화 기록/오답노트/OCR 교정 로그에 '풀이 사진'으로 남기기 위함."""
    images = [Image.open(io.BytesIO(base64.b64decode(r["png"]))).convert("RGB") for r in rows if r.get("png")]
    if not images:
        return b""
    width = max(img.width for img in images)
    height = sum(img.height for img in images) + gap * (len(images) + 1)
    canvas = Image.new("RGB", (width + gap * 2, height), "white")
    y = gap
    for img in images:
        canvas.paste(img, (gap, y))
        y += img.height + gap
    buf = io.BytesIO()
    canvas.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


PEN_READ_SYSTEM_PROMPT = (
    "너는 태블릿 펜으로 쓴 수학 풀이를 글자로 옮기는 전사 전문가다. 문제를 풀거나 고치지 마라.\n"
    "이미지에는 번호가 붙은 칸(1, 2, 3 ...)이 위에서 아래로 있고, 한 칸이 풀이 한 줄이다.\n"
    "각 칸 옆의 [수식 인식기 후보]는 획 좌표로 읽은 결과인데, 수식은 대체로 정확하지만 "
    "한글(예: 그러므로, 따라서, 벤 다이어그램에서)은 자주 깨지거나 엉뚱한 기호로 바뀐다.\n"
    "규칙: 이미지가 최종 기준이다. 후보와 이미지가 다르면 이미지를 따라라. 한글은 한글 그대로, "
    "수식 부분만 $...$로 감싸라. 안 보이는 내용을 지어내지 마라. 쓴 사람이 틀리게 썼으면 틀린 그대로 옮겨라.\n"
    "출력: 칸마다 한 줄씩 '[칸번호] 내용' 형식으로만. 설명 금지."
)


def _stitch_pen_rows_numbered(rows, gap=18, label_w=44):
    """펜 칸 이미지들을 번호를 붙여 위에서 아래로 이어 붙인다 (AI가 칸과 줄을 짝지을 수 있게)."""
    items = [(i, Image.open(io.BytesIO(base64.b64decode(r["png"]))).convert("RGB"))
             for i, r in enumerate(rows, start=1) if r.get("png")]
    if not items:
        return b""
    width = max(img.width for _, img in items) + label_w + gap * 2
    height = sum(img.height for _, img in items) + gap * (len(items) + 1)
    canvas = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.load_default(size=26)
    except TypeError:  # 오래된 Pillow
        font = ImageFont.load_default()
    y = gap
    for n, img in items:
        draw.rectangle([gap - 6, y - 6, width - gap + 6, y + img.height + 6], outline=(210, 214, 220))
        draw.text((gap, y + img.height // 2 - 14), str(n), fill=(43, 51, 128), font=font)
        canvas.paste(img, (gap + label_w, y))
        y += img.height + gap
    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue()


def read_pen_rows(rows):
    """펜 칸들 → 줄별 글자 (한글+수식). 칸마다 Mathpix 획 인식을 '후보'로 만들고,
    번호 붙인 칸 이미지와 함께 AI가 최종으로 읽는다. AI가 실패하면 Mathpix 후보를 그대로 쓴다."""
    filled = [r for r in rows if r.get("strokes")]
    candidates = []
    for r in filled:
        ok, result, _err = recognize_strokes_latex(r.get("strokes") or [])
        candidates.append(result["latex"] if ok else "")
    image = _stitch_pen_rows_numbered(filled)
    if not image or not api_key:
        return [c for c in candidates if c.strip()]
    hint = "\n".join(f"[{i}] 수식 인식기 후보: {c or '(못 읽음)'}" for i, c in enumerate(candidates, start=1))
    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=MODEL_NAME, max_tokens=1500, system=PEN_READ_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                             "data": base64.b64encode(image).decode("utf-8")}},
                {"type": "text", "text": f"칸 {len(filled)}개.\n{hint}"},
            ]}],
        )
        text = get_response_text(response)
    except Exception:
        return [c for c in candidates if c.strip()]
    by_row = {}
    for m in re.finditer(r"^\s*\[(\d+)\]\s*(.*)$", text, flags=re.MULTILINE):
        by_row[int(m.group(1))] = m.group(2).strip()
    lines = [by_row.get(i) or candidates[i - 1] for i in range(1, len(filled) + 1)]
    return [line for line in lines if line and line.strip()]


def run_pen_ocr_stage(pen_rows, problem_bytes, problem_media_type, draft_key, mode, book_title="", problem_code=""):
    """✏️ 펜 풀이용 1단계(전사): 칸 이미지를 AI가 읽고 Mathpix 획 인식은 수식 후보로 쓴다 (read_pen_rows).

    사진 OCR(run_handwriting_ocr_stage)과 똑같은 draft 형식을 만들어서, 이후 Quick-Edit
    확인 → 2단계 검증(verify_transcribed_solution) → 로그 저장은 기존 흐름을 그대로 탄다.
    - 칸 = 줄이라 줄 나눔 오류가 없다.
    - AI가 실패하면 Mathpix 결과만으로 진행한다.
    """
    try:
        stitched = _stitch_pen_rows_jpeg(pen_rows)
        if stitched:
            send_telegram_photo(stitched, st.session_state.student_name, f"{mode} - 풀이 (펜)")
        # 자체 해설(#27)과 같은 방식: 번호 붙인 칸 이미지를 AI가 직접 읽고, Mathpix 획 인식은
        # 수식 후보로만 참고한다. "그러므로", "∴", "따라서" 같은 글이 섞여도 덜 깨진다.
        with st.spinner("✏️ 펜 글씨를 칸별로 읽는 중입니다..."):
            lines = read_pen_rows(pen_rows)

        # 수식만 있는 줄(Mathpix 후보를 그대로 쓴 경우 등)은 $...$로 감싸서 이후 단계와 형식을 맞춘다
        raw_transcribed = "\n".join(line if "$" in line else f"${line}$" for line in lines if line.strip())
        if lines:
            ocr_badge = ("success", f"✅ 펜 글씨 읽기 완료 ({len(lines)}줄)")
        else:
            ocr_badge = ("error", "❌ 펜 글씨를 읽지 못했어요. 아래에서 직접 고쳐 주세요.")

        with st.spinner("기하 맥락으로 숫자/기호 오독을 교정하는 중입니다..."):
            sanity_checked = sanity_check_ocr_text(raw_transcribed, problem_bytes, problem_media_type)

        st.session_state[draft_key] = {
            "images_submitted": [
                {"bytes": problem_bytes, "mime": problem_media_type},
                {"bytes": stitched, "mime": "image/jpeg"},
            ],
            "label": "✏️ 문제 사진 + 펜 풀이를 올렸어요!",
            "api_text": (
                f"[모드: {mode} / 과목: {st.session_state.student_grade}] 문제 사진과 태블릿 펜 풀이(한 칸에 한 줄)가 "
                "전달되었어. 첫 줄부터 줄 단위로 연산을 검증해서 잘한 점과 부호/계산 실수가 발생한 정확한 위치를 "
                "다정하게 지적해줘."
            ),
            "original_text": raw_transcribed,
            "edited_text": sanity_checked,
            "ocr_badge": ocr_badge,
            "sanity_corrected": sanity_checked.strip() != raw_transcribed.strip(),
            "solution_image_bytes": stitched,
            "book_title": book_title,
            "problem_code": problem_code,
        }
        st.rerun()
    except Exception as e:
        show_friendly_error(e)


def render_pen_input_section(state_prefix, mode, messages_key, registered_book_titles):
    """'✏️ 태블릿에서 처음부터 풀래요' 화면: 교재/번호 + 문제 사진 + (문제를 보면서) 펜 입력 칸.

    종이에 이미 푼 풀이를 다시 쓰게 하는 화면이 아니라, 처음부터 태블릿에서 푸는 학생용이다.

    '다 썼어요'를 누르면 run_pen_ocr_stage()가 draft를 만들고, 그 아래는 사진 풀이와 같은
    Quick-Edit 화면이 이어진다. draft가 있는 동안에는 펜 칸을 다시 그리지 않는다.
    """
    draft_key = f"{state_prefix}_ocr_draft"
    last_submit_key = f"{state_prefix}_pen_last_submit"

    problem_file = st.file_uploader("1️⃣ 풀 문제를 찍어 올려 주세요", type=["jpg", "jpeg", "png"], key=f"{state_prefix}_pen_prob")
    book_title, problem_code = render_optional_book_picker(f"{state_prefix}_pen", registered_book_titles)

    if st.session_state.get(draft_key):
        st.caption("✏️ 펜 풀이를 읽었어요. 아래에서 확인해 주세요.")
        return

    if not problem_file:
        st.caption("문제 사진을 올리면, 그 문제를 보면서 바로 아래에 풀 수 있어요.")
        return

    # 문제를 보면서 풀 수 있게 펜 칸 바로 위에 문제를 띄운다.
    st.image(problem_file, caption="📌 이 문제를 보면서 아래에 풀어 보세요", use_container_width=True)
    st.markdown("2️⃣ **한 칸에 한 줄씩** 풀어 보세요 (칸이 모자라면 '+ 칸 추가')")
    result = pen_canvas(rows=6, key=f"{state_prefix}_pen_canvas")

    if not (result and result.get("rows")) or result.get("submittedAt") == st.session_state.get(last_submit_key):
        return
    if not problem_file:
        st.warning("📷 문제 사진을 먼저 올린 뒤 '다 썼어요'를 다시 눌러 주세요.")
        return
    if not api_key:
        st.error("AI 연결 설정(ANTHROPIC_API_KEY)이 없어요. 선생님에게 알려 주세요.")
        return

    st.session_state[last_submit_key] = result["submittedAt"]
    # 새 풀이 = 새 질문 (사진 업로드 흐름과 똑같이 대화/오답노트 카드를 새로 시작한다)
    st.session_state[messages_key] = []
    st.session_state[f"{state_prefix}_archive_entry_id"] = None
    st.session_state.pop(f"{state_prefix}_ocr_edit_area", None)

    p_bytes = problem_file.getvalue()
    send_telegram_photo(p_bytes, st.session_state.student_name, f"{mode} - 문제 (펜)")
    run_pen_ocr_stage(
        result["rows"], p_bytes, problem_file.type, draft_key, mode,
        book_title=book_title, problem_code=problem_code.strip(),
    )
