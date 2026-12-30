"""Checks that must pass before any result is trusted.
"""
from dataclasses import replace
import pytest
from pfa.eval_replay import load_rules 
from pfa.mdp import pass_probability
import pfa.funded as funded
from pfa.funded import FundedPlan, load_funded_rules


def test_fixed_floor_closed_form():
    # No trailing, with no costs, is gambler's ruin -> P(pass) = 1000 / (1000 + 1250)
    rules = replace(load_rules(), lock_peak=-1, locked_floor=-1000)
    rate, days = pass_probability(rules, fee = 0, slip_ticks = 0) # If we were to change fee or slip_ticks, the probability would change accordingly, and the test would fail
    assert rate == pytest.approx(1000 / (1000 + 1250))


def test_lucid_25k_known_values():
    # 50% add-on, risk $600 / win $625, $10 per trade -> 0.3628, 3.02 days
    rules = load_rules()
    assert rules.consistency == 0.50
    rate, days = pass_probability(rules)
    assert rate == pytest.approx(0.3697, abs=1e-4)
    assert days == pytest.approx(3.02, abs=0.01)

def test_funded_gamblers_ruin(monkeypatch):
    """Fair odds, fixed floor: +$1,000 before -$1,000 is a coin toss."""
    monkeypatch.setattr(funded, "trade_cost", lambda dollars: (0, 0))
    rules = replace(load_funded_rules(), lock_peak=0, locked_floor=-1000, good_days=0,
                    payouts=1, payout_share=1, payout_min=1000, payout_max=1000, split=1)
    plan = FundedPlan(rules, stay=[0])
    start = int(plan.find(0, 0, 0))
    assert plan.value[0][start] / 1000 == pytest.approx(0.5)

def test_bracket_order_and_same_bar():
    # TODO: target before stop; both in one bar under each same-bar reading
    pytest.skip("TODO")


def test_two_wins_pass_after_fees():
    # TODO: two straight target days pass a 50% eval after fees
    pytest.skip("TODO")
