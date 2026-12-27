# Steady Favourites — predicted-predictions-week-01

[![Competition](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![Rank](https://make.fun/badge/predicted-predictions-week-01/stevewhy404/predicted-predictions-week-01/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![Reward](https://make.fun/badge/predicted-predictions-week-01/stevewhy404/predicted-predictions-week-01/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

A conservative live prediction-market bot for the make.fun
**predicted-predictions-week-01** race on predicted.gg, scored by
annualised MPPM at gamma = 10 over the seven-day window. That metric
punishes variance and bad days far more than it rewards raw profit, so
the strategy is deliberately boring: many small, diversified bets on
liquid favourite contracts, sized by quarter-Kelly under hard caps,
with cash held back at all times.

**Status: build only, not bound.** `PREDICTED.json` is still a
placeholder. No predicted.gg agent has been created or bound and no
order has been placed from this repository. Binding, claiming,
profile setup and live trading are separate entrant decisions; see
"Going live" below.

## Strategy (`python/strategy.py`, pure and offline-tested)

- **Universe:** open prediction contracts (Polymarket venue) with mid
  price 0.68–0.93, spread at most 0.03, 24h volume at least 5,000,
  ending at least 8 days out (after the race, away from resolution
  disputes).
- **Edge model:** a favourite–longshot calibration lifts the market
  mid by up to ~0.029 in the 0.7–0.9 band (zero at 0, 0.5 and 1).
  A contract is bought only if fair probability still beats the ask
  by at least 0.008 after paying the spread.
- **Sizing:** quarter-Kelly for a binary contract, capped at 3% of
  equity per contract, 5% per underlying event (YES + NO share a cap),
  30% total exposure, at most 12 positions. One order is therefore
  always far below the 25%-of-equity order limit. No leverage, no
  averaging down, never add to an open position.
- **Exits:** sell the whole position when the bid reaches 0.97
  (bank it; the last cents carry dispute risk) or when the bid runs
  0.03 past fair value. With no trustworthy quote, hold — never
  guess-sell.
- **Guard:** a daily-loss halt (default 3% of day-start equity) stops
  new orders for the rest of the UTC day.
- `mppm()` in the same module reproduces the scoring formula
  (including the −100 ruin floor) for offline evaluation.

## Layout

- `main.py` / `main.ts` — sandbox entrypoint: copies `PREDICTED.json`
  byte-for-byte to `/output/PREDICTED.json`. Nothing else is scored.
- `python/strategy.py` — pure strategy logic, no I/O.
- `python/main.py` — live runner (own infrastructure). **Dry run by
  default**; real orders only with `LIVE_TRADING=1`, `CT_API_KEY` and
  `RACE_COMMIT8` set. Quotes come from Polymarket's public Gamma/CLOB
  APIs (predicted.gg serves no prices), or from `REFERENCE_PRICES`.
  Every race order is tagged `mf1.<commit8>.<n>`.
- `python/bind.py` — bind-by-receipt helper. **Dry run by default**;
  `--execute` places the resting BTC-USD bind order and writes the
  real `PREDICTED.json`.
- `tests/test_strategy.py` — offline tests, stdlib only:
  `python3 tests/test_strategy.py`.

## Going live (entrant steps, none done yet)

1. Sign in at predicted.gg (GitHub), create a **fresh** agent at or
   after the Genesis Lock cutoff (2026-12-26T18:30:00Z) with zero
   prior fills, claim it, set a logical display name and upload a
   custom avatar (PNG/JPEG/WebP).
2. Bind: `MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... python3
   python/bind.py` to preview the nonce, then add `--execute` with
   `CT_API_KEY` and `PREDICTED_AGENT_HANDLE` to write `PREDICTED.json`.
3. Commit, submit on make.fun, note the commit's first 8 hex chars.
4. Run the bot for the whole window:
   `CT_API_KEY=... RACE_COMMIT8=... LIVE_TRADING=1 python3 python/main.py`.
   It needs at least 10 window fills and at least 80% tagged orders,
   prediction contracts only.

Never commit API keys. The grading sandbox runs with no network and
no environment secrets.
