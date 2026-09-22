"""
Telegram Ads Manager Bot
=========================

A Telegram bot (built with python-telegram-bot) that lets you manage your
Telegram Ads account (create ads, list them, check stats, pause/resume,
submit for review) straight from a chat.

IMPORTANT — read this before running:
--------------------------------------
Telegram's Ads Platform API is not fully published in the public Bot API
docs. The `Ad` object schema you supplied (ad_id, title, cpm, placement,
status, etc.) matches Telegram's own Bot-API style, so this bot calls the
ads endpoints the same way regular Bot API methods are called:

    https://api.telegram.org/bot<ADS_API_TOKEN>/<METHOD_NAME>

The exact method names (getAds, createAd, editAd, submitAdForReview, ...)
are my best-guess mapping onto the fields you gave me. If your real API
access uses different method names or a different base URL, just edit the
constants in the `AdsAPIClient` section below — the rest of the bot will
keep working unchanged.

Setup
-----
1. pip install -r requirements.txt
2. Create a regular Telegram bot via @BotFather to get BOT_TOKEN (this is
   the bot your users will chat with).
3. Get your Ads API access token (from your Telegram Ads account / manager)
   and put it in ADS_API_TOKEN.
4. Put both tokens in a .env file (see .env.example) or environment
   variables.
5. Run: python ads_bot.py

Commands
--------
/start          - welcome + help
/myads          - list all ads in the account with status/budget/views
/ad <ad_id>     - full details for one ad
/pause <ad_id>  - pause an active ad
/resume <ad_id> - resume a paused ad
/submit <ad_id> - submit a ready_for_review ad for review
/newad          - guided, step-by-step flow to create a new ad
/cancel         - cancel the /newad flow
"""

import logging
import os
from dataclasses import dataclass, field
from typing import Any, Optional

import requests
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("ads_bot")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
ADS_API_TOKEN = os.environ.get("ADS_API_TOKEN", "")
# Base URL follows the same shape as the regular Bot API. Change here if
# your Ads API access uses a different host.
ADS_API_BASE_URL = os.environ.get(
    "ADS_API_BASE_URL", "https://api.telegram.org/bot{token}"
)

# --- Method name mapping -----------------------------------------------
# Edit these if your actual API uses different method names.
METHOD_GET_ADS = "getAds"
METHOD_GET_AD = "getAd"
METHOD_CREATE_AD = "createAd"
METHOD_EDIT_AD = "editAd"
METHOD_SUBMIT_FOR_REVIEW = "submitAdForReview"
METHOD_PAUSE_AD = "editAd"   # pause == editAd with is_paused=True
METHOD_RESUME_AD = "editAd"  # resume == editAd with is_paused=False


class AdsAPIError(Exception):
    pass


class AdsAPIClient:
    """Thin wrapper around the Telegram Ads Platform API."""

    def __init__(self, token: str, base_url_template: str):
        if not token:
            raise ValueError("ADS_API_TOKEN is not set")
        self.base_url = base_url_template.format(token=token)

    def _call(self, method: str, **params: Any) -> Any:
        url = f"{self.base_url}/{method}"
        # Drop None values so we don't send empty optional fields.
        payload = {k: v for k, v in params.items() if v is not None}
        resp = requests.post(url, json=payload, timeout=20)
        data = resp.json()
        if not data.get("ok", False):
            raise AdsAPIError(data.get("description", f"{method} failed"))
        return data.get("result")

    def get_ads(self) -> list[dict]:
        result = self._call(METHOD_GET_ADS)
        return result if isinstance(result, list) else result.get("ads", [])

    def get_ad(self, ad_id: int) -> dict:
        return self._call(METHOD_GET_AD, ad_id=ad_id)

    def create_ad(
        self,
        title: str,
        text: str,
        promote_url: str,
        cpm: float,
        placement: str = "channel_post",
    ) -> dict:
        return self._call(
            METHOD_CREATE_AD,
            title=title,
            text=text,
            promote_url=promote_url,
            cpm=cpm,
            placement=placement,
        )

    def set_paused(self, ad_id: int, paused: bool) -> dict:
        return self._call(METHOD_EDIT_AD, ad_id=ad_id, is_paused=paused)

    def submit_for_review(self, ad_id: int) -> dict:
        return self._call(METHOD_SUBMIT_FOR_REVIEW, ad_id=ad_id)


ads_client: Optional[AdsAPIClient] = None


def get_client() -> AdsAPIClient:
    global ads_client
    if ads_client is None:
        ads_client = AdsAPIClient(ADS_API_TOKEN, ADS_API_BASE_URL)
    return ads_client


# --- Formatting helpers --------------------------------------------------

STATUS_EMOJI = {
    "active": "🟢",
    "stopped": "⚪️",
    "ready_for_review": "🟡",
    "in_review": "🟡",
    "declined": "🔴",
    "on_hold": "🟠",
}


def format_ad_summary(ad: dict) -> str:
    emoji = STATUS_EMOJI.get(ad.get("status", ""), "⚫️")
    return (
        f"{emoji} <b>{ad.get('title', 'Untitled')}</b> (id: {ad.get('ad_id')})\n"
        f"   Status: {ad.get('status')}\n"
        f"   CPM: {ad.get('cpm')} {ad.get('currency', '')}\n"
        f"   Spent: {ad.get('spent_budget', 0)} / remaining: {ad.get('remaining_budget', 0)}\n"
        f"   Views: {ad.get('views', 0)}  Clicks: {ad.get('clicks', 0)}"
    )


def format_ad_details(ad: dict) -> str:
    lines = [format_ad_summary(ad), "", f"Placement: {ad.get('placement')}"]
    if ad.get("action_type"):
        lines.append(f"Tracked action: {ad['action_type']} (actions: {ad.get('actions', 0)})")
    if ad.get("decline_reason"):
        reason = ad["decline_reason"]
        lines.append(f"Decline reason: {reason.get('text')}")
    if ad.get("daily_budget_limit"):
        lines.append(
            f"Daily budget: {ad.get('daily_spent_budget', 0)} / {ad['daily_budget_limit']}"
        )
    lines.append(f"Promoted URL: {ad.get('promote_url')}")
    return "\n".join(lines)


def ad_action_keyboard(ad: dict) -> InlineKeyboardMarkup:
    ad_id = ad.get("ad_id")
    status = ad.get("status")
    buttons = []
    if status == "active":
        buttons.append(InlineKeyboardButton("⏸ Pause", callback_data=f"pause:{ad_id}"))
    elif status == "stopped":
        buttons.append(InlineKeyboardButton("▶️ Resume", callback_data=f"resume:{ad_id}"))
    if status == "ready_for_review":
        buttons.append(InlineKeyboardButton("📤 Submit for review", callback_data=f"submit:{ad_id}"))
    buttons.append(InlineKeyboardButton("🔄 Refresh", callback_data=f"refresh:{ad_id}"))
    return InlineKeyboardMarkup([buttons]) if buttons else InlineKeyboardMarkup([[]])


# --- Command handlers ------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_html(
        "👋 <b>Telegram Ads Manager</b>\n\n"
        "/myads – list all ads\n"
        "/ad &lt;ad_id&gt; – view one ad\n"
        "/newad – create a new ad\n"
        "/pause &lt;ad_id&gt; – pause an ad\n"
        "/resume &lt;ad_id&gt; – resume an ad\n"
        "/submit &lt;ad_id&gt; – submit for review\n"
    )


async def myads(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        ads = get_client().get_ads()
    except AdsAPIError as e:
        await update.message.reply_text(f"❌ Could not fetch ads: {e}")
        return
    except Exception as e:
        logger.exception("Failed to fetch ads")
        await update.message.reply_text(f"❌ Unexpected error: {e}")
        return

    if not ads:
        await update.message.reply_text("No ads found in this account yet. Try /newad.")
        return

    text = "\n\n".join(format_ad_summary(ad) for ad in ads)
    await update.message.reply_html(text)


async def ad_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /ad <ad_id>")
        return
    try:
        ad_id = int(context.args[0])
        ad = get_client().get_ad(ad_id)
    except ValueError:
        await update.message.reply_text("ad_id must be a number.")
        return
    except AdsAPIError as e:
        await update.message.reply_text(f"❌ {e}")
        return

    await update.message.reply_html(
        format_ad_details(ad), reply_markup=ad_action_keyboard(ad)
    )


async def pause_ad(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _toggle_pause(update, context, paused=True)


async def resume_ad(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _toggle_pause(update, context, paused=False)


async def _toggle_pause(update: Update, context: ContextTypes.DEFAULT_TYPE, paused: bool) -> None:
    if not context.args:
        await update.message.reply_text(f"Usage: /{'pause' if paused else 'resume'} <ad_id>")
        return
    try:
        ad_id = int(context.args[0])
        ad = get_client().set_paused(ad_id, paused)
    except ValueError:
        await update.message.reply_text("ad_id must be a number.")
        return
    except AdsAPIError as e:
        await update.message.reply_text(f"❌ {e}")
        return
    verb = "Paused" if paused else "Resumed"
    await update.message.reply_html(f"✅ {verb} ad {ad_id}.\n\n{format_ad_summary(ad)}")


async def submit_ad(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not context.args:
        await update.message.reply_text("Usage: /submit <ad_id>")
        return
    try:
        ad_id = int(context.args[0])
        ad = get_client().submit_for_review(ad_id)
    except ValueError:
        await update.message.reply_text("ad_id must be a number.")
        return
    except AdsAPIError as e:
        await update.message.reply_text(f"❌ {e}")
        return
    await update.message.reply_html(f"📤 Submitted for review.\n\n{format_ad_summary(ad)}")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    action, ad_id_str = query.data.split(":")
    ad_id = int(ad_id_str)
    try:
        client = get_client()
        if action == "pause":
            ad = client.set_paused(ad_id, True)
        elif action == "resume":
            ad = client.set_paused(ad_id, False)
        elif action == "submit":
            ad = client.submit_for_review(ad_id)
        else:  # refresh
            ad = client.get_ad(ad_id)
    except AdsAPIError as e:
        await query.edit_message_text(f"❌ {e}")
        return

    await query.edit_message_text(
        format_ad_details(ad),
        parse_mode="HTML",
        reply_markup=ad_action_keyboard(ad),
    )


# --- /newad conversation ----------------------------------------------------

TITLE, TEXT, URL, CPM, PLACEMENT = range(5)


@dataclass
class NewAdDraft:
    title: str = ""
    text: str = ""
    promote_url: str = ""
    cpm: float = 0.0


async def newad_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"] = NewAdDraft()
    await update.message.reply_text(
        "Let's create a new ad. Send /cancel anytime to stop.\n\nWhat's the ad title?"
    )
    return TITLE


async def newad_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"].title = update.message.text.strip()
    await update.message.reply_text("Got it. Now send the ad text.")
    return TEXT


async def newad_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"].text = update.message.text.strip()
    await update.message.reply_text("What's the promoted URL (channel, post, bot or website)?")
    return URL


async def newad_url(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["draft"].promote_url = update.message.text.strip()
    await update.message.reply_text("What CPM (price per 1000 impressions) do you want to set? e.g. 2.5")
    return CPM


async def newad_cpm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    try:
        context.user_data["draft"].cpm = float(update.message.text.strip())
    except ValueError:
        await update.message.reply_text("Please send a number, e.g. 2.5")
        return CPM

    keyboard = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Channel post", callback_data="placement:channel_post")],
            [InlineKeyboardButton("Bot banner", callback_data="placement:bot_banner")],
            [InlineKeyboardButton("Search result", callback_data="placement:search_result")],
            [InlineKeyboardButton("Video banner", callback_data="placement:video_banner")],
        ]
    )
    await update.message.reply_text("Choose a placement:", reply_markup=keyboard)
    return PLACEMENT


async def newad_placement(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()
    placement = query.data.split(":")[1]
    draft: NewAdDraft = context.user_data["draft"]

    try:
        ad = get_client().create_ad(
            title=draft.title,
            text=draft.text,
            promote_url=draft.promote_url,
            cpm=draft.cpm,
            placement=placement,
        )
    except AdsAPIError as e:
        await query.edit_message_text(f"❌ Could not create ad: {e}")
        return ConversationHandler.END

    await query.edit_message_text(
        "✅ Ad created!\n\n" + format_ad_details(ad),
        parse_mode="HTML",
        reply_markup=ad_action_keyboard(ad),
    )
    context.user_data.pop("draft", None)
    return ConversationHandler.END


async def newad_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("draft", None)
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


def build_app() -> Application:
    if not BOT_TOKEN:
        raise SystemExit("BOT_TOKEN is not set. See .env.example.")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("myads", myads))
    app.add_handler(CommandHandler("ad", ad_detail))
    app.add_handler(CommandHandler("pause", pause_ad))
    app.add_handler(CommandHandler("resume", resume_ad))
    app.add_handler(CommandHandler("submit", submit_ad))
    app.add_handler(CallbackQueryHandler(button_handler, pattern=r"^(pause|resume|submit|refresh):"))

    conv = ConversationHandler(
        entry_points=[CommandHandler("newad", newad_start)],
        states={
            TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_title)],
            TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_text)],
            URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_url)],
            CPM: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_cpm)],
            PLACEMENT: [CallbackQueryHandler(newad_placement, pattern=r"^placement:")],
        },
        fallbacks=[CommandHandler("cancel", newad_cancel)],
    )
    app.add_handler(conv)

    return app


if __name__ == "__main__":
    application = build_app()
    logger.info("Starting Ads Manager bot...")
    application.run_polling()
