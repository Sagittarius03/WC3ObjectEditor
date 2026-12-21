"""Short-lived sharing violations while Windows scans a newly written file."""
import time


def replace_file(source, destination):
    for delay in (.05, .1, .2, .4, .8, None):
        try:
            return source.replace(destination)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (32, 33) or delay is None:
                raise
            time.sleep(delay)
