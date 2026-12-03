import asyncio
import io
import logging
import os
import re
from pathlib import Path

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from urban_analytics.quality.datasets import DATASETS
from urban_analytics.quality.report import html_report, telegram_summary
from urban_analytics.quality.runner import run_checks

MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
DEFAULT_MONTH = os.environ.get("QUALITY_MONTH", "2024-01")
DATA_DIR = Path(os.environ.get("QUALITY_DATA_DIR", "data"))
PROJECT_ROOT = Path(os.environ.get("QUALITY_PROJECT_ROOT", "."))
ALL = "all"


def allowed_chats() -> set[int]:
    return {int(value) for value in os.environ.get("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if value.strip()}


def is_allowed(update: Update) -> bool:
    chats = allowed_chats()
    return not chats or update.effective_chat.id in chats


def keyboard(month: str) -> InlineKeyboardMarkup:
    buttons = [[InlineKeyboardButton(dataset.title, callback_data=f"check:{name}:{month}")]
               for name, dataset in DATASETS.items()]
    buttons.append([InlineKeyboardButton("All datasets", callback_data=f"check:{ALL}:{month}")])
    return InlineKeyboardMarkup(buttons)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Data quality bot for the urban analytics project.\n\n"
        "/check – choose a dataset and run Great Expectations\n"
        "/check 2024-03 – the same for another month\n\n"
        f"Your chat id: {update.effective_chat.id}"
    )


async def check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_allowed(update):
        await update.message.reply_text("This chat is not allowed to run checks.")
        return
    month = context.args[0] if context.args else DEFAULT_MONTH
    if not MONTH_PATTERN.match(month):
        await update.message.reply_text("Month must look like 2024-01.")
        return
    await update.message.reply_text(f"Which dataset should I check for {month}?", reply_markup=keyboard(month))


async def run_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, choice, month = query.data.split(":")
    datasets = list(DATASETS) if choice == ALL else [choice]
    titles = ", ".join(DATASETS[name].title for name in datasets)
    await query.edit_message_text(f"⏳ Running checks for {titles} · {month}…")

    results = []
    for name in datasets:
        try:
            result = await asyncio.to_thread(run_checks, name, month, DATA_DIR, PROJECT_ROOT)
        except Exception as error:
            logging.exception("check failed for %s", name)
            await query.message.reply_text(f"⚠️ {DATASETS[name].title}: could not run the checks ({error})")
            continue
        results.append(result)
        await query.message.reply_text(telegram_summary(result), parse_mode=ParseMode.HTML)

    if results:
        report = io.BytesIO(html_report(results).encode("utf-8"))
        report.name = f"data_quality_{choice}_{month}.html"
        await query.message.reply_document(report, caption="Full report – open in a browser")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    application = Application.builder().token(os.environ["TELEGRAM_BOT_TOKEN"]).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("check", check))
    application.add_handler(CallbackQueryHandler(run_selected, pattern=r"^check:"))
    application.run_polling()


if __name__ == "__main__":
    main()
