# Telegram-бот для тестов

Бот запускает тесты в формате Telegram Quiz Poll по трём темам:

- Terapiya testlari
- Gistologiya
- JSST

## Формат вопросов

Добавьте вопросы в соответствующий JSON-файл внутри `questions/`:

```json
[
  {
    "text": "Текст вопроса",
    "options": ["Вариант 1", "Вариант 2", "Вариант 3", "Вариант 4"],
    "correct_option_ids": [1],
    "explanation": "Пояснение после ответа (необязательно)"
  }
]
```

`correct_option_ids` начинается с нуля: `[0]` — первый вариант, `[1]` — второй и т.д. Для нескольких правильных ответов укажите, например, `[0, 2]`. Если ключа нет, оставьте `[]`: вопрос будет показан, но не войдёт в автоматический результат.

Файлы тем:

- `questions/terapiya.json`
- `questions/gistologiya.json`
- `questions/jsst.json`

## Запуск

1. Создайте бота через `@BotFather` и получите токен.
2. Скопируйте `.env.example` в `.env` и вставьте токен в `BOT_TOKEN`.
3. Установите зависимости:

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. Запустите:

   ```bash
   python bot.py
   ```

Команда `/start` или `/menu` показывает выбор темы. Вопросы каждой темы перемешиваются, а в конце бот показывает количество правильных ответов и процент.

## Бесплатный деплой на Render

Проект поддерживает два режима:

- без `WEBHOOK_BASE_URL` бот работает локально через polling;
- с `WEBHOOK_BASE_URL` бот запускает webhook-сервер для Render.

Для Render используйте `render.yaml` или создайте Free Web Service вручную:

```text
Build Command: pip install -r requirements.txt
Start Command: python bot.py
```

В переменных окружения укажите:

```text
BOT_TOKEN=токен_бота
WEBHOOK_BASE_URL=https://имя-сервиса.onrender.com
```

После запуска проверьте адрес `https://имя-сервиса.onrender.com/health`: он должен вернуть `{"status":"ok"}`. Render Free может приостанавливать сервис после простоя, поэтому первый ответ после паузы может появиться с задержкой.
