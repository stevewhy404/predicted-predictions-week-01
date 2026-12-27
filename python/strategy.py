"""Pure strategy logic for the predicted-predictions-week-01 race.

Scoring is annualised MPPM at gamma=10, which punishes variance and
left-tail days far more than it rewards raw profit.  So this strategy is
deliberately boring:

* only liquid, tight-spread favourite contracts (mid 0.68-0.93), where the
  favourite-longshot bias tends to leave a small calibration edge;
* quarter-Kelly sizing with hard caps (3% of equity per contract, 5% per
  underlying event, 30% total exposure, at most 12 positions);
* no averaging down, no leverage, cash-paid binary contracts only;
* exits when the market price runs well past fair value or near 1.

Everything here is pure and offline-testable: no network, no clock, no I/O.
The live runner in main.py feeds it quotes and executes its intents.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Quote:
    symbol: str          # e.g. SOME_EVENT_YES.POLYMARKET
    bid: float
    ask: float
    volume_24h: float = 0.0
    days_to_end: float = 999.0

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2.0

    @property
    def spread(self) -> float:
        return self.ask - self.bid

    @property
    def group(self) -> str:
        """Underlying event, so YES and NO of one market share one cap."""
        for marker in ("_YES.", "_NO."):
            if marker in self.symbol:
                return self.symbol.split(marker)[0]
        return self.symbol


@dataclass(frozen=True)
class Config:
    min_mid: float = 0.68
    max_mid: float = 0.93
    max_spread: float = 0.03
    min_volume_24h: float = 5_000.0
    min_days_to_end: float = 8.0
    min_edge: float = 0.008        # fair probability minus ask, after spread
    kelly_fraction: float = 0.25
    max_position_frac: float = 0.03
    max_group_frac: float = 0.05
    max_exposure_frac: float = 0.30
    max_positions: int = 12
    min_notional: float = 1.0
    take_profit_bid: float = 0.97
    exit_overprice: float = 0.03   # bid exceeds fair value by this much


@dataclass
class Intent:
    symbol: str
    side: str            # "buy" or "sell"
    notional: float = 0.0    # buys: cash to spend
    qty: float = 0.0         # sells: contracts to sell
    reason: str = ""


def fair_probability(mid: float) -> float:
    """Shrink the market mid toward a favourite-longshot calibration.

    Empirically, high-probability contracts settle slightly more often
    than their price implies and longshots slightly less.  The correction
    peaks in the 0.7-0.9 band and vanishes at 0, 0.5 and 1, so it can
    never invent a large edge: at mid=0.80 it adds about 0.024, roughly
    the favourite underpricing reported for liquid prediction markets.
    The min_edge gate then demands most of that survive the spread.
    """
    if not 0.0 < mid < 1.0:
        return min(max(mid, 0.0), 1.0)
    correction = 0.60 * mid * (1.0 - mid) * (mid - 0.5)
    return min(0.995, max(0.005, mid + correction))


def kelly_fraction_of_equity(fair: float, ask: float, cfg: Config) -> float:
    """Quarter-Kelly stake for a binary contract bought at `ask`."""
    if ask <= 0.0 or ask >= 1.0 or fair <= ask:
        return 0.0
    full_kelly = (fair - ask) / (1.0 - ask)
    return min(cfg.max_position_frac, cfg.kelly_fraction * full_kelly)


def _eligible(q: Quote, cfg: Config) -> bool:
    return (
        0.0 < q.bid < q.ask < 1.0
        and cfg.min_mid <= q.mid <= cfg.max_mid
        and q.spread <= cfg.max_spread
        and q.volume_24h >= cfg.min_volume_24h
        and q.days_to_end >= cfg.min_days_to_end
    )


def _score(q: Quote, edge: float) -> float:
    """Rank candidates: edge first, then liquidity, then tightness."""
    return edge * 100.0 + min(math.log10(q.volume_24h + 1.0), 6.0) * 0.1 - q.spread


def plan_orders(
    quotes: list[Quote],
    positions: dict[str, float],
    equity: float,
    cfg: Config = Config(),
) -> list[Intent]:
    """Return buy/sell intents. `positions` maps symbol -> contracts held."""
    if equity <= 0.0 or not math.isfinite(equity):
        return []
    by_symbol = {q.symbol: q for q in quotes}
    intents: list[Intent] = []

    # --- exits first: free cash and cut overpriced risk -------------------
    held_value: dict[str, float] = {}
    for symbol, qty in sorted(positions.items()):
        if qty <= 0.0:
            continue
        q = by_symbol.get(symbol)
        if q is None or not (0.0 < q.bid < 1.0):
            # No trustworthy quote: hold, never guess-sell, but still
            # charge the position against every cap at a conservative
            # 0.90 per contract so missing data cannot inflate buying.
            held_value[symbol] = qty * 0.90
            continue
        held_value[symbol] = qty * q.mid
        fair = fair_probability(q.mid)
        if q.bid >= cfg.take_profit_bid:
            intents.append(Intent(symbol, "sell", qty=qty,
                                  reason=f"take profit bid {q.bid:.3f}"))
            held_value[symbol] = 0.0
        elif q.bid - fair >= cfg.exit_overprice:
            intents.append(Intent(symbol, "sell", qty=qty,
                                  reason=f"overpriced bid {q.bid:.3f} fair {fair:.3f}"))
            held_value[symbol] = 0.0

    # --- entries: greedy by score under every cap -------------------------
    exposure = sum(held_value.values())
    group_value: dict[str, float] = {}
    for symbol, value in held_value.items():
        q = by_symbol.get(symbol)
        group = q.group if q else symbol
        group_value[group] = group_value.get(group, 0.0) + value
    open_count = sum(1 for v in held_value.values() if v > 0.0)

    candidates: list[tuple[float, Quote, float]] = []
    for q in quotes:
        if positions.get(q.symbol, 0.0) > 0.0:
            continue  # never add to / average down an open position
        if not _eligible(q, cfg):
            continue
        fair = fair_probability(q.mid)
        edge = fair - q.ask
        if edge < cfg.min_edge:
            continue
        candidates.append((_score(q, edge), q, edge))

    for _s, q, edge in sorted(candidates, key=lambda c: c[0], reverse=True):
        if open_count >= cfg.max_positions:
            break
        stake = equity * kelly_fraction_of_equity(fair_probability(q.mid), q.ask, cfg)
        stake = min(
            stake,
            equity * cfg.max_position_frac - held_value.get(q.symbol, 0.0),
            equity * cfg.max_group_frac - group_value.get(q.group, 0.0),
            equity * cfg.max_exposure_frac - exposure,
        )
        if stake < cfg.min_notional:
            continue
        # One order may open at most 25% of equity; our 3% cap is far below.
        intents.append(Intent(q.symbol, "buy", notional=round(stake, 2),
                              reason=f"edge {edge:.3f} ask {q.ask:.3f}"))
        exposure += stake
        group_value[q.group] = group_value.get(q.group, 0.0) + stake
        open_count += 1
    return intents


def mppm(daily_returns: list[float], gamma: float = 10.0, periods: int = 365) -> float:
    """Annualised Manipulation-Proof Performance Measure (GISW 2007).

    Risk-free rate taken as 0.  A ruin day floors the score at -100,
    matching the competition's liquidation floor.
    """
    if not daily_returns:
        return 0.0
    terms = []
    for r in daily_returns:
        if 1.0 + r <= 0.0:
            return -100.0
        terms.append((1.0 + r) ** (1.0 - gamma))
    value = (periods / (1.0 - gamma)) * math.log(sum(terms) / len(terms))
    return max(-100.0, value)
