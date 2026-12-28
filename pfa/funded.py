"""Funded account solver: what to risk, what to target and when to ask for a payout.

It works backward from the last payout. Every stage is the same problem, and the only
difference is what a payout leads to: nothing after the last one, and the already solved
next stage before that. The value of a state is the dollars it is worth to you.
"""
import json
from dataclasses import dataclass

import numpy as np

from .data import ROOT

GRID = 50                # dollars between balances
TOP = 6000               # highest balance on the grid
STOP_PTS = 60            # contracts are chosen so a stop sits about this far away
MICRO = 2                # dollars per point for one MNQ
STAY = [1.0, 0.6, 0.3, 0.3, 0.0]   # my guess: chance of keeping the account after payouts 1 to 5
MAX_REWARD = 3.5           # target can be at most this many times the risk


@dataclass
class FundedRules:
    """The funded account's rules, in dollars measured from the starting balance."""
    max_loss: float
    lock_peak: float
    locked_floor: float
    daily_loss_limit: float
    good_days: int           # winning days needed for each payout
    good_day_min: float      # profit that makes a day count
    payout_min: float
    payout_max: float
    payout_share: float      # share of the profit you can ask for
    split: float             # your share of each payout
    payouts: int


def load_funded_rules(path=ROOT / "configs" / "lucid_flex_25k.json"):
    f = json.loads(path.read_text())["funded"]
    return FundedRules(
        max_loss=f["max_loss"],
        lock_peak=f["lock_when_peak_reaches"],
        locked_floor=f["locked_floor"],
        daily_loss_limit=f["daily_loss_limit"],
        good_days=f["qualifying_days"],
        good_day_min=f["qualifying_day_min"],
        payout_min=f["payout_min"],
        payout_max=f["payout_max"],
        payout_share=f["payout_share_of_profit"],
        split=f["split"],
        payouts=f["payouts_before_live"],
    )


def contract_size(risk, stop_pts=STOP_PTS, most=10):
    """Dollars per point that puts the stop at least stop_pts away, up to `most` micros."""
    micros = np.clip(np.floor(risk / (stop_pts * MICRO)), 1, most)
    return micros * MICRO


def trade_cost(dollars_per_point, micro_fee=1.0):
    """Round-trip fee and one tick of slippage on a stop, for this contract size."""
    fee = dollars_per_point / MICRO * micro_fee
    return fee, 0.25 * dollars_per_point


def floor_of(peak, rules):
    return np.where(peak < rules.lock_peak, peak - rules.max_loss, rules.locked_floor)


class FundedPlan:
    """The solved plan. value, risk, target and payout are indexed [payouts taken][state].

    edge: extra chance of winning each trade (0.01 = one more win per 100 trades).
    day_cost: what a day in this account costs you, because the slot could be running a new
    eval instead. At 0, any real edge makes the solver trade tiny sizes for hundreds of days.
    """

    def __init__(self, rules, edge=0.0, day_cost=0.0, stay=STAY):
        self.rules = rules
        self.edge = edge
        self.day_cost = day_cost
        self.stay = stay
        self._build_states()
        self._build_trades()

        self.value, self.risk, self.target, self.payout = [], [], [], []
        next_value = np.zeros(len(self.balance))          # nothing comes after the last payout
        for k in reversed(range(rules.payouts)):          # last payout first
            value, best, amount = self._solve_stage(stay[k] * next_value)
            self.value.insert(0, value)
            self.risk.insert(0, self.actions[best, 0])
            self.target.insert(0, self.actions[best, 1])
            self.payout.insert(0, amount)
            next_value = value

    def _build_states(self):
        """Every (balance, peak, good days) above its floor. A locked peak stays at lock_peak."""
        r = self.rules
        balance, peak, good = np.meshgrid(
            np.arange(-r.max_loss, TOP + GRID, GRID),
            np.arange(0, r.lock_peak + GRID, GRID),
            np.arange(r.good_days + 1), indexing="ij")
        shape = balance.shape
        balance, peak, good = balance.ravel(), peak.ravel(), good.ravel()
        alive = (balance > floor_of(peak, r)) & ((balance <= peak) | (peak == r.lock_peak))

        self.lookup = np.full(shape, -1)                  # grid position -> state number
        self.lookup.ravel()[np.flatnonzero(alive)] = np.arange(alive.sum())
        self.balance, self.peak, self.good = balance[alive], peak[alive], good[alive].astype(int)

    def find(self, balance, peak, good):
        """State number for these values. -1 means the account is gone."""
        r = self.rules
        balance = np.clip(balance, -r.max_loss, TOP)
        i = np.rint((balance + r.max_loss) / GRID).astype(int)
        j = np.rint(np.minimum(peak, r.lock_peak) / GRID).astype(int)
        return self.lookup[i, j, good]

    def _build_trades(self):
        """Where each risk and target can take each state, and the chance that it wins."""
        r = self.rules
        self.actions = np.array([
            (risk, target)
            for risk in np.arange(GRID, r.daily_loss_limit + GRID, GRID)
            for target in [50, 100, 150, 200, 250, 300, 400, 500, 600, 700, 800, 1000, 1250, 1500, 1750, 2000]
            if target <= MAX_REWARD * risk])

        risk, target = self.actions[:, 0:1], self.actions[:, 1:2]
        fee, slip = trade_cost(contract_size(risk))
        # fair odds, less what the trade costs, plus any edge
        fair = risk / (risk + target)
        edge = self.edge * np.minimum(1, target / risk)      # small targets keep little of the edge
        self.p_win = fair + edge - (fee + (1 - fair) * slip) / (risk + target)

        room = self.balance - floor_of(self.peak, r)
        self.allowed = risk <= room
        won = self.balance + target
        good = np.minimum(self.good + (target >= r.good_day_min), r.good_days)
        self.win_state = self.find(won, np.maximum(self.peak, won), good)
        lost = np.where(self.allowed, self.balance - risk, self.balance)
        dead = lost <= floor_of(self.peak, r)
        self.loss_state = np.where(
            dead, -1, self.find(lost, np.broadcast_to(self.peak, lost.shape), np.broadcast_to(self.good, lost.shape)))

    def _payout_choice(self, next_value):
        """Best amount to ask for in each state, and what asking is worth."""
        r = self.rules
        worth = np.full(len(self.balance), -np.inf)
        amount = np.zeros(len(self.balance))
        for ask in np.arange(r.payout_min, r.payout_max + GRID, GRID):
            ok = (self.good >= r.good_days) & (ask <= r.payout_share * self.balance)
            after = self.find(self.balance - ask, np.full(len(self.balance), r.lock_peak), 0)
            total = np.where(ok & (after >= 0), r.split * ask + next_value[after], -np.inf)
            better = total > worth
            worth[better], amount[better] = total[better], ask
        return worth, amount

    def _solve_stage(self, next_value, tol=1e-6):
        """Value iteration: keep taking the best choice until no value changes."""
        # choice 1: withdraw. next_value is what the account is worth after this payout
        ask_worth, ask_amount = self._payout_choice(next_value)
        value = np.zeros(len(self.balance) + 1)           # the extra last entry is a closed account
        while True:
            # choice 2: the best trade from each state
            trade = np.where(self.allowed,
                             self.p_win * value[self.win_state] + (1 - self.p_win) * value[self.loss_state] - self.day_cost, -np.inf)
            # each state is worth the better of the two
            new = np.maximum(trade.max(axis=0), ask_worth)
            change = np.abs(new - value[:-1]).max()
            value[:-1] = new
            if change < tol:
                break
        amount = np.where(ask_worth >= trade.max(axis=0), ask_amount, 0)
        return value[:-1].copy(), trade.argmax(axis=0), amount

    def order(self, balance, peak, good, paid):
        """What to do now: (risk, target, payout to request). Uses the nearest state on the grid."""
        room = balance - float(floor_of(peak, self.rules))
        near = balance if room >= GRID else balance - room + GRID
        s = int(self.find(near, max(peak, 0), min(good, self.rules.good_days)))
        ask = min(self.payout[paid][s], self.rules.payout_share * balance)
        ask = float(ask) if ask >= self.rules.payout_min else 0.0
        return float(min(self.risk[paid][s], room)), float(self.target[paid][s]), ask

    def forecast(self, max_days=2000):
        """Follow the plan from a new account: dollars, chance of any payout, payouts and days."""
        n = len(self.balance)
        start = int(self.find(0, 0, 0))
        alive = np.zeros((self.rules.payouts, n))
        alive[0, start] = 1.0
        dollars = days = payouts = any_payout = 0.0
        action = [self._action_index(k) for k in range(self.rules.payouts)]
        columns = np.arange(n)

        for _ in range(max_days):
            # payouts first, then everyone still open trades one day
            for k in range(self.rules.payouts):
                asking = self.payout[k] > 0
                chance = alive[k] * asking
                payouts += chance.sum()
                dollars += self.rules.split * (chance * self.payout[k]).sum()
                any_payout += chance.sum() if k == 0 else 0
                alive[k] = alive[k] * ~asking 
                if k + 1 < self.rules.payouts:
                    after = self.find(self.balance - self.payout[k], np.full(n, self.rules.lock_peak), 0)
                    np.add.at(alive[k + 1], after[asking], self.stay[k] * chance[asking])
            days += alive.sum()
            if alive.sum() < 1e-9:
                break
            tomorrow = np.zeros_like(alive)
            for k in range(self.rules.payouts):
                a = action[k]
                p, win, loss = self.p_win[a, 0], self.win_state[a, columns], self.loss_state[a, columns]
                np.add.at(tomorrow[k], win, alive[k] * p)
                open_after_loss = loss >= 0
                np.add.at(tomorrow[k], loss[open_after_loss], (alive[k] * (1 - p))[open_after_loss])
            alive = tomorrow

        return dict(dollars=float(dollars), any_payout=float(any_payout), payouts=float(payouts), days=float(days))

    def _action_index(self, k):
        pairs = {tuple(a): i for i, a in enumerate(self.actions)}
        return np.array([pairs[t] for t in zip(self.risk[k], self.target[k])])
