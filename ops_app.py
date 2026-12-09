"""알찬 1to7 단독 앱 (Streamlit Cloud에서 Main file path를 이 파일로 지정해 따로 배포).

PROOV(app.py)와 같은 저장소·같은 Secrets·같은 DB를 쓰지만 화면은 1to7만 있다.
같은 주소에서 열고 싶으면 PROOV 주소 뒤에 ?ops 를 붙여도 된다.
"""
import streamlit as st

st.set_page_config(page_title="알찬 1to7", page_icon=":material/dashboard:", layout="centered")

from core.ui import inject_custom_css  # noqa: E402
from features.ops_page import render_ops_app  # noqa: E402

inject_custom_css()
render_ops_app()
