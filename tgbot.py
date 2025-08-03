import os
import sys
import re
import logging
import certifi
import pdfplumber
from PyPDF2 import PdfReader
from telegram import Update, ForceReply
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters
)
import g4f
import pandas as pd

g4f.check_version = False
g4f.debug.logging = True
os.environ['CURL_CA_BUNDLE'] = certifi.where()
cookie_dir = os.path.join(os.getenv('APPDATA', ''), 'g4f', 'cookies')
os.makedirs(cookie_dir, exist_ok=True)

# Telegram Token
# Use os.env or paste your token like a string
TELEGRAM_TOKEN = '8263444419:AAGlU8ZzEvOUp91pyfl-nonWRgh1J0s1-sI'

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

CHOOSING, TYPING_BACKGROUND, ASKING = range(3)

PDF_PATHS = {
    'AI': 'pdfs/AI.pdf',
    'AI_PRODUCT': 'pdfs/AI_PRODUCT.pdf'
}

data_store = {
    'program': None,
    'plan_table_text': '',
    'plan_full_text': '',
    'background': ''
}

def extract_plan_text(path: str) -> str:
    reader = PdfReader(path)
    all_lines = []
    for i, page in enumerate(reader.pages):
        try:
            text = page.extract_text()
        except Exception:
            continue
        if not text:
            continue
        lines = text.splitlines()
        for line in lines:
            match = re.search(r'(.*?)\s(\d)(\d{3})$', line)
            if match:
                name = match.group(1).strip()
                zed = match.group(2)
                hours = match.group(3)
                all_lines.append(f"{name} {zed} з.ед., {hours} ч.")
            else:
                all_lines.append(line)
    return '\n'.join(all_lines)

def extract_full_text(path: str) -> str:
    texts = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            txt = page.extract_text() or ''
            texts.append(txt)
    return '\n'.join(texts)

async def call_gpt(prompt: str) -> str:
    from g4f.client import Client
    from g4f.Provider import __providers__
    for provider in __providers__:
        try:
            client = Client(provider=provider)
            resp = client.chat.completions.create(
                model='gpt-4o-mini',
                messages=[{'role':'user','content':prompt}],
                stream=False
            )
            if hasattr(resp, 'choices') and resp.choices:
                return resp.choices[0].message.content
            return str(resp)
        except Exception as e:
            logger.warning(f"Provider {provider.__name__} failed: {e}")
    return 'Все провайдеры не сработали.'

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        'Здравствуйте! Выберите программу: AI или AI_PRODUCT',
        reply_markup=ForceReply(selective=True)
    )
    return CHOOSING

async def choose_program(update: Update, context: ContextTypes.DEFAULT_TYPE):
    choice = update.message.text.strip().upper()
    if choice not in PDF_PATHS:
        await update.message.reply_text('Введите AI или AI_PRODUCT.')
        return CHOOSING
    path = PDF_PATHS[choice]
    if not os.path.exists(path):
        await update.message.reply_text(f'Не найден {path}')
        return CHOOSING

    data_store['plan_table_text'] = extract_plan_text(path)
    data_store['plan_full_text'] = extract_full_text(path)
    data_store['program'] = choice

    await update.message.reply_text(
        f'План {choice} загружен. Опишите бэкграунд.',
        reply_markup=ForceReply(selective=True)
    )
    return TYPING_BACKGROUND

async def background(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data_store['background'] = update.message.text.strip()
    await update.message.reply_text('Бэкграунд сохранён. Используйте /ask или /recommend')
    return ASKING

async def ask(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = " ".join(context.args).strip()
    if not q:
        return await update.message.reply_text("Укажите вопрос.")

    prompt = (
        f"У тебя есть учебный план (структурированный так):\n"
        f"{data_store['plan_table_text']}\n\n"
        f"Вопрос: {q}\n"
        "Ответь, ссылаясь на строки плана, и выводи нагрузку в формате «<з.ед.> з.ед., <часы> ч.»"
    )
    res = await call_gpt(prompt)
    await update.message.reply_text(res)

async def recommend(update: Update, context: ContextTypes.DEFAULT_TYPE):
    bg = data_store['background']
    if not bg:
        return await update.message.reply_text("Сначала опишите бэкграунд.")
    prompt = (
        f"У тебя есть учебный план:\n{data_store['plan_table_text']}\n\n"
        f"Бэкграунд: {bg}\n"
        "Предложи 3 элективных курса и объясни выбор, включая нагрузку в формате «<з.ед.> з.ед., <часы> ч.»"
    )
    res = await call_gpt(prompt)
    await update.message.reply_text(res)

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text('Пока!')
    return ConversationHandler.END

if __name__ == '__main__':
    app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    conv = ConversationHandler(
        entry_points=[CommandHandler('start', start)],
        states={
            CHOOSING: [MessageHandler(filters.TEXT & ~filters.COMMAND, choose_program)],
            TYPING_BACKGROUND: [MessageHandler(filters.TEXT & ~filters.COMMAND, background)],
            ASKING: [
                CommandHandler('ask', ask),
                CommandHandler('recommend', recommend)
            ]
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )
    app.add_handler(conv)
    app.run_polling()