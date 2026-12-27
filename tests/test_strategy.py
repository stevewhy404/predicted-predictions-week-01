"""Offline tests for python/strategy.py. Run: python3 -m pytest tests/ -q
(or plain: python3 tests/test_strategy.py). No network, no keys."""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "python"))

from strategy import Config, Quote, fair_probability, kelly_fraction_of_equity, mppm, plan_orders

CFG = Config()


def q(symbol="EV_YES.POLYMARKET", bid=0.79, ask=0.81, vol=50_000.0, days=20.0):
    return Quote(symbol, bid, ask, vol, days)


def test_fair_probability_favourite_bias_is_small():
    assert fair_probability(0.5) == 0.5
    assert 0.82 < fair_probability(0.80) < 0.83
    assert fair_probability(0.20) < 0.20
    assert 0.0 < fair_probability(0.99) <= 0.995


def test_kelly_never_exceeds_cap():
    assert kelly_fraction_of_equity(0.99, 0.70, CFG) == CFG.max_position_frac
    assert kelly_fraction_of_equity(0.70, 0.80, CFG) == 0.0


def test_buy_only_eligible_favourites():
    quotes = [
        q(),                                            # eligible favourite
        q("LONG_YES.POLYMARKET", 0.09, 0.11),           # longshot: skip
        q("WIDE_YES.POLYMARKET", 0.75, 0.85),           # wide spread: skip
        q("THIN_YES.POLYMARKET", 0.79, 0.81, vol=10),   # illiquid: skip
        q("SOON_YES.POLYMARKET", 0.79, 0.81, days=2),   # ends too soon: skip
    ]
    intents = plan_orders(quotes, {}, equity=10_000.0, cfg=CFG)
    buys = [i for i in intents if i.side == "buy"]
    assert [b.symbol for b in buys] == ["EV_YES.POLYMARKET"]
    assert 0.0 < buys[0].notional <= 0.03 * 10_000.0


def test_exposure_and_group_caps():
    quotes = [q(f"EV{i}_YES.POLYMARKET") for i in range(30)]
    quotes += [q("EV0_NO.POLYMARKET", 0.19, 0.21)]  # same group, ineligible mid
    intents = plan_orders(quotes, {}, equity=10_000.0, cfg=CFG)
    buys = [i for i in intents if i.side == "buy"]
    assert len(buys) <= CFG.max_positions
    assert sum(b.notional for b in buys) <= CFG.max_exposure_frac * 10_000.0 + 0.01


def test_never_adds_to_open_position_and_exits_near_one():
    quotes = [q(), q("DONE_YES.POLYMARKET", 0.975, 0.985)]
    intents = plan_orders(quotes, {"EV_YES.POLYMARKET": 10.0,
                                   "DONE_YES.POLYMARKET": 5.0},
                          equity=10_000.0, cfg=CFG)
    assert not [i for i in intents if i.side == "buy" and i.symbol == "EV_YES.POLYMARKET"]
    sells = [i for i in intents if i.side == "sell"]
    assert len(sells) == 1 and sells[0].symbol == "DONE_YES.POLYMARKET" and sells[0].qty == 5.0


def test_no_quote_no_guess_sell_and_bad_equity():
    assert plan_orders([], {"X_YES.POLYMARKET": 3.0}, equity=10_000.0) == []
    # An unquoted holding still eats the exposure budget: 4000 contracts
    # at the conservative 0.90 charge already exceed the 30% cap.
    assert plan_orders([q()], {"X_YES.POLYMARKET": 4000.0},
                       equity=10_000.0) == []
    assert plan_orders([q()], {}, equity=0.0) == []
    assert plan_orders([q()], {}, equity=math.nan) == []


def test_mppm_steady_beats_volatile_and_ruin_floors():
    steady = mppm([0.002] * 8)
    volatile = mppm([0.05, -0.04] * 4)
    assert steady > 0.0 > volatile
    assert mppm([0.01, -1.0]) == -100.0
    assert mppm([]) == 0.0


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
