"""Optional messages. Set any of: TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID, or N8N_WEBHOOK_URL (+ N8N_WEBHOOK_HEADER /
N8N_WEBHOOK_SECRET, the same variables the daily job uses). No variables = silent. Never raises."""
import os


def send(text: str) -> bool:
    ok = False
    try:
        import requests
        tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        if tok and chat:
            ok = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", json={"chat_id": chat, "text": text},
                               timeout=30).ok or ok
        url = os.environ.get("N8N_WEBHOOK_URL")
        if url:
            ok = requests.post(url, json={"text": text, "message": text, "source": "samhita-pdf-automation"},
                               headers={os.environ.get("N8N_WEBHOOK_HEADER", "X-Secret"): os.environ.get("N8N_WEBHOOK_SECRET", "")},
                               timeout=30).ok or ok
    except Exception as e:  # a failed message must never fail the import
        print(f"notify: {e}")
    return ok
