# Telegram Ads Manager Bot

A Telegram chat bot for managing your Telegram Ads account: list ads, view
details, create new ads, pause/resume, and submit for review.

## ⚠️ Important note on the API

Telegram's Ads Platform API isn't fully published, so this bot calls it
the same way as the regular Bot API (`https://api.telegram.org/bot<token>/METHOD_NAME`),
using method names inferred from the `Ad` object schema you provided
(`getAds`, `getAd`, `createAd`, `editAd`, `submitAdForReview`). If your real
access uses different method/endpoint names, edit the constants near the
top of `ads_bot.py` (`METHOD_GET_ADS`, `METHOD_CREATE_AD`, etc.) — everything
else works unchanged.

## Setup

1. **Install dependencies**
   ```bash
   python3 -m venv venv
   source venv/bin/activate      # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Create your chat bot**
   Talk to [@BotFather](https://t.me/BotFather) on Telegram → `/newbot` →
   copy the token it gives you.

3. **Get your Ads API token**
   This comes from your Telegram Ads account / account manager. It's
   separate from the chat bot token above.

4. **Configure**
   ```bash
   cp .env.example .env
   ```
   Then edit `.env` and fill in `BOT_TOKEN` and `ADS_API_TOKEN`.

5. **Run**
   ```bash
   python ads_bot.py
   ```
   Open Telegram, find your bot, send `/start`.

## Commands

| Command | What it does |
|---|---|
| `/start` | Shows the help menu |
| `/myads` | Lists every ad in the account with status, budget, views, clicks |
| `/ad <ad_id>` | Full detail view of one ad, with inline pause/resume/submit buttons |
| `/newad` | Step-by-step guided flow to create a new ad (title → text → URL → CPM → placement) |
| `/pause <ad_id>` | Pauses an active ad |
| `/resume <ad_id>` | Resumes a paused ad |
| `/submit <ad_id>` | Submits a `ready_for_review` ad for review |
| `/cancel` | Cancels the `/newad` flow |

## Deploying so it stays running

Locally, `python ads_bot.py` uses polling and works fine while your machine
is on. For 24/7 uptime, run it on a small VPS or container with a process
manager (systemd, `pm2`, or Docker) so it restarts automatically. Webhooks
are also supported by `python-telegram-bot` if you'd rather not poll —
ask me if you want that version instead.

## Extending it

- Add `/stats <ad_id>` to pull a time-series if your API exposes one.
- Add photo/video upload support (`AdPhoto` / `AdVideo` fields) via
  `context.bot.send_photo` + a file-upload step in `/newad`.
- Add a `/schedule <ad_id>` command wired to `AdSchedule` / `week_hours_mask`.
