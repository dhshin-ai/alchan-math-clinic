"""✏️ 태블릿 펜 입력 칸 - npm 빌드 없이 쓰는 Streamlit 양방향 컴포넌트.

학생이 한 칸에 한 단계씩 펜으로 쓰고 '다 썼어요'를 누르면, 칸마다
{"line", "row", "strokes": [[{x, y, t, p}, ...], ...], "png": base64} 를 돌려준다.
- strokes: Mathpix v3/strokes로 보내는 획 좌표 (사진 OCR보다 훨씬 정확)
- png: 글씨 영역만 잘라낸 흰 배경 이미지 (Vision 폴백/기록 저장용)
펜(애플펜슬)을 한 번 쓰면 이후 손가락/손바닥 터치는 무시한다.
"""
from pathlib import Path

import streamlit.components.v1 as components

_component = components.declare_component(
    "pen_canvas", path=str(Path(__file__).parent / "frontend")
)


def pen_canvas(rows=5, row_height=96, key=None):
    """'다 썼어요'를 누르기 전에는 None, 누른 뒤에는 {"rows": [...], "submittedAt": ms}."""
    return _component(rows=rows, row_height=row_height, key=key, default=None)
