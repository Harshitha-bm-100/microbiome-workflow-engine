import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from workflows.pipeline import process_next_job


class Command(BaseCommand):
    help = "Process queued workflow jobs one at a time."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process a single queued job and exit.",
        )

    def handle(self, *args, **options):
        if options["once"]:
            self._process_one()
            return

        stop = False

        def request_stop(signum, frame):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

        self.stdout.write(self.style.SUCCESS("Worker started. Waiting for jobs."))
        while not stop:
            # The site and the worker are separate processes, so a long job
            # does not hold the web request open.
            close_old_connections()
            job = process_next_job()
            if job is None:
                time.sleep(1)
                continue
            job.refresh_from_db()
            self.stdout.write(f"Job {job.pk} is {job.status}.")
        self.stdout.write(self.style.SUCCESS("Worker stopped."))

    def _process_one(self):
        job = process_next_job()
        if job is None:
            self.stdout.write("No queued jobs.")
            return
        job.refresh_from_db()
        self.stdout.write(f"Job {job.pk} is {job.status}.")
