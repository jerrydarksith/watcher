cd import requests
import logging
import os
import json
import datetime
import pytz
from telegram import Update, KeyboardButton, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters

# === Логування ===
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# === Часова зона ===
timezone = pytz.timezone('Europe/Kiev')

# === Файли конфігурації ===
USER_DATA_FILE = "users.json"
LOGS_FILE = "logs.json"

# === Авторизація на порталі ===
LOGIN_URL = "https://portal-api.epicentrk.ua/api/system/common/tokens/auth"
from dotenv import load_dotenv
load_dotenv()

PORTAL_CREDENTIALS = {
    "login": os.getenv("PORTAL_LOGIN"),
    "password": os.getenv("PORTAL_PASSWORD")
}

# === ID для перевірки ===
EMPLOYEE_ID_MANAGER = 28317  # Начальник складу

# === Часові рамки ===
SLEEP_HOURS = (19, 8)

# === Функції роботи з файлами ===
def load_users():
    if os.path.exists(USER_DATA_FILE):
        with open(USER_DATA_FILE, "r") as f:
            return json.load(f)
    return {}

def save_users(users):
    with open(USER_DATA_FILE, "w") as f:
        json.dump(users, f, indent=4)

def load_logs():
    if os.path.exists(LOGS_FILE):
        with open(LOGS_FILE, 'r') as f:
            return json.load(f)
    return []

def save_logs(logs):
    with open(LOGS_FILE, 'w') as f:
        json.dump(logs, f, indent=4)

def clear_logs_if_new_day():
    logs = load_logs()
    if logs:
        last_log_date = logs[-1]['created'].split("T")[0]
        today_date = datetime.datetime.now(timezone).strftime("%Y-%m-%d")
        if last_log_date != today_date:
            save_logs([logs[-1]])  # Зберігаємо тільки останній запис за вчора

# === Функція отримання токена ===
def get_access_token():
    try:
        response = requests.post(LOGIN_URL, json=PORTAL_CREDENTIALS, timeout=10)
        if response.status_code == 200:
            return response.json()["authToken"]["accessToken"]
        else:
            logging.error(f"❌ Помилка авторизації: {response.text}")
    except Exception as e:
        logging.error(f"❌ Exception при отриманні токена: {e}")
    return None

# === Функція перевірки проходу ===
def check_employee_passing(employee_id, access_token):
    date_str = datetime.datetime.now().strftime("%Y/%m/%d")
    url = f"https://portal-api.epicentrk.ua/api/organization/checkpoint/checks/unit/employee/statistics?employeeId={employee_id}&date={date_str}"
    headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 200:
            return response.json() or []
        else:
            logging.error(f"❌ Помилка запиту: {response.text}")
    except Exception as e:
        logging.error(f"❌ Exception при check_employee_passing: {e}")
    return []

# === Моніторинг проходу ===
async def monitor_passages(context):
    try:
        clear_logs_if_new_day()  # Перевірка та очищення логів

        now = datetime.datetime.now(timezone).hour
        if SLEEP_HOURS[0] <= now or now < SLEEP_HOURS[1]:
            logging.info("⏳ Нічний режим. Моніторинг зупинено.")
            return
        
        users = load_users()
        logs = load_logs()
        access_token = get_access_token()
        if not access_token:
            logging.error("❌ Неможливо отримати токен. Моніторинг пропущено.")
            return

        new_logs_manager = check_employee_passing(EMPLOYEE_ID_MANAGER, access_token)
        new_entries = []

        for log in new_logs_manager:
            if not logs or log['created'] > logs[-1]['created']:
                new_entries.append(log)
                logs.append(log)

        if new_entries:
            save_logs(logs)
            for log in new_entries:
                message_text = f"🔔 Новий запис: {log['areaName']} | {log['created']} | {log['type']}"
                for user_id in users.keys():
                    try:
                        await context.bot.send_message(chat_id=user_id, text=message_text)
                        logging.info(f"✅ Повідомлення надіслано користувачу {user_id}")
                    except Exception as e:
                        logging.error(f"❌ Помилка відправки {user_id}: {e}")

    except Exception as e:
        logging.error(f"❌ Помилка у monitor_passages: {e}")

# === Реєстрація користувачів ===
async def handle_phone(update, context):
    try:
        users = load_users()
        user_id = str(update.effective_user.id)
        phone_number = update.message.contact.phone_number if update.message.contact else "Невідомо"
        
        if user_id not in users:
            users[user_id] = {"username": update.effective_user.username or "Невідомий", "phone": phone_number, "role": "user"}
            save_users(users)
            await update.message.reply_text(f"✅ Ви успішно зареєстровані! Ваш номер телефону: {phone_number}")
        else:
            await update.message.reply_text("✅ Ви вже зареєстровані!")
    except Exception as e:
        logging.error(f"❌ Помилка у handle_phone: {e}")

# === Команди бота ===
async def start_command(update, context):
    try:
        users = load_users()
        user_id = str(update.effective_user.id)
        if user_id not in users:
            keyboard = [[KeyboardButton("Поділитись номером телефону", request_contact=True)]]
            reply_markup = ReplyKeyboardMarkup(keyboard, one_time_keyboard=True)
            await update.message.reply_text("Привіт! Для завершення реєстрації поділіться своїм номером телефону.", reply_markup=reply_markup)
        else:
            await update.message.reply_text("✅ Ви вже зареєстровані!")
    except Exception as e:
        logging.error(f"❌ Помилка у start_command: {e}")

async def lastlog_command(update, context):
    try:
        logs = load_logs()
        if logs:
            last_log = logs[-1]
            log_message = f"Останній запис:\n{last_log['areaName']} | {last_log['created']} | {last_log['type']}"
        else:
            log_message = "📅 Немає записів у журналі!"
        await update.message.reply_text(log_message)
    except Exception as e:
        logging.error(f"❌ Помилка у lastlog_command: {e}")

async def listusers_command(update, context):
    try:
        users = load_users()
        if users:
            user_list = "Список користувачів:\n"
            for user_id, user_data in users.items():
                user_list += f"ID: {user_id}, Ім'я: {user_data['username']}, Телефон: {user_data['phone']}, Роль: {user_data['role']}\n"
        else:
            user_list = "📚 Список користувачів порожній!"
        await update.message.reply_text(user_list)
    except Exception as e:
        logging.error(f"❌ Помилка у listusers_command: {e}")

# === Запуск бота ===
TELEGRAM_TOKEN = "7534674719:AAHLsUJTvOC4brd1Umf8Wf0V6IxgEfkbNGk"
application = Application.builder().token(TELEGRAM_TOKEN).build()

application.add_handler(MessageHandler(filters.CONTACT, handle_phone))
application.add_handler(CommandHandler("start", start_command))
application.add_handler(CommandHandler("lastlog", lastlog_command))
application.add_handler(CommandHandler("listusers", listusers_command))

if __name__ == '__main__':
    application.job_queue.run_repeating(monitor_passages, interval=60)
    application.run_polling()
