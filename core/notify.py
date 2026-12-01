"""텔레그램·슬랙·구글시트 알림.

(app.py에서 기능별로 분리 - 코드 내용은 그대로 옮겼다.)
"""
from datetime import datetime
from datetime import timedelta
from datetime import timezone
import requests
import streamlit as st
from core.branding import get_branding

def send_telegram_alert(msg_type, content_preview):
    """학생 질문 제출 시 선생님 폰으로 실시간 텔레그램 알림을 쏜다.

    토큰/챗ID는 코드에 하드코딩하지 않고 st.secrets에서만 읽는다.
    (TELEGRAM_TOKEN, TELEGRAM_CHAT_ID 를 .streamlit/secrets.toml 또는
    배포 플랫폼의 Secrets에 설정해야 동작한다.)
    """
    token = st.secrets.get("TELEGRAM_TOKEN", "")
    chat_id = st.secrets.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return

    text = (
        f"📱 *[{get_branding()['academy_name']} AI 클리닉 실시간 알림]*\n\n"
        f"📌 *유형:* {msg_type}\n"
        f"💬 *내용:* {content_preview[:150]}"
    )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "Markdown",
    }
    try:
        requests.post(url, json=payload, timeout=2)
    except Exception:
        pass


def send_telegram_photo(photo_bytes, student_name="익명 학생", extra_info=""):
    """학생이 올린 문제 사진 원본을 텔레그램으로 전송합니다."""
    token = st.secrets.get("TELEGRAM_TOKEN", "")
    chat_id = st.secrets.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return

    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    caption = (
        f"📱 *[{get_branding()['academy_name']} AI 클리닉 - 새 문제 접수]*\n\n"
        f"👤 *학생:* {student_name}\n"
        f"💬 *메모:* {extra_info[:100]}"
    )

    files = {"photo": ("problem.jpg", photo_bytes, "image/jpeg")}
    data = {"chat_id": chat_id, "caption": caption, "parse_mode": "Markdown"}

    try:
        requests.post(url, data=data, files=files, timeout=5)
    except Exception:
        pass


def log_to_slack_and_gsheet(student_name, student_grade, mode, student_text, ai_reply, skip_telegram=False):
    slack_webhook_url = st.secrets.get("SLACK_WEBHOOK_URL", "")
    slack_bot_token = st.secrets.get("SLACK_BOT_TOKEN", "")
    slack_channel_id = st.secrets.get("SLACK_CHANNEL_ID", "")
    gsheet_url = st.secrets.get("GSHEET_WEBHOOK_URL", "")

    # 사진 업로드 건은 send_telegram_photo가 이미 원본 사진 + 학생 이름을 텔레그램으로
    # 보냈으므로, 여기서 중복으로 텍스트 알림을 또 쏘지 않는다.
    if not skip_telegram:
        send_telegram_alert(mode, student_text if student_text else "(사진 업로드)")

    kst = timezone(timedelta(hours=9))
    now_str = datetime.now(kst).strftime("%Y-%m-%d %H:%M:%S")

    thread_ts = st.session_state.get("slack_thread_ts", None)

    slack_text = (
        f"🔔 *[{get_branding()['academy_name']} 수학 클리닉]*\n"
        f"• *학생*: {student_name} ({student_grade})\n"
        f"• *시각*: {now_str}\n"
        f"• *모드*: {mode}\n"
        f"• *최신 입력*: {student_text if student_text else '(사진 업로드)'}\n\n"
        f"🤖 *AI 마지막 답변*:\n{ai_reply}"
    )

    if slack_bot_token and slack_channel_id:
        try:
            headers = {
                "Authorization": f"Bearer {slack_bot_token}",
                "Content-Type": "application/json; charset=utf-8"
            }
            payload = {
                "channel": slack_channel_id,
                "text": slack_text
            }
            if thread_ts:
                payload["thread_ts"] = thread_ts

            res = requests.post("https://slack.com/api/chat.postMessage", headers=headers, json=payload, timeout=3)
            res_json = res.json()
            if res_json.get("ok") and not thread_ts:
                st.session_state.slack_thread_ts = res_json.get("ts")
        except Exception:
            pass
    elif slack_webhook_url:
        try:
            slack_payload = {"text": slack_text}
            if thread_ts:
                slack_payload["thread_ts"] = thread_ts
            requests.post(slack_webhook_url, json=slack_payload, timeout=3)
        except Exception:
            pass

    if gsheet_url:
        try:
            gsheet_payload = {
                "timestamp": now_str,
                "student_name": f"{student_name} ({student_grade})",
                "mode": mode,
                "prompt": student_text if student_text else "(사진 최초 제출)",
                "response": ai_reply
            }
            requests.post(gsheet_url, json=gsheet_payload, timeout=3)
        except Exception:
            pass
