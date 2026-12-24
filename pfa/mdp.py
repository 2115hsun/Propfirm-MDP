"""Zero-edge benchmark.

TODO: exact eval pass probability for a bracket policy when direction has no edge.
"""


def pass_probability(rules, policy, cost_per_trade=0.0, risk_usd=None, win_usd=None):
    # TODO: states (balance, end-of-day peak, best day) on a $25 grid
    # TODO: win probability of a bracket = risk / (risk + target), less the cost per trade
    # TODO: pass and fail absorb; solve two sparse linear systems for P(pass) and expected days
    # TODO: return (pass probability, expected trading days)
    raise NotImplementedError
