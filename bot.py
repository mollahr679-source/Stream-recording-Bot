import os
import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

BOT_TOKEN = os.environ.get("TG_BOT_TOKEN", "").strip()
GH_PAT = os.environ.get("GH_PAT", "").strip()
GH_REPO = os.environ.get("GH_REPO", "").strip()
WORKFLOW_FILE = "record.yml"
ALLOWED_CHAT_ID = os.environ.get("TG_CHAT_ID", "").strip()

GITHUB_API = "https://api.github.com"

# স্টেট ট্র্যাক করার জন্য: user_id -> dict
USER_SESSIONS: dict[int, dict] = {}


def gh_headers() -> dict:
    return {
        "Authorization": f"Bearer {GH_PAT}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def is_authorized(update: Update) -> bool:
    if not ALLOWED_CHAT_ID:
        return True
    chat_id = str(update.effective_chat.id) if update.effective_chat else ""
    user_id = str(update.effective_user.id) if update.effective_user else ""
    return ALLOWED_CHAT_ID in {chat_id, user_id}


def trigger_workflow(stream_url: str, title: str, drm_key: str) -> tuple[bool, str]:
    url = f"{GITHUB_API}/repos/{GH_REPO}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    payload = {
        "ref": "main",
        "inputs": {
            "stream_url": stream_url,
            "title": title,
            "drm_key": drm_key,
        },
    }
    try:
        res = requests.post(url, headers=gh_headers(), json=payload, timeout=20)
        if res.status_code in (200, 201, 204):
            return True, "GitHub Actions-এ রেকর্ডিং শুরু হয়েছে!"
        return False, f"GitHub API Error ({res.status_code}): {res.text}"
    except Exception as e:
        return False, f"রিকোয়েস্ট ফেল করেছে: {e}"


def set_stop_flag(value: str = "true") -> tuple[bool, str]:
    url = f"{GITHUB_API}/repos/{GH_REPO}/actions/variables/RECORD_STOP"
    payload = {"name": "RECORD_STOP", "value": value}
    try:
        res = requests.patch(url, headers=gh_headers(), json=payload, timeout=20)
        if res.status_code == 404:
            res = requests.post(
                f"{GITHUB_API}/repos/{GH_REPO}/actions/variables",
                headers=gh_headers(),
                json=payload,
                timeout=20,
            )
        if res.status_code in (200, 201, 204):
            return True, "Stop সিগন্যাল পাঠানো হয়েছে! রেকর্ডিং শেষ হয়ে Gofile লিংক আসবে।"
        return False, f"Stop ভেরিয়েবল আপডেট হয়নি ({res.status_code}): {res.text}"
    except Exception as e:
        return False, f"Stop সিগন্যাল পাঠাতে সমস্যা হয়েছে: {e}"


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        await update.message.reply_text("আপনার এই বট ব্যবহারের অনুমতি নেই।")
        return

    user_id = update.effective_user.id
    USER_SESSIONS[user_id] = {"step": "waiting_url"}
    await update.message.reply_text(
        "লাইভ স্ট্রিম রেকর্ডার বটে স্বাগতম!\n\n"
        "১ম ধাপ: আপনার **.m3u8** অথবা **.mpd** স্ট্রিম লিংকটি পাঠান।"
    )


async def stop_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        await update.message.reply_text("আপনার এই বট ব্যবহারের অনুমতি নেই।")
        return

    ok, msg = set_stop_flag("true")
    await update.message.reply_text(msg if ok else f"❌ {msg}")


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_authorized(update):
        return

    user_id = update.effective_user.id
    text = (update.message.text or "").strip()
    session = USER_SESSIONS.get(user_id)

    if not session:
        await update.message.reply_text("নতুন রেকর্ডিং শুরু করতে /start লিখুন।")
        return

    step = session.get("step")

    if step == "waiting_url":
        if not (text.startswith("http://") or text.startswith("https://")):
            await update.message.reply_text("সঠিক http/https স্ট্রিম লিংক পাঠান।")
            return
        session["stream_url"] = text
        session["step"] = "waiting_title"
        await update.message.reply_text(
            "২য় ধাপ: রেকর্ডিংয়ের একটি **Title** (নাম) লিখুন।"
        )

    elif step == "waiting_title":
        session["title"] = text if text else "recording"
        session["step"] = "waiting_drm"
        await update.message.reply_text(
            "৩য় ধাপ: **DRM Key** থাকলে দিন (যেমন `key_id:key` বা শুধু key)।\n"
            "DRM না থাকলে `skip` অথবা `none` লিখুন।"
        )

    elif step == "waiting_drm":
        drm_val = "" if text.lower() in {"skip", "none", "no", "-"} else text
        session["drm_key"] = drm_val
        session["step"] = "ready"

        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton("▶️ Start Recording", callback_data="start_rec")]]
        )
        summary = (
            "সব তথ্য রেডি:\n"
            f"• Title: {session['title']}\n"
            f"• DRM: {'Provided' if drm_val else 'None'}\n"
            f"• Link: {session['stream_url']}\n\n"
            "শুরু করতে নিচের বাটনে চাপুন:"
        )
        await update.message.reply_text(summary, reply_markup=keyboard)


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if not is_authorized(update):
        await query.edit_message_text("অনুমতি নেই।")
        return

    user_id = update.effective_user.id
    session = USER_SESSIONS.get(user_id)

    if query.data == "start_rec":
        if not session or session.get("step") != "ready":
            await query.edit_message_text("সেশন পাওয়া যায়নি। আবার /start দিয়ে শুরু করুন।")
            return

        # নতুন রেকর্ডিং শুরুর আগে RECORD_STOP false নিশ্চিত করা
        set_stop_flag("false")

        ok, msg = trigger_workflow(
            stream_url=session["stream_url"],
            title=session["title"],
            drm_key=session["drm_key"],
        )
        USER_SESSIONS.pop(user_id, None)

        if ok:
            await query.edit_message_text(
                f"✅ {msg}\n"
                f"Title: {session['title']}\n\n"
                "লাইভ আপডেট এখানে আসবে। থামাতে /stop লিখুন।"
            )
        else:
            await query.edit_message_text(f"❌ {msg}")


def main() -> None:
    if not BOT_TOKEN or not GH_PAT or not GH_REPO:
        raise RuntimeError("TG_BOT_TOKEN, GH_PAT, এবং GH_REPO এনভায়রনমেন্ট ভেরিয়েবল সেট করুন।")

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("stop", stop_cmd))
    app.add_handler(CallbackQueryHandler(handle_button))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("Bot is running...")
    app.run_polling()


if __name__
