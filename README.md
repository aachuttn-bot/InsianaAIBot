# Insiana AI Telegram Bot

A ChatGPT-style AI assistant on Telegram: users send any question, the bot answers with clear information (Google-style), and `/pic` generates pictures.

## Features
- Any text message gets an AI reply (typing indicator while thinking)
- `/pic <description>` generates an AI picture and sends it as a photo
- **Information only, like Google**: the bot answers questions and makes pictures — programming code requests get a polite refusal (and don't use up the free quota)
- **Free AI out of the box**: uses the pollinations.ai free text + image APIs — no API key needed
- **Bring your own key**: set `LLM_API_BASE` / `LLM_API_KEY` / `LLM_MODEL` for OpenAI or any OpenAI-compatible endpoint (Groq, OpenRouter, Together, DeepSeek, ...)
- **Stars paywall**: `FREE_PER_DAY` free messages per user per day (default 5), then a `STARS_PRICE` Stars invoice (default 50) unlocks unlimited chat + pics for `PASS_HOURS` (default 24h). Pics share the same quota.
- Owner-only `/stats` (set `OWNER_ID` from @userinfobot)
- Usage stored in SQLite under `DATA_DIR` (use `/data` on FadeHost so it survives redeploys)
- Concurrency-safe: AI and image calls run in threads so one slow request never freezes the bot for everyone

## Commands
- `/start` — welcome + free messages left today
- `/pic <description>` — generate a picture (e.g. `/pic a sunset over the sea`)
- `/stats` — owner only: users, messages, active passes

## Run locally
```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=your-token-from-botfather
python bot.py
```

## Deploy
See DEPLOY.md (FadeHost free tier or your PC).

## Files
- `bot.py` — the bot
- `requirements.txt` — dependencies
- `.env.example` — config template (copy to `.env`; never commit real tokens)
- `test_smoke.py` — run `python test_smoke.py` to verify logic (no network needed)
- `DEPLOY.md` — hosting steps
