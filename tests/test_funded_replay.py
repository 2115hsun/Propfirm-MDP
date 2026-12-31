import numpy as np
import pandas as pd
import pytest

from pfa.funded_replay import (Coin, big_trade, block_order, climbs, dry_spells, flipped, group, load_funded, night_market,
                               take, together, with_breakeven)
from pfa.data import Session
from pfa.variance import Market, make_plan, resolve_breakeven

RULES = load_funded()


class Fake:
    """Every trade wins, or every trade loses."""

    def __init__(self, wins, n=300):
        self.signal, self.wins = np.ones(n, int), wins

    def __len__(self):
        return len(self.signal)

    def per_point(self, i, risk, most):
        return 2.0

    def fill(self, i, minute, side, risk, target, per_point):
        return ("target", target, 0, False) if self.wins else ("stop", -risk, 0, False)

    def trade(self, i, k, side, risk, target, most):
        return self.fill(i, 0, side, risk, target, 2.0)[:2]


def test_rules_and_coin_odds():
    assert (RULES.goal, RULES.ask, RULES.payouts, RULES.daily_loss) == (2000, 1000, 4, 600)
    assert RULES.coin(0) == pytest.approx(1 / 3)
    assert [RULES.coin(k) for k in (1, 2, 3)] == pytest.approx([9 / 19] * 3)
    assert (RULES.most(0), RULES.most(-600), RULES.most(999), RULES.most(1000)) == (10, 10, 10, 20)


def test_big_trades_go_straight_to_the_goal():
    assert big_trade(RULES, 0, 0) == (600, 2000)
    assert big_trade(RULES, -600, 0) == (400, 2600)          # the room that is left
    assert big_trade(RULES, 1000, 2000) == (600, 1000)       # after a payout the floor is at +100
    assert big_trade(RULES, 400, 2000) == (300, 1600)
    assert big_trade(RULES, 0, 0, risk=600, step=625) == (600, 625)


def test_two_losses_end_an_account():
    lose = Fake(False)
    balance, peak, status, _ = take(RULES, lose, 0, 10, 0.0, 0.0)
    assert (balance, status) == (-600, None)
    assert take(RULES, lose, 1, 10, balance, peak)[2] == "dead"


@pytest.mark.parametrize("paid", [0, 1])
def test_split_risk_keeps_the_geometry(paid):
    """$600 and then the rest gives the same odds as room / (room + distance)."""
    coin = Coin(Fake(True, 50000), seed=1)
    reached, _ = climbs(RULES, coin, 10, paid)
    assert reached.mean() == pytest.approx(RULES.coin(paid), abs=0.01)


def test_smaller_payouts_are_easier_to_reach():
    odds = [load_funded(ask=ask).coin(0) for ask in (500, 750, 1000)]
    assert odds == pytest.approx([1 / 2, 2 / 5, 1 / 3])
    # after a $750 payout the balance is +$750, with $650 of room and $750 to go
    assert load_funded(ask=750).coin(1) == pytest.approx(650 / 1400)
    assert load_funded(ask=500).coin(1) == pytest.approx(400 / 900)


def test_only_waits_for_an_allowed_day():
    only = np.arange(len(Fake(True))) % 4 == 0
    reached, took = climbs(RULES, Fake(True), 10, only=only)
    assert reached.all() and list(took[:5]) == [1, 4, 3, 2, 1]


def test_group_staggers_the_accounts():
    table = np.arange(12).reshape(6, 2)
    assert group(table, 2, 0)[0] == 0 + 1
    assert group(table, 3, 1)[0] == table[0, 0] + table[1, 1] + table[2, 0]


def fake_bars(n=24):
    """Flat prices, except that every night rises 1 point a minute from 20:00."""
    stamps = pd.date_range("2024-01-01 18:00", periods=n * 1440, freq="min", tz="America/New_York")
    stamps = stamps[stamps.hour != 17]
    session = (stamps + pd.Timedelta(hours=6)).tz_localize(None).normalize()
    since = (stamps.hour * 60 + stamps.minute - 20 * 60) % 1440
    price = 15000.0 + np.where(since < 13.5 * 60, since, 0)
    return pd.DataFrame({"open": price, "high": price + 1, "low": price - 1, "close": price, "session": session}, index=stamps)


def test_night_market_is_the_night_before_and_ends_before_the_open():
    from pfa.data import sessions
    bars = fake_bars()
    days = sessions(bars)
    night = night_market(bars, days, Market(days, micros=10))
    assert len(night) == len(days) - 20 and night.days[0].day == days[20].day
    assert {len(d.open) for d in night.days} == {13 * 60 + 30}
    assert night.days[0].open[0] == 15000 and night.days[0].open[-1] == 15000 + 809
    # a long makes 100 points, a short loses its 30 points
    assert night.fill(0, 0, 1, 600, 2000, 20.0)[:2] == ("target", 2000)
    assert night.fill(0, 0, -1, 600, 2000, 20.0)[:2] == ("stop", -600)


def test_flips_are_even_and_leave_the_original_alone():
    base = Fake(True, 20000)
    new = flipped(base, 3)
    assert abs(new.signal.mean()) < 0.03 and (base.signal == 1).all()


def test_together_counts_evals_and_payouts():
    plan = make_plan("lucid-flex-25k", "DLL on, 50%", "x")
    pack = plan.price * plan.covers
    order = np.array([[i, i] for i in range(60)])
    lose = together(plan, RULES, Fake(False), Fake(False), [10], order)
    # every eval loses twice and is replaced: a pack every second day and never a payout
    assert list(lose["spent"][:5]) == pytest.approx([pack, 0, pack, 0, pack])
    assert list(lose["failed"][:4]) == [0, 5, 0, 5] and lose["paid"].sum() == 0
    win = together(plan, RULES, Fake(True), Fake(True), [10], order)
    # evals pass on day 2, the first big trade is on day 3 and its payout comes 8 trading days after
    assert np.flatnonzero(win["paid"])[0] == 2 + 1 + 8 and win["paid"][11] == 900
    assert win["passed"][1] == 5 and win["jumps"].max() == 1
    assert together(plan, RULES, Fake(True), Fake(True), [10, 25, 40], order)["jumps"].max() == 3
    # evals pass but every funded account dies on its second big trade
    mixed = together(plan, RULES, Fake(True), Fake(False), [10], order)
    assert mixed["lost"].sum() == 29 and mixed["jumps"].sum() == 0
    # no signal: nothing is bought
    assert (together(plan, RULES, Fake(True), Fake(True), [10], np.full((10, 2), -1)) == 0).all().all()


def test_dry_spells_split_at_payouts():
    table = pd.DataFrame({"spent": [280, 0, 280, 280, 0, 280], "paid": [0, 0, 900, 0, 1800, 0], "passed": 1, "failed": 2, "jumps": 0, "lost": 1})
    spells = dry_spells(table)
    assert list(spells["first"]) == [0, 2, 4] and list(spells["days"]) == [2, 2, 2]
    assert list(spells["spent"]) == [280, 560, 280]          # money spent on a payout day belongs to the next stretch
    assert list(spells["failed"]) == [4, 4, 4]


def test_block_order_keeps_days_in_runs():
    order = block_order(50, 5000, np.random.default_rng(0), block=20)
    assert order.min() >= 0 and order.max() < 50
    assert np.mean(np.diff(order) % 50 == 1) == pytest.approx(0.95, abs=0.02)


def test_a_bankroll_pauses_for_payouts_and_is_ruined_only_when_nothing_is_left():
    plan = make_plan("lucid-flex-25k", "DLL on, 50%", "x")
    pack = plan.price * plan.covers
    order = np.array([[i, i] for i in range(60)])
    lose = together(plan, RULES, Fake(False), Fake(False), [10], order, cash=2.5 * pack)
    assert lose["spent"].sum() == pytest.approx(2 * pack)
    assert np.flatnonzero(lose["ruined"])[0] == 3            # the second pack fails on the fourth day
    # money for one pack: it passes, buying stops until the first payout, then starts again
    win = together(plan, RULES, Fake(True), Fake(True), [10], order, cash=1.5 * pack)
    assert win["spent"][1:11].sum() == 0 and win["spent"][11] == pytest.approx(pack) and not win["ruined"].any()
    # plenty of money changes nothing
    free, rich = (together(plan, RULES, Fake(True), Fake(False), [10], order, cash=c) for c in (np.inf, 1e6))
    assert free.equals(rich)


def test_breakeven_stop():
    def day(*bars):
        high, low = (np.array(x, float) for x in zip(*bars))
        return Session(pd.Timestamp("2026-01-02"), np.full(len(bars), 100.0), high, low, np.full(len(bars), 105.0))

    goes = lambda d, side=1: (lambda f: (f.outcome, f.points, f.bars_held))(resolve_breakeven(d, 0, side, 10, 30))
    assert goes(day((109, 95), (109, 99), (131, 101))) == ("target", 30, 3)          # never up 10 before falling back
    assert goes(day((111, 101), (112, 100), (131, 101))) == ("breakeven", 0, 2)
    assert goes(day((111, 99), (112, 101), (131, 101))) == ("target", 30, 3)         # the stop moves after the minute
    assert goes(day((111, 101), (112, 85))) == ("breakeven", 0, 2)                    # falls through the entry first
    assert goes(day((105, 89), (120, 100))) == ("stop", -10, 1)
    assert goes(day((111, 101), (112, 101))) == ("open", 5, 2)
    assert goes(day((99, 89), (100, 95)), -1) == ("breakeven", 0, 2)


def test_only_the_full_risk_trade_goes_to_breakeven():
    market = Market.__new__(Market)
    bars = [(100, 99.9), (111, 101), (112, 99), (140, 101)]
    high, low = (np.array(x, float) for x in zip(*bars))
    market.days, market.signal = [Session(pd.Timestamp("2026-01-02"), np.full(4, 100.0), high, low, high)], np.array([1])
    market.seen = {}
    new = with_breakeven(market, 600)
    assert new.fill(0, 0, 1, 600, 1800, 60.0)[:2] == ("breakeven", 0)
    assert new.fill(0, 0, 1, 400, 1200, 40.0)[:2] == ("target", 1200)
    assert market.fill(0, 0, 1, 600, 1800, 60.0)[:2] == ("target", 1800)
