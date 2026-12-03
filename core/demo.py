"""
체험용 학원 (다른 학원 원장님께 보여 줄 데모).

총괄 관리자가 설정 화면에서 버튼 한 번으로 만든다.
- 학원: PROOV 체험학원 (학생용 코드 PROOVDEMO)
- 선생님 계정: demo / (관리자가 정한 비밀번호)
- 중3 학생 5명, 최근 7일 설명 미션 4개, 미션 기록, 오답노트, 질문·첨삭, 코멘트, 학부모 링크

다시 누르면 체험학원 기록만 지우고 '오늘' 날짜 기준으로 새로 채운다.
(진짜 학원 기록은 건드리지 않는다: academy_id가 체험학원인 행과 demo_ 학생만 지운다.)
"""
from datetime import datetime, timedelta, timezone

from core.config import KST, supabase
from core.teachers import hash_password

DEMO_CODE = "PROOVDEMO"
DEMO_NAME = "PROOV 체험학원"
DEMO_LOGIN = "demo"
DEMO_TUTOR = "체험T"
CLASS = "중3"
DATA_TABLES = ["explain_attempts", "explain_missions", "wrong_notes", "student_questions",
               "student_comments", "parent_links"]

RUBRIC = [
    {"name": "개념 정확성", "max": 3, "look_for": "핵심 개념·성질을 바르게 썼는지"},
    {"name": "논리적인 순서", "max": 3, "look_for": "왜 그런지 이유가 순서대로 이어지는지"},
    {"name": "수학 용어", "max": 2, "look_for": "정확한 수학 용어·기호를 썼는지"},
]
STARTERS = ["먼저 ~를 찾으면", "왜냐하면 ~이기 때문에", "그래서 ~가 된다"]

# (며칠 전, pack)
MISSIONS = [
    (6, {
        "title": "집합의 연산",
        "problem_text": "전체집합 $U=\\{1,2,3,\\cdots,10\\}$의 두 부분집합 $A=\\{1,2,3,5\\}$, $B$에 대하여 "
                        "$A^C\\cap B^C=\\{8,9,10\\}$, $A\\cap B=\\{2,3\\}$일 때, 집합 $B$를 구하시오.",
        "answer": "$B=\\{2,3,4,6,7\\}$",
        "blanks": [
            {"sentence": "A^C∩B^C는 드모르간 법칙에 의해 ___ 와 같다.", "answer": "(A∪B)^C",
             "options": ["(A∪B)^C", "(A∩B)^C", "A∪B", "A∩B^C"]},
            {"sentence": "그래서 A∪B = ___ 이다.", "answer": "{1,2,3,4,5,6,7}",
             "options": ["{1,2,3,4,5,6,7}", "{8,9,10}", "{2,3}", "{1,5}"]},
        ],
        "order_steps": ["드모르간 법칙으로 A^C∩B^C = (A∪B)^C 로 바꾼다",
                        "A∪B = U − {8,9,10} = {1,2,…,7} 을 구한다",
                        "A에 없는 원소 4, 6, 7은 B에 들어간다",
                        "A∩B = {2,3} 을 더해 B = {2,3,4,6,7}"],
        "question": "왜 4, 6, 7이 B에 들어가야 하는지 설명해 보세요.",
        "model_explanation": "드모르간 법칙에 의해 $A^C\\cap B^C=(A\\cup B)^C$이므로 $A\\cup B=\\{1,\\cdots,7\\}$이다. "
                             "4, 6, 7은 $A\\cup B$에 있지만 $A$에는 없으니 반드시 $B$에 있어야 한다. "
                             "여기에 $A\\cap B=\\{2,3\\}$을 더하면 $B=\\{2,3,4,6,7\\}$이다.",
    }),
    (4, {
        "title": "근의 공식",
        "problem_text": "이차방정식 $x^2-4x+1=0$을 근의 공식을 이용하여 푸시오.",
        "answer": "$x=2\\pm\\sqrt{3}$",
        "blanks": [
            {"sentence": "짝수 공식을 쓰면 a=1, b'= ___, c=1 이다.", "answer": "-2", "options": ["-2", "-4", "2", "4"]},
            {"sentence": "b'² − ac = ___ 이다.", "answer": "3", "options": ["3", "12", "5", "-3"]},
        ],
        "order_steps": ["x의 계수가 짝수라서 b' = −2 로 놓는다",
                        "b'² − ac = 4 − 1 = 3 을 계산한다",
                        "x = (−b' ± √(b'²−ac)) / a 에 넣는다",
                        "x = 2 ± √3"],
        "question": "x의 계수가 짝수일 때 짝수 공식을 쓰면 왜 계산이 간단해지는지 설명해 보세요.",
        "model_explanation": "$b=2b'$로 놓으면 근의 공식의 분자와 분모가 모두 2로 약분되어 "
                             "$x=\\dfrac{-b'\\pm\\sqrt{b'^2-ac}}{a}$가 된다. 여기서는 $b'=-2$이므로 "
                             "$x=2\\pm\\sqrt{4-1}=2\\pm\\sqrt{3}$이다.",
    }),
    (2, {
        "title": "인수분해",
        "problem_text": "$x^2-x-12$를 인수분해하시오.",
        "answer": "$(x-4)(x+3)$",
        "blanks": [
            {"sentence": "곱해서 ___, 더해서 −1 인 두 수를 찾는다.", "answer": "-12", "options": ["-12", "12", "-1", "1"]},
            {"sentence": "그 두 수는 ___ 이다.", "answer": "-4와 3", "options": ["-4와 3", "4와 -3", "-6과 2", "-12와 1"]},
        ],
        "order_steps": ["상수항 −12, x의 계수 −1 을 확인한다",
                        "곱이 −12, 합이 −1 인 두 수를 찾는다",
                        "두 수는 −4와 3",
                        "(x − 4)(x + 3)"],
        "question": "왜 곱이 −12이고 합이 −1인 두 수를 찾아야 하는지 설명해 보세요.",
        "model_explanation": "$(x+p)(x+q)=x^2+(p+q)x+pq$이므로 $pq=-12$, $p+q=-1$인 두 수를 찾으면 된다. "
                             "$-4$와 $3$이므로 $(x-4)(x+3)$이다.",
    }),
    (0, {
        "title": "이차방정식의 판별식",
        "problem_text": "이차방정식 $x^2+2x+k=0$이 서로 다른 두 실근을 가질 때, 실수 $k$의 값의 범위를 구하시오.",
        "answer": "$k<1$",
        "blanks": [
            {"sentence": "서로 다른 두 실근을 가지려면 판별식 ___ 이어야 한다.", "answer": "D>0",
             "options": ["D>0", "D=0", "D<0", "D≥0"]},
            {"sentence": "D/4 = ___ 이다.", "answer": "1-k", "options": ["1-k", "4-4k", "1+k", "k-1"]},
        ],
        "order_steps": ["서로 다른 두 실근 ⇔ D > 0 을 쓴다",
                        "D/4 = 1² − 1·k = 1 − k 를 계산한다",
                        "1 − k > 0 을 세운다",
                        "k < 1"],
        "question": "왜 판별식이 0보다 커야 서로 다른 두 실근이 되는지 설명해 보세요.",
        "model_explanation": "근의 공식에서 $\\sqrt{D}$ 부분이 $\\pm$로 두 근을 나누는데, $D>0$이어야 그 값이 0이 아닌 실수가 되어 "
                             "서로 다른 두 실근이 된다. $\\dfrac{D}{4}=1-k>0$이므로 $k<1$이다.",
    }),
]

STUDENTS = [("demo_s1", "김하늘"), ("demo_s2", "이준서"), ("demo_s3", "박서윤"),
            ("demo_s4", "최민준"), ("demo_s5", "정유나")]

# 학생별 Lv3 기록: {미션 제목: (점수[개념, 순서, 용어], 설명, 빠진 점)}
LV3 = {
    "demo_s1": {
        "집합의 연산": ([3, 2, 2], "드모르간 법칙으로 A여집합 교집합 B여집합은 A합집합B의 여집합이라서 A∪B는 1부터 7까지예요. 4,6,7은 A에 없으니까 B에 있어야 하고 교집합 2,3도 B라서 B는 2,3,4,6,7이에요.", "왜 A∪B에서 8,9,10을 빼는지 한 줄 더 있으면 좋아요."),
        "근의 공식": ([3, 2, 2], "b가 2b'이면 근의 공식에서 분자랑 분모에 2가 다 생겨서 약분돼요. 그래서 x = -b' ± 루트(b'제곱-ac) 나누기 a가 돼서 2±루트3이에요.", "약분되는 과정을 식으로 한 번 보여 주면 완벽해요."),
        "인수분해": ([3, 3, 2], "(x+p)(x+q)를 전개하면 x제곱 + (p+q)x + pq 라서 pq가 상수항 -12, p+q가 x의 계수 -1이어야 해요. 그래서 -4랑 3이고 (x-4)(x+3)이에요.", ""),
        "이차방정식의 판별식": ([3, 2, 2], "근의 공식에서 루트 D 앞에 ±가 있어서 D가 0보다 크면 더한 것과 뺀 것이 달라져서 두 근이 달라요. D/4 = 1-k > 0 이니까 k<1이에요.", "D=0, D<0일 때와 비교하면 더 설득력 있어요."),
    },
    "demo_s2": {
        "집합의 연산": ([2, 2, 1], "A∪B가 1부터 7이니까 A에 없는 4,6,7을 B에 넣고 2,3도 넣어요.", "왜 A∪B가 1부터 7인지(드모르간 법칙)를 말하지 않았어요."),
        "근의 공식": ([2, 2, 2], "짝수 공식은 b를 반으로 나눈 b'를 써서 계산하는 거라 숫자가 작아져서 편해요. b'=-2, b'제곱-ac=3이라 x=2±루트3.", "왜 반으로 나눠도 되는지(약분) 설명이 빠졌어요."),
        "이차방정식의 판별식": ([2, 1, 2], "판별식이 0보다 크면 서로 다른 두 실근이에요. D/4=1-k>0이라서 k<1.", "'왜' 0보다 커야 하는지 근의 공식과 연결해 보세요."),
    },
    "demo_s3": {
        "집합의 연산": ([1, 1, 1], "B는 2,3,4,6,7이에요. 8,9,10이 빠져서요.", "드모르간 법칙과 A∪B를 구하는 과정이 없어요."),
        "인수분해": ([2, 2, 2], "곱해서 -12 더해서 -1이 되는 수를 찾으면 -4랑 3이라서 (x-4)(x+3)이에요. 전개했을 때 그렇게 되니까요.", "전개식 x²+(p+q)x+pq를 직접 써 주면 좋아요."),
        "이차방정식의 판별식": ([1, 1, 1], "D가 0보다 크면 두 근이에요. 그래서 k<1.", "D/4 계산과 이유가 빠졌어요."),
    },
    "demo_s4": {
        "집합의 연산": ([1, 0, 1], "그냥 그림 그려서 남는 거 넣었어요.", "어떤 법칙으로 그렇게 되는지 말로 설명해 보세요."),
        "근의 공식": ([2, 2, 1], "짝수 공식에 넣으면 x = 2±루트3이에요. b'를 쓰면 4로 나누는 계산이 없어져요.", "왜 4로 나누는 게 없어지는지(2로 약분) 한 줄 더."),
        "이차방정식의 판별식": ([3, 2, 2], "근의 공식에서 ±루트D 부분 때문에 근이 두 개로 갈라지는데, D가 0보다 커야 그 값이 0이 아닌 실수라서 두 근이 달라져요. D/4 = 1-k > 0 이라서 k<1이에요.", "아주 좋아요. D=0이면 중근이 되는 것도 말하면 완벽해요."),
    },
}
# 학생별 Lv1·Lv2 통과 (미션 제목 목록) / 오늘 Lv1만 한 학생
LV12 = {
    "demo_s1": ["집합의 연산", "근의 공식", "인수분해", "이차방정식의 판별식"],
    "demo_s2": ["집합의 연산", "근의 공식", "이차방정식의 판별식"],
    "demo_s3": ["집합의 연산", "인수분해", "이차방정식의 판별식"],
    "demo_s4": ["집합의 연산", "근의 공식", "이차방정식의 판별식"],
    "demo_s5": [],
}

NOTES = [
    # (학생, 며칠 전, 단원, 유형, 상태, 줄들, 왜, 바른 줄, 다음 확인, 학생 반성, 다시 풀 문제, 답)
    ("demo_s2", 4, "근의 공식", "계산", "open",
     [("$x^2-4x+1=0$", "ok"), ("$b'=-2,\\ b'^2-ac=4-1=3$", "ok"), ("$x=\\dfrac{-2\\pm\\sqrt{3}}{1}$", "wrong")],
     "$-b'$에서 부호를 바꾸지 않았어요. $b'=-2$이면 $-b'=2$예요.", "$x=2\\pm\\sqrt{3}$",
     "$-b'$ 넣을 때 부호부터 확인", "b'가 음수인데 그대로 넣어서 부호가 틀렸다", "$x^2-6x+4=0$을 푸시오.", "$x=3\\pm\\sqrt{5}$"),
    ("demo_s2", 1, "근의 공식", "계산", "open",
     [("$x^2+2x-2=0$", "ok"), ("$b'^2-ac=1+2=3$", "ok"), ("$x=1\\pm\\sqrt{3}$", "wrong")],
     "이번에도 $-b'$의 부호예요. $b'=1$이면 $-b'=-1$이에요.", "$x=-1\\pm\\sqrt{3}$",
     "$-b'$ 넣을 때 부호부터 확인", "또 -b' 부호를 안 바꿨다 이번엔 반대로", "$x^2+4x+1=0$을 푸시오.", "$x=-2\\pm\\sqrt{3}$"),
    ("demo_s3", 0, "이차방정식의 판별식", "개념", "open",
     [("$x^2+2x+k=0$", "ok"), ("$D=4-4k\\ge 0$", "wrong"), ("$k\\le 1$", "after")],
     "'서로 다른 두 실근'은 $D>0$이에요. $D\\ge0$은 중근까지 포함해요.", "$D=4-4k>0$",
     "'서로 다른'이 있으면 등호 없이 $D>0$", "서로 다른이라는 말을 못 보고 등호를 넣었다", "$x^2-6x+k=0$이 서로 다른 두 실근을 가질 때 $k$의 범위는?", "$k<9$"),
    ("demo_s1", 2, "인수분해", "계산", "fixed",
     [("$x^2-x-12$", "ok"), ("$(x+4)(x-3)$", "wrong")],
     "곱은 $-12$로 맞지만 합이 $+1$이 돼요. 부호를 바꿔야 해요.", "$(x-4)(x+3)$",
     "인수분해 후 전개해서 x의 계수 확인", "합을 확인 안 하고 곱만 봤다", "$x^2+2x-15$를 인수분해하시오.", "$(x+5)(x-3)$"),
    ("demo_s4", 3, "집합의 연산", "개념", "fixed",
     [("$A^C\\cap B^C=\\{8,9,10\\}$", "ok"), ("$A\\cap B=\\{8,9,10\\}^C$", "wrong")],
     "$A^C\\cap B^C$는 $(A\\cap B)^C$가 아니라 $(A\\cup B)^C$예요.", "$A\\cup B=\\{1,\\cdots,7\\}$",
     "여집합의 교집합 → 합집합의 여집합", "드모르간을 반대로 썼다 교집합 합집합 바뀜", "$A^C\\cup B^C=\\{1,2\\}$일 때 $A\\cap B$는? ($U=\\{1,\\cdots,5\\}$)", "$\\{3,4,5\\}$"),
]

QUESTIONS = [
    # (학생, 며칠 전, 시, 문제 번호, 학생 풀이/질문, AI 답)
    ("demo_s1", 0, 18, "17", "x²-5x+6=0 판별식 25-24=1 이라서 서로 다른 두 실근", "1~3번 줄 모두 맞아요. D=1>0이라 서로 다른 두 실근이 맞고, 실제로 근은 2와 3이에요."),
    ("demo_s2", 0, 19, "21", "D/4=1-k≥0 그래서 k≤1", "2번 줄에서 막혔어요. 문제는 '서로 다른 두 실근'이라 등호가 없어야 해요. D/4=1-k>0 → k<1."),
    ("demo_s3", 0, 20, "일반질문", "판별식은 왜 b²-4ac예요?", "좋은 질문이야! 근의 공식 x=(-b±√(b²-4ac))/2a에서 루트 안에 있는 값이라서, 이 값의 부호가 근이 몇 개인지 '판별'해 줘. 그래서 이름이 판별식이야."),
    ("demo_s4", 1, 18, "8", "x²+6x+9=(x+3)²", "1번 줄 맞아요. 완전제곱식을 바로 알아봤네요."),
    ("demo_s2", 1, 21, "12", "x=(-2±√3)/1 = -2±√3", "2번 줄에서 -b' 부호를 확인해 보세요. b'=-2이면 -b'=2라서 x=2±√3이에요."),
    ("demo_s5", 2, 19, "일반질문", "인수분해에서 곱이랑 합을 왜 봐요?", "(x+p)(x+q)를 전개하면 x²+(p+q)x+pq가 돼. 그래서 x의 계수는 합, 상수항은 곱이랑 같아야 해."),
    ("demo_s3", 3, 18, "5", "B={2,3,4,6,7} 8,9,10 빠짐", "답은 맞아요. 다만 'A∪B={1,…,7}'을 어떻게 구했는지 한 줄 써 보면 설명 미션에도 도움이 돼요."),
]

COMMENTS = [
    ("demo_s3", 1, "집합 문제는 답은 맞히지만 왜 그런지 말로 설명하는 연습이 더 필요해요. 이번 주에 드모르간 법칙을 말로 설명하는 미션을 다시 내 줄게요."),
    ("demo_s2", 0, "개념 설명은 좋아졌어요. 근의 공식에서 −b' 부호 실수가 두 번 반복돼서, 이번 주는 '부호 먼저 확인' 습관을 잡을게요."),
]


def _at(days_ago, hour, minute=0):
    d = datetime.now(KST).date() - timedelta(days=days_ago)
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=KST).astimezone(timezone.utc).isoformat()


def _demo_academy():
    res = supabase.table("academies").select("*").eq("join_code", DEMO_CODE).limit(1).execute()
    rows = res.data or []
    if rows:
        return rows[0]
    supabase.table("academies").insert({"name": DEMO_NAME, "join_code": DEMO_CODE}).execute()
    return (supabase.table("academies").select("*").eq("join_code", DEMO_CODE).limit(1).execute().data or [None])[0]


def demo_academy_id():
    if not supabase:
        return None
    try:
        rows = supabase.table("academies").select("id").eq("join_code", DEMO_CODE).limit(1).execute().data or []
        return rows[0]["id"] if rows else None
    except Exception:
        return None


def _clear(aid):
    for t in DATA_TABLES:
        try:
            supabase.table(t).delete().eq("academy_id", aid).execute()
        except Exception:
            pass
    for kid, _ in STUDENTS:
        try:
            supabase.table("users").delete().eq("kakao_id", kid).execute()
        except Exception:
            pass


def seed_demo(teacher_password):
    """(성공 여부, 메시지). 체험학원을 만들거나 기록을 오늘 기준으로 새로 채운다."""
    if not supabase:
        return False, "DB 연결이 없어요."
    if len(teacher_password or "") < 6:
        return False, "체험용 선생님 비밀번호는 6자 이상으로 정해 주세요."
    try:
        academy = _demo_academy()
        aid = academy["id"]
        try:
            supabase.table("academies").update({
                "app_title": DEMO_NAME, "tutor_name": DEMO_TUTOR,
                "welcome_text": "PROOV 체험학원이에요. 자유롭게 둘러보세요.",
                "pass_grades": [CLASS, "고1"],
            }).eq("id", aid).execute()
        except Exception:
            pass

        # 선생님 계정 (있으면 비밀번호만 새로)
        found = supabase.table("teachers").select("id").eq("login_id", DEMO_LOGIN).limit(1).execute().data or []
        if found:
            supabase.table("teachers").update({
                "academy_id": aid, "password_hash": hash_password(teacher_password),
                "display_name": DEMO_TUTOR, "is_active": True,
            }).eq("id", found[0]["id"]).execute()
        else:
            supabase.table("teachers").insert({
                "academy_id": aid, "login_id": DEMO_LOGIN, "display_name": DEMO_TUTOR,
                "password_hash": hash_password(teacher_password),
            }).execute()

        _clear(aid)
        names = dict(STUDENTS)
        for kid, name in STUDENTS:
            supabase.table("users").upsert({"kakao_id": kid, "nickname": name, "pass_grade": CLASS,
                                            "academy_id": aid}).execute()

        mission_ids = {}
        for days, pack in MISSIONS:
            full = dict(pack, rubric=RUBRIC, pass_score=6, starters=STARTERS)
            d = (datetime.now(KST).date() - timedelta(days=days)).isoformat()
            res = supabase.table("explain_missions").insert({
                "academy_id": aid, "class_name": CLASS, "mission_date": d, "title": pack["title"],
                "pack": full, "created_by": DEMO_TUTOR, "created_at": _at(days, 15),
            }).execute()
            mission_ids[pack["title"]] = ((res.data or [{}])[0].get("id"), days)

        attempts = []
        for i, (kid, name) in enumerate(STUDENTS):
            base = {"academy_id": aid, "kakao_id": kid, "student_name": name, "class_name": CLASS}
            for title in LV12[kid]:
                mid, days = mission_ids[title]
                attempts.append(dict(base, mission_id=mid, level=1, score=2, max_score=2, passed=True,
                                     detail={}, created_at=_at(days, 17 + i % 3, 5)))
                attempts.append(dict(base, mission_id=mid, level=2, score=4, max_score=4, passed=True,
                                     detail={}, created_at=_at(days, 17 + i % 3, 9)))
            for title, (scores, text, missing) in LV3.get(kid, {}).items():
                mid, days = mission_ids[title]
                total = sum(scores)
                attempts.append(dict(base, mission_id=mid, level=3, score=total, max_score=8, passed=total >= 6,
                                     explanation=text,
                                     detail={"scores": [{"name": r["name"], "max": r["max"], "score": sc, "comment": ""}
                                                        for r, sc in zip(RUBRIC, scores)],
                                             "missing_point": missing, "missing_sentence": "",
                                             "mode": "voice" if i % 2 else "text"},
                                     created_at=_at(days, 17 + i % 3, 20)))
        mid, _ = mission_ids["이차방정식의 판별식"]
        attempts.append({"academy_id": aid, "kakao_id": "demo_s5", "student_name": names["demo_s5"],
                         "class_name": CLASS, "mission_id": mid, "level": 1, "score": 1, "max_score": 2,
                         "passed": False, "detail": {}, "created_at": _at(0, 19, 40)})
        for row in attempts:
            supabase.table("explain_attempts").insert(row).execute()

        for (kid, days, unit, etype, status, lines, why, correct, check, refl, rp, ra) in NOTES:
            row = {
                "academy_id": aid, "kakao_id": kid, "student_name": names[kid], "source": "review",
                "unit": unit, "problem_text": "", "error_type": etype, "status": status,
                "lines": [{"text": t, "status": s} for t, s in lines],
                "why": why, "correct_line": correct, "next_check": check, "reflection": refl,
                "retry_problem": rp, "retry_answer": ra,
                "retry_due": (datetime.now(KST).date() - timedelta(days=days) + timedelta(days=3)).isoformat(),
                "created_at": _at(days, 20),
            }
            if status == "fixed":
                row["fixed_at"] = _at(max(days - 1, 0), 21)
                row["retry_tries"] = 1
            supabase.table("wrong_notes").insert(row).execute()

        for (kid, days, hour, code, text, feedback) in QUESTIONS:
            supabase.table("student_questions").insert({
                "academy_id": aid, "kakao_id": kid, "student_name": names[kid], "problem_code": code,
                "ocr_text": text, "ai_feedback": feedback, "created_at": _at(days, hour, 10),
            }).execute()

        for (kid, days, text) in COMMENTS:
            supabase.table("student_comments").insert({
                "academy_id": aid, "kakao_id": kid, "author": DEMO_TUTOR, "text": text,
                "created_at": _at(days, 22),
            }).execute()
        for kid in ("demo_s2", "demo_s3"):
            supabase.table("parent_links").insert({
                "academy_id": aid, "kakao_id": kid, "student_name": names[kid], "created_by": DEMO_TUTOR,
            }).execute()
    except Exception as e:
        return False, f"체험학원을 채우다 멈췄어요: {e}"
    return True, (f"'{DEMO_NAME}'을 오늘 기준으로 채웠어요. 선생님 아이디 **{DEMO_LOGIN}** · "
                  f"학생 5명 · 설명 미션 4개 · 오답노트 {len(NOTES)}개")
