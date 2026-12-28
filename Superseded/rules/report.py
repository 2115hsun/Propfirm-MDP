"""Reporting.

TODO: read saved runs and draw the standard figures. No computation beyond grouping.
"""


def latest_run(kind="eval"):
    # TODO: newest folder in results/<kind>/
    raise NotImplementedError


def load(run):
    # TODO: summary, manifest, attempts, trades
    raise NotImplementedError


def table(summary):
    # TODO: one row per source and same-bar reading, plus the zero-edge theory row
    raise NotImplementedError


def plot_pass_rates(summary, ax=None):
    # TODO: pass rate per source with 95% intervals; theory as a dashed line
    raise NotImplementedError


def plot_by_year(attempts, reading="stop", ax=None):
    # TODO: pass rate by the year each attempt started, one line per source
    raise NotImplementedError


def plot_days_to_pass(attempts, reading="stop", ax=None):
    # TODO: histogram of trading days to pass, per source
    raise NotImplementedError


def plot_outcomes(trades, reading="stop", ax=None):
    # TODO: share of trades ending at target / stop / open, per source
    raise NotImplementedError
