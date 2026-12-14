import asyncio
import json
import logging
import os
import random
from dataclasses import dataclass
from pathlib import Path

from aiohttp import web
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    PollAnswer,
    Update,
)
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
QUESTIONS_DIR = BASE_DIR / "questions"


@dataclass(frozen=True)
class Question:
    text: str
    options: list[str]
    correct_option_ids: tuple[int, ...]
    explanation: str = ""


TOPICS = {
    "terapiya": ("Terapiya testlari", "terapiya.json"),
    "gistologiya": ("Gistologiya", "gistologiya.json"),
    "jsst": ("JSST", "jsst.json"),
    "biofizika": ("Biofizika", "biofizika.json"),
}


@dataclass
class Session:
    topic_key: str
    questions: list[Question]
    chat_id: int
    position: int = 0
    correct: int = 0
    answered_poll_ids: set[str] | None = None

    def __post_init__(self) -> None:
        if self.answered_poll_ids is None:
            self.answered_poll_ids = set()


sessions: dict[int, Session] = {}
poll_context: dict[str, tuple[int, int]] = {}
multi_answers: dict[str, tuple[int, ...]] = {}
multi_check_tasks: dict[str, asyncio.Task] = {}
router = Router()


def load_questions() -> dict[str, list[Question]]:
    loaded: dict[str, list[Question]] = {}
    for topic_key, (_, filename) in TOPICS.items():
        path = QUESTIONS_DIR / filename
        try:
            raw_questions = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            logging.warning("Question file not found: %s", path)
            loaded[topic_key] = []
            continue
        except json.JSONDecodeError as error:
            raise RuntimeError(f"Invalid JSON in {path}: {error}") from error

        questions: list[Question] = []
        for index, raw in enumerate(raw_questions, start=1):
            try:
                options = [str(option) for option in raw["options"]]
                raw_correct_ids = raw.get("correct_option_ids")
                if raw_correct_ids is None and "correct_option_id" in raw:
                    raw_correct_ids = [raw["correct_option_id"]]
                correct_ids = tuple(int(value) for value in (raw_correct_ids or []))
                if len(options) < 2 or any(
                    not 0 <= correct < len(options) for correct in correct_ids
                ):
                    raise ValueError("invalid options or correct_option_id")
                questions.append(
                    Question(
                        text=str(raw["text"]),
                        options=options,
                        correct_option_ids=correct_ids,
                        explanation=str(raw.get("explanation", "")),
                    )
                )
            except (KeyError, TypeError, ValueError) as error:
                raise RuntimeError(
                    f"Invalid question #{index} in {path}: {error}"
                ) from error
        loaded[topic_key] = questions
    return loaded


def topic_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=title, callback_data=f"topic:{key}")]
            for key, (title, _) in TOPICS.items()
        ]
    )


def menu_text() -> str:
    return (
        "Test mavzusini tanlang:\n\n"
        "1. Terapiya testlari\n"
        "2. Gistologiya\n"
        "3. JSST\n"
        "4. Biofizika"
    )


def poll_option_text(value: str) -> str:
    """Keep source options within Telegram's 100-character poll limit."""
    return value if len(value) <= 100 else value[:97].rstrip() + "..."

def shuffle_question(question: Question) -> Question:
    indexes = list(range(len(question.options)))
    random.shuffle(indexes)

    return Question(
        text=question.text,
        options=[question.options[i] for i in indexes],
        correct_option_ids=tuple(
            new_index
            for new_index, old_index in enumerate(indexes)
            if old_index in question.correct_option_ids
        ),
        explanation=question.explanation,
    )


def answer_feedback(question: Question, selected_ids: tuple[int, ...]) -> str:
    selected = set(selected_ids)
    correct = set(question.correct_option_ids)
    if not correct:
        heading = "Javob qabul qilindi. Bu savol uchun javob kaliti yo'q."
    elif selected == correct:
        heading = "✅ Javob to'liq to'g'ri!"
    else:
        heading = "❌ Javob noto'g'ri yoki to'liq emas."

    lines = [heading, ""]
    for index, option in enumerate(question.options):
        if index in correct and index in selected:
            marker = "✅"
        elif index in correct:
            marker = "✔️ To'g'ri, lekin tanlanmagan"
        elif index in selected:
            marker = "❌ Noto'g'ri tanlangan"
        else:
            marker = "▫️"
        lines.append(f"{marker} {index + 1}. {option}")
    return "\n".join(lines)


async def finish_answer(
    bot: Bot,
    poll_id: str,
    user_id: int,
    question_position: int,
    selected_ids: tuple[int, ...],
) -> None:
    session = sessions.get(user_id)
    if session is None or session.position != question_position:
        return
    if poll_id in session.answered_poll_ids:
        return

    question = session.questions[session.position]
    session.answered_poll_ids.add(poll_id)
    if question.correct_option_ids and set(selected_ids) == set(
        question.correct_option_ids
    ):
        session.correct += 1
    session.position += 1
    await bot.send_message(
        session.chat_id,
        answer_feedback(question, selected_ids),
    )
    await send_next_question(bot, user_id, session.chat_id)


async def send_next_question(bot: Bot, user_id: int, chat_id: int) -> None:
    session = sessions[user_id]
    if session.position >= len(session.questions):
        total = len(session.questions)
        scored_total = sum(
            bool(question.correct_option_ids) for question in session.questions
        )
        percent = round(session.correct / scored_total * 100) if scored_total else 0
        topic_title = TOPICS[session.topic_key][0]
        sessions.pop(user_id, None)
        score_line = (
            f"Natija: {session.correct}/{scored_total} "
            f"({percent}%)"
            if scored_total
            else "Bu mavzuda hali belgilangan to'g'ri javoblar yo'q."
        )
        unscored_line = (
            f"Javob kalitisiz savollar: {total - scored_total}."
            if total > scored_total
            else ""
        )
        await bot.send_message(
            chat_id,
            f"Test yakunlandi: {topic_title}\n"
            f"Jami savollar: {total}\n"
            f"{score_line}\n"
            f"{unscored_line}\n\n"
            "Boshqa mavzuni tanlang:",
            reply_markup=topic_keyboard(),
        )
        return

    question = session.questions[session.position]
    question_text = f"{session.position + 1}/{len(session.questions)}. {question.text}"
    if len(question.correct_option_ids) > 1:
        question_text += "\nBarcha mos variantlarni tanlang."
    poll_args = {
        "chat_id": chat_id,
        "question": question_text,
        "options": [poll_option_text(option) for option in question.options],
        "is_anonymous": False,
    }
    if len(question.correct_option_ids) == 1:
        poll_args.update(
            {
                "type": "quiz",
                "correct_option_id": question.correct_option_ids[0],
                "explanation": question.explanation or None,
            }
        )
    else:
        poll_args.update(
            {
                "type": "regular",
                "allows_multiple_answers": len(question.correct_option_ids) > 1,
            }
        )
    poll = await bot.send_poll(**poll_args)
    poll_context[poll.poll.id] = (user_id, session.position)


@router.message(CommandStart())
@router.message(Command("menu"))
async def start_handler(message: Message) -> None:
    await message.answer(
        "Test yechish botiga xush kelibsiz!\n\n" + menu_text(),
        reply_markup=topic_keyboard(),
    )


@router.callback_query(F.data.startswith("topic:"))
async def topic_handler(callback: CallbackQuery, bot: Bot) -> None:
    if callback.message is None or callback.from_user is None:
        return
    topic_key = callback.data.split(":", 1)[1]
    if topic_key not in TOPICS:
        await callback.answer("Noma'lum mavzu", show_alert=True)
        return

    questions = [
        shuffle_question(question)
        for question in loaded_questions[topic_key]
    ]
    random.shuffle(questions)
    if not questions:
        await callback.answer("Bu mavzuda hozircha savollar yo'q", show_alert=True)
        return

    sessions[callback.from_user.id] = Session(
        topic_key, questions, callback.message.chat.id
    )
    await callback.answer()
    await callback.message.answer(
        f"Test boshlanmoqda: {TOPICS[topic_key][0]}\n"
        f"Savollar soni: {len(questions)}"
    )
    await send_next_question(bot, callback.from_user.id, callback.message.chat.id)


@router.poll_answer()
async def poll_answer_handler(answer: PollAnswer, bot: Bot) -> None:
    context = poll_context.get(answer.poll_id)
    if context is None or not answer.user:
        return
    user_id, question_position = context
    session = sessions.get(user_id)
    if session is None or session.position != question_position:
        return

    question = session.questions[session.position]
    if len(question.correct_option_ids) > 1:
        multi_answers[answer.poll_id] = tuple(answer.option_ids)
        old_task = multi_check_tasks.get(answer.poll_id)
        if old_task is not None:
            old_task.cancel()

        async def check_after_pause() -> None:
            await asyncio.sleep(3)
            current_context = poll_context.pop(answer.poll_id, None)
            if current_context != (user_id, question_position):
                return
            selected_ids = multi_answers.pop(answer.poll_id, tuple())
            multi_check_tasks.pop(answer.poll_id, None)
            await finish_answer(
                bot,
                answer.poll_id,
                user_id,
                question_position,
                selected_ids,
            )

        multi_check_tasks[answer.poll_id] = asyncio.create_task(check_after_pause())
        return

    poll_context.pop(answer.poll_id, None)
    await finish_answer(
        bot,
        answer.poll_id,
        user_id,
        question_position,
        tuple(answer.option_ids),
    )


loaded_questions: dict[str, list[Question]] = {}
WEBHOOK_PATH = "/telegram/webhook"


async def webhook_handler(request: web.Request) -> web.Response:
    bot: Bot = request.app["bot"]
    dispatcher: Dispatcher = request.app["dispatcher"]
    update = Update.model_validate(
        await request.json(), context={"bot": bot}
    )
    await dispatcher.feed_update(bot, update)
    return web.Response(text="OK")


async def health_handler(_: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


async def run_webhook(
    bot: Bot, dispatcher: Dispatcher, webhook_base_url: str
) -> None:
    app = web.Application()
    app["bot"] = bot
    app["dispatcher"] = dispatcher
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_post(WEBHOOK_PATH, webhook_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(
        runner,
        "0.0.0.0",
        int(os.getenv("PORT", "10000")),
    )
    await site.start()

    webhook_url = webhook_base_url.rstrip("/") + WEBHOOK_PATH
    await bot.set_webhook(
        webhook_url,
        allowed_updates=dispatcher.resolve_used_update_types(),
    )
    logging.info("Webhook is running at %s", webhook_url)
    try:
        await asyncio.Event().wait()
    finally:
        await bot.delete_webhook(drop_pending_updates=False)
        await runner.cleanup()


async def main() -> None:
    global loaded_questions
    load_dotenv(BASE_DIR / ".env")
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN is not set. Copy .env.example to .env and add the token.")
    loaded_questions = load_questions()
    logging.info(
        "Loaded questions: %s",
        {key: len(value) for key, value in loaded_questions.items()},
    )

    bot = Bot(token=token)
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    webhook_base_url = os.getenv("WEBHOOK_BASE_URL")
    if webhook_base_url:
        await run_webhook(bot, dispatcher, webhook_base_url)
    else:
        await dispatcher.start_polling(bot)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
