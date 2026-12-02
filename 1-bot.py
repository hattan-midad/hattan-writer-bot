import json, os, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests

TOKEN = os.environ["TELEGRAM_TOKEN"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]
SECRET = os.environ.get("WEBHOOK_SECRET", "writer-bot-secret-change-me")
# Optional: comma-separated Telegram user ids allowed to use the bot. Empty = everyone.
ALLOWED = {x.strip() for x in os.environ.get("ALLOWED_USER_IDS", "").split(",") if x.strip()}
MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.8-flash").split(",")]
BASE_URL = os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")
TG = f"https://api.telegram.org/bot{TOKEN}"
HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY = {}  # chat_id -> list of turns (lost on restart, that's fine)
MAX_TURNS = 12

def personality():
    with open(os.path.join(HERE, "personality.md"), encoding="utf-8") as f:
        return f.read()

def tg(method, **data):
    try:
        return requests.post(f"{TG}/{method}", json=data, timeout=30).json()
    except Exception as e:
        print("tg error", e)

def ask_gemini(chat_id, text):
    hist = HISTORY.setdefault(chat_id, [])
    hist.append({"role": "user", "parts": [{"text": text}]})
    del hist[:-MAX_TURNS]
    body = {
        "systemInstruction": {"parts": [{"text": personality()}]},
        "contents": hist,
        "generationConfig": {"temperature": 0.9, "maxOutputTokens": 2048},
    }
    for model in MODELS:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": GEMINI_KEY}, json=body, timeout=60)
            if r.status_code == 200:
                parts = r.json()["candidates"][0]["content"]["parts"]
                out = "".join(p.get("text", "") for p in parts).strip()
                if out:
                    hist.append({"role": "model", "parts": [{"text": out}]})
                    return out
            print("gemini", model, r.status_code, r.text[:200])
        except Exception as e:
            print("gemini error", model, e)
    hist.pop()
    return "معلش، أنا مضغوطة شوية دلوقتي 🌿 جرّبي تبعتيلي تاني بعد دقيقة."

def handle(update):
    msg = update.get("message") or {}
    text, chat = msg.get("text"), msg.get("chat", {}).get("id")
    if not text or not chat:
        return
    uid = str(msg.get("from", {}).get("id", ""))
    if ALLOWED and uid not in ALLOWED:
        tg("sendMessage", chat_id=chat, text="البوت خاص حاليًا 🤍")
        return
    if text.startswith("/start"):
        HISTORY.pop(chat, None)
        tg("sendMessage", chat_id=chat, text="أهلًا بيكي ✨ أنا رفيقة كتابتك. ابعتيلي فكرة، نص، أو قوليلي إنك مش لاقية شغف، ونبدأ سوا 🌸")
        return
    if text.startswith("/new"):
        HISTORY.pop(chat, None)
        tg("sendMessage", chat_id=chat, text="بدأنا صفحة جديدة 🤍")
        return
    tg("sendChatAction", chat_id=chat, action="typing")
    answer = ask_gemini(chat, text)
    for i in range(0, len(answer), 4000):
        tg("sendMessage", chat_id=chat, text=answer[i:i + 4000])

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        if self.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
            self.send_response(403); self.end_headers(); return
        n = int(self.headers.get("Content-Length", 0))
        update = json.loads(self.rfile.read(n) or b"{}")
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        threading.Thread(target=handle, args=(update,), daemon=True).start()
    def log_message(self, *a):
        pass

def poll():
    tg("deleteWebhook")
    offset = 0
    while True:
        r = tg("getUpdates", offset=offset, timeout=50) or {}
        for u in r.get("result", []):
            offset = u["update_id"] + 1
            threading.Thread(target=handle, args=(u,), daemon=True).start()
        time.sleep(0.5)

if __name__ == "__main__":
    if BASE_URL:
        print(tg("setWebhook", url=BASE_URL, secret_token=SECRET, allowed_updates=["message"]))
        port = int(os.environ.get("PORT", 10000))
        HTTPServer(("0.0.0.0", port), Handler).serve_forever()
    else:
        print("No PUBLIC_URL: using polling (local testing)")
        poll()
