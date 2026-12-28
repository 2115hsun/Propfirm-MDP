"""Where trades come from.

Both sources answer one question: what is the next trade at or after this minute?
Minutes count from 9:30, so 0 is the open and 105 is 11:15. Trades are asked for one at
a time because the next one can't start until the last one has closed.
"""
import importlib.util
import math

import numpy as np

from .data import OPEN_MINUTE, ROOT

LAST_ENTRY = 11 * 60 + 15 - OPEN_MINUTE

# the settings Rules/Export_ledger.py uses for the 884-trade ledger
DUAL_KERNEL = dict(
    hF=4.0, x0F=1, rF=8.0, hS=16.0, x0S=3, rS=8.0, atr_len=14,
    slope_len_f=1, slope_min_f=0.0, slope_len_s=3, slope_min_s=0.0,
    min_body_pts=0, use_wick=True, use_ext=False, use_er=False, use_cq=False,
    min_gap_bars=2, sess_start="09:30", sess_end="11:15",
)
def stop_widths(days, share=0.15, lookback=20):
    """Stop distance in points for each day: a share of the average dailyi range before it."""
    ranges = [day.high.max() - day.low.min() for day in days]
    widths = {}
    for i in range(lookback,len(days)):
        widths[days[i].day] = share * np.mean(ranges[i - lookback:i])
    return widths

class OpeningCandle:
    """Trade the direction of the first 10 minutes, one account every 15 minutes."""
    overlap = True

    def __init__(self, minutes=10, min_body=0.20, gap=15):
        self.minutes = minutes
        self.min_body = min_body
        self.gap = gap
     

    def direction(self, day):
        """+1, -1, or 0 when the candle's body is too small to call."""
        high = day.high[:self.minutes].max()
        low = day.low[:self.minutes].min()
        body = day.close[self.minutes - 1] - day.open[0]
        if high == low or abs(body) / (high - low) <= self.min_body:
            return 0
        return 1 if body > 0 else -1

    def next_entry(self, day, minute):
        direction = self.direction(day)
        if direction == 0:
            return None                      # no trade today
        late = max(0, minute - self.minutes)
        return self.minutes + math.ceil(late / self.gap) * self.gap, direction
    
class DayCoin(OpeningCandle):
    """The opening candle's days and times, with one random direction per day. The fair comparison."""

    def __init__(self, seed=0):
        super().__init__()
        self.seed = seed

    def direction(self, day):
        if super().direction(day) == 0:
            return 0                         # skip the same days
        rng = np.random.default_rng((self.seed, day.day.toordinal()))
        return int(rng.choice([1, -1]))
    
class CoinFlip:
    """Enter as soon as the last trade closes, long or short at random."""
    overlap = False

    def __init__(self, seed=0):
        self.rng = np.random.default_rng(seed)

    def next_entry(self, day, minute):
        return minute, int(self.rng.choice([1, -1]))


class DualKernel:
    """dual_kernel_v2 signals, entered at the open of the bar after the signal."""
    overlap = False

    def __init__(self, bars, params=DUAL_KERNEL):
        path = ROOT / "Rules" / "strategies" / "dual_kernel_v2.py"
        spec = importlib.util.spec_from_file_location("dual_kernel_v2", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        rows, directions = module.get_strategy(**params).entries(bars)
        times = bars.index[rows]
        minutes = times.hour * 60 + times.minute - OPEN_MINUTE + 1

        self.signals = {}                    # session -> [(minute, direction), ...]
        for session, minute, direction in zip(bars["session"].iloc[rows], minutes, directions):
            self.signals.setdefault(str(session)[:10], []).append((int(minute), int(direction)))

    def next_entry(self, day, minute):
        for signal_minute, direction in self.signals.get(str(day.day)[:10], []):
            if signal_minute >= minute:
                return signal_minute, direction
        return None                          # no more signals today


def measure_edge(trades):
    """Extra chance of winning compared with a coin flip, and its standard error.

    With no edge, stop / (stop + target) of trades win and the average points are zero.
    Every extra 1% of wins adds 1% of (stop + target) points, so the edge is
    points / (stop + target). Trades from one day are grouped in the standard error.

    Compare a strategy with the coin flip, not with zero. A bar that touches both levels counts
    as a stop, so even a coin flip reads about -0.4%.
    """
    extra = trades["points"] / (trades["stop_pts"] + trades["target_pts"])
    by_day = (extra - extra.mean()).groupby(trades["day"]).sum()
    return extra.mean(), math.sqrt((by_day ** 2).sum()) / len(extra)
