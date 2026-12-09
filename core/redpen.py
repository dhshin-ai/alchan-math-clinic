"""
빨간 펜 첨삭: AI가 알려 준 '틀린 곳' 위치에 학생 사진 위로 빨간 동그라미 + 짧은 메모를 그린다.

- AI가 보는 사진과 우리가 그리는 사진이 같아야 좌표가 맞는다. 그래서 업로드 사진을
  먼저 똑바로 세우고(EXIF 회전) 긴 변 1568px 이하 JPEG로 만든 뒤, 그 사진을 AI에 보내고
  같은 사진 위에 그린다.
- AI 출력: 'MARK: x1,y1,x2,y2 | 메모' (픽셀 좌표, 최대 3줄). 다 맞았으면 'MARK: 없음'.
"""
import io
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

RED = (229, 57, 53)
MAX_SIDE = 1568
FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Pretendard-Bold.ttf"


def prepare_photo(raw_bytes):
    """(jpeg bytes, 가로, 세로). AI에 보낼 사진이자 빨간 펜을 그릴 바탕."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw_bytes))).convert("RGB")
    scale = min(1.0, MAX_SIDE / max(img.size))
    if scale < 1.0:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue(), img.width, img.height


def mark_instruction(width, height):
    return (
        f"\n\n[사진 크기: 가로 {width}px, 세로 {height}px]\n"
        "출력 맨 끝에 MARK 줄을 추가해라 - 학생 풀이 사진에서 틀린 곳(틀린 식 한 줄, 잘못 그린 그래프, "
        "잘못 고른 보기 표시 등)을 감싸는 네모의 픽셀 좌표와 빨간 펜 메모(10자 이내)다.\n"
        "MARK: x1,y1,x2,y2 | 메모\n"
        "예: MARK: 120,560,480,610 | 부호 확인!\n"
        "- 왼쪽 위가 (0,0)이다. 손글씨나 그림 그 자체를 딱 맞게 감싸라 (문제 지문 말고 학생이 쓴 부분).\n"
        "- 틀린 곳이 여러 군데면 최대 3줄. 다 맞았으면 'MARK: 없음'.\n"
        "- 메모에 정답이나 고친 식을 쓰지 마라. (예: '부호!', '여기 다시', 'y절편?')"
    )


def parse_marks(raw_text, width, height):
    marks = []
    for line in (raw_text or "").splitlines():
        s = line.strip()
        if not s.upper().startswith("MARK:"):
            continue
        body = s.split(":", 1)[1].strip()
        box, _, note = body.partition("|")
        nums = [int(float(n)) for n in re.findall(r"-?\d+(?:\.\d+)?", box)[:4]]
        if len(nums) < 4:
            continue
        x1, y1, x2, y2 = nums
        x1, x2 = sorted((max(0, min(width, x1)), max(0, min(width, x2))))
        y1, y2 = sorted((max(0, min(height, y1)), max(0, min(height, y2))))
        if x2 - x1 < 4 or y2 - y1 < 4:
            continue
        marks.append({"box": (x1, y1, x2, y2), "note": note.strip()[:14]})
    return marks[:3]


def strip_mark_lines(raw_text):
    return "\n".join(l for l in (raw_text or "").splitlines() if not l.strip().upper().startswith("MARK:"))


def _font(size):
    try:
        return ImageFont.truetype(str(FONT_PATH), size)
    except Exception:
        return ImageFont.load_default()


def draw_marks(jpeg_bytes, marks):
    """빨간 펜 표시를 그린 JPEG bytes. 표시할 게 없으면 None."""
    if not marks:
        return None
    img = Image.open(io.BytesIO(jpeg_bytes)).convert("RGBA")
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    w, h = img.size
    stroke = max(4, round(max(w, h) / 220))
    font = _font(max(22, round(max(w, h) / 34)))
    for i, m in enumerate(marks):
        x1, y1, x2, y2 = m["box"]
        pad_x, pad_y = max(12, (x2 - x1) * 0.08), max(10, (y2 - y1) * 0.25)
        ex = [x1 - pad_x, y1 - pad_y, x2 + pad_x, y2 + pad_y]
        # 펜으로 두 번 그은 것처럼 살짝 어긋나게 두 번
        draw.ellipse(ex, outline=RED, width=stroke)
        draw.ellipse([ex[0] + 3, ex[1] - 2, ex[2] - 2, ex[3] + 3], outline=RED, width=max(2, stroke // 2))
        note = m.get("note") or ""
        label = f"{i + 1}  {note}".strip() if len(marks) > 1 else note
        if not label:
            continue
        tb = draw.textbbox((0, 0), label, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        lx = min(max(0, ex[0]), w - tw - 16)
        ly = ex[1] - th - 22 if ex[1] - th - 22 > 0 else min(h - th - 14, ex[3] + 8)
        draw.rounded_rectangle([lx, ly, lx + tw + 16, ly + th + 14], radius=8, fill=(255, 255, 255, 200), outline=RED, width=2)
        draw.text((lx + 8, ly + 7 - tb[1]), label, fill=RED, font=font)
    img = Image.alpha_composite(img, layer).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def locate_marks(jpeg_bytes, width, height, diagnosis_text):
    """첨삭 답에 MARK가 없을 때 쓰는 전용 호출: 진단 내용을 주고 '사진 어디에 빨간 펜을 칠지'만 묻는다."""
    import base64

    import anthropic

    from core.config import MODEL_NAME, api_key

    client = anthropic.Anthropic(api_key=api_key)
    response = client.messages.create(
        model=MODEL_NAME,
        max_tokens=300,
        system=(
            "너는 수학 선생님 대신 학생 풀이 사진에 빨간 펜 표시 위치만 찾는 도구다. 문제를 풀거나 설명하지 마라. "
            "MARK 줄만 출력하라."
        ),
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(jpeg_bytes).decode("utf-8")}},
            {"type": "text", "text": (
                "아래는 이 사진 속 학생 풀이에 대한 선생님 진단이다. 진단이 가리키는 '학생이 틀린 부분'"
                "(학생이 쓴 식 한 줄, 그린 그래프, 보기에 한 표시 등)이 사진의 어디에 있는지 찾아라.\n\n"
                f"[진단]\n{diagnosis_text}\n"
                + mark_instruction(width, height)
                + "\n\n다른 말 없이 MARK 줄만 출력하라."
            )},
        ]}],
    )
    return "".join(getattr(b, "text", "") for b in response.content)


def red_pen(jpeg_bytes, width, height, raw_reply, diagnosis_text):
    """첨삭 답(raw_reply)에 MARK가 있으면 그걸로, 없으면 전용 호출로 위치를 찾아 그린다."""
    marks = parse_marks(raw_reply, width, height)
    if not marks and "다 맞았" not in (diagnosis_text or ""):
        raw = locate_marks(jpeg_bytes, width, height, diagnosis_text)
        marks = parse_marks(raw, width, height)
        if not marks:
            print(f"[빨간 펜] 위치를 못 받음: {raw[:200]!r}")
    return draw_marks(jpeg_bytes, marks)
