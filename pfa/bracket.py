"""Bracket resolution.

TODO: resolve one bracket order (stop and target) on one session's minute bars.
"""


class Fill:
    # TODO: outcome (target / stop / open at the close), points, same_bar flag, bars held
    pass


def resolve(session, i, direction, stop_pts, target_pts, same_bar="stop"):
    # TODO: enter at the open of bar i, long (+1) or short (-1)
    # TODO: find the first bar touching the stop and the first touching the target
    # TODO: neither touched -> exit at the last close
    # TODO: both in the same bar -> read as `same_bar` ("stop" = conservative, "target" = optimistic)
    raise NotImplementedError
