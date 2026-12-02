"""🔐 로그인 유지 - 브라우저 localStorage 저장소 (npm 빌드 없이 쓰는 양방향 컴포넌트).

session_store(ops, nonce) → {"stored": {slot: token, ...}, "nonce": ...} 또는 처음 몇 순간은 None.
토큰은 core/remember.py가 서버 비밀값으로 서명한 것만 믿는다.
"""
from pathlib import Path

import streamlit.components.v1 as components

_component = components.declare_component(
    "session_store", path=str(Path(__file__).parent / "frontend")
)


def session_store(ops=None, nonce="init", key="proov_session_store"):
    return _component(ops=ops or [], nonce=nonce, key=key, default=None)
