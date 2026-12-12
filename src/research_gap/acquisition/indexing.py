"""Ordered local indexing shared by the two live acquisition paths."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from time import monotonic


@contextmanager
def index_during_acquisition(index, warming, statuses, on_drain):
    """One ordered writer, bounded by the shortlist. Never share the encoder with warm-up."""
    def process(outcome):
        if warming:
            warming.join()
        return index.index(outcome)

    pending = []
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="passage-index") as pool:
        yield lambda outcome: pending.append(pool.submit(process, outcome))
        on_drain(monotonic())
        statuses.extend(task.result() for task in pending)
