"""Startup and periodic JobQueue tasks."""

import logging

from telegram.ext import Application, ContextTypes


logger = logging.getLogger(__name__)
SCHEDULER_INTERVAL_SECONDS = 30


async def scheduler_tick(context: ContextTypes.DEFAULT_TYPE) -> None:
    scheduler = context.application.bot_data["scheduler_service"]
    try:
        await scheduler.tick(context.bot)
    except Exception as error:
        logger.error(
            "JobQueue scheduler tick failed (%s).", type(error).__name__
        )


async def start_scheduler(application: Application) -> None:
    job_queue = application.job_queue
    if job_queue is None:
        raise RuntimeError(
            "JobQueue support is missing; install python-telegram-bot[job-queue]."
        )
    scheduler = application.bot_data["scheduler_service"]
    await scheduler.recover()
    job_queue.run_repeating(
        scheduler_tick,
        interval=SCHEDULER_INTERVAL_SECONDS,
        first=1,
        name="personal-assistant-scheduler",
    )
