from aiogram import Bot, Dispatcher, types
from aiogram.utils import executor
from aiogram.dispatcher import FSMContext
from aiogram.dispatcher.filters.state import State, StatesGroup
from aiogram.contrib.fsm_storage.memory import MemoryStorage
import logging
import gspread
import os
import json
from dotenv import load_dotenv
from oauth2client.service_account import ServiceAccountCredentials

# Загрузка переменных окружения из .env
load_dotenv()

# Проверка и получение переменных окружения
API_TOKEN = os.getenv('API_TOKEN')
ADMIN_CHAT_ID_RAW = os.getenv('ADMIN_CHAT_ID')
TELEGRAM_GROUP_LINK = os.getenv('TELEGRAM_GROUP_LINK')
GOOGLE_CREDS = os.getenv('GOOGLE_CREDS')
SHEET_NAME = os.getenv('SHEET_NAME', 'Sheet1')  # Получаем имя листа из .env, по умолчанию Sheet1

if not all([API_TOKEN, ADMIN_CHAT_ID_RAW, TELEGRAM_GROUP_LINK, GOOGLE_CREDS]):
    raise ValueError("Одна или несколько переменных окружения не установлены.")

try:
    ADMIN_CHAT_ID = int(ADMIN_CHAT_ID_RAW)
except ValueError:
    raise ValueError("ADMIN_CHAT_ID должен быть числом.")

# Логирование
logging.basicConfig(level=logging.INFO)
bot = Bot(token=API_TOKEN)
dp = Dispatcher(bot, storage=MemoryStorage())

# Авторизация Google Sheets
scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
creds_dict = json.loads(GOOGLE_CREDS)
creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
client = gspread.authorize(creds)
sheet = client.open("Telegram_bot_share").worksheet(SHEET_NAME)  # Используем переменную SHEET_NAME

# Состояния
class Registration(StatesGroup):
    first_name = State()
    last_name = State()
    phone = State()
    players = State()
    team_choice = State()
    team_name = State()

@dp.message_handler(commands='start')
async def cmd_start(message: types.Message, state: FSMContext):
    await Registration.first_name.set()
    await message.answer("Привет! Давайте зарегистрируем вас. Введите ваше имя:")

@dp.message_handler(state=Registration.first_name)
async def get_first_name(message: types.Message, state: FSMContext):
    await state.update_data(first_name=message.text)
    await Registration.next()
    await message.answer("Введите вашу фамилию:")

@dp.message_handler(state=Registration.last_name)
async def get_last_name(message: types.Message, state: FSMContext):
    await state.update_data(last_name=message.text)
    await Registration.next()
    await message.answer("Введите ваш номер телефона:")

@dp.message_handler(state=Registration.phone)
async def get_phone(message: types.Message, state: FSMContext):
    await state.update_data(phone=message.text)
    await Registration.next()
    await message.answer("Сколько игроков включая вас вы хотите зарегистрировать?(Максимум - 12)")

@dp.message_handler(state=Registration.players)
async def get_players(message: types.Message, state: FSMContext):
    text = message.text.strip()
    if not text.isdigit():
        await message.answer("Пожалуйста, введите число.")
        return
    count = int(text)
    if count < 1 or count > 12:
        await message.answer("Допустимое количество игроков: от 1 до 12. Пожалуйста, введите заново.")
        return
    await state.update_data(players=count)
    await Registration.team_choice.set()
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
    markup.add("У нас есть команда", "Мы в поиске команды")
    await message.answer("У вас уже есть команда или вы в поиске?", reply_markup=markup)

@dp.message_handler(state=Registration.team_choice)
async def handle_team_choice(message: types.Message, state: FSMContext):
    if message.text == "У нас есть команда":
        await state.update_data(team_status="Есть команда")
        await Registration.team_name.set()
        await message.answer("Введите название вашей команды:", reply_markup=types.ReplyKeyboardRemove())
    elif message.text == "Мы в поиске команды":
        await state.update_data(team_status="В поиске", team_name="В поиске команды")
        await finish_registration(message, state)
    else:
        markup = types.ReplyKeyboardMarkup(resize_keyboard=True, one_time_keyboard=True)
        markup.add("У нас есть команда", "Мы в поиске команды")
        await message.answer("Пожалуйста, выберите один из предложенных вариантов:", reply_markup=markup)

@dp.message_handler(state=Registration.team_name)
async def get_team_name(message: types.Message, state: FSMContext):
    await state.update_data(team_name=message.text)
    await finish_registration(message, state)

async def finish_registration(message: types.Message, state: FSMContext):
    try:
        print("Завершение регистрации...")
        data = await state.get_data()

        # Проверка и установка заголовков таблицы
        headers = sheet.row_values(1)
        expected_headers = ["имя", "фамилия", "номер телефона", "игроков", "есть команда", "название команды"]
        if headers != expected_headers:
            sheet.delete_rows(1)
            sheet.insert_row(expected_headers, index=1)

        # Добавление данных
        row = [
            data.get('first_name', ''),
            data.get('last_name', ''),
            data.get('phone', ''),
            data.get('players', ''),
            data.get('team_status', ''),
            data.get('team_name', ''),
        ]
        sheet.append_row(row)

        # Уведомление админу
        await bot.send_message(
            ADMIN_CHAT_ID,
            f"🆕 Новая регистрация:\n"
            f"👤 {data['first_name']} {data['last_name']}\n"
            f"📞 {data['phone']}\n"
            f"🎲 Игроков: {data['players']}\n"
            f"🧩 Команда: {data.get('team_name', 'не указана')}"
        )

        # Ответ пользователю
        await message.answer(
            f"🎉 Спасибо за регистрацию, {data['first_name']}!\n\n"
            f"👥 Кол-во игроков: {data['players']}\n"
            f"🧩 Команда: {data.get('team_name', 'не указана')}\n"
            f"📢 Присоединяйтесь к нашей группе: {TELEGRAM_GROUP_LINK}"
        )

        await state.finish()

    except Exception as e:
        print(f"[ОШИБКА в finish_registration]: {e}")
        await message.answer("Произошла ошибка при завершении регистрации.")

# Получить chat_id (один раз)
@dp.message_handler(commands='getid')
async def get_id(message: types.Message):
    await message.answer(f"Ваш chat_id: {message.chat.id}")

executor.start_polling(dp, skip_updates=True)