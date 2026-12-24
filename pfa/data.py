"""Data loading.
"""
from pathlib import Path
import pandas as pd
from dataclasses import dataclass
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "Rules" / "data" / "NQ_1m_backadj.parquet"
COLUMNS = ["open", "high", "low", "close", "session"]
OPEN_MINUTE = 9*60 + 30


def load_bars(path=DATA_FILE, start=None, end=None):
    df = pd.read_parquet(path)
    df = df.tz_convert("America/New_York")
    df = df[COLUMNS]
    df = df.sort_index()
    if start is not None:
        df = df[df["session"] >= start]
    if end is not None:
        df = df[df["session"] <= end]
    return df


def fingerprint(path):
    path = Path(path)
    info = path.stat()
    return {
        "file": str(path),
        "size": info.st_size,
        "modified": info.st_mtime,
        "hash": pd.util.hash_pandas_object(pd.read_parquet(path).head(10)).sum()
    }

@dataclass
class Session:
    # One regular session's minute bars (day, times, open, high, low, close)
    day: pd.Timestamp
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    
    # Index_at(time_of_day) -> position of the first bar at or after that time
    def index_at(self, time_of_day):
        """Position of the bar that starts at time_of_day (a datetime.time)."""
        return time_of_day.hour * 60 + time_of_day.minute - OPEN_MINUTE

def sessions(bars, start="09:30", flat_by="15:59", min_bars=380):
    # Split bars into regular sessions; drop half days (fewer than min_bars minutes)
    rth = bars.between_time(start, flat_by)
    out = []
    for day, g in rth.groupby("session"):
        if len(g) < min_bars:
            continue
        out.append(Session(
            day=pd.Timestamp(day),
            open=g["open"].to_numpy(),
            high=g["high"].to_numpy(),
            low=g["low"].to_numpy(),
            close=g["close"].to_numpy()
        ))
    return out


def coverage(bars, sess):
    # TODO: first and last bar, number of sessions, first and last session date
    raise NotImplementedError
