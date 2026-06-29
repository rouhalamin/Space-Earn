"""
Space Earn – Telegram Bot (Webhook / FastAPI)
=============================================
Deploy on Render / Railway / Fly.io / any free cloud host.
No public IP or fixed port needed — just set the environment
variables below and point Telegram to your HTTPS URL.

REQUIRED ENVIRONMENT VARIABLES (set in your host dashboard):
  BOT_TOKEN      – Telegram bot token from @BotFather
  WEBHOOK_URL    – Full HTTPS URL of your deployed app, e.g.
                   https://space-earn.onrender.com
  MINI_APP_URL   – URL of the Mini App HTML page, e.g.
                   https://your-username.github.io/space-earn

OPTIONAL:
  CLICK_SECRET   – Random string for HMAC click verification
                   (defaults to a built-in value; change in prod)
  PORT           – Port to listen on (default 8000)
"""

# ─── PASTE YOUR VALUES HERE (used as fallbacks if env vars absent) ─────────
BOT_TOKEN    = "YOUR_BOT_TOKEN_HERE"        # e.g. "7123456789:AAFxxxxxx"
WEBHOOK_URL  = "https://your-app.onrender.com"
MINI_APP_URL = "https://your-username.github.io/space-earn"
CLICK_SECRET = "space_earn_hmac_secret_change_me"
# ───────────────────────────────────────────────────────────────────────────

import hashlib
import hmac
import json
import logging
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.ext import Application, CommandHandler, ContextTypes

# ─── RESOLVE CONFIG (env vars override hard-coded values) ──────────────────
BOT_TOKEN    = os.getenv("BOT_TOKEN",    BOT_TOKEN)
WEBHOOK_URL  = os.getenv("WEBHOOK_URL",  WEBHOOK_URL)
MINI_APP_URL = os.getenv("MINI_APP_URL", MINI_APP_URL)
CLICK_SECRET = os.getenv("CLICK_SECRET", CLICK_SECRET)
PORT         = int(os.getenv("PORT", "8000"))

# Derived webhook path – Telegram will POST updates here
WEBHOOK_PATH   = f"/webhook/{BOT_TOKEN}"
WEBHOOK_FULL   = f"{WEBHOOK_URL}{WEBHOOK_PATH}"

# ─── CONSTANTS ──────────────────────────────────────────────────────────────
DB_PATH              = "space_earn.db"
REFERRAL_BONUS       = 10_000
MAX_ENERGY           = 500
ENERGY_RECHARGE_SECS = 150   # 2.5 minutes

LEVELS = [
    {"name": "Moon",       "min_score": 0,           "image": "moon.png"},
    {"name": "Mars",       "min_score": 50_000,       "image": "mars.png"},
    {"name": "Jupiter",    "min_score": 200_000,      "image": "jupiter.png"},
    {"name": "Saturn",     "min_score": 500_000,      "image": "saturn.png"},
    {"name": "Uranus",     "min_score": 1_000_000,    "image": "uranus.png"},
    {"name": "Neptune",    "min_score": 2_500_000,    "image": "neptune.png"},
    {"name": "Pluto",      "min_score": 5_000_000,    "image": "pluto.png"},
    {"name": "Sun",        "min_score": 10_000_000,   "image": "sun.png"},
    {"name": "Milky Way",  "min_score": 25_000_000,   "image": "milkyway.png"},
    {"name": "Black Hole", "min_score": 50_000_000,   "image": "blackhole.png"},
    {"name": "TON 618",    "min_score": 100_000_000,  "image": "ton618.png"},
]

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("space_earn")


# ═══════════════════════════════════════════════════════════════════════════
#  DATABASE
# ═══════════════════════════════════════════════════════════════════════════

def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id        INTEGER PRIMARY KEY,
                username       TEXT    DEFAULT '',
                first_name     TEXT    DEFAULT '',
                score          INTEGER DEFAULT 0,
                level          INTEGER DEFAULT 0,
                energy         INTEGER DEFAULT 500,
                last_energy_ts REAL    DEFAULT 0,
                referrer_id    INTEGER DEFAULT NULL,
                wallet_address TEXT    DEFAULT NULL,
                joined_at      REAL    DEFAULT (unixepoch())
            );

            CREATE TABLE IF NOT EXISTS referrals (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                referrer_id  INTEGER NOT NULL,
                referred_id  INTEGER NOT NULL UNIQUE,
                bonus_given  INTEGER DEFAULT 0,
                created_at   REAL    DEFAULT (unixepoch()),
                FOREIGN KEY (referrer_id) REFERENCES users(user_id),
                FOREIGN KEY (referred_id) REFERENCES users(user_id)
            );

            CREATE TABLE IF NOT EXISTS click_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                clicks      INTEGER NOT NULL,
                score_delta INTEGER NOT NULL,
                verified    INTEGER DEFAULT 0,
                ts          REAL    DEFAULT (unixepoch())
            );
        """)
    log.info("SQLite database ready → %s", DB_PATH)


# ═══════════════════════════════════════════════════════════════════════════
#  USER HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def _level_for_score(score: int) -> int:
    lv = 0
    for i, entry in enumerate(LEVELS):
        if score >= entry["min_score"]:
            lv = i
    return lv


def upsert_user(user_id: int, username: str, first_name: str) -> sqlite3.Row:
    with _db() as conn:
        conn.execute("""
            INSERT INTO users (user_id, username, first_name)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username   = excluded.username,
                first_name = excluded.first_name
        """, (user_id, username or "", first_name or ""))
    return get_user(user_id)


def get_user(user_id: int) -> Optional[sqlite3.Row]:
    with _db() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()


def add_score(user_id: int, delta: int) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE users SET score = score + ? WHERE user_id = ?",
            (delta, user_id),
        )
        row = conn.execute(
            "SELECT score FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        new_level = _level_for_score(row["score"])
        conn.execute(
            "UPDATE users SET level = ? WHERE user_id = ?",
            (new_level, user_id),
        )


def get_current_energy(user: sqlite3.Row) -> int:
    elapsed   = time.time() - (user["last_energy_ts"] or 0)
    recharged = int((elapsed / ENERGY_RECHARGE_SECS) * MAX_ENERGY)
    return min(MAX_ENERGY, user["energy"] + recharged)


def deduct_energy(user_id: int, clicks: int) -> bool:
    user = get_user(user_id)
    if not user:
        return False
    current = get_current_energy(user)
    if current < clicks:
        return False
    with _db() as conn:
        conn.execute(
            "UPDATE users SET energy = ?, last_energy_ts = ? WHERE user_id = ?",
            (current - clicks, time.time(), user_id),
        )
    return True


# ═══════════════════════════════════════════════════════════════════════════
#  REFERRAL
# ═══════════════════════════════════════════════════════════════════════════

def process_referral(referred_id: int, referrer_id: int) -> None:
    if referred_id == referrer_id:
        return
    if not get_user(referrer_id):
        return
    with _db() as conn:
        exists = conn.execute(
            "SELECT 1 FROM referrals WHERE referred_id = ?", (referred_id,)
        ).fetchone()
        if exists:
            return
        conn.execute(
            "INSERT INTO referrals (referrer_id, referred_id, bonus_given) VALUES (?,?,?)",
            (referrer_id, referred_id, REFERRAL_BONUS),
        )
    add_score(referrer_id, REFERRAL_BONUS)
    log.info("Referral: %s invited %s → +%d pts", referrer_id, referred_id, REFERRAL_BONUS)


def get_referrals(referrer_id: int) -> list:
    with _db() as conn:
        return conn.execute("""
            SELECT u.first_name, u.username, r.created_at, r.bonus_given
            FROM   referrals r
            JOIN   users u ON u.user_id = r.referred_id
            WHERE  r.referrer_id = ?
            ORDER  BY r.created_at DESC
        """, (referrer_id,)).fetchall()


# ═══════════════════════════════════════════════════════════════════════════
#  CLICK VERIFICATION  (HMAC-SHA256)
# ═══════════════════════════════════════════════════════════════════════════

def _sign(user_id: int, clicks: int, ts: int) -> str:
    payload = f"{user_id}:{clicks}:{ts}"
    return hmac.new(
        CLICK_SECRET.encode(), payload.encode(), hashlib.sha256
    ).hexdigest()


def verify_click_batch(
    user_id: int,
    clicks: int,
    ts: int,
    signature: str,
    max_age: int = 30,
) -> bool:
    if abs(time.time() - ts) > max_age:
        return False
    if clicks <= 0 or clicks > MAX_ENERGY:
        return False
    return hmac.compare_digest(_sign(user_id, clicks, ts), signature)


# ═══════════════════════════════════════════════════════════════════════════
#  TELEGRAM BOT HANDLERS
# ═══════════════════════════════════════════════════════════════════════════

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    args = context.args or []

    upsert_user(user.id, user.username or "", user.first_name or "")

    # Referral processing
    if args and args[0].startswith("ref_"):
        try:
            referrer_id = int(args[0][4:])
            process_referral(user.id, referrer_id)
        except (ValueError, IndexError):
            pass

    db_user    = get_user(user.id)
    level_info = LEVELS[db_user["level"]]

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "🚀 Launch Space Earn",
            web_app=WebAppInfo(url=f"{MINI_APP_URL}?uid={user.id}"),
        )],
        [InlineKeyboardButton(
            "👥 Invite Friends",
            url=f"https://t.me/{context.bot.username}?start=ref_{user.id}",
        )],
    ])

    await update.message.reply_text(
        f"👋 Welcome, *{user.first_name}*!\n\n"
        f"🪐 Planet: *{level_info['name']}*\n"
        f"⭐ Score: *{db_user['score']:,}*\n\n"
        "Tap the planet, earn *$SPACE* coins and rise through the cosmos!\n"
        "Invite friends to collect *+10,000 pts* per referral. 🎁",
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user    = update.effective_user
    db_user = get_user(user.id)
    if not db_user:
        await update.message.reply_text("Use /start first.")
        return

    lv      = LEVELS[db_user["level"]]
    energy  = get_current_energy(db_user)
    next_lv = LEVELS[min(db_user["level"] + 1, len(LEVELS) - 1)]
    needed  = max(0, next_lv["min_score"] - db_user["score"])

    await update.message.reply_text(
        f"📊 *Your Stats*\n\n"
        f"🪐 Planet : *{lv['name']}*\n"
        f"⭐ Score  : *{db_user['score']:,}*\n"
        f"⚡ Energy : *{energy} / {MAX_ENERGY}*\n"
        f"💼 Wallet : `{db_user['wallet_address'] or 'Not connected'}`\n\n"
        f"🎯 Next   : *{next_lv['name']}* — need *{needed:,}* more pts",
        parse_mode="Markdown",
    )


async def cmd_referral(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user     = update.effective_user
    upsert_user(user.id, user.username or "", user.first_name or "")
    ref_link = f"https://t.me/{context.bot.username}?start=ref_{user.id}"
    refs     = get_referrals(user.id)

    text = (
        f"🔗 *Your Referral Link:*\n`{ref_link}`\n\n"
        f"👥 Total Referrals  : *{len(refs)}*\n"
        f"💰 Total Bonus Earned: *{len(refs) * REFERRAL_BONUS:,}* pts\n"
    )
    if refs:
        text += "\n*Recent Invites:*\n"
        for r in refs[:5]:
            name = r["first_name"] or r["username"] or "Pilot"
            text += f"  • {name}\n"

    await update.message.reply_text(text, parse_mode="Markdown")


# ═══════════════════════════════════════════════════════════════════════════
#  BUILD TELEGRAM APPLICATION (no updater / no polling)
# ═══════════════════════════════════════════════════════════════════════════

def build_telegram_app() -> Application:
    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .updater(None)          # webhook mode – no built-in updater
        .build()
    )
    app.add_handler(CommandHandler("start",    cmd_start))
    app.add_handler(CommandHandler("stats",    cmd_stats))
    app.add_handler(CommandHandler("referral", cmd_referral))
    app.add_handler(CommandHandler("ref",      cmd_referral))
    return app


# ═══════════════════════════════════════════════════════════════════════════
#  FASTAPI APP
# ═══════════════════════════════════════════════════════════════════════════

telegram_app: Application = None   # initialised in lifespan


@asynccontextmanager
async def lifespan(fastapi_app: FastAPI):
    """Startup / shutdown lifecycle."""
    global telegram_app

    # 1. Database
    init_db()

    # 2. Telegram bot
    telegram_app = build_telegram_app()
    await telegram_app.initialize()
    await telegram_app.start()

    # 3. Register webhook with Telegram
    await telegram_app.bot.set_webhook(
        url=WEBHOOK_FULL,
        allowed_updates=["message", "callback_query"],
        drop_pending_updates=True,
    )
    log.info("Webhook set → %s", WEBHOOK_FULL)

    yield  # ← app is running

    # Teardown
    await telegram_app.bot.delete_webhook()
    await telegram_app.stop()
    await telegram_app.shutdown()
    log.info("Bot shut down cleanly.")


app = FastAPI(title="Space Earn API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# ─── Helper ────────────────────────────────────────────────────────────────
def _json(data: dict, status: int = 200):
    from fastapi.responses import JSONResponse
    return JSONResponse(content=data, status_code=status)


def _parse_init_data(init_data: str) -> Optional[int]:
    """Extract user_id from Telegram WebApp initData string."""
    try:
        params = dict(
            pair.split("=", 1)
            for pair in init_data.split("&")
            if "=" in pair
        )
        user_obj = json.loads(params.get("user", "{}"))
        uid = int(user_obj.get("id", 0))
        return uid if uid else None
    except Exception:
        return None


# ═══════════════════════════════════════════════════════════════════════════
#  WEBHOOK ENDPOINT  (Telegram → this server)
# ═══════════════════════════════════════════════════════════════════════════

@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request):
    body = await request.json()
    update = Update.de_json(data=body, bot=telegram_app.bot)
    await telegram_app.process_update(update)
    return Response(status_code=200)


# ═══════════════════════════════════════════════════════════════════════════
#  MINI APP API ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════

@app.post("/api/sync")
async def api_sync(request: Request):
    """Mini App calls this on load to get full user state."""
    body     = await request.json()
    user_id  = _parse_init_data(body.get("initData", ""))
    if not user_id:
        return _json({"error": "Unauthorized"}, 401)

    user = get_user(user_id)
    if not user:
        return _json({"error": "User not found. Open the bot first."}, 404)

    energy   = get_current_energy(user)
    lv       = LEVELS[user["level"]]
    next_lv  = LEVELS[min(user["level"] + 1, len(LEVELS) - 1)]

    return _json({
        "user_id":              user_id,
        "score":                user["score"],
        "level":                user["level"],
        "level_name":           lv["name"],
        "level_image":          lv["image"],
        "next_level_name":      next_lv["name"],
        "next_level_score":     next_lv["min_score"],
        "energy":               energy,
        "max_energy":           MAX_ENERGY,
        "energy_recharge_secs": ENERGY_RECHARGE_SECS,
        "wallet_address":       user["wallet_address"],
    })


@app.post("/api/clicks")
async def api_clicks(request: Request):
    """Receives a HMAC-verified click batch from the Mini App."""
    body      = await request.json()
    user_id   = _parse_init_data(body.get("initData", ""))
    if not user_id:
        return _json({"error": "Unauthorized"}, 401)

    clicks    = int(body.get("clicks", 0))
    ts        = int(body.get("ts", 0))
    signature = str(body.get("sig", ""))

    if not verify_click_batch(user_id, clicks, ts, signature):
        return _json({"error": "Invalid or expired click signature"}, 400)

    if not deduct_energy(user_id, clicks):
        return _json({"error": "Insufficient energy"}, 400)

    score_delta = clicks   # 1 pt per tap — scale here if needed
    add_score(user_id, score_delta)

    with _db() as conn:
        conn.execute(
            "INSERT INTO click_log (user_id, clicks, score_delta, verified) VALUES (?,?,?,1)",
            (user_id, clicks, score_delta),
        )

    user = get_user(user_id)
    return _json({
        "ok":             True,
        "new_score":      user["score"],
        "new_level":      user["level"],
        "new_level_name": LEVELS[user["level"]]["name"],
        "new_level_image":LEVELS[user["level"]]["image"],
        "energy":         get_current_energy(user),
    })


@app.get("/api/sign_secret")
async def api_sign_secret(uid: int = 0):
    """
    Returns the HMAC secret so the Mini App can self-sign click batches.
    In a high-security setup you would validate the session here too.
    """
    if not uid:
        return _json({"error": "Missing uid"}, 400)
    return _json({"secret": CLICK_SECRET, "ts": int(time.time())})


@app.post("/api/wallet/connect")
async def api_wallet_connect(request: Request):
    body    = await request.json()
    user_id = _parse_init_data(body.get("initData", ""))
    if not user_id:
        return _json({"error": "Unauthorized"}, 401)

    wallet = str(body.get("wallet_address", "")).strip()
    if len(wallet) < 10:
        return _json({"error": "Invalid wallet address"}, 400)

    with _db() as conn:
        conn.execute(
            "UPDATE users SET wallet_address = ? WHERE user_id = ?",
            (wallet, user_id),
        )
    return _json({"ok": True, "wallet_address": wallet})


@app.post("/api/wallet/disconnect")
async def api_wallet_disconnect(request: Request):
    body    = await request.json()
    user_id = _parse_init_data(body.get("initData", ""))
    if not user_id:
        return _json({"error": "Unauthorized"}, 401)

    with _db() as conn:
        conn.execute(
            "UPDATE users SET wallet_address = NULL WHERE user_id = ?",
            (user_id,),
        )
    return _json({"ok": True})


@app.get("/api/referrals")
async def api_referrals(request: Request):
    init_data = request.query_params.get("initData", "")
    user_id   = _parse_init_data(init_data)
    if not user_id:
        return _json({"error": "Unauthorized"}, 401)

    bot_info = await telegram_app.bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    refs     = get_referrals(user_id)

    return _json({
        "ref_link":    ref_link,
        "total":       len(refs),
        "bonus_earned": len(refs) * REFERRAL_BONUS,
        "referrals": [
            {
                "name":  r["first_name"] or r["username"] or "Pilot",
                "bonus": r["bonus_given"],
                "date":  datetime.fromtimestamp(r["created_at"]).strftime("%Y-%m-%d"),
            }
            for r in refs
        ],
    })


@app.get("/api/leaderboard")
async def api_leaderboard():
    with _db() as conn:
        rows = conn.execute("""
            SELECT user_id, first_name, username, score, level
            FROM   users
            ORDER  BY score DESC
            LIMIT  50
        """).fetchall()
    return _json({
        "leaderboard": [
            {
                "rank":    i + 1,
                "user_id": r["user_id"],
                "name":    r["first_name"] or r["username"] or "Pilot",
                "score":   r["score"],
                "level":   LEVELS[r["level"]]["name"],
            }
            for i, r in enumerate(rows)
        ]
    })


@app.get("/health")
async def health():
    """Ping endpoint – Render / Railway use this to verify the app is up."""
    return {"status": "ok", "service": "space_earn"}


# ═══════════════════════════════════════════════════════════════════════════
#  ENTRY POINT  (local dev: `python space_earn_bot.py`)
# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("space_earn_bot:app", host="0.0.0.0", port=PORT, reload=False)
