"""Backend config — env-driven, with safe defaults for local dev."""
import os
from pathlib import Path

ROOT = Path(__file__).parent.parent  # padel-mini-app/frontend/

# DB path — points at the sandbox copy by default. Override via env when
# we want to flip to prod DB later.
DB_PATH = os.getenv("DB_PATH", "/home/ubuntu/padel-mini-app/padel-dev.db")

# Telegram bot token — used to validate WebApp initData (HMAC-SHA256).
# In dev we keep it in .env at /home/ubuntu/padel-mini-app/.env (not committed).
BOT_TOKEN = os.getenv("BOT_TOKEN", "")

# Bot @username used to build invite deep links (https://t.me/<username>?start=…).
# Dev → PadelMastersDev_bot, prod → PadelMasters_bot.
BOT_USERNAME = os.getenv("BOT_USERNAME", "PadelMasters_bot")

# Vercel/preview URLs that are allowed to hit the API. Comma-separated env.
# In dev we open localhost too.
CORS_ORIGINS = [
    o.strip() for o in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,"
        "http://127.0.0.1:5173,"
        "https://web.telegram.org,"
        "https://padel-mini-app.vercel.app",
    ).split(",") if o.strip()
]
# Vercel previews change URL on every PR. Two URL shapes exist:
#   1. <project>-<branch>.vercel.app — e.g. padel-mini-app-mu.vercel.app
#   2. <project>-<hash>-<team>-projects.vercel.app — team-scoped previews,
#      e.g. padel-mini-2bi2qaeb4-xenonpro90s-projects.vercel.app
# Both project-name forms (`padel-mini-app` and the truncated `padel-mini`)
# are accepted via this regex. Anchored to .vercel.app so nothing else slips in.
CORS_ORIGIN_REGEX = os.getenv(
    "CORS_ORIGIN_REGEX",
    r"https://padel-mini[a-z0-9-]*\.vercel\.app",
)

# Validate Telegram initData. Disabled in dev so we can hit endpoints from
# curl/browser without a real Telegram session. In production set to "1".
REQUIRE_TELEGRAM_AUTH = os.getenv("REQUIRE_TELEGRAM_AUTH", "0") == "1"

# Brand of this instance. Beyond colours it selects which optional features are
# on: FCE doubles as a networking surface for the league, the padel club does
# not need social profiles.
BRAND = os.getenv("BRAND", "padel")
# The FCE cup as a whole — the strip, the cup page, free games, the admin
# tools. Off unless switched on per instance: the launch moved from 15 Dec to
# 1 Jan, so it lives on dev until then (Roman, 2026-12-13).
FCE_CUP = os.getenv("FCE_CUP", "0") == "1" and BRAND != "fce"

FEATURES = {
    "social": BRAND == "fce",
    "fce_cup": FCE_CUP,
}

# Sponsor presence on the cards the club sends after every tournament. Off by
# default and switched on per instance, because the cards go out the same
# evening: the logo must not appear before the programme is announced. Never
# applies to the FCE instance itself, where it would be the club's own mark.
FCE_SPONSOR = os.getenv("FCE_SPONSOR", "0") == "1" and FCE_CUP

# Where a player goes to register. The real one carries FCE's promo code for
# the $1 000 of commission-free volume, so it lives in config and can be
# swapped without touching the app (Roman, 2026-11-25).
FCE_SIGNUP_URL = os.getenv("FCE_SIGNUP_URL", "https://fce.global/signup?ref=padelmasters")

# Free games are earned from this club-local date on: the programme opens with
# the cup quarter. Launch moved from 15 Dec to 1 Jan (Roman, 2026-12-13), so the
# evenings before it pay nothing even once the cup is switched on.
FCE_VOUCHERS_FROM = os.getenv("FCE_VOUCHERS_FROM", "2027-01-01")
