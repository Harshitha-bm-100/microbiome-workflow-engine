import signal
import time

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Run the background worker. Later phases queue workflow jobs here."

    def handle(self, *args, **options):
        stop = False

        def request_stop(signum, frame):
            nonlocal stop
            stop = True

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

        self.stdout.write(self.style.SUCCESS("Worker started. Waiting for jobs."))
        while not stop:
            time.sleep(1)
        self.stdout.write(self.style.SUCCESS("Worker stopped."))
