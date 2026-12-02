import json, os, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
import requests

TOKEN = os.environ["TELEGRAM_TOKEN"]
OR_KEY = os.environ["OPENROUTER_API_KEY"]
SECRET = os.environ.get("WEBHOOK_SECRET", "writer-bot-secret-change-me")
# Optional: comma-separated Telegram user ids allowed to use the bot. Empty = everyone.
ALLOWED = {x.strip() for x in os.environ.get("ALLOWED_USER_IDS", "").split(",") if x.strip()}
MODELS_OVERRIDE = [m.strip() for m in os.environ.get("OPENROUTER_MODELS", "").split(",") if m.strip()]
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

PREFER = ["gpt-oss-120b", "qwen3", "llama-3.3-70b", "gemma", "deepseek", "glm", "nemotron-3-ultra", "mistral", "ernie"]
BAD = ["decider", "toolcall", "embed", "guard", "moderation", "vl", "image", "audio", "lightning"]
_cache = {"t": 0, "ids": []}

def free_models():
    """Pick currently-free OpenRouter chat models, best guesses for Arabic first."""
    if MODELS_OVERRIDE:
        return MODELS_OVERRIDE
    if time.time() - _cache["t"] < 3600 and _cache["ids"]:
        return _cache["ids"]
    try:
        data = requests.get("https://openrouter.ai/api/v1/models", timeout=20).json()["data"]
        ids = []
        for m in data:
            mid = m.get("id", "")
            p = m.get("pricing", {})
            outs = (m.get("architecture") or {}).get("output_modalities") or ["text"]
            if (mid.endswith(":free") or (p.get("prompt") == "0" and p.get("completion") == "0")) \
                    and outs == ["text"] and (m.get("context_length") or 0) >= 8000 \
                    and not any(b in mid.lower() for b in BAD):
                ids.append(mid)
        def rank(mid):
            for i, k in enumerate(PREFER):
                if k in mid.lower():
                    return i
            return len(PREFER)
        ids.sort(key=rank)
        if ids:
            _cache.update(t=time.time(), ids=ids[:5])
    except Exception as e:
        print("model list error", e)
    return _cache["ids"] or []

def ask_llm(chat_id, text):
    hist = HISTORY.setdefault(chat_id, [])
    hist.append({"role": "user", "content": text})
    del hist[:-MAX_TURNS]
    messages = [{"role": "system", "content": personality()}] + hist
    for model in free_models() + ["openrouter/free"]:
        try:
            r = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={"Authorization": f"Bearer {OR_KEY}", "X-Title": "Writer bot"},
                json={"model": model, "messages": messages, "temperature": 0.9, "max_tokens": 2500},
                timeout=90)
            if r.status_code == 200:
                out = (r.json()["choices"][0]["message"].get("content") or "").strip()
                if out:
                    hist.append({"role": "assistant", "content": out})
                    return out
            print("llm", model, r.status_code, r.text[:200])
        except Exception as e:
            print("llm error", model, e)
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
    answer = ask_llm(chat, text)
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
