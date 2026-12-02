"""📄 오답노트 PDF - 아이패드에 모아 보거나 출력해서 바인더에 꽂을 수 있게.

- 글씨체: 앱 화면과 같은 Pretendard (OFL, assets/fonts/)
- 수식: $...$ 부분을 화면(KaTeX)과 같은 Computer Modern 모양으로 그려 문장 안에 끼워 넣는다
  (그리지 못하는 수식은 글자로 풀어서 넣는다)
- 문제마다: 어디서 틀렸나 · 왜 · 바른 한 줄 · 다음엔 이것부터 · 내가 쓴 한 줄 · 다시 풀어 보기(빈칸)
- 마지막 쪽: 다시 풀어 보기 정답
"""
import io
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from html import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from utils.line_check import latex_to_plain

NAVY = colors.HexColor("#2B3380")
TEAL = colors.HexColor("#00756F")
TEAL_SOFT = colors.HexColor("#E0F5F4")
RED = colors.HexColor("#B91C1C")
RED_SOFT = colors.HexColor("#FEF2F2")
INK = colors.HexColor("#1F2937")
MUTED = colors.HexColor("#6B7280")
LINE = colors.HexColor("#E5E7EB")
INDIGO_SOFT = colors.HexColor("#EEF0FB")

BODY_SIZE = 10.5
_FONT, _BOLD = "Helvetica", "Helvetica-Bold"


FONT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "fonts")


def _register_fonts():
    """앱 화면과 같은 Pretendard(OFL, assets/fonts/)를 등록. 못 찾으면 기본 글꼴(한글은 깨짐)."""
    global _FONT, _BOLD
    if _FONT == "Pretendard":
        return True
    try:
        pdfmetrics.registerFont(TTFont("Pretendard", os.path.join(FONT_DIR, "Pretendard-Regular.ttf")))
        pdfmetrics.registerFont(TTFont("Pretendard-Bold", os.path.join(FONT_DIR, "Pretendard-Bold.ttf")))
        _FONT, _BOLD = "Pretendard", "Pretendard-Bold"
        return True
    except Exception:
        return False


# ---------------- 수식 → 그림 ----------------
_MATH_RE = re.compile(r"\$(.+?)\$")


def _mathtext_safe(tex):
    t = tex.replace(r"\left", "").replace(r"\right", "")
    t = re.sub(r"\\text\{([^}]*)\}", r"\\mathrm{\1}", t)
    t = t.replace(r"\therefore", r"\because")  # mathtext에 없는 기호 대충 대체
    t = t.replace(r"\dfrac", r"\frac").replace(r"\tfrac", r"\frac")
    return t


def _math_image(tex, tmpdir, size, color="#1F2937"):
    """수식 하나를 PNG로. (경로, 폭pt, 높이pt) 또는 None."""
    try:
        import matplotlib
        from matplotlib import mathtext
        from matplotlib.font_manager import FontProperties
        matplotlib.rcParams["mathtext.fontset"] = "cm"  # 화면의 KaTeX와 같은 Computer Modern
        from PIL import Image
        path = os.path.join(tmpdir, f"m{abs(hash((tex, size, color)))}.png")
        if not os.path.exists(path):
            mathtext.math_to_image(f"${_mathtext_safe(tex)}$", path, prop=FontProperties(size=size),
                                   dpi=220, format="png", color=color)
        with Image.open(path) as im:
            w, h = im.size
        return path, w * 72 / 220, h * 72 / 220
    except Exception:
        return None


def _rich(text, tmpdir, size=BODY_SIZE, color="#1F2937"):
    """'글자 $수식$ 글자' → reportlab Paragraph 마크업 (수식은 그림)."""
    out, pos = [], 0
    for m in _MATH_RE.finditer(text or ""):
        out.append(escape(text[pos:m.start()]))
        img = _math_image(m.group(1), tmpdir, size, color)
        if img:
            path, w, h = img
            out.append(f'<img src="{path}" width="{w:.1f}" height="{h:.1f}" valign="middle"/>')
        else:
            out.append(escape(latex_to_plain(m.group(1))))
        pos = m.end()
    out.append(escape((text or "")[pos:]))
    return "".join(out).replace("\n", "<br/>")


# ---------------- 문서 ----------------
KST = timezone(timedelta(hours=9))


def _kst_date(iso):
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST).strftime("%Y.%m.%d")
    except Exception:
        return str(iso or "")[:10]


def _styles():
    base = dict(fontName=_FONT, fontSize=BODY_SIZE, leading=BODY_SIZE * 1.75, textColor=INK)
    return {
        "body": ParagraphStyle("body", **base),
        "bold": ParagraphStyle("bold", **dict(base, fontName=_BOLD)),
        "label": ParagraphStyle("label", **dict(base, fontName=_BOLD, fontSize=8.5, leading=12, textColor=MUTED)),
        "title": ParagraphStyle("title", **dict(base, fontName=_BOLD, fontSize=13, leading=18, textColor=NAVY)),
        "cover": ParagraphStyle("cover", **dict(base, fontName=_BOLD, fontSize=20, leading=28, textColor=NAVY)),
        "red": ParagraphStyle("red", **dict(base, fontName=_BOLD, textColor=RED)),
        "muted": ParagraphStyle("muted", **dict(base, textColor=MUTED)),
    }


def _box(rows, bg=None, border=LINE):
    t = Table([[r] for r in rows], colWidths=[None])
    style = [
        ("BOX", (0, 0), (-1, -1), 0.8, border),
        ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, 0), 7), ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
    ]
    if bg is not None:
        style.append(("BACKGROUND", (0, 0), (-1, -1), bg))
    t.setStyle(TableStyle(style))
    return t


def _lines_table(lines, st, tmpdir):
    data, style = [], [
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    for i, line in enumerate(lines or [], start=1):
        status = line.get("status", "ok")
        tag = {"ok": "맞음", "wrong": "여기!", "after": "이어서 틀림"}.get(status, "")
        color = "#B91C1C" if status == "wrong" else ("#9CA3AF" if status == "after" else "#1F2937")
        text_style = st["red"] if status == "wrong" else (st["muted"] if status == "after" else st["body"])
        data.append([
            Paragraph(str(i), st["label"]),
            Paragraph(_rich(line.get("text", ""), tmpdir, color=color), text_style),
            Paragraph(tag, st["red"] if status == "wrong" else st["label"]),
        ])
        if status == "wrong":
            style += [("BACKGROUND", (0, i - 1), (-1, i - 1), RED_SOFT),
                      ("BOX", (0, i - 1), (-1, i - 1), 1, colors.HexColor("#FCA5A5"))]
    if not data:
        return Spacer(1, 1)
    t = Table(data, colWidths=[8 * mm, None, 22 * mm])
    t.setStyle(TableStyle(style))
    return t


def build_wrong_notes_pdf(notes, student_name, academy_name, tutor_name, title_suffix=""):
    """오답노트 dict 목록 → PDF bytes."""
    _register_fonts()
    st = _styles()
    tmpdir = tempfile.mkdtemp(prefix="proov_pdf_")
    buf = io.BytesIO()
    today = datetime.now(KST).strftime("%Y.%m.%d")

    def on_page(canvas, doc):
        canvas.saveState()
        w, h = A4
        canvas.setFont(_BOLD, 9)
        canvas.setFillColor(NAVY)
        canvas.drawString(15 * mm, h - 11 * mm, "PROOV 오답노트")
        canvas.setFont(_FONT, 9)
        canvas.setFillColor(MUTED)
        canvas.drawRightString(w - 15 * mm, h - 11 * mm, f"{academy_name} · {student_name}")
        canvas.drawString(15 * mm, 9 * mm, f"{academy_name} · 수학 {tutor_name}")
        canvas.drawRightString(w - 15 * mm, 9 * mm, f"{doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=17 * mm, bottomMargin=15 * mm,
                            title=f"PROOV 오답노트 - {student_name}", author=f"{academy_name} {tutor_name}")
    story = [
        Paragraph(f"{escape(student_name)}의 오답노트", st["cover"]),
        Paragraph(f"{escape(academy_name)} · {today} 저장 · {len(notes)}문제{escape(title_suffix)}", st["muted"]),
        Spacer(1, 4 * mm),
    ]
    answers = []
    for n_i, n in enumerate(notes, start=1):
        when = _kst_date(n.get("created_at"))
        head = f"{n_i}. {escape(n.get('unit') or '오답')}"
        meta = " · ".join(x for x in [when, n.get("error_type") or "", "고쳐진 실수" if n.get("status") == "fixed" else ""] if x)
        block = [
            Paragraph(head, st["title"]),
            Paragraph(escape(meta), st["label"]),
            Spacer(1, 2 * mm),
        ]
        if n.get("problem_text"):
            block += [_box([Paragraph("문제", st["label"]), Paragraph(_rich(n["problem_text"], tmpdir), st["body"])]),
                      Spacer(1, 2 * mm)]
        block += [Paragraph("① 어디서 틀렸나 - 내 풀이", st["label"]), _lines_table(n.get("lines"), st, tmpdir),
                  Spacer(1, 2 * mm)]
        block += [_box([Paragraph(f"② 왜 틀렸나 · {escape(n.get('error_type') or '')}", st["label"]),
                        Paragraph(_rich(n.get("why", ""), tmpdir), st["body"])]), Spacer(1, 2 * mm)]
        block += [_box([Paragraph("③ 바른 한 줄", st["label"]),
                        Paragraph(_rich(n.get("correct_line", ""), tmpdir), st["bold"])], bg=TEAL_SOFT, border=TEAL),
                  Spacer(1, 2 * mm)]
        block += [_box([Paragraph("④ 다음엔 이것부터 확인", st["label"]),
                        Paragraph(_rich(n.get("next_check", ""), tmpdir), st["body"])]), Spacer(1, 2 * mm)]
        if n.get("reflection"):
            block += [_box([Paragraph("내가 쓴 한 줄", st["label"]),
                            Paragraph(_rich(n["reflection"], tmpdir), st["bold"])], bg=INDIGO_SOFT, border=NAVY),
                      Spacer(1, 2 * mm)]
        story.append(KeepTogether(block))
        if n.get("retry_problem"):
            answers.append((n_i, n.get("retry_answer", "")))
            story.append(KeepTogether([
                _box([Paragraph(f"다시 풀어 보기 ({n_i}번)", st["label"]),
                      Paragraph(_rich(n["retry_problem"], tmpdir), st["body"]),
                      Spacer(1, 32 * mm)]),
            ]))
        story.append(Spacer(1, 7 * mm))

    if answers:
        story += [PageBreak(), Paragraph("다시 풀어 보기 정답", st["title"]), Spacer(1, 3 * mm)]
        rows = [[Paragraph(f"{i}번", st["bold"]), Paragraph(_rich(a, tmpdir), st["body"])] for i, a in answers]
        t = Table(rows, colWidths=[18 * mm, None])
        t.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
        story.append(t)

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
