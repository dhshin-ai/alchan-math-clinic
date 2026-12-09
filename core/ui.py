"""공용 화면 요소: CSS, 오류 안내, 그래프/수식 렌더링, 로그인 안내.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
import ast
import html
import re
import streamlit as st
from core.config import KAKAO_CLIENT_ID
from core.data import get_kakao_login_url

def inject_custom_css():
    st.markdown(
        """
    <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    @import url('https://fonts.googleapis.com/css2?family=Gowun+Dodum&display=swap');

    html, body, .stApp {
        font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }

    [data-testid="stIcon"], i, [class*="icon"], [class*="material"] {
        font-family: inherit !important;
    }

    .stApp {
        background-color: #F8FAFC;
    }

    /* 사이드바는 완전히 숨기지 않고 기본 펼침(expanded) 상태로 둔다 - 로그아웃 버튼이
       여기 들어있다. "선생님 모드" 진입은 태블릿/모바일에서 사이드바를 열기 번거로운
       문제 때문에 '👤 마이페이지' 화면 맨 아래로 옮겼다. */

    /* ==========================================
       📱 모바일 앱 셸 - Streamlit 기본 크롬 숨기기 + 폰 화면 폭으로 고정
       ========================================== */
    #MainMenu,
    [data-testid="stToolbar"],
    [data-testid="stDecoration"],
    [data-testid="stStatusWidget"],
    footer,
    .viewerBadge_container__1QSob,
    [class*="viewerBadge"] {
        display: none !important;
    }

    /* stHeader 자체는 display:none으로 지우지 않는다 - 사이드바를 접었다가 다시 펼치는
       토글 버튼(▶)이 Streamlit 버전에 따라 이 헤더 영역 안에 같이 렌더링되는데, 헤더를
       통째로 숨기면 PC에서 사이드바를 한 번 접으면 다시 펼 방법이 사라져 버린다. 보기
       싫은 메뉴/툴바 등은 위에서 각각 개별적으로 숨기고, 헤더 자체는 투명하게 깔아
       공간만 접어 둔다. */
    header[data-testid="stHeader"] {
        background: transparent !important;
        height: auto !important;
    }

    /* 본문을 스마트폰 폭(480px)으로 가운데 정렬해서, PC에서도 폰 화면처럼 보이게 한다.
       하단 고정 탭바(아래 stRadio 스타일)에 마지막 콘텐츠가 가리지 않도록 아래쪽
       여백도 넉넉히 둔다. */
    .main .block-container {
        max-width: 480px !important;
        margin: 0 auto !important;
        padding-top: 1.2rem !important;
        padding-left: 1rem !important;
        padding-right: 1rem !important;
        padding-bottom: 100px !important;
    }

    /* ==========================================
       🧭 하단 고정 탭바 (st.radio를 스마트폰 앱의 Bottom Tab Bar로 변신시킨다)
       ========================================== */
    div[data-testid="stRadio"] {
        position: fixed !important;
        left: 0 !important;
        right: 0 !important;
        bottom: 0 !important;
        width: 100% !important;
        max-width: 480px !important;
        margin: 0 auto !important;
        background-color: #FFFFFF !important;
        border-top: 1px solid #E5E7EB !important;
        box-shadow: 0 -6px 18px rgba(15, 23, 42, 0.07) !important;
        padding: 0.35rem 0.3rem calc(0.35rem + env(safe-area-inset-bottom, 0px)) !important;
        z-index: 9999 !important;
    }

    /* 위젯 라벨("모드 선택")은 화면에 보일 필요가 없다 */
    div[data-testid="stRadio"] > label {
        display: none !important;
    }

    div[data-testid="stRadio"] [role="radiogroup"] {
        display: flex !important;
        flex-direction: row !important;
        justify-content: space-around !important;
        align-items: stretch !important;
        width: 100% !important;
        gap: 0.2rem !important;
    }

    div[data-testid="stRadio"] [role="radiogroup"] label {
        flex: 1 1 0 !important;
        display: flex !important;
        align-items: center !important;
        justify-content: center !important;
        background: transparent !important;
        margin: 0 !important;
        padding: 0.55rem 0.2rem !important;
        border-radius: 14px !important;
        cursor: pointer !important;
        transition: background-color 0.15s ease !important;
    }

    div[data-testid="stRadio"] [role="radiogroup"] label > div {
        font-size: 0.8rem !important;
        font-weight: 700 !important;
        color: #94A3B8 !important;
        text-align: center !important;
        white-space: nowrap !important;
    }

    /* 실제 동그라미 라디오 버튼은 완전히 제거한다. BaseWeb이 input 자체에 원형
       스타일(appearance 등)을 CSS-in-JS로 입혀서 specificity가 높을 수 있으므로,
       아래 속성 전부에 !important를 붙여 무조건 이긴다. 또한 "label의 직속 자식
       div"로만 제한하지 않고(그 사이에 감싸는 wrapper div가 있을 수 있음), label
       내부 어디에 있든 첫 번째 자식인 원형 장식 div를 descendant 선택자로 넓게
       잡아 숨긴다. */
    div[data-testid="stRadio"] [role="radiogroup"] label input {
        position: absolute !important;
        opacity: 0 !important;
        width: 1px !important;
        height: 1px !important;
        margin: 0 !important;
        padding: 0 !important;
        pointer-events: none !important;
    }
    div[role="radiogroup"] label div:first-child {
        display: none !important;
    }

    /* 선택된 탭 강조 (iPad Safari 포함 최신 브라우저는 :has() 지원) */
    div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {
        background-color: #EEF2FF !important;
    }
    div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) > div {
        color: #3A449A !important;
    }

    h1, h2, h3 {
        color: #3A449A !important;
        font-weight: 800 !important;
        word-break: keep-all !important;
    }

    h1 {
        font-size: clamp(1.3rem, 4vw, 1.8rem) !important;
        line-height: 1.35 !important;
    }

    .guide-box {
        background-color: #FFFFFF;
        border: 2px solid #3A449A;
        border-radius: 12px;
        padding: 1.2rem 1.4rem;
        margin-bottom: 1.8rem;
        box-shadow: 0 4px 12px rgba(58, 68, 154, 0.06);
    }
    .guide-title {
        color: #3A449A;
        font-weight: 800;
        font-size: 1.15rem;
        margin-bottom: 0.6rem;
    }
    .guide-item {
        color: #1E293B;
        font-size: 0.98rem;
        margin-bottom: 0.4rem;
        line-height: 1.6;
    }

    blockquote {
        background-color: #FFFFFF !important;
        border-left: 5px solid #00A19D !important;
        border-radius: 12px !important;
        padding: 1.2rem 1.5rem !important;
        box-shadow: 0 4px 12px rgba(58, 68, 154, 0.08) !important;
        margin: 1.2rem 0 !important;
    }

    blockquote *, blockquote p, blockquote li, blockquote span, blockquote div {
        color: #000000 !important;
        font-weight: 500 !important;
        opacity: 1 !important;
    }

    .stChatMessage, .stChatMessage * {
        color: #000000 !important;
    }

    /* ==========================================
       🔓 "80% 풀이 바로 보기" - 보조적인 마지막 수단이라는 느낌으로 톤다운
       (강조색을 빼서 학생이 메인 버튼으로 착각해 바로 누르지 않도록 한다)
       ========================================== */
    div[data-testid$="_80_btn"] button {
        background-color: #F0F2F6 !important;
        color: #6B7280 !important;
        border: 1px solid #D1D5DB !important;
        box-shadow: none !important;
        font-weight: 500 !important;
    }

    div[data-testid$="_80_btn"] button:hover {
        background-color: #E5E7EB !important;
        color: #4B5563 !important;
        border-color: #D1D5DB !important;
    }

    div[data-testid$="_80_btn"] button:focus:not(:active) {
        color: #6B7280 !important;
        border-color: #D1D5DB !important;
        box-shadow: none !important;
    }

    /* ==========================================
       💬 오리지널 카카오 로그인 버튼 (공식 브랜드 컬러)
       ========================================== */
    .kakao-login-btn {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 0.45rem;
        width: 100%;
        background-color: #FEE500;
        color: #000000 !important;
        font-weight: 700;
        font-size: 1.05rem;
        text-decoration: none !important;
        border-radius: 12px;
        padding: 0.85rem 1rem;
        margin: 0.6rem 0;
        box-shadow: 0 4px 10px rgba(254, 229, 0, 0.45);
        transition: transform 0.15s ease, box-shadow 0.15s ease;
    }

    .kakao-login-btn:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 16px rgba(254, 229, 0, 0.6);
    }

    .kakao-login-btn-icon {
        font-size: 1.2rem;
        line-height: 1;
    }

    [data-testid="stFileUploader"] {
        background-color: #FFFFFF;
        border-radius: 12px;
        padding: 0.6rem;
    }

    .katex-display {
        background-color: #F1F5F9;
        padding: 0.5rem;
        border-radius: 8px;
        color: #000000 !important;
    }

    /* 캔버스(필기 칠판) 모바일 반응형 강제 적용 */
    div[data-testid="stCanvas"] iframe, div[data-testid="stCanvas"] canvas,
    [data-testid="stCustomComponentV1"] iframe,
    .st-key-math_canvas iframe, .st-key-math_canvas canvas {
        max-width: 100% !important;
        height: auto !important;
    }

    /* ==========================================
       ✍️ 아이패드 판서/노트 감성 - AI 답변 박스
       (질문 클리닉 말풍선 + 개념 PASS 피드백 공통 적용)
       ========================================== */
    .handwritten-note .wrong-red, .handwritten-note .wrong-red *, .handwritten-note span.wrong-red {
        color: #C62828 !important;
        font-weight: 800 !important;
    }
    .handwritten-note {
        position: relative;
        background-color: #FDFBF7;
        background-image:
            linear-gradient(#ECE6D6 1px, transparent 1px),
            linear-gradient(90deg, #ECE6D6 1px, transparent 1px);
        background-size: 26px 26px;
        border: 1px solid #ECE4D0;
        border-radius: 16px;
        box-shadow: 0 8px 20px rgba(120, 104, 68, 0.14), 0 1px 3px rgba(120, 104, 68, 0.08);
        padding: 1.1rem 1.4rem;
        margin: 0.4rem 0 0.9rem 0;
    }

    .handwritten-note,
    .handwritten-note p,
    .handwritten-note li,
    .handwritten-note span,
    .handwritten-note em {
        font-family: 'Gowun Dodum', 'Pretendard', sans-serif !important;
        color: #4A3F2E !important;
        font-size: 1.14rem !important;
        line-height: 1.85 !important;
        font-weight: 400 !important;
    }

    .handwritten-note strong {
        font-family: 'Gowun Dodum', 'Pretendard', sans-serif !important;
        color: #2E4A8F !important;
        font-weight: 700 !important;
    }

    /* 수식(LaTeX/KaTeX)은 손글씨 폰트의 영향을 받지 않고 원래 수식 폰트를 유지해 기호가 깨지지 않게 한다 */
    .handwritten-note .katex,
    .handwritten-note .katex * {
        font-family: KaTeX_Main, KaTeX_Math, "Times New Roman", serif !important;
        color: #1E293B !important;
    }

    .handwritten-note .katex-display {
        background-color: rgba(255, 255, 255, 0.55) !important;
    }

    /* AI 답변이 간혹 인용문(>) 형식을 쓸 때도 노트 배경과 어울리도록 보정 */
    .handwritten-note blockquote {
        background-color: rgba(255, 255, 255, 0.55) !important;
        box-shadow: none !important;
    }
    .handwritten-note blockquote *,
    .handwritten-note blockquote p,
    .handwritten-note blockquote li {
        font-family: 'Gowun Dodum', 'Pretendard', sans-serif !important;
        color: #4A3F2E !important;
    }

    /* ==========================================
       📅 개념 PASS 탭 상단 - 오늘 날짜/요일 배너
       ========================================== */
    .pass-date-banner {
        background: linear-gradient(135deg, #3A449A, #00A19D);
        border-radius: 16px;
        padding: 0.9rem 1.3rem;
        margin-bottom: 1rem;
        text-align: center;
        box-shadow: 0 6px 16px rgba(58, 68, 154, 0.25);
    }

    .pass-date-banner .pass-date-text {
        color: #FFFFFF;
        font-weight: 800;
        font-size: 1.25rem;
        letter-spacing: 0.01em;
    }

    @media (max-width: 480px) {
        .pass-date-banner .pass-date-text {
            font-size: 1.05rem;
        }
    }

    /* ==========================================
       🎮 듀오링고 스타일 PASS 스탬프 쿠폰판
       ========================================== */
    .stamp-board {
        background: linear-gradient(180deg, #FFFDF5, #FFF8E1);
        border: 1px solid #FFE9A8;
        border-radius: 22px;
        padding: 1.3rem 1.4rem 1.6rem;
        margin: 0.6rem 0 1.3rem 0;
        box-shadow: 0 10px 24px rgba(255, 193, 7, 0.16);
    }

    .stamp-board-title {
        font-weight: 800;
        font-size: 1.05rem;
        color: #3A449A;
        margin-bottom: 0.8rem;
    }

    .stamp-progress-track {
        width: 100%;
        height: 16px;
        background: #F1EADA;
        border-radius: 999px;
        overflow: hidden;
        box-shadow: inset 0 1px 3px rgba(0, 0, 0, 0.1);
        margin-bottom: 0.6rem;
    }

    .stamp-progress-fill {
        height: 100%;
        background: linear-gradient(90deg, #FFC800, #FF9F1C);
        border-radius: 999px;
        transition: width 0.5s ease;
    }

    .stamp-motivation {
        font-family: 'Gowun Dodum', 'Pretendard', sans-serif !important;
        font-size: 1.08rem;
        color: #8A5A00;
        font-weight: 700;
        margin-bottom: 1.1rem;
    }

    .stamp-row {
        display: flex;
        flex-wrap: wrap;
        align-items: flex-end;
        justify-content: center;
        gap: 12px;
        row-gap: 20px;
    }

    .stamp-cell {
        width: 52px;
        height: 52px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 1.5rem;
        flex-shrink: 0;
    }

    .stamp-cell.earned {
        background: radial-gradient(circle at 32% 28%, #FFEA8A, #FFC800 70%);
        box-shadow: 0 4px 0 #E2A500, 0 8px 16px rgba(255, 180, 0, 0.45);
        transform: translateY(-4px);
    }

    .stamp-cell.locked {
        background: #E5E5E5;
        color: #ADADAD;
        box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.1);
    }

    .stamp-cell.reward {
        width: 80px;
        height: 80px;
        font-size: 2.4rem;
    }

    .stamp-cell.reward.earned {
        background: radial-gradient(circle at 32% 28%, #FFF1B0, #FFC800 65%);
        box-shadow: 0 5px 0 #E2A500, 0 12px 22px rgba(255, 180, 0, 0.5);
    }

    .stamp-cell.reward.locked {
        background: #EDEDED;
        box-shadow: inset 0 2px 5px rgba(0, 0, 0, 0.12);
    }

    @media (max-width: 480px) {
        .stamp-cell {
            width: 42px;
            height: 42px;
            font-size: 1.25rem;
        }
        .stamp-cell.reward {
            width: 64px;
            height: 64px;
            font-size: 1.9rem;
        }
        .stamp-row {
            gap: 8px;
            row-gap: 16px;
        }
    }

    /* ==========================================================
       🎨 디자인 시스템 (2026-12 리뉴얼) - '설명하기 훈련' 시안과 같은 모양
       흰 카드 + 얇은 회색 테두리 + 둥근 모서리, 청록(주 버튼)·남색(제목)·주황(강조).
       위의 기존 규칙보다 뒤에 있어서 같은 대상이면 이쪽이 이긴다.
       ========================================================== */
    :root {
        --c-navy: #2B3380;
        --c-teal: #00A19D;
        --c-teal-dark: #00756F;
        --c-teal-soft: #E0F5F4;
        --c-ink: #1F2937;
        --c-muted: #4B5563;
        --c-line: #E5E7EB;
        --c-line-strong: #D1D5DB;
        --c-bg: #F8FAFC;
        --c-amber: #F59E0B;
        --c-amber-soft: #FFF7ED;
        --c-amber-ink: #92400E;
        --c-indigo-soft: #EEF0FB;
        --c-red-soft: #FEF2F2;
        --c-red-ink: #991B1B;
    }
    .stApp { background-color: var(--c-bg); color: var(--c-ink); }

    /* 제목: 남색, 굵게 */
    h1, h2, h3 { color: var(--c-navy) !important; letter-spacing: -0.01em; }
    h1 { font-weight: 900 !important; }
    h2, h3 { font-weight: 800 !important; }
    h4, h5, h6 { color: var(--c-ink) !important; font-weight: 700 !important; }
    [data-testid="stCaptionContainer"], .stCaption { color: var(--c-muted) !important; }

    /* 첫 화면 머리말 (app.py의 .app-hero) */
    .app-hero { padding: 0.4rem 0.1rem 1rem; }
    .app-hero-kicker { margin: 0; display: flex; align-items: center; flex-wrap: wrap; gap: 0.45rem; font-size: 0.82rem; }
    .proov-mark { font-weight: 900; letter-spacing: 0.08em; color: #FFFFFF; background: var(--c-navy); border-radius: 6px; padding: 0.12rem 0.5rem; font-size: 0.78rem; }
    .app-hero-academy { font-weight: 700; color: var(--c-navy); }
    .app-hero-date { margin: 0; font-size: 0.82rem; font-weight: 500; color: var(--c-muted); }
    .app-hero-date::before { content: "·"; margin-right: 0.45rem; color: var(--c-line-strong); }
    .app-hero-title { margin: 0.25rem 0 0; font-size: 1.6rem; line-height: 1.25; font-weight: 900; color: var(--c-navy); letter-spacing: -0.02em; }
    .app-hero-text { margin: 0.45rem 0 0; font-size: 0.92rem; line-height: 1.55; color: var(--c-muted); }

    /* 버튼: 주 버튼 = 청록 꽉 찬 버튼, 보조 버튼 = 흰 바탕 + 테두리 */
    [data-testid^="stBaseButton-primary"] {
        background: var(--c-teal) !important;
        border: 0 !important;
        color: #FFFFFF !important;
        border-radius: 14px !important;
        min-height: 3rem !important;
        font-weight: 700 !important;
        box-shadow: none !important;
    }
    [data-testid^="stBaseButton-primary"]:hover { background: var(--c-teal-dark) !important; }
    [data-testid^="stBaseButton-secondary"] {
        background: #FFFFFF !important;
        border: 1px solid var(--c-line-strong) !important;
        color: #374151 !important;
        border-radius: 14px !important;
        min-height: 2.9rem !important;
        font-weight: 700 !important;
        box-shadow: none !important;
    }
    [data-testid^="stBaseButton-secondary"]:hover {
        border-color: var(--c-teal) !important;
        color: var(--c-teal-dark) !important;
        background: #FFFFFF !important;
    }
    [data-testid^="stBaseButton"] p { font-weight: 700 !important; }

    /* 입력칸: 둥근 모서리 + 청록 포커스 */
    [data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div,
    [data-testid="stDateInput"] [data-baseweb="input"] {
        border-radius: 12px !important;
        border: 1px solid var(--c-line-strong) !important;
        background: #FFFFFF !important;
    }
    [data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within,
    [data-baseweb="select"] > div:focus-within {
        border-color: var(--c-teal) !important;
        box-shadow: 0 0 0 3px var(--c-teal-soft) !important;
    }
    [data-testid="stWidgetLabel"] p { font-weight: 700 !important; color: #374151 !important; font-size: 0.88rem !important; }

    /* 접는 상자(expander) = 흰 카드 */
    [data-testid="stExpander"] details {
        background: #FFFFFF !important;
        border: 1px solid var(--c-line) !important;
        border-radius: 16px !important;
    }
    [data-testid="stExpander"] summary { padding-top: 0.85rem !important; padding-bottom: 0.85rem !important; }
    [data-testid="stExpander"] summary p { font-weight: 700 !important; color: var(--c-ink) !important; }

    /* 사진 올리기 = 점선 카드 */
    [data-testid="stFileUploader"] { background: transparent !important; padding: 0 !important; }
    [data-testid="stFileUploaderDropzone"] {
        background: #FFFFFF !important;
        border: 1px dashed #9CA3AF !important;
        border-radius: 16px !important;
    }

    /* 알림 상자: 왼쪽 굵은 선 없이 부드러운 색 카드 */
    [data-testid="stAlertContainer"] { border-radius: 14px !important; border: 1px solid transparent !important; }
    [data-testid="stAlertContentInfo"] { color: var(--c-navy) !important; }
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentInfo"]) { background: var(--c-indigo-soft) !important; }
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) { background: var(--c-teal-soft) !important; }
    [data-testid="stAlertContentSuccess"] { color: #00564F !important; }
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) { background: var(--c-amber-soft) !important; border-color: var(--c-amber) !important; }
    [data-testid="stAlertContentWarning"] { color: var(--c-amber-ink) !important; }
    [data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) { background: var(--c-red-soft) !important; }
    [data-testid="stAlertContentError"] { color: var(--c-red-ink) !important; }

    /* 탭: 회색 트랙 위 흰 알약 (시안의 '말로 하기/글로 쓰기'와 같은 모양) */
    [data-testid="stTabs"] [role="tablist"] {
        background: var(--c-line);
        border-radius: 14px;
        padding: 4px;
        gap: 4px;
    }
    [data-testid="stTabs"] [role="tab"] {
        border-radius: 10px !important;
        padding: 0.45rem 0.8rem !important;
        min-height: 2.6rem;
        background: transparent;
    }
    [data-testid="stTabs"] [role="tab"] p { font-weight: 600 !important; color: var(--c-muted) !important; }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] { background: #FFFFFF !important; }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] p { color: var(--c-navy) !important; font-weight: 800 !important; }
    [data-baseweb="tab-highlight"], [data-baseweb="tab-border"] { display: none !important; }

    /* 숫자 카드(metric) */
    [data-testid="stMetric"] {
        background: #FFFFFF;
        border: 1px solid var(--c-line);
        border-radius: 16px;
        padding: 0.85rem 1rem;
    }
    [data-testid="stMetricValue"] { color: var(--c-ink) !important; font-weight: 900 !important; }

    /* 표 */
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid var(--c-line);
        border-radius: 14px;
        overflow: hidden;
    }

    /* 대화 말풍선 */
    [data-testid="stChatMessage"] {
        background: #FFFFFF !important;
        border: 1px solid var(--c-line) !important;
        border-radius: 16px !important;
        padding: 0.8rem 0.9rem !important;
    }
    [data-testid="stChatInput"] > div {
        border-radius: 16px !important;
        border: 1px solid var(--c-line-strong) !important;
        background: #FFFFFF !important;
    }

    /* 구분선은 옅게 */
    hr { border-color: var(--c-line) !important; }

    /* 기존 안내 카드(.guide-box)를 시안 카드로 */
    .guide-box {
        border: 1px solid var(--c-line) !important;
        border-radius: 18px !important;
        box-shadow: none !important;
    }
    .guide-title { color: var(--c-navy) !important; font-weight: 900 !important; }

    /* 개념 PASS 날짜 배너: 그라데이션 대신 단색 남색 카드 */
    .pass-date-banner {
        background: var(--c-navy) !important;
        box-shadow: none !important;
        border-radius: 16px !important;
    }

    /* PASS 스탬프판: 주황 강조 카드 톤 */
    .stamp-board {
        background: var(--c-amber-soft) !important;
        border: 1px solid var(--c-amber) !important;
        box-shadow: none !important;
        border-radius: 18px !important;
    }
    .stamp-board-title { color: var(--c-navy) !important; }
    .stamp-progress-track { background: #FDE7C4 !important; box-shadow: none !important; }
    .stamp-progress-fill { background: var(--c-amber) !important; }
    .stamp-motivation { color: var(--c-amber-ink) !important; }

    /* 하단 탭바: 선택된 탭 = 청록 */
    div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) { background-color: var(--c-teal-soft) !important; }
    div[data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) > div { color: var(--c-teal-dark) !important; }
    div[data-testid="stRadio"] [role="radiogroup"] label > div { color: #6B7280 !important; }

    /* 인용문(AI 답변의 >)도 카드 모양 */
    blockquote {
        border-left: 0 !important;
        border: 1px solid var(--c-line) !important;
        border-radius: 16px !important;
        box-shadow: none !important;
    }

    /* 버튼 아이콘(Material) 정렬·크기 */
    [data-testid^="stBaseButton"] [data-testid="stIconMaterial"] { font-size: 1.25rem !important; }
    [data-testid^="stBaseButton-primary"] { min-height: 3.4rem !important; border-radius: 16px !important; font-size: 1.02rem !important; }
    [data-testid^="stBaseButton-tertiary"] { color: var(--c-teal-dark) !important; font-weight: 700 !important; min-height: 2.75rem !important; padding-left: 0 !important; }
    [data-testid^="stBaseButton-tertiary"] p { font-weight: 700 !important; }

    /* 🃏 선택 카드 버튼 - key가 card_로 시작하는 버튼은 모두 시안의 단계 카드 모양.
       (key 끝이 _alt면 남색 아이콘, _amber면 주황 아이콘) */
    [class*="st-key-card_"] button {
        min-height: 4.6rem !important;
        padding: 0.85rem 1rem !important;
        border-radius: 16px !important;
        border: 1px solid var(--c-line) !important;
        background: #FFFFFF !important;
        justify-content: flex-start !important;
        text-align: left !important;
    }
    [class*="st-key-card_"] button:hover { border-color: var(--c-teal) !important; background: #FFFFFF !important; }
    [class*="st-key-card_"] button:disabled { opacity: 0.55 !important; }
    [class*="st-key-card_"] button > div {
        flex: 1 1 auto !important; width: 100% !important; margin: 0 !important;
        display: flex !important; justify-content: flex-start !important;
    }
    [class*="st-key-card_"] [data-testid="stMarkdownContainer"] { text-align: left !important; flex: 1 1 auto; }
    [class*="st-key-card_"] button > div > span {
        display: flex !important; align-items: center !important; gap: 0.85rem !important; width: 100%;
    }
    [class*="st-key-card_"] [data-testid="stIconMaterial"] {
        flex: none;
        width: 2.6rem; height: 2.6rem; border-radius: 50%;
        display: inline-flex !important; align-items: center; justify-content: center;
        background: var(--c-teal-soft); color: var(--c-teal-dark) !important; font-size: 1.35rem !important;
    }
    /* 아이콘을 감싼 칸이 16px로 고정돼 있어서 동그라미가 밖으로 삐져나오던 것 보정 */
    [class*="st-key-card_"] span:has(> [data-testid="stIconMaterial"]) {
        width: auto !important; height: auto !important; flex: none !important;
        margin-right: 0.65rem !important;
    }
    /* 카드 모양 팝오버(눌러서 펼치는 카드): 글자는 왼쪽 꽉, 펼침 화살표는 동그라미 없이 오른쪽 끝 */
    [class*="st-key-card_"] [data-testid="stPopoverButton"] > div > div:first-child { flex: 1 1 auto !important; display: flex !important; justify-content: flex-start !important; }
    [class*="st-key-card_"] [data-testid="stPopoverButton"] > div > div:first-child > span {
        display: flex !important; align-items: center !important; justify-content: flex-start !important; gap: 0.85rem !important; width: 100%;
    }
    [class*="st-key-card_"] [data-testid="stPopoverButton"] > div > div[aria-hidden="true"] [data-testid="stIconMaterial"] {
        background: transparent !important; width: auto !important; height: auto !important;
        color: var(--c-muted) !important; font-size: 1.25rem !important;
    }
    [class*="st-key-card_"][class*="_on"] button { border: 2px solid var(--c-teal) !important; background: var(--c-teal-soft) !important; }
    [class*="st-key-card_"][class*="_on"] [data-testid="stIconMaterial"] { background: #FFFFFF !important; }
    [class*="st-key-card_tmenu"] button { min-height: 4.2rem !important; }
    [class*="st-key-card_"][class*="_alt"] [data-testid="stIconMaterial"] { background: var(--c-indigo-soft); color: var(--c-navy) !important; }
    [class*="st-key-card_"][class*="_amber"] [data-testid="stIconMaterial"] { background: var(--c-amber-soft); color: var(--c-amber-ink) !important; }
    [class*="st-key-card_"] p {
        text-align: left !important; margin: 0 !important;
        font-size: 0.84rem !important; font-weight: 400 !important; color: var(--c-muted) !important; line-height: 1.5 !important;
    }
    [class*="st-key-card_"] p strong { font-size: 1rem !important; font-weight: 700 !important; color: var(--c-ink) !important; }

    /* 🗣️ 설명 미션 - 점수 카드 / 순서 맞추기 문장 버튼 */
    .explain-score { background: #FFFFFF; border: 1px solid var(--c-line); border-radius: 18px; padding: 1.1rem 1.2rem; margin: 0.3rem 0 0.9rem; text-align: center; }
    .explain-score.highlight { border-color: var(--c-teal); background: var(--c-teal-soft); }
    .explain-score-label { margin: 0; font-size: 0.85rem !important; font-weight: 600; color: var(--c-muted); }
    .explain-score-num { margin: 0.1rem 0 0; font-size: 2.6rem !important; font-weight: 900; color: var(--c-navy); line-height: 1.2; }
    .explain-score-num span { font-size: 1.3rem !important; font-weight: 700; color: var(--c-muted); }
    .explain-score-head { margin: 0.25rem 0 0; font-size: 1.05rem !important; font-weight: 700; color: var(--c-ink); }
    [class*="st-key-expool_"] button, [class*="st-key-exstack_"] button {
        justify-content: flex-start !important; text-align: left !important; min-height: 3rem !important;
        border-radius: 14px !important; padding: 0.6rem 0.9rem !important;
    }
    [class*="st-key-expool_"] button > div, [class*="st-key-exstack_"] button > div { width: 100% !important; justify-content: flex-start !important; }
    [class*="st-key-expool_"] [data-testid="stMarkdownContainer"], [class*="st-key-exstack_"] [data-testid="stMarkdownContainer"] { text-align: left !important; width: 100%; }
    [class*="st-key-expool_"] button p, [class*="st-key-exstack_"] button p { text-align: left !important; font-weight: 500 !important; font-size: 0.95rem !important; }
    [class*="st-key-exstack_"] button { background: var(--c-teal-soft) !important; border-color: var(--c-teal) !important; }
    [class*="st-key-exstack_"] button p { color: var(--c-teal-dark) !important; font-weight: 700 !important; }
    [class*="st-key-expool_"] button { border-style: dashed !important; }

    /* 로그인 유지용 보이지 않는 저장소 칸이 자리를 차지하지 않게 */
    [class*="st-key-proov_session_store"] { position: absolute !important; width: 0 !important; height: 0 !important; overflow: hidden !important; margin: 0 !important; }

    /* 화면 제목 (render_page_header) - 아이콘 동그라미 + 제목 + 한 줄 설명 */
    .page-head { display: flex; align-items: center; gap: 0.85rem; margin: 0.2rem 0 1rem; }
    .page-head-icon, .info-card-icon {
        flex: none; width: 2.9rem; height: 2.9rem; border-radius: 50%;
        display: inline-flex; align-items: center; justify-content: center;
        font-family: "Material Symbols Rounded" !important; font-size: 1.5rem; font-weight: 400 !important; line-height: 1;
        font-feature-settings: "liga"; -webkit-font-feature-settings: "liga"; letter-spacing: normal; text-transform: none;
        background: var(--c-teal-soft); color: var(--c-teal-dark);
    }
    .page-head-icon.alt, .info-card-icon.alt { background: var(--c-indigo-soft); color: var(--c-navy); }
    .page-head-icon.amber, .info-card-icon.amber { background: var(--c-amber-soft); color: var(--c-amber-ink); }
    .page-head-title { margin: 0; font-size: 1.3rem; font-weight: 900; color: var(--c-navy); letter-spacing: -0.02em; line-height: 1.3; }
    .page-head-sub { margin: 0.15rem 0 0; font-size: 0.86rem; color: var(--c-muted); line-height: 1.5; }

    /* 정보 카드 (render_info_card) - 오늘의 미션 등 */
    .info-card {
        display: flex; align-items: center; gap: 0.85rem;
        background: #FFFFFF; border: 1px solid var(--c-line); border-radius: 16px;
        padding: 0.9rem 1rem; margin: 0.4rem 0 0.9rem;
    }
    .info-card.highlight { border-color: var(--c-teal); background: var(--c-teal-soft); }
    .info-card.highlight .info-card-icon { background: #FFFFFF; }
    .info-card-label { margin: 0; font-size: 0.8rem; font-weight: 600; color: var(--c-muted); }
    .info-card-value { margin: 0.1rem 0 0; font-size: 1.02rem; font-weight: 800; color: var(--c-ink); line-height: 1.45; }
    .info-card-text { margin: 0.1rem 0 0; font-size: 0.86rem; color: var(--c-muted); line-height: 1.5; }
    </style>
    """,
        unsafe_allow_html=True,
    )



def render_page_header(icon, title, subtitle="", tone=""):
    """화면 맨 위 제목: Material 아이콘 동그라미 + 굵은 제목 + 한 줄 설명.

    icon은 Material Symbols 이름(예: "search", "help", "workspace_premium").
    tone은 ""(청록) / "alt"(남색) / "amber"(주황).
    """
    sub = f'<p class="page-head-sub">{html.escape(subtitle)}</p>' if subtitle else ""
    st.markdown(
        f'<div class="page-head"><span class="page-head-icon {tone}">{icon}</span>'
        f'<div><p class="page-head-title">{html.escape(title)}</p>{sub}</div></div>',
        unsafe_allow_html=True,
    )


def render_info_card(icon, label, value="", text="", tone="", highlight=False):
    """아이콘 + 작은 라벨 + 굵은 값(+설명)으로 된 정보 카드. (오늘의 미션 등)"""
    value_html = f'<p class="info-card-value">{html.escape(value)}</p>' if value else ""
    text_html = f'<p class="info-card-text">{html.escape(text)}</p>' if text else ""
    st.markdown(
        f'<div class="info-card{" highlight" if highlight else ""}">'
        f'<span class="info-card-icon {tone}">{icon}</span>'
        f'<div><p class="info-card-label">{html.escape(label)}</p>{value_html}{text_html}</div></div>',
        unsafe_allow_html=True,
    )


NO_BOOK_LABEL = "교재 없음 (그냥 사진만)"


def render_optional_book_picker(key_prefix, book_titles, with_code=True):
    """교재·문제 번호는 '알면 적는' 선택 칸. 접혀 있고, 기본값은 교재 없음.

    교재를 고르면 선생님 자체 해설 DB와 대조해서 더 정확하게 첨삭한다.
    돌려주는 값: (book_title 또는 "", problem_code 또는 "")
    """
    with st.expander("교재·문제 번호 적기 (선택 · 알면 더 정확해요)"):
        options = [NO_BOOK_LABEL] + [t for t in book_titles if t]
        book = st.selectbox("교재", options, key=f"{key_prefix}_book_title")
        code = ""
        if with_code:
            code = st.text_input("문제 번호", value="", placeholder="예: 0353", key=f"{key_prefix}_problem_code")
    return ("" if book == NO_BOOK_LABEL else book), code.strip()

def get_response_text(response):
    text_parts = []
    for block in response.content:
        if hasattr(block, "text"):
            text_parts.append(block.text)
    full_text = "\n".join(text_parts)
    cleaned = re.sub(r"<thinking>.*?</thinking>", "", full_text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<thinking>.*$", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def show_friendly_error(exc, friendly_message="😥 일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요."):
    """예외가 나면 학생/선생님 화면에는 친절한 한 줄만 보여주고, 기술적인 원문은 접어서
    필요할 때만(디버깅 등) 펼쳐 보게 한다. raw 예외 문자열을 화면에 그대로 띄우지 않는다."""
    st.error(friendly_message)
    with st.expander("기술적인 오류 내용 보기"):
        st.code(str(exc))


def is_safe_matplotlib_code(code_str):
    """모델이 생성한 도형 코드를 exec 하기 전 AST 화이트리스트로 검증한다.

    - import 문 금지 (필요한 모듈은 이미 스코프에 제공됨)
    - 밑줄(_)로 시작하는 모든 속성 접근 금지 (__getattribute__/__class__ 등 우회 차단)
    - 던더 이름 금지, 파일/OS/네트워크 관련 속성 금지
    - 허용된 내장 함수 외의 이름 호출 금지 (getattr/eval/exec/open 등 차단)
    - 500만 초과 숫자 상수·지수 8 초과 금지 (메모리 폭탄 방지)
    """
    try:
        tree = ast.parse(code_str)
    except Exception:
        return False

    allowed_call_names = {
        "range", "len", "enumerate", "zip", "min", "max", "abs", "sum", "round",
        "list", "tuple", "dict", "set", "float", "int", "str", "bool",
        "sorted", "reversed", "map", "filter",
    }
    denied_attrs = {
        "secrets", "environ", "system", "popen", "getenv", "putenv", "savefig",
        "communicate", "check_output", "check_call", "run", "Popen",
        "read", "write", "open", "remove", "unlink", "rename",
        "load", "loads", "connect", "urlopen", "request",
    }

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return False
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in denied_attrs:
                return False
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            return False
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in allowed_call_names:
                return False
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            if abs(node.value) > 5_000_000:
                return False
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            rhs = node.right
            if isinstance(rhs, ast.Constant) and isinstance(rhs.value, (int, float)) and rhs.value > 8:
                return False
    return True


import streamlit.components.v1 as components


def render_jsxgraph(js_code):
    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <link rel="stylesheet" type="text/css" href="https://cdn.jsdelivr.net/npm/jsxgraph/distrib/jsxgraph.css" />
        <script type="text/javascript" src="https://cdn.jsdelivr.net/npm/jsxgraph/distrib/jsxgraphcore.js"></script>
        <style>
            body {{ margin: 0; padding: 0; background-color: #f8fafc; }}
            #jxgbox {{ width: 100%; max-width: 360px; height: 300px; margin: 10px auto; border-radius: 12px; border: 2px solid #3A449A; background-color: #ffffff; }}
        </style>
    </head>
    <body>
        <div id="jxgbox" class="jxgbox"></div>
        <script type="text/javascript">
            var board = JXG.JSXGraph.initBoard('jxgbox', {{
                boundingbox: [-7, 7, 7, -7],
                axis: true,
                showCopyright: false,
                showNavigation: false,
                keepaspectratio: true
            }});
            try {{
                {js_code}
            }} catch(e) {{
                console.log(e);
            }}
        </script>
    </body>
    </html>
    """
    components.html(html_content, height=325)


def render_handwritten_note(markdown_text):
    """AI 답변을 '아이패드 판서 노트' 감성 박스(.handwritten-note)로 감싸서 렌더링한다.

    여는 태그와 닫는 태그를 반드시 같은 st.markdown() 호출 안에 넣어야 한다 - 서로 다른
    호출로 나누면 각 호출이 독립된 DOM 블록이 되어 하나의 박스로 묶이지 않는다.
    태그 바로 안쪽에 빈 줄을 둬야 내부 텍스트가 LaTeX 수식을 포함해 마크다운으로 정상 처리된다.
    """
    # [[ ]]로 감싼 문장 = 학생이 틀린/막힌 지점 → 진한 빨간 굵은 글씨
    markdown_text = re.sub(r"\[\[(.+?)\]\]", r'<span class="wrong-red">\1</span>', markdown_text)
    st.markdown(f'<div class="handwritten-note">\n\n{markdown_text}\n\n</div>', unsafe_allow_html=True)


def render_assistant_content(content):
    # JS 코드 블록(```javascript 또는 ```js) 감지 및 JSXGraph 렌더링
    pattern = r"```(?:javascript|js)\s*(.*?)\s*```"
    parts = re.split(pattern, content, flags=re.DOTALL | re.IGNORECASE)

    for i, part in enumerate(parts):
        if i % 2 == 0:
            if part.strip():
                render_handwritten_note(part)
        else:
            js_code = part.strip()
            render_jsxgraph(js_code)


def _render_clinic_message(msg):
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant":
            if msg.get("marked"):  # 🖍️ 빨간 펜 첨삭 사진
                st.image(msg["marked"], use_container_width=True)
            render_assistant_content(msg["content"])
        elif msg.get("images"):
            for img in msg["images"]:
                st.image(img["bytes"], width=320)
            if msg["content"]:
                st.caption(msg["content"])
        else:
            st.markdown(msg["content"])

def _login_state():
    """카카오 로그인 후 돌아올 정보: 보고 있던 탭 + (학원 링크로 왔다면) 학원 코드."""
    mode = st.session_state.selected_mode
    code = st.session_state.get("brand_academy_code")
    return f"{mode}|{code}" if code else mode


def render_login_required_gate(feature_label):
    """로그인 전 상태에서 각 탭 내부에 뜨는 안내.

    카카오 로그인만 끝나면 과목/학년을 묻지 않고 바로 기능을 쓸 수 있다(콴다 스타일) -
    로그인 자체를 가로막는 별도의 '학년 선택' 단계는 없다. 탭 3개가 동시에 이 함수를
    호출할 수 있지만, 이 함수 자체는 더 이상 탭별로 분기할 위젯이 없다.
    """
    if st.session_state.kakao_login_error:
        st.error(st.session_state.kakao_login_error)
        if st.session_state.get("kakao_login_error_detail"):
            with st.expander("기술적인 오류 내용 보기"):
                st.code(st.session_state.kakao_login_error_detail)
        st.session_state.kakao_login_error = None
        st.session_state.kakao_login_error_detail = None

    st.markdown(
        f"""
        <div class="guide-box" style="text-align:center;">
            <div class="guide-title">🔒 로그인하고 같이 시작해볼까?</div>
            <div class="guide-item"><b>{feature_label}</b>은 로그인하면 바로 쓸 수 있어. 카카오로 편하게 로그인해줘 😊</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if KAKAO_CLIENT_ID:
        st.markdown(
            f'<a href="{get_kakao_login_url(state=_login_state())}" class="kakao-login-btn">'
            f'<span class="kakao-login-btn-icon">💬</span>카카오 로그인</a>',
            unsafe_allow_html=True,
        )
    else:
        st.warning("카카오 로그인이 아직 설정되지 않았습니다. 선생님에게 문의해 주세요.")
    # 🔎 로그인 유지 확인 표시 (로그인이 자꾸 풀릴 때 원인 찾기용)
    _diag = st.session_state.get("_remember_diag")
    st.caption(f"로그인 유지 확인: {_diag}" if _diag else "로그인 유지 확인: 브라우저 저장소를 읽는 중")
