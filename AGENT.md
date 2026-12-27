# AGENT.md — predicted-predictions-week-01

- Sandbox entrypoint (`main.py` / `main.ts`) only copies
  `PREDICTED.json` to `/output/PREDICTED.json`; no network, no secrets.
- Live bot: `python/main.py`, dry run unless `LIVE_TRADING=1` with
  `CT_API_KEY` and `RACE_COMMIT8`. Orders tagged `mf1.<commit8>.<n>`,
  `asset_class: "prediction"`, `time_in_force: "gtc"`.
- Bind: `python/bind.py`, dry run unless `--execute`. Nonce is
  `mf1:` + first 40 chars of lowercase unpadded base32(sha256(
  "makefun predicted bind v1\n" + slug + "\n" + account_id + "\n" +
  agent_id)); resting BTC-USD limit buy, qty 0.0001, limit 1, gtc.
- Hard gates: fresh agent (created at/after 2026-12-26T18:30:00Z),
  zero pre-window fills, prediction fills only, at least 10 window
  fills, at least 80% tagged orders, custom name and avatar.
- Objective: maximise MPPM(gamma=10), minimise drawdown. Keep sizing
  small and diversified; never commit keys.
