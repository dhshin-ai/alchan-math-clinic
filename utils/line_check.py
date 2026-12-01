"""🧮 줄별 기계 검사 - 앞줄과 이 줄이 '같은 식'인지 숫자 대입으로 확인한다.

AI가 아니라 계산기라서 틀리지 않는다. 곱셈공식 전개/인수분해/식 정리/일차·이차방정식
변형처럼 '식을 같은 값으로 바꿔 쓰는' 단원에서, 학생 풀이 중 값이 처음 달라진 줄을
결정적으로 찾아낸다. 판단할 수 없는 줄(한글 설명, 선분 기호, 부등식 등)은 'unknown'으로
남기고, 그 줄은 기존처럼 AI 검증(verify_transcribed_solution)에 맡긴다.

결과는 학생에게 직접 보여주지 않는다(정답 위치 노출 방지) - 2단계 검증 프롬프트에
'확실한 근거'로만 넘겨서 AI가 맞는 줄을 틀렸다고 우기거나 틀린 줄을 놓치지 않게 한다.
"""
import random
import re

from sympy import lambdify
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)

_LATEX_SIMPLE = [
    (r"\\left|\\right", ""),
    (r"\\cdot|\\times", "*"),
    (r"\\div", "/"),
    (r"\\,|\\;|\\!|\\quad|\\qquad", " "),
    (r"\\le(q)?|\\ge(q)?|<|>|\\neq", " @@ "),  # 부등식/≠ → 판단 보류 표시
]


def _brace_group(s, i):
    """s[i]가 '{'일 때 짝이 맞는 '}'까지의 내용과 다음 위치를 돌려준다."""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    raise ValueError("중괄호 짝이 안 맞음")


def latex_to_plain(latex):
    """자주 쓰는 LaTeX만 계산기 문법으로 바꾼다. 못 바꾸면 ValueError."""
    s = latex.strip().strip("$").strip()
    s = re.sub(r"^\\\(|\\\)$|^\\\[|\\\]$", "", s).strip()
    for pat, rep in _LATEX_SIMPLE:
        s = re.sub(pat, rep, s)
    # \frac{a}{b}, \dfrac, \tfrac → ((a)/(b))
    while True:
        m = re.search(r"\\[dt]?frac\s*", s)
        if not m:
            break
        a, k = _brace_group(s, m.end())
        b, k2 = _brace_group(s, k)
        s = s[:m.start()] + f"(({a})/({b}))" + s[k2:]
    # \sqrt{a} → sqrt(a)
    while True:
        m = re.search(r"\\sqrt\s*", s)
        if not m:
            break
        a, k = _brace_group(s, m.end())
        s = s[:m.start()] + f"sqrt({a})" + s[k:]
    s = s.replace("{", "(").replace("}", ")")
    s = s.replace("−", "-").replace("×", "*").replace("²", "^2").replace("³", "^3")
    if "\\" in s or "@@" in s or re.search(r"[가-힣]", s):
        raise ValueError("계산기로 바꿀 수 없는 기호")
    return s.strip().lstrip("=").strip()


def _to_func(plain):
    if plain.count("=") == 1:
        lhs, rhs = plain.split("=")
        if not lhs.strip() or not rhs.strip():
            raise ValueError("빈 변")
        return parse_expr(lhs, transformations=_TRANSFORMS) - parse_expr(rhs, transformations=_TRANSFORMS), True
    if "=" in plain:
        # a = b = c 처럼 등호가 이어지면 마지막 식만 본다 (전개 과정을 한 줄에 이어 쓴 경우)
        plain = plain.split("=")[-1]
    return parse_expr(plain, transformations=_TRANSFORMS), False


def check_equivalent(prev_latex, cur_latex, trials=8):
    """'same' | 'different' | 'unknown'"""
    try:
        fa, eq_a = _to_func(latex_to_plain(prev_latex))
        fb, eq_b = _to_func(latex_to_plain(cur_latex))
        if eq_a != eq_b:
            return "unknown"  # 식 ↔ 방정식 전환은 판단 보류
        syms = sorted(fa.free_symbols | fb.free_symbols, key=lambda x: x.name)
        if not syms and not eq_a:
            syms = []
        ga, gb = lambdify(syms, fa, "math"), lambdify(syms, fb, "math")
        ratio = None
        for _ in range(trials):
            vals = [random.uniform(-3, 3) + 0.37 for _ in syms]
            va, vb = float(ga(*vals)), float(gb(*vals))
            if not eq_a:
                if abs(va - vb) > 1e-7 * (1 + abs(va)):
                    return "different"
            else:
                # 방정식: (좌변-우변)의 비율이 일정하면 같은 방정식 (양변에 같은 수를 곱하거나 이항)
                if abs(vb) < 1e-9:
                    if abs(va) < 1e-9:
                        continue
                    return "different"
                r = va / vb
                if ratio is None:
                    ratio = r
                elif abs(r - ratio) > 1e-7 * (1 + abs(ratio)):
                    return "different"
        return "same"
    except Exception:
        return "unknown"


def check_lines(latex_lines):
    """줄 목록 → [{"line": n, "latex": ..., "result": same/different/unknown/first}]

    판단 불가(unknown) 줄은 건너뛰고, 그 앞의 마지막 판단 가능한 줄과 비교한다.
    """
    out, prev = [], None
    for i, line in enumerate(latex_lines, start=1):
        if prev is None:
            try:
                _to_func(latex_to_plain(line))
                prev = line
                out.append({"line": i, "latex": line, "result": "first"})
            except Exception:
                out.append({"line": i, "latex": line, "result": "unknown"})
            continue
        res = check_equivalent(prev, line)
        if res != "unknown":
            prev = line
        out.append({"line": i, "latex": line, "result": res})
    return out


def format_machine_check(results):
    """2단계 검증 프롬프트에 붙일 요약. 판단한 줄이 하나도 없으면 빈 문자열."""
    if not any(r["result"] in ("same", "different") for r in results):
        return ""
    label = {
        "first": "비교 기준(첫 식)",
        "same": "앞의 식과 값이 같음 ✓ (이 줄로 넘어오는 변형은 맞음)",
        "different": "앞의 식과 값이 달라짐 ✗ (이 줄로 넘어오는 과정에서 오류)",
        "unknown": "기계 판단 불가 → 네가 판단",
    }
    return "\n".join(f"{r['line']}줄: {label[r['result']]}" for r in results)
