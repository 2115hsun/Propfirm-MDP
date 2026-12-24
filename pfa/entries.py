"""Entry sources.

TODO: where and which way each eval trade enters.
"""


def strategy_signals(root, bars, module, params, window):
    # TODO: build the strategy from Rules/strategies/<module>.py with `params`
    # TODO: keep the first signal per day inside `window`; enter on the next minute's open
    # TODO: return {day: (time_of_day, direction)}
    raise NotImplementedError


def placebo(signals, seed):
    # TODO: same days and entry times as `signals`, with a random direction
    raise NotImplementedError


def at_open(sessions, seed, start="09:30"):
    # TODO: enter at `start` every session with a random direction
    raise NotImplementedError
