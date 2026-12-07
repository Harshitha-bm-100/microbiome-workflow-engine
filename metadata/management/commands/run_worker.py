import signal
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from workflows.pipeline import process_next_job

# The command’s main job is to keep asking the pipeline to process queued jobs, one at a time
# BaseCommand is Django’s base class for commands you run with manage.py
class Command(BaseCommand):
    help = "Process queued workflow jobs one at a time."
    # This lets you run the worker in two ways:
    # python manage.py run_worker — keep checking for jobs.
    # python manage.py run_worker --once — check for and process one job, then exit.
    # action="store_true" means the option is True if you include --once, and False if you leave it out.

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process a single queued job and exit.",
        )
    #Django calls handle() when you start the command. 
    #If you supplied --once, it processes one job with _process_one() and then return exits handle()

    def handle(self, *args, **options):
        if options["once"]:
            self._process_one()
            return
        #Without --once, it continues to the worker loop below.
        stop = False #tracks whether the worker should stop. It starts as False.

        def request_stop(signum, frame): #If Django receives a stop signal, request_stop() changes it to True
            nonlocal stop #nonlocal stop means this function is changing the stop variable defined in the enclosing handle() function
            stop = True

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)

        self.stdout.write(self.style.SUCCESS("Worker started. Waiting for jobs."))
        while not stop:
            # The site and the worker are separate processes, so a long job
            # does not hold the web request open.
            close_old_connections() #closes any old database connections that might be hanging around.
            job = process_next_job() #asks the pipeline to process the next job.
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

    
