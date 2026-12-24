"""Checks that must pass before any result is trusted.

TODO: write each test.
"""
import pytest


def test_fixed_floor_closed_form():
    # TODO: no trailing, no consistency -> P(pass) = 1000 / (1000 + 1250)
    pytest.skip("TODO")


def test_lucid_25k_known_values():
    # TODO: 50% add-on, risk $600 / win $625, $10 per trade -> 0.3628, 3.02 days
    # TODO: 40% default, risk $600 / win $500 -> 0.3363
    pytest.skip("TODO")


def test_bracket_order_and_same_bar():
    # TODO: target before stop; both in one bar under each same-bar reading
    pytest.skip("TODO")


def test_two_wins_pass_after_fees():
    # TODO: two straight target days pass a 50% eval after fees
    pytest.skip("TODO")
