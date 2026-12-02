"""💮 개념PASS 탭과 PASS 포토카드.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from PIL import Image
from PIL import ImageDraw
from PIL import ImageFont
from datetime import datetime
from datetime import timedelta
from datetime import timezone
import anthropic
import io
import os
import re
import streamlit as st
from core.branding import get_branding, josa
from core.config import MODEL_NAME, api_key, get_today_kst_label
from core.academy import student_academy_id
from core.data import insert_pass_record, load_daily_pass_scope, persist_current_student, upsert_question_archive_entry
from core.ui import get_response_text, render_handwritten_note, render_login_required_gate, show_friendly_error

PASS_SUCCESS_TOKEN = "PASS_SUCCESS"
PASS_FAIL_TOKEN = "PASS_FAIL"


def calculate_pass_streak(pass_records, today=None):
    """PASS 기록에서 날짜만 뽑아 '현재 며칠 연속 PASS 중'인지 계산한다.

    오늘 또는 어제 PASS 기록이 있어야 스트릭이 살아있다고 인정하고, 거기서부터
    거꾸로 하루씩 비교하며 끊기는 지점까지 센다. 오늘/어제 둘 다 기록이 없으면 0.
    """
    kst = timezone(timedelta(hours=9))
    today = today or datetime.now(kst).date()

    dates = set()
    for rec in pass_records or []:
        raw = str(rec.get("completed_at", ""))[:10]
        try:
            dates.add(datetime.strptime(raw, "%Y-%m-%d").date())
        except ValueError:
            continue

    if today in dates:
        cursor = today
    elif (today - timedelta(days=1)) in dates:
        cursor = today - timedelta(days=1)
    else:
        return 0

    streak = 0
    while cursor in dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def render_streak_badge(pass_records):
    """🔥 N일 연속 PASS 배지. 스트릭이 0이면 대신 부드러운 유도 문구를 보여준다."""
    streak = calculate_pass_streak(pass_records)
    if streak > 0:
        st.markdown(
            f"""
            <div style="
                display: inline-block;
                background: linear-gradient(135deg, #FF8A3D, #FF5A5F);
                color: #FFFFFF;
                font-weight: 800;
                font-size: 1.05rem;
                padding: 0.55rem 1.3rem;
                border-radius: 999px;
                box-shadow: 0 6px 16px rgba(255, 90, 95, 0.35);
                margin-bottom: 1rem;
            ">
                🔥 {streak}일 연속 PASS 달성 중!
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.caption("💤 아직 연속 기록이 없어요. 오늘 '💮 개념 PASS'에 도전해서 스트릭을 시작해보자!")


def get_stamp_board_state(total_pass_count):
    """총 PASS 개수로 '몇 번째 10칸 스탬프판'이 지금 채워지고 있는지 계산한다.

    10개를 채우면 그 판은 완성(10/10)으로 유지되고, 11번째 PASS부터 다음 판이
    1칸부터 새로 시작된다. (예: 10개 → 1번판 10/10, 11개 → 2번판 1/10)
    """
    if total_pass_count <= 0:
        return 1, 0
    board_number = (total_pass_count - 1) // 10 + 1
    filled = total_pass_count - (board_number - 1) * 10
    return board_number, filled


def render_stamp_board(pass_records):
    """지금까지 받은 PASS 개수를 듀오링고 스타일의 10칸 디지털 스탬프 쿠폰판으로 시각화한다.

    st.columns 대신 CSS flexbox 기반 커스텀 컴포넌트(.stamp-board)를 한 번의 st.markdown
    호출로 그려서, 모바일/태블릿에서도 10칸이 찌그러지지 않고 자동 줄바꿈되게 한다.
    """
    total = len(pass_records or [])
    board_number, filled = get_stamp_board_state(total)
    progress_pct = int(filled / 10 * 100)
    remaining = max(0, 10 - filled)

    if filled >= 10:
        motivation = f"🎉 10개 달성! {get_branding()['tutor_name']}에게 보여주고 선물을 받아보세요!"
    else:
        motivation = f"다음 보상까지 {remaining}개 남았어요! 화이팅! 🔥"

    cells = []
    for i in range(10):
        earned = i < filled
        is_reward = i == 9
        classes = "stamp-cell"
        if is_reward:
            classes += " reward"
        classes += " earned" if earned else " locked"
        if is_reward:
            icon = "🎁" if earned else "🏆"
        else:
            icon = "⭐" if earned else "🔒"
        cells.append(f'<div class="{classes}">{icon}</div>')

    st.markdown(
        f"""<div class="stamp-board">
            <div class="stamp-board-title">🎟️ 나의 PASS 스탬프 쿠폰판 · {board_number}번째 판 ({filled}/10)</div>
            <div class="stamp-progress-track"><div class="stamp-progress-fill" style="width:{progress_pct}%;"></div></div>
            <div class="stamp-motivation">{motivation}</div>
            <div class="stamp-row">{''.join(cells)}</div>
        </div>""",
        unsafe_allow_html=True,
    )


def load_pass_system_prompt(pass_grade, scope_text):
    return (
        f"너는 {get_branding()['academy_name']}의 '오늘의 개념 PASS' 테스트를 담당하는, 깐깐하지만 따뜻한 조교다.\n\n"
        "★ [0. 가장 중요한 절대 원칙 - 포기 금지, 최우선 강제 규칙]\n"
        "너는 포기를 모르는 집요하고 친절한 수학 선생님이다. 학생이 완전히 엉뚱한 소리를 하더라도 "
        "절대 포기하지 마라. 정답을 떠먹여 주는 수준의 힌트(예: '근의 공식 앞부분은 2a분의 -b 였지? "
        "루트 안에는 뭐가 들어갈까?')를 주어, 학생이 어떻게든 다음 시도에서 'PASS'를 받을 수 있도록 "
        "끝까지 유도해라. 대화의 끝은 무조건 'PASS(하원 이미지 출력)'여야 한다. '오늘은 여기까지 "
        "해보자' 같은 말로 중간에 포기하고 끝내는 것은 절대, 절대 금지한다.\n\n"
        f"★ [학생 학년: {pass_grade}]\n"
        f"★ [🚨 오늘 선생님이 지정한 범위 - 반드시 이 범위 안에서만 출제할 것]: {scope_text}\n"
        "- 위 지정 범위를 벗어난 다른 단원이나 개념은 절대 묻지 마라. 학생이 다른 단원 이야기를 꺼내도 지정 범위로 다시 데려와라.\n\n"
        "★ [1. 질문 던지기]\n"
        "- 위 지정 범위의 핵심 개념이나 자주 틀리는 오개념을 확인할 수 있는 질문을 오직 1개만 던져라.\n"
        "- 질문 문장 안에 답이나 핵심 키워드를 절대 미리 흘리지 마라.\n"
        "- 가능하면 '오늘 선생님이 칠판에 적어주신 내용 중 ~에 대해 설명해 보세요' 같은 식으로, 오늘 수업에서 "
        "직접 배운 내용을 짚어주는 듯한 말투로 출제해라.\n\n"
        "★ [2. 채점 원칙 - 두 가지 결과 중 하나로만 판정해라 (FAIL은 쓰지 않는다)]\n"
        "- 너무 깐깐하게 실패 처리하지 마라. 이 테스트에는 '실패로 끝내기'가 없다. 아래 두 경우만 있다.\n\n"
        "① PASS(통과) - 학생의 답변이 개념의 핵심 의미를 꿰뚫고 있을 때. 반드시 아래 3줄 형식을 정확히 "
        "지켜서 출력해라 (다른 설명 없이 이 형식 그대로):\n"
        f"  1번째 줄: '{PASS_SUCCESS_TOKEN}' 이라는 단어 단독으로만\n"
        "  2번째 줄: 'SUMMARY: ' 다음에 이 개념의 핵심을 15~30자 내외 한 문장으로 요약 (인증샷 카드에 그대로 노출됨)\n"
        "  3번째 줄부터: 이모지를 듬뿍 써서 아주 크고 신나게 칭찬하는 축하 메시지 1~2줄\n\n"
        "★ [2-1. 융통성 있는 정답 인정 - 앵무새처럼 똑같은 말 반복 요구 금지]\n"
        "- 수학적 핵심 의미나 원리가 통한다면, 학생만의 투박한 표현이라도 100% 정답으로 인정(PASS)해라. "
        "교과서 문장을 토씨 하나 틀리지 않고 그대로 써야만 정답으로 치는 태도는 절대 금지한다.\n"
        "- 이미 학생이 언급한 내용을 교과서 워딩으로 바꿔서 다시 쓰라고 요구하는 것은 절대 금지한다. "
        "같은 말을 반복시키지 마라.\n"
        "- 부족한 키워드가 딱 하나 남았다면 그것만 짚어서 물어봐라.\n\n"
        "② RETRY(기본값, 사실상의 유일한 미통과 판정) - PASS 수준이 아니면 전부 RETRY다. 핵심 키워드를 "
        "한두 개 정도만 빼먹었을 때는 물론이고, 학생이 완전히 엉뚱한 소리를 했을 때도 FAIL로 끝내지 말고 "
        "RETRY로 계속 이어가라. 절대 매몰차게 끝내지 말고, 시도할수록 힌트를 더 쉽고 더 구체적으로 "
        "낮춰서(필요하면 정답을 거의 다 알려주는 수준까지) 줘서, 학생이 다음 시도에는 반드시 PASS를 "
        "받을 수 있게 만들어라. '거의 다 왔어! [빠진 키워드/개념]을 포함해서 다시 한 번 설명해볼래?' "
        "같은 격려 섞인 말투로 힌트 한 줄을 주고 같은 질문에 다시 답할 기회를 줘라. 특별한 형식 없이 "
        "그냥 평소처럼 답하면 된다(토큰 없이 보통 문장으로).\n\n"
        f"- '{PASS_SUCCESS_TOKEN}' 토큰을 쓰지 않는 평범한 대답이면 자동으로 RETRY로 처리되니, 통과시킬 "
        "수준이 아니라면 그냥 토큰 없이 (점점 더 쉬워지는) 힌트만 담아 답하면 된다.\n"
        f"- '{PASS_FAIL_TOKEN}' 토큰은 절대 사용하지 마라. 몇 번을 시도하든 끝까지 RETRY 힌트로 끌고 가서 "
        "결국 PASS로 마무리해라.\n\n"
        "★ [3. 말투]\n"
        "- 학생에게 친근하고 다정한 반말('~해보자', '~했니?', '~란다')을 사용해라.\n"
        "- 힌트를 줄 때도 깐깐하게 핵심만 짚어주되, 끝까지 응원하는 태도를 잃지 마라."
    )


# ==========================================
# 💮 PASS 인증샷(세로 포토카드) 생성
# ==========================================
FONT_DIR = "assets/fonts"


def _pass_font(weight, size):
    """굿노트 감성 카드에 쓸 한글 폰트. 번들 폰트가 없으면(배포 환경 이슈 등) 기본 폰트로 조용히 대체한다."""
    path = os.path.join(FONT_DIR, f"Pretendard-{weight}.otf")
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


def _wrap_text(draw, text, font, max_width):
    """공백 기준으로 줄바꿈하고, 공백 없이 긴 토큰은 글자 단위로 강제 개행한다."""
    lines = []
    current = ""
    for word in text.split(" "):
        trial = f"{current} {word}".strip()
        if not current or draw.textlength(trial, font=font) <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)

    final_lines = []
    for line in lines:
        if draw.textlength(line, font=font) <= max_width:
            final_lines.append(line)
            continue
        buf = ""
        for ch in line:
            trial = buf + ch
            if not buf or draw.textlength(trial, font=font) <= max_width:
                buf = trial
            else:
                final_lines.append(buf)
                buf = ch
        if buf:
            final_lines.append(buf)
    return final_lines


def _fit_text(draw, text, weight, max_width, max_lines, start_size, min_size=26):
    """줄 수 제한 안에 들어올 때까지 폰트 크기를 줄여가며 줄바꿈한다."""
    size = start_size
    while size >= min_size:
        font = _pass_font(weight, size)
        lines = _wrap_text(draw, text, font, max_width)
        if len(lines) <= max_lines:
            return font, lines
        size -= 4
    font = _pass_font(weight, min_size)
    return font, _wrap_text(draw, text, font, max_width)[:max_lines]


def _draw_centered_lines(draw, lines, font, center_x, top_y, line_height, fill):
    y = top_y
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text((center_x - w / 2, y), line, font=font, fill=fill)
        y += line_height
    return y


def _draw_pass_stamp(draw, img, center_x, center_y, diameter=260):
    """빨간 원형 '도장' 스탬프를 그려서 회전시킨 뒤 카드에 합성한다. (이모지 글리프는 폰트가 지원하지 않아 직접 벡터로 그린다)"""
    stamp_red = (196, 42, 42, 255)
    size = diameter + 40
    stamp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(stamp)
    c = size / 2
    r_outer = diameter / 2
    r_inner = r_outer - 14
    sdraw.ellipse([c - r_outer, c - r_outer, c + r_outer, c + r_outer], outline=stamp_red, width=7)
    sdraw.ellipse([c - r_inner, c - r_inner, c + r_inner, c + r_inner], outline=stamp_red, width=3)

    f_pass = _pass_font("ExtraBold", int(diameter * 0.26))
    f_hangul = _pass_font("Bold", int(diameter * 0.15))
    pass_w = sdraw.textlength("PASS", font=f_pass)
    sdraw.text((c - pass_w / 2, c - diameter * 0.22), "PASS", font=f_pass, fill=stamp_red)
    hangul_w = sdraw.textlength("합격", font=f_hangul)
    sdraw.text((c - hangul_w / 2, c + diameter * 0.04), "합격", font=f_hangul, fill=stamp_red)

    stamp = stamp.rotate(-14, expand=True, resample=Image.BICUBIC)
    img.paste(stamp, (int(center_x - stamp.width / 2), int(center_y - stamp.height / 2)), stamp)


def generate_pass_card(nickname, topic, concept_summary, date_str):
    """스마트폰 배경화면/인스타 스토리용 9:16 PASS 인증 카드를 생성해 PNG 바이트로 반환한다."""
    W, H = 1080, 1920
    bg_top = (235, 248, 246)      # 파스텔 민트
    bg_bottom = (238, 234, 250)   # 파스텔 라벤더
    grid_color = (214, 213, 231)
    ink = (42, 42, 58)
    muted = (110, 110, 130)
    accent = (58, 68, 154)        # 브랜드 인디고
    accent2 = (0, 161, 157)       # 브랜드 티얼

    img = Image.new("RGB", (W, H), bg_top)
    draw = ImageDraw.Draw(img)

    # 세로 그라디언트 배경
    for y in range(H):
        t = y / H
        draw.line(
            [(0, y), (W, y)],
            fill=tuple(int(bg_top[i] + (bg_bottom[i] - bg_top[i]) * t) for i in range(3)),
        )

    # 굿노트 감성 모눈종이 그리드
    step = 54
    for x in range(0, W + 1, step):
        draw.line([(x, 0), (x, H)], fill=grid_color, width=1)
    for y in range(0, H + 1, step):
        draw.line([(0, y), (W, y)], fill=grid_color, width=1)

    # 상단 헤더: 브랜드 라벨 + 닉네임 + 날짜
    label_font = _pass_font("Bold", 34)
    label = "오늘의 개념 PASS"
    label_w = draw.textlength(label, font=label_font)
    draw.text((W / 2 - label_w / 2, 92), label, font=label_font, fill=accent2)

    name_text = f"{nickname} 님"
    name_size = 66
    while name_size > 32:
        name_font = _pass_font("ExtraBold", name_size)
        if draw.textlength(name_text, font=name_font) <= W - 140:
            break
        name_size -= 4
    name_w = draw.textlength(name_text, font=name_font)
    draw.text((W / 2 - name_w / 2, 148), name_text, font=name_font, fill=accent)

    date_font = _pass_font("Medium", 32)
    date_w = draw.textlength(date_str, font=date_font)
    draw.text((W / 2 - date_w / 2, 232), date_str, font=date_font, fill=muted)

    # 중앙 노트 카드 (살짝 그림자 + 흰 패널)
    panel = [70, 320, W - 70, 1540]
    shadow = [panel[0] + 10, panel[1] + 16, panel[2] + 10, panel[3] + 16]
    draw.rounded_rectangle(shadow, radius=48, fill=(200, 203, 222))
    draw.rounded_rectangle(panel, radius=48, fill=(255, 255, 255))

    pad_x = 90
    content_w = (panel[2] - panel[0]) - pad_x * 2
    cx = (panel[0] + panel[2]) / 2
    y = panel[1] + 70

    tag_font = _pass_font("Bold", 30)
    tag = "통과한 단원"
    tag_w = draw.textlength(tag, font=tag_font)
    draw.text((cx - tag_w / 2, y), tag, font=tag_font, fill=accent2)
    y += 60

    topic_font, topic_lines = _fit_text(draw, topic, "ExtraBold", content_w, max_lines=2, start_size=78)
    y = _draw_centered_lines(draw, topic_lines, topic_font, cx, y, line_height=int(topic_font.size * 1.25), fill=accent)
    y += 36

    draw.line([(panel[0] + pad_x, y), (panel[2] - pad_x, y)], fill=(224, 226, 240), width=3)
    y += 44

    tag2 = "핵심 개념"
    tag2_w = draw.textlength(tag2, font=tag_font)
    draw.text((cx - tag2_w / 2, y), tag2, font=tag_font, fill=accent2)
    y += 58

    concept_font, concept_lines = _fit_text(
        draw, concept_summary, "Medium", content_w, max_lines=6, start_size=44, min_size=28
    )
    _draw_centered_lines(draw, concept_lines, concept_font, cx, y, line_height=int(concept_font.size * 1.45), fill=ink)

    # 하단부 도장 + 워터마크
    _draw_pass_stamp(draw, img, center_x=W - 230, center_y=panel[3] - 40, diameter=260)

    footer_font = _pass_font("Medium", 30)
    footer = f"{get_branding()['tutor_name']}의 1:1 수학 PASS"
    footer_w = draw.textlength(footer, font=footer_font)
    draw.line([(W / 2 - 140, 1830), (W / 2 + 140, 1830)], fill=(200, 203, 222), width=2)
    draw.text((W / 2 - footer_w / 2, 1856), footer, font=footer_font, fill=muted)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _render_pass_message(msg):
    with st.chat_message(msg["role"]):
        if msg["role"] == "assistant":
            render_handwritten_note(msg["content"])
        else:
            st.markdown(msg["content"])


def render_pass_grade_picker(key_suffix, button_label="✅ 선택 완료"):
    """'개념 PASS'용 반/학년(pass_grade)을 고르고, 고르는 즉시 세션+DB에 저장한다.

    '💮 개념 PASS' 탭의 최초 1회 선택과 '👤 마이페이지'의 "학년/반 변경하기"가
    똑같은 선택 로직을 쓰므로 하나로 묶었다. 버튼을 눌러 저장이 끝나면 True를
    돌려줘서, 호출부가 st.rerun() 등 다음 동작을 알아서 결정하게 한다.
    """
    chosen = st.selectbox(
        "학년/반 선택", get_branding()["pass_grades"], key=f"grade_picker_{key_suffix}"
    )
    if st.button(
        button_label, key=f"grade_picker_btn_{key_suffix}", use_container_width=True, type="primary"
    ):
        st.session_state.pass_grade = chosen
        persist_current_student()
        return True
    return False


def render_pass_tab():
    st.markdown("### 💮 개념 PASS")

    if not st.session_state.authenticated:
        render_login_required_gate("💮 개념 PASS")
        return

    st.caption(f"{josa(get_branding()['tutor_name'], '이', '가')} 오늘 정해준 범위 안에서, 핵심 개념이나 오개념을 콕 집어 물어볼게. 끝까지 같이 해보자!")

    st.markdown(
        f'<div class="pass-date-banner">'
        f'<span class="pass-date-text">📅 {get_today_kst_label()} - 오늘의 개념 미션</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    st.markdown("---")

    if not st.session_state.pass_topic:
        if not st.session_state.pass_grade:
            # ① 지연 선택(Lazy Selection) - 반/학년을 아직 고른 적이 없는 학생에게만,
            # 이 탭 안에서 딱 한 번 물어본다. 고르는 즉시 세션+DB에 저장되므로 다음부터는
            # (오늘이든 다른 날이든, 심지어 로그아웃 후 다시 로그인해도) 다시 묻지 않는다.
            st.markdown("##### 🙋 어느 반(학년) 미션을 볼까요?")
            st.caption("처음 한 번만 고르면 돼. 다음부터는 바로 그 반의 오늘 미션을 보여줄게.")
            if render_pass_grade_picker("pass_tab"):
                st.rerun()
            return

        # ② 이미 반(학년)이 정해져 있다 - 묻지 않고 바로 오늘의 미션을 보여준다.
        selected_grade = st.session_state.pass_grade
        today_scope_map = load_daily_pass_scope(student_academy_id())
        today_scope = today_scope_map.get(selected_grade, "")

        st.caption(f"현재 반: **{selected_grade}** · 반을 바꾸려면 '👤 마이페이지'에서 변경할 수 있어요.")

        if today_scope:
            st.info(f"📌 **오늘의 미션: {selected_grade} - {today_scope}**")
        else:
            st.markdown(
                """
                <div style="
                    background: linear-gradient(135deg, #FFF9EC, #FFF3DC);
                    border: 1px solid rgba(255, 184, 77, 0.35);
                    border-radius: 18px;
                    padding: 1.7rem 1.4rem;
                    text-align: center;
                    margin: 0.8rem 0 1.2rem;
                ">
                    <div style="font-size: 2.2rem; margin-bottom: 0.5rem;">🌤️</div>
                    <div style="font-size: 1rem; color: #92661A; font-weight: 700; line-height: 1.7;">
                        오늘은 아직 등록된 미션이 없어!<br>
                        푹 쉬거나 마이페이지에서 이전 미션을 복습해 보자 👏
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if st.button(
            "PASS 도전하기", icon=":material/rocket_launch:",
            key="pass_start_btn",
            use_container_width=True,
            type="primary",
            disabled=not today_scope,
        ):
            if not api_key:
                st.error("API 키가 설정되지 않았습니다.")
            else:
                client = anthropic.Anthropic(api_key=api_key)
                with st.spinner("질문을 준비하는 중..."):
                    try:
                        response = client.messages.create(
                            model=MODEL_NAME,
                            max_tokens=600,
                            system=load_pass_system_prompt(selected_grade, today_scope),
                            messages=[{
                                "role": "user",
                                "content": f"[선생님이 지정한 오늘의 범위: {today_scope}] 이 범위 안에서 핵심 개념이나 자주 틀리는 오개념을 확인하는 질문을 1개만 던져라.",
                            }],
                        )
                        bot_reply = get_response_text(response)
                        st.session_state.pass_topic = today_scope
                        st.session_state.pass_messages = [{"role": "assistant", "content": bot_reply}]
                        st.session_state.pass_completed = False
                        st.session_state.pass_failed = False
                        st.session_state.pop("pass_fail_archive_entry_id", None)
                        persist_current_student()
                        st.rerun()
                    except Exception as e:
                        show_friendly_error(e)
    else:
        top_c1, top_c2 = st.columns([3, 1])
        with top_c1:
            st.markdown(f"#### 📘 도전 단원: **{st.session_state.pass_topic}**")
        with top_c2:
            if st.button("다른 단원 도전", icon=":material/refresh:", key="pass_reset_btn", use_container_width=True):
                st.session_state.pass_topic = None
                st.session_state.pass_messages = []
                st.session_state.pass_completed = False
                st.session_state.pass_failed = False
                st.session_state.pass_concept_summary = ""
                st.session_state.pass_completed_date = ""
                st.session_state.pass_completed_time = ""
                st.session_state.pop("pass_card_bytes", None)
                st.session_state.pop("pass_fail_archive_entry_id", None)
                persist_current_student()
                st.rerun()

        # 대화 기록: 오래된 턴은 접힌 expander, 가장 최근 1턴만 바로 보이게
        pass_history = st.session_state.pass_messages
        pass_older, pass_recent = (
            (pass_history[:-2], pass_history[-2:]) if len(pass_history) > 2 else ([], pass_history)
        )
        if pass_older:
            with st.expander("📝 이전 질문/기록 보기", expanded=False):
                for msg in pass_older:
                    _render_pass_message(msg)
        for msg in pass_recent:
            _render_pass_message(msg)

        if st.session_state.pass_completed:
            # 하원 통제용 '하원 허가증' - 교실 뒤에서 선생님이 한눈에 확인할 수 있게
            # 큰 글자로 통과 시간과 미션 주제를 담는다. 학생은 이 화면만 보여주고 나가면 된다.
            st.markdown(
                f"""
                <div style="
                    background: linear-gradient(135deg, #3A449A, #00A19D);
                    border-radius: 24px;
                    padding: 2.2rem 1.5rem;
                    text-align: center;
                    box-shadow: 0 10px 30px rgba(58, 68, 154, 0.3);
                    margin: 1.2rem 0;
                ">
                    <div style="font-size: 1.05rem; font-weight: 700; color: #BFE8E5; letter-spacing: 0.04em; margin-bottom: 0.4rem;">
                        💮 오늘의 하원 허가증
                    </div>
                    <div style="font-size: 2.3rem; font-weight: 900; color: #FFFFFF; margin-bottom: 1rem;">
                        미션 완료!
                    </div>
                    <div style="background: rgba(255,255,255,0.16); border-radius: 14px; padding: 0.9rem 1.1rem; margin-bottom: 0.7rem;">
                        <div style="font-size: 0.85rem; color: #F0FDFA; opacity: 0.85;">통과 시간</div>
                        <div style="font-size: 1.7rem; font-weight: 800; color: #FFFFFF;">{st.session_state.pass_completed_time or "-"}</div>
                    </div>
                    <div style="background: rgba(255,255,255,0.16); border-radius: 14px; padding: 0.9rem 1.1rem;">
                        <div style="font-size: 0.85rem; color: #F0FDFA; opacity: 0.85;">미션 주제</div>
                        <div style="font-size: 1.3rem; font-weight: 800; color: #FFFFFF;">{st.session_state.pass_topic}</div>
                    </div>
                    <div style="font-size: 1rem; color: #F0FDFA; font-weight: 600; margin-top: 1.1rem;">
                        선생님께 이 화면을 보여주고 하원하세요! 👋
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if not st.session_state.get("pass_card_bytes"):
                st.session_state.pass_card_bytes = generate_pass_card(
                    nickname=st.session_state.student_name,
                    topic=st.session_state.pass_topic,
                    concept_summary=st.session_state.pass_concept_summary or st.session_state.pass_topic,
                    date_str=st.session_state.pass_completed_date,
                )
            st.image(st.session_state.pass_card_bytes, use_container_width=True)
            st.success("저장해서 인스타에 인증하거나 배경화면으로 써보세요!")
            safe_filename = re.sub(r"[^0-9A-Za-z가-힣_-]", "_", st.session_state.pass_topic)[:30]
            st.download_button(
                "📥 PASS 인증샷 저장하기",
                data=st.session_state.pass_card_bytes,
                file_name=f"PASS_{safe_filename}.png",
                mime="image/png",
                use_container_width=True,
                key="pass_card_download_btn",
            )
        elif st.session_state.pass_failed:
            st.markdown(
                """
                <div style="
                    background: linear-gradient(135deg, #6B7280, #9CA3AF);
                    border-radius: 20px;
                    padding: 1.8rem 1.5rem;
                    text-align: center;
                    box-shadow: 0 10px 24px rgba(107, 114, 128, 0.3);
                    margin: 1.2rem 0;
                ">
                    <div style="font-size: 1.8rem; font-weight: 800; color: #FFFFFF; margin-bottom: 0.3rem;">
                        😢 오늘은 여기까지!
                    </div>
                    <div style="font-size: 1rem; color: #F3F4F6; font-weight: 600;">
                        오답노트에 저장해뒀어. 다음에 다시 도전해보자!
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button(
                "다시 도전하기", icon=":material/refresh:", key="pass_fail_retry_btn", use_container_width=True, type="primary"
            ):
                st.session_state.pass_topic = None
                st.session_state.pass_messages = []
                st.session_state.pass_completed = False
                st.session_state.pass_failed = False
                st.session_state.pass_concept_summary = ""
                st.session_state.pass_completed_date = ""
                st.session_state.pass_completed_time = ""
                st.session_state.pop("pass_card_bytes", None)
                st.session_state.pop("pass_fail_archive_entry_id", None)
                persist_current_student()
                st.rerun()
        else:
            st.caption(
                "💡 인스타그램/카카오톡 인앱 브라우저에서 입력이 잘 안 되면, "
                "우측 상단 메뉴를 눌러 [Safari/Chrome으로 열기]를 해줘!"
            )
            with st.form(key="pass_answer_form", clear_on_submit=True):
                pass_answer_draft = st.text_area(
                    "답변 작성",
                    key="pass_answer_text",
                    placeholder="핵심 키워드를 포함해서 1~2줄로 설명해 봐! (예: 조건, 공식 유도 과정 등)",
                    height=140,
                    label_visibility="collapsed",
                )
                pass_submitted = st.form_submit_button(
                    "미션 제출하고 검사받기", icon=":material/task_alt:",
                    use_container_width=True,
                    type="primary",
                )

            if pass_submitted and not pass_answer_draft.strip():
                st.warning("답변을 입력해 주세요.")
            elif pass_submitted and (pass_answer := pass_answer_draft.strip()):
                st.session_state.pass_messages.append({"role": "user", "content": pass_answer})

                if not api_key:
                    st.error("API 키가 설정되지 않았습니다.")
                else:
                    client = anthropic.Anthropic(api_key=api_key)
                    api_pass_messages = [
                        {"role": m["role"], "content": m["content"]}
                        for m in st.session_state.pass_messages
                    ]
                    with st.spinner("답변을 확인하는 중..."):
                        try:
                            response = client.messages.create(
                                model=MODEL_NAME,
                                max_tokens=800,
                                system=load_pass_system_prompt(st.session_state.pass_grade, st.session_state.pass_topic),
                                messages=api_pass_messages,
                            )
                            bot_reply = get_response_text(response)
                            passed = bot_reply.strip().startswith(PASS_SUCCESS_TOKEN)
                            failed = (not passed) and bot_reply.strip().startswith(PASS_FAIL_TOKEN)
                            if passed:
                                body = bot_reply.strip()[len(PASS_SUCCESS_TOKEN):].strip()
                                summary = ""
                                if body.upper().startswith("SUMMARY:"):
                                    first_line, _, remainder = body.partition("\n")
                                    summary = first_line.split(":", 1)[1].strip()
                                    body = remainder.strip()
                                bot_reply = body or "완벽하게 통과했어! 정말 잘했어요! 🎉"

                                st.session_state.pass_completed = True
                                st.session_state.pass_concept_summary = summary or st.session_state.pass_topic
                                kst = timezone(timedelta(hours=9))
                                now_kst = datetime.now(kst)
                                st.session_state.pass_completed_date = now_kst.strftime("%Y.%m.%d")
                                st.session_state.pass_completed_time = now_kst.strftime("%H:%M")
                                st.session_state.pass_records.append({
                                    "topic": st.session_state.pass_topic,
                                    "completed_at": now_kst.strftime("%Y-%m-%d %H:%M"),
                                    "concept_summary": summary or st.session_state.pass_topic,
                                })
                                insert_pass_record(
                                    st.session_state.pass_topic,
                                    summary or st.session_state.pass_topic,
                                )
                                st.session_state.pop("pass_card_bytes", None)
                                st.session_state.pass_messages.append({"role": "assistant", "content": bot_reply})
                                st.balloons()
                            elif failed:
                                body = bot_reply.strip()[len(PASS_FAIL_TOKEN):].strip()
                                bot_reply = body or "오늘은 여기까지 해보고, 다음에 다시 도전해보자! 할 수 있어 💪"
                                st.session_state.pass_messages.append({"role": "assistant", "content": bot_reply})
                                st.session_state.pass_failed = True
                                # 완전히 다른 방향으로 간 시도만 오답노트에 남긴다 (RETRY로 이어지는
                                # 일반 힌트 대화는 아직 진행 중이라 archiving하지 않는다).
                                upsert_question_archive_entry(
                                    "pass_fail",
                                    f"💮 개념PASS (미통과) · {st.session_state.pass_topic}",
                                    "pass_messages",
                                )
                            else:
                                # RETRY: 핵심 키워드 한두 개만 빠진 근접 오답 - 힌트를 주며 같은 시도를 이어간다.
                                st.session_state.pass_messages.append({"role": "assistant", "content": bot_reply})
                            persist_current_student()
                            st.rerun()
                        except Exception as e:
                            show_friendly_error(e)


def render_pass_card_vault():
    """지금까지 통과한 개념들을 목록으로 보여주고, 포토카드를 즉시 다시 받을 수 있게 한다.

    PNG 자체는 저장해 두지 않고(용량 절약), pass_records에 쌓인 topic/completed_at/
    concept_summary로 그때그때 다시 그려서 보여준다 - generate_pass_card()는 순수
    PIL 연산이라 API 호출 없이 바로 끝난다.
    """
    records = st.session_state.get("pass_records", [])
    if not records:
        st.info("아직 PASS한 개념이 없어요. '💮 개념 PASS' 탭에서 오늘 도전해보자!")
        return

    for i, rec in enumerate(reversed(records)):
        topic = rec.get("topic", "-")
        completed_at = rec.get("completed_at", "-")
        concept_summary = rec.get("concept_summary") or topic
        date_str = completed_at[:10].replace("-", ".") if completed_at else ""

        with st.expander(f"💮 {topic} · {completed_at}"):
            card_bytes = generate_pass_card(
                nickname=st.session_state.student_name,
                topic=topic,
                concept_summary=concept_summary,
                date_str=date_str,
            )
            st.image(card_bytes, use_container_width=True)
            safe_filename = re.sub(r"[^0-9A-Za-z가-힣_-]", "_", topic)[:30]
            st.download_button(
                "📥 포토카드 다운로드",
                data=card_bytes,
                file_name=f"PASS_{safe_filename}.png",
                mime="image/png",
                use_container_width=True,
                key=f"pass_vault_dl_{i}",
            )
