# Deploy the Insiana AI Bot

## 1. Create the bot (2 min)
1. Open Telegram, talk to **@BotFather**
2. Send `/newbot`, pick a name (e.g. `My AI Assistant`) and username (must end in `bot`)
3. Copy the token it gives you — keep it secret

## 2. Get the code on GitHub
1. Create a **private** GitHub repo (e.g. `insiana-ai-bot`)
2. Upload `bot.py`, `requirements.txt`, `.env.example`, `README.md` from
   `~/workspace/telegram-insiana-ai-bot/` — do NOT upload any file with your real token

## 3. Host it — pick one

### Option A: FadeHost (free, always-on) — recommended
Note: FadeHost allows **one free app per account**. ShortyLinkBot already uses yours,
so either move ShortyLinkBot elsewhere, pay $2/month for the Starter tier, or use Option B.
1. Create app from your GitHub repo
2. Set environment variables:
   - `TELEGRAM_BOT_TOKEN` = your BotFather token
   - `DATA_DIR` = `/data`
   - (optional) `OWNER_ID` = your Telegram user ID from @userinfobot
   - (optional) `FREE_PER_DAY`, `STARS_PRICE`, `PASS_HOURS`
3. Deploy — every push to GitHub auto-redeploys

### Option B: Your PC (free, full control)
1. `pip install -r requirements.txt`
2. Set `TELEGRAM_BOT_TOKEN` (and any other vars) in your environment
3. Run `python bot.py` — works only while the PC is on
4. Remember: **one token = one running bot**. Don't run the same bot on PC and host at once.

## 4. Optional: use your own AI key (better/faster answers)
The bot works with no key via the free pollinations.ai API. For better quality:
1. Get a free key from Groq (console.groq.com) or OpenRouter — both have free tiers
2. Set `LLM_API_BASE=https://api.groq.com/openai/v1`, `LLM_API_KEY=...`, `LLM_MODEL=llama-3.3-70b-versatile`
   (For OpenAI: `LLM_API_BASE=https://api.openai.com/v1`, `LLM_MODEL=gpt-4o-mini`)

## 5. Test
1. Open your bot in Telegram, send `/start`
2. Ask it something — first 5 answers a day are free
3. Send a 6th message → you should get a 50-Stars invoice → pay → unlimited chat for 24h
