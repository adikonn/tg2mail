import logging
import os
import json
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from telethon import TelegramClient, events
from telethon.tl.types import User, Chat, Channel
from telethon.sessions import StringSession
from telethon.utils import get_peer_id

import asyncio
from datetime import datetime

# Настройка логирования
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('telegram_bot.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Конфигурация Telegram
API_ID = 22969094
API_HASH = ""
SESSION = ""

# Конфигурация email
SMTP_SERVER = 'smtp.yandex.com'
SMTP_PORT = 587
EMAIL_FROM = 'mail@yandex.ru'
EMAIL_PASSWORD = ''
EMAIL_TO = 'mail@gmail.com'

WHITELISTED_CHATS = []

# Создание клиента
client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)

def send_email(subject, body, attachments=None):
    """
    Отправка email через Yandex SMTP с возможными вложениями
    """
    try:
        msg = MIMEMultipart()
        msg['From'] = EMAIL_FROM
        msg['To'] = EMAIL_TO
        msg['Subject'] = subject
        
        # Добавление текста сообщения
        msg.attach(MIMEText(body, 'plain', 'utf-8'))
        
        # Добавление вложений
        if attachments:
            for file_path in attachments:
                if os.path.exists(file_path):
                    with open(file_path, 'rb') as attachment:
                        part = MIMEBase('application', 'octet-stream')
                        part.set_payload(attachment.read())
                        encoders.encode_base64(part)
                        filename = os.path.basename(file_path)
                        part.add_header(
                            'Content-Disposition',
                            f'attachment; filename= {filename}'
                        )
                        msg.attach(part)
                    logger.info(f"Файл {file_path} добавлен к письму")
        
        # Подключение к SMTP серверу и отправка
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.ehlo()
        server.starttls()
        server.login(EMAIL_FROM, EMAIL_PASSWORD)
        server.sendmail(EMAIL_FROM, EMAIL_TO, msg.as_string())
        server.quit()
        
        logger.info(f"Email успешно отправлен: {subject}")
        return True
        
    except Exception as e:
        logger.error(f"Ошибка при отправке email: {e}")
        return False

def get_sender_info(sender):
    """
    Получение информации об отправителе
    """
    info = []
    
    if isinstance(sender, User):
        info.append(f"Тип: Пользователь")
        info.append(f"ID: {sender.id}")
        info.append(f"Имя: {sender.first_name or ''} {sender.last_name or ''}".strip())
        if sender.username:
            info.append(f"Username: @{sender.username}")
        if sender.phone:
            info.append(f"Телефон: {sender.phone}")
        info.append(f"Bot: {'Да' if sender.bot else 'Нет'}")
        info.append(f"Verified: {'Да' if sender.verified else 'Нет'}")
    elif isinstance(sender, (Chat, Channel)):
        info.append(f"Тип: {'Канал' if isinstance(sender, Channel) else 'Чат'}")
        info.append(f"ID: {sender.id}")
        info.append(f"Название: {sender.title}")
        if hasattr(sender, 'username') and sender.username:
            info.append(f"Username: @{sender.username}")
    
    return '\n'.join(info)

async def process_and_email(event, is_private_hint=None):
    try:
        is_private = event.is_private if is_private_hint is None else is_private_hint
        has_media = event.message.media is not None
        sender = await event.get_sender()

        sender_info = get_sender_info(sender)
        message_type = "Личное сообщение" if is_private else ("Сообщение с файлом" if has_media else "Сообщение из группы")
        subject = f"[Telegram Bot] {message_type} от {getattr(sender, 'first_name', 'Unknown')}"

        body_parts = [
            "=== ИНФОРМАЦИЯ ОБ ОТПРАВИТЕЛЕ ===",
            sender_info,
            "\n=== ИНФОРМАЦИЯ О СООБЩЕНИИ ===",
            f"Дата: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"ID сообщения: {event.message.id}",
            f"Личное сообщение: {'Да' if is_private else 'Нет'}",
            "\n=== ТЕКСТ СООБЩЕНИЯ ===",
            event.message.text or "(сообщение без текста)"
        ]
        body = "\n".join(body_parts)

        attachments = []
        if has_media:
            try:
                if not os.path.exists('temp_downloads'):
                    os.makedirs('temp_downloads')
                file_path = await client.download_media(event.message.media, file='temp_downloads/')
                if file_path:
                    attachments.append(file_path)
                    logger.info(f"Файл скачан: {file_path}")
                    body += f"\n\n=== ВЛОЖЕНИЯ ===\nФайл: {os.path.basename(file_path)}"
            except Exception as e:
                logger.error(f"Ошибка при скачивании медиа: {e}")
                body += f"\n\nОшибка при скачивании файла: {str(e)}"

        send_email(subject, body, attachments)

        for file_path in attachments:
            try:
                if os.path.exists(file_path):
                    os.remove(file_path)
                    logger.info(f"Временный файл удален: {file_path}")
            except Exception as e:
                logger.error(f"Ошибка при удалении файла {file_path}: {e}")

    except Exception as e:
        logger.error(f"Ошибка в process_and_email: {e}", exc_info=True)

# ===== Обработчик ЛИЧНЫХ сообщений (всегда) =====
@client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
async def handle_private(event):
    await process_and_email(event, is_private_hint=True)

# ===== Обработчик ГРУПП/КАНАЛОВ по белому списку =====
# Фильтрация по chats работает с username, ссылками t.me/<>, int ID (-100...), Peer... и уже виденными сущностями
if WHITELISTED_CHATS:
    @client.on(events.NewMessage(incoming=True, chats=WHITELISTED_CHATS))
    async def handle_whitelisted_chats(event):
        # Для групповых: отправляем ТОЛЬКО если:
        # - сообщение содержит файл ИЛИ у вас требование получать все — тогда уберите условие has_media
        has_media = event.message.media is not None
        if has_media:
            await process_and_email(event, is_private_hint=False)

# ===== Необязательная команда для диагностики (в ЛС себе) =====
@client.on(events.NewMessage(pattern=r"^/whitelist$"))
async def show_whitelist(event):
    if not WHITELISTED_CHATS:
        await event.reply("Белый список пуст.")
        return
    lines = []
    for c in WHITELISTED_CHATS:
        lines.append(str(c))
    await event.reply("Белый список чатов:\n" + "\n".join(lines))

async def main():
    """
    Основная функция запуска бота
    """
    try:
        logger.info("Запуск Telegram бота...")
        
        # Подключение к Telegram
        await client.start()
        logger.info("Бот успешно подключен к Telegram")
        # dialogs = await client.get_dialogs()
        # my_private_titles = {"Прима 2.0", "ВШЭ. 2025. ПАДИИ", "Алгебра Онлайн"}
        # ids = [get_peer_id(d.entity) for d in dialogs if getattr(d.entity, "title", None) in my_private_titles]
        # file = open('dialog.txt', 'w')
        # print(ids, file=file)
        # file.close()
        # Получение информации о текущем пользователе
        me = await client.get_me()
        logger.info(f"Бот запущен как: {me.first_name} (@{me.username})")
        
        # Бесконечный цикл для поддержания работы бота
        logger.info("Бот работает. Нажмите Ctrl+C для остановки.")
        await client.run_until_disconnected()
        
    except KeyboardInterrupt:
        logger.info("Получен сигнал остановки...")
    except Exception as e:
        logger.error(f"Критическая ошибка: {e}", exc_info=True)
    finally:
        logger.info("Бот остановлен")

if __name__ == '__main__':
    asyncio.run(main())
