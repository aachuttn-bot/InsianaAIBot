"""Insiana AI Telegram bot - a ChatGPT-style assistant on Telegram.

How it works:
- User sends /start -> welcome message
- User sends any text -> bot replies with an AI answer (information, Google-style)
- User sends /pic <description> -> bot generates and sends a picture
- AI backend: bring-your-own-key OpenAI-compatible chat endpoint,
  OR pollinations.ai free text API (no key needed, default)
- Images: free pollinations.ai image API (no key needed)
- Stars paywall: FREE_PER_DAY free messages per user per day,
  then a STARS_PRICE invoice unlocks unlimited chat for PASS_HOURS.
- Owner-only /stats shows user counts (needs OWNER_ID).

Env vars (see .env.example):
  TELEGRAM_BOT_TOKEN, LLM_API_BASE, LLM_API_KEY, LLM_MODEL,
  SYSTEM_PROMPT, FREE_PER_DAY, STARS_PRICE, PASS_HOURS, OWNER_ID, DATA_DIR
"""

import asyncio
import io
import json
import logging
import os
import sqlite3
import time
import urllib.parse

import requests
from telegram import LabeledPrice, Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PreCheckoutQueryHandler,
    filters,
)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO
)
log = logging.getLogger("insiana-ai-bot")

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")

# --- AI backend config -------------------------------------------------
LLM_API_BASE = os.environ.get("LLM_API_BASE", "https://text.pollinations.ai").rstrip("/")
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_MODEL = os.environ.get("LLM_MODEL", "openai-fast")
SYSTEM_PROMPT = os.environ.get(
    "SYSTEM_PROMPT",
    "You are Insiana AI, a helpful information assistant on Telegram. "
    "Answer questions with accurate, clear information, like a smart search engine "
    "that explains things simply. Keep answers concise. "
    "Never provide programming code or scripts, even if asked. "
    "Use simple formatting (no markdown tables).",
)

# --- Image generation config (free pollinations.ai, no key needed) --------
IMAGE_API_BASE = os.environ.get("IMAGE_API_BASE", "https://image.pollinations.ai/prompt").rstrip("/")

# --- Content policy: information only, like Google -----------------------
# Insiana AI answers questions and makes pictures. It does not share
# programming code, so obvious code requests get a polite refusal.
CODE_BLOCK_PHRASES = (
    "write code",
    "give me code",
    "give me the code",
    "send me code",
    "code please",
    "write a program",
    "make a program",
    "write a script",
    "make a script",
    "write a function",
    "code in python",
    "code in javascript",
    "python script",
)

CODE_REFUSAL = (
    "I don't share programming code \u2014 I answer questions and make pictures. "
    "Ask me anything else, or try /pic !"
)


def is_code_request(text: str) -> bool:
    t = text.lower()
    return any(p in t for p in CODE_BLOCK_PHRASES)

# --- Paywall config -----------------------------------------------------
FREE_PER_DAY = int(os.environ.get("FREE_PER_DAY", "5"))
STARS_PRICE = int(os.environ.get("STARS_PRICE", "50"))
PASS_HOURS = int(os.environ.get("PASS_HOURS", "24"))
OWNER_ID = int(os.environ.get("OWNER_ID", "0") or 0)

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(os.path.dirname(__file__), "data"))
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "usage.db")


# --- Storage -------------------------------------------------------------
def db():
    con = sqlite3.connect(DB_PATH)
    con.execute(
        "CREATE TABLE IF NOT EXISTS usage (user_id INTEGER, day TEXT, free_used INTEGER DEFAULT 0,"
        " pass_until REAL DEFAULT 0, total INTEGER DEFAULT 0,"
        " PRIMARY KEY (user_id, day))"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS users (user_id INTEGER PRIMARY KEY, first_seen REAL)"
    )
    return con


def get_row(user_id: int) -> dict:
    day = time.strftime("%Y-%m-%d")
    con = db()
    try:
        con.execute(
            "INSERT OR IGNORE INTO users (user_id, first_seen) VALUES (?, ?)",
            (user_id, time.time()),
        )
        con.execute(
            "INSERT OR IGNORE INTO usage (user_id, day) VALUES (?, ?)", (user_id, day)
        )
        cur = con.execute(
            "SELECT free_used, pass_until, total FROM usage WHERE user_id=? AND day=?",
            (user_id, day),
        )
        free_used, pass_until, total = cur.fetchone()
        con.commit()
        return {"free_used": free_used, "pass_until": pass_until, "total": total}
    finally:
        con.close()


def record_use(user_id: int, used_free: bool):
    day = time.strftime("%Y-%m-%d")
    con = db()
    try:
        if used_free:
            con.execute(
                "UPDATE usage SET free_used=free_used+1, total=total+1 WHERE user_id=? AND day=?",
                (user_id, day),
            )
        else:
            con.execute(
                "UPDATE usage SET total=total+1 WHERE user_id=? AND day=?", (user_id, day)
            )
        con.commit()
    finally:
        con.close()


def grant_pass(user_id: int):
    day = time.strftime("%Y-%m-%d")
    con = db()
    try:
        con.execute(
            "INSERT OR IGNORE INTO usage (user_id, day) VALUES (?, ?)", (user_id, day)
        )
        con.execute(
            "UPDATE usage SET pass_until=? WHERE user_id=? AND day=?",
            (time.time() + PASS_HOURS * 3600, user_id, day),
        )
        con.commit()
    finally:
        con.close()


def has_access(user_id: int) -> tuple[bool, bool]:
    """Returns (allowed, used_free_slot)."""
    row = get_row(user_id)
    if row["pass_until"] > time.time():
        return True, False
    if row["free_used"] < FREE_PER_DAY:
        return True, True
    return False, False


def stats() -> dict:
    con = db()
    try:
        users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        total_msgs = con.execute("SELECT COALESCE(SUM(total),0) FROM usage").fetchone()[0]
        payers = con.execute(
            "SELECT COUNT(DISTINCT user_id) FROM usage WHERE pass_until > ?",
            (time.time(),),
        ).fetchone()[0]
        return {"users": users, "messages": total_msgs, "active_passes": payers}
    finally:
        con.close()


# --- AI ------------------------------------------------------------------
def ai_reply(prompt: str) -> str:
    """Get an AI answer. Uses OpenAI-compatible endpoint when a key is set,
    otherwise the free pollinations.ai text API (no key needed)."""
    if LLM_API_KEY:
        url = f"{LLM_API_BASE}/chat/completions"
        headers = {"Authorization": f"Bearer {LLM_API_KEY}"}
        payload = {
            "model": LLM_MODEL,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        }
        r = requests.post(url, headers=headers, json=payload, timeout=60)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    # Free path: pollinations.ai GET endpoint.
    # The free tier has a daily per-network limit per model, so try the
    # configured model first, then fall back to the other free model.
    q = urllib.parse.quote(prompt)
    sys = urllib.parse.quote(SYSTEM_PROMPT)
    models = [LLM_MODEL] + [m for m in ("openai-fast", "openai") if m != LLM_MODEL]
    last_err = None
    for model in models:
        url = f"{LLM_API_BASE}/{q}?model={urllib.parse.quote(model)}&system={sys}"
        for attempt in range(2):
            try:
                r = requests.get(url, timeout=60)
                r.raise_for_status()
                text = r.text.strip()
                if text:
                    return text
                last_err = ValueError("AI returned an empty reply")
            except Exception as e:  # 402 free-limit, 429, timeout, 5xx...
                last_err = e
                log.warning("AI model %s attempt %s failed: %s", model, attempt + 1, e)
            time.sleep(1.5)
    raise last_err or RuntimeError("AI unavailable")


def gen_image(prompt: str) -> bytes:
    """Generate an image with the free pollinations.ai image API (no key needed).
    Returns raw image bytes. Blocking: call via asyncio.to_thread."""
    q = urllib.parse.quote(prompt)
    last_err = None
    for model in ("flux", "turbo"):
        seed = int(time.time()) % 100000
        url = (
            f"{IMAGE_API_BASE}/{q}?width=1024&height=1024&nologo=true"
            f"&model={model}&seed={seed}"
        )
        try:
            r = requests.get(url, timeout=120)
            r.raise_for_status()
            ctype = r.headers.get("Content-Type", "")
            if not ctype.startswith("image/"):
                raise ValueError(f"Image API did not return an image (got {ctype!r})")
            return r.content
        except Exception as e:  # free-limit 402, timeout, 5xx...
            last_err = e
            log.warning("Image model %s failed: %s", model, e)
            time.sleep(1.5)
    raise last_err or RuntimeError("Image generation unavailable")


# --- Handlers -------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    row = get_row(update.effective_user.id)
    left = max(0, FREE_PER_DAY - row["free_used"])
    await update.message.reply_text(
        "Hi! I'm Insiana AI \u2014 ask me anything, like Google with a brain.\n"
        "\u2022 Send any question \u2014 I answer with clear information\n"
        "\u2022 /pic a sunset over the sea \u2014 I generate a picture\n\n"
        f"You get {FREE_PER_DAY} free messages a day. After that, {STARS_PRICE} Stars "
        f"unlocks unlimited chat for {PASS_HOURS} hours.\n\n"
        f"Free messages left today: {left}"
    )


async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if OWNER_ID and update.effective_user.id == OWNER_ID:
        s = stats()
        await update.message.reply_text(
            f"Users: {s['users']}\nMessages: {s['messages']}\n"
            f"Active passes: {s['active_passes']}"
        )
    else:
        await update.message.reply_text("This command is for the bot owner only.")


async def send_invoice_for_pass(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    payload = json.dumps({"kind": "day_pass", "user_id": user_id})
    await context.bot.send_invoice(
        chat_id=update.effective_chat.id,
        title="Insiana AI Unlimited",
        description=f"Unlimited Insiana AI chat for {PASS_HOURS} hours.",
        payload=payload,
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice("Day pass", STARS_PRICE)],
    )


async def precheckout(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.pre_checkout_query
    try:
        payload = json.loads(q.invoice_payload)
        ok = (
            payload.get("kind") == "day_pass"
            and payload.get("user_id") == q.from_user.id
        )
    except Exception:
        ok = False
    await q.answer(ok=ok, error_message="This invoice isn't for you." if not ok else None)


async def on_paid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    try:
        payload = json.loads(payment.invoice_payload)
    except Exception:
        payload = {}
    if payload.get("kind") == "day_pass":
        grant_pass(update.effective_user.id)
        await update.message.reply_text(
            f"Payment received! Insiana AI is now unlimited for {PASS_HOURS} hours. Ask me anything."
        )


def parse_pic_request(text: str):
    """Users often type 'pic of a alien' instead of /pic. Detect that and
    return the picture prompt, or None for a normal question."""
    t = text.strip()
    low = t.lower()
    for prefix in (
        "pic of ", "picture of ", "photo of ", "image of ",
        "pic ", "picture ", "photo ", "image ",
        "draw ", "generate a pic of ", "generate a picture of ",
        "make a pic of ", "make a picture of ",
    ):
        if low.startswith(prefix):
            prompt = t[len(prefix):].strip(" :")
            return prompt or None
    # "alien pic" / "sunset photo" typed the other way round.
    for suffix in (" pic", " picture", " photo", " image"):
        if low.endswith(suffix) and len(t) > len(suffix) + 2:
            return t[: -len(suffix)].strip(" :") or None
    return None


async def send_pic(update: Update, context: ContextTypes.DEFAULT_TYPE, prompt: str):
    user_id = update.effective_user.id
    allowed, used_free = has_access(user_id)
    if not allowed:
        await update.message.reply_text(
            f"You've used your {FREE_PER_DAY} free messages for today.\n"
            f"Get unlimited chat + pics for {PASS_HOURS} hours for {STARS_PRICE} Stars:"
        )
        await send_invoice_for_pass(update, context)
        return
    await context.bot.send_chat_action(update.effective_chat.id, "upload_photo")
    try:
        img_bytes = await asyncio.to_thread(gen_image, prompt)
    except Exception:
        log.exception("Image generation failed")
        await update.message.reply_text(
            "Sorry, the free picture maker hit its limit right now. "
            "Your free use was not counted \u2014 please try again later."
        )
        return
    record_use(user_id, used_free)
    await update.message.reply_photo(
        photo=io.BytesIO(img_bytes), caption=f"\U0001f5bc\ufe0f {prompt[:200]}"
    )


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = (update.message.text or "").strip()
    if not text:
        return
    # Information only, like Google: refuse programming code requests.
    if is_code_request(text):
        await update.message.reply_text(CODE_REFUSAL)
        return
    # "pic of a alien" typed as plain text -> make a picture.
    pic_prompt = parse_pic_request(text)
    if pic_prompt:
        await send_pic(update, context, pic_prompt)
        return
    allowed, used_free = has_access(user_id)
    if not allowed:
        await update.message.reply_text(
            f"You've used your {FREE_PER_DAY} free messages for today.\n"
            f"Get unlimited chat for {PASS_HOURS} hours for {STARS_PRICE} Stars:"
        )
        await send_invoice_for_pass(update, context)
        return
    await context.bot.send_chat_action(update.effective_chat.id, "typing")
    # Run the blocking HTTP call in a thread so one slow AI answer
    # never freezes the bot for everyone else.
    try:
        answer = await asyncio.to_thread(ai_reply, text)
    except Exception as e:
        log.exception("AI call failed")
        await update.message.reply_text(
            "Sorry, the AI is busy right now. Your free use was not counted \u2014 "
            "please try again in a minute."
        )
        return
    record_use(user_id, used_free)
    # Telegram message limit is 4096 chars; split long answers.
    for i in range(0, len(answer), 4000):
        await update.message.reply_text(answer[i : i + 4000])


async def pic_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    prompt = " ".join(context.args).strip() if context.args else ""
    if not prompt:
        await update.message.reply_text(
            "Send /pic followed by what you want to see.\n"
            "Example: /pic a cute robot drinking chai"
        )
        return
    await send_pic(update, context, prompt)


def main():
    if not TOKEN:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN env var first.")
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("pic", pic_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(PreCheckoutQueryHandler(precheckout))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, on_paid))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    log.info("Insiana AI bot starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
