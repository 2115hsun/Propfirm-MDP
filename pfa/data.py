"""Data loading.

TODO: load the NQ 1-minute bars and cut them into trading sessions.
"""


def latest_file(folder):
    # TODO: return the newest data file (.parquet, .csv, .csv.zst) in `folder`
    raise NotImplementedError


def load_bars(path, start=None, end=None):
    # TODO: read the file; index by timestamp in New York time (nanoseconds);
    #       keep open/high/low/close; drop duplicate minutes; sort; cut to [start, end]
    raise NotImplementedError


def fingerprint(path):
    # TODO: file name, size, modified time and a short hash, so every run records its data
    raise NotImplementedError


class Session:
    # TODO: one regular session's minute bars (day, times, open, high, low, close)
    # TODO: index_at(time_of_day) -> position of the first bar at or after that time
    pass


def sessions(bars, start="09:30", flat_by="15:59", min_bars=380):
    # TODO: split bars into regular sessions; drop half days (fewer than min_bars minutes)
    raise NotImplementedError


def coverage(bars, sess):
    # TODO: first and last bar, number of sessions, first and last session date
    raise NotImplementedError
