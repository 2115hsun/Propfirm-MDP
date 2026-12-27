"""Bracket resolution.
"""
from dataclasses import dataclass
import numpy as np

@dataclass
class Fill:
    # Outcome (target / stop / open at the close), points, same_bar flag, bars held
    outcome: str  # "target", "stop", or "open"
    points: float
    same_bar: bool
    bars_held: int
    pass

def first_hit(hit):
    """Position of the first True, or len(hit) if it never happens."""
    return int(np.argmax(hit)) if hit.any() else len(hit)


def resolve(day, i, direction, stop_pts, target_pts, same_bar="stop"):
    # Enter at the open of bar i, long (+1) or short (-1)
    entry = day.open[i]
    high, low = day.high[i:], day.low[i:]

    if direction == 1:
        best, worst = high - entry, entry - low
    else:
        best, worst = entry - low, high - entry

    hit_target = first_hit(best >= target_pts)
    hit_stop = first_hit(worst >= stop_pts)

    # Neither touched -> exit at the last close
    if hit_target == len(high) and hit_stop == len(high):
        return Fill(
            outcome="open",
            points=direction * (day.close[-1] - entry),
            same_bar=False,
            bars_held=len(high)
        )
    
    # Both in the same bar -> read as `same_bar` ("stop" = conservative, "target" = optimistic)
    if hit_target == hit_stop:
        if same_bar == "stop":
            return Fill(
                outcome="stop",
                points=-stop_pts,
                same_bar=True,
                bars_held=min(hit_target, hit_stop) + 1
            )
        elif same_bar == "target":
            return Fill(
                outcome="target",
                points=target_pts,
                same_bar=True,
                bars_held=min(hit_target, hit_stop) + 1
            )

    # Otherwise, which one happened first determines the outcome
    if hit_target < hit_stop:
        return Fill(
            outcome="target",
            points=target_pts,
            same_bar=False,
            bars_held=min(hit_target, hit_stop) + 1
        )
    else:
        return Fill(
            outcome="stop",
            points=-stop_pts,
            same_bar=False,
            bars_held=min(hit_target, hit_stop) + 1
        )

