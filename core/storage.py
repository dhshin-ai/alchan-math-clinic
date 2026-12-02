"""🔒 학생 사진 보기 - 비공개 저장소의 사진을 잠깐만 열리는 주소(서명 URL)로 바꿔서 보여준다.

DB에는 예전처럼 사진의 '공개 주소 모양' 문자열이 남아 있다 (예전 기록과 새 기록 모두).
저장소를 비공개로 바꾸면 그 주소로는 안 열리므로, 화면에 보여줄 때만
.../object/public/<버킷>/<경로>  →  1시간짜리 서명 주소로 바꾼다.
(migrations/010_private_photos.sql 로 버킷을 비공개로 바꾼다)
"""
import re
from urllib.parse import unquote

import streamlit as st

from core.config import supabase

SIGNED_SECONDS = 3600
_PUBLIC_RE = re.compile(r"/storage/v1/object/public/([^/]+)/(.+?)(?:\?.*)?$")


@st.cache_data(ttl=SIGNED_SECONDS - 600, show_spinner=False)
def _signed(bucket, path):
    res = supabase.storage.from_(bucket).create_signed_url(path, SIGNED_SECONDS)
    if isinstance(res, dict):
        return res.get("signedURL") or res.get("signedUrl") or res.get("signed_url") or ""
    return getattr(res, "signed_url", "") or getattr(res, "signedURL", "") or ""


def viewable_image_url(url):
    """화면에 띄울 수 있는 사진 주소. 바꿀 수 없으면 원래 주소 그대로."""
    if not url or not supabase:
        return url
    m = _PUBLIC_RE.search(str(url))
    if not m:
        return url
    try:
        return _signed(m.group(1), unquote(m.group(2))) or url
    except Exception:
        return url


def show_student_photo(url, width=280):
    """학생 사진 하나를 보여준다. 열 수 없으면 짧은 안내만."""
    view = viewable_image_url(url)
    try:
        st.image(view, width=width)
    except Exception:
        st.caption("사진을 불러오지 못했어요.")
