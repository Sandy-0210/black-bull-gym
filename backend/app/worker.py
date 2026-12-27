"""Background scheduler. Run exactly one (or more: every job is idempotent): python -m app.worker"""
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from .db import SessionLocal
from .services.reminders import run_due_reminders
from .services.whatsapp import process_queue

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("worker")


def reminders_job():
    with SessionLocal() as db:
        count = run_due_reminders(db)
        if count:
            log.info("Queued %d reminders", count)


def queue_job():
    with SessionLocal() as db:
        count = process_queue(db)
        if count:
            log.info("Processed %d messages", count)


def main():
    scheduler = BlockingScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300})
    reminders_job()
    queue_job()
    scheduler.add_job(reminders_job, "interval", minutes=15)
    scheduler.add_job(queue_job, "interval", seconds=30)
    scheduler.start()


if __name__ == "__main__":
    main()
