"""말 → 글 (음성 받아쓰기). OpenAI Transcriptions API.

Secrets에 OPENAI_API_KEY가 있을 때만 켜진다 (없으면 is_stt_available() == False → 화면에서 '말로 하기'를 숨김).
모델은 OPENAI_TRANSCRIBE_MODEL로 바꿀 수 있다 (기본 gpt-transcribe).
"""
import requests
import streamlit as st

API_URL = "https://api.openai.com/v1/audio/transcriptions"
DEFAULT_MODEL = "gpt-transcribe"
FALLBACK_MODEL = "gpt-4o-mini-transcribe"
MATH_PROMPT = (
    "중·고등학생이 수학 문제 풀이를 말로 설명하는 녹음. 수학 용어와 기호를 정확히 받아 적기: "
    "여집합, 교집합, 합집합, 드모르간 법칙, 부분집합, 원소, 인수분해, 근의 공식, 판별식, 이차방정식, "
    "일차함수, 기울기, 절편, 꼭짓점, 대칭축, 분산, 표준편차, 평균, 제곱근, 루트, 분모, 분자."
)


def _api_key():
    return str(st.secrets.get("OPENAI_API_KEY", "") or "").strip()


def is_stt_available():
    return bool(_api_key())


def transcribe(audio_bytes, filename="speech.wav", mime="audio/wav"):
    """녹음 bytes → 글자. 실패하면 ValueError(학생에게 보여줄 문장)."""
    key = _api_key()
    if not key:
        raise ValueError("말로 하기가 아직 설정되지 않았어요. 글로 써 주세요.")
    if not audio_bytes:
        raise ValueError("녹음이 비어 있어요. 다시 녹음해 주세요.")
    model = str(st.secrets.get("OPENAI_TRANSCRIBE_MODEL", "") or DEFAULT_MODEL).strip()
    last_error = ""
    for m in dict.fromkeys([model, FALLBACK_MODEL]):  # 순서 유지, 중복 제거
        try:
            res = requests.post(
                API_URL,
                headers={"Authorization": f"Bearer {key}"},
                files={"file": (filename, audio_bytes, mime)},
                data={"model": m, "prompt": MATH_PROMPT, "response_format": "json"},
                timeout=60,
            )
        except requests.RequestException as e:
            last_error = str(e)
            continue
        if res.status_code == 200:
            text = (res.json() or {}).get("text", "").strip()
            if not text:
                raise ValueError("말소리가 잘 안 들렸어요. 조용한 곳에서 다시 녹음해 주세요.")
            return text
        last_error = f"{res.status_code} {res.text[:200]}"
        if res.status_code in (401, 403, 429):
            break  # 키·한도 문제는 다른 모델로 바꿔도 같다
    raise ValueError(f"받아 적지 못했어요. 글로 써 주세요. ({last_error})")
