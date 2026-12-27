"""Live runner for predicted-predictions-week-01 (Python 3.13, stdlib only).

Runs on the entrant's own infrastructure, never in the grading sandbox.
Safety posture: DRY RUN by default.  Real orders are sent only when
LIVE_TRADING=1 is set explicitly, together with CT_API_KEY and
RACE_COMMIT8 (first 8 hex chars of the submitted commit).  Every race
order is tagged client_order_id "mf1.<commit8>.<n>".

Quotes: predicted.gg serves no market prices, so bid/ask come from
Polymarket's public Gamma + CLOB book APIs (no key), matched to
predicted.gg symbols by market slug.  Set REFERENCE_PRICES
("SYM=PRICE,...") to supply your own mids instead; spread is then
assumed 0.01 around the mid.

Env: PREDICTED_API_URL/CT_API_URL, CT_API_KEY, RACE_COMMIT8,
LIVE_TRADING, POLL_INTERVAL_SEC (default 300), ONCE=1, TRADE_SYMBOLS,
REFERENCE_PRICES, MAX_DAILY_LOSS_FRAC (default 0.03), BOT_STATE_PATH.
Never commit keys.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import Config, Quote, plan_orders  # noqa: E402

USER_AGENT = "predicted-predictions-week-01-steady-favourites"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


def log(msg: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat()}] {msg}", flush=True)


def http_json(url: str, payload=None, api_key: str = "") -> object:
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT,
               "Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(url, data=data, headers=headers,
                  method="GET" if payload is None else "POST")
    try:
        with urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} {url}: "
                           f"{exc.read().decode(errors='replace')[:300]}") from exc


def symbol_for(slug: str, side: str, token: str) -> str:
    """predicted.gg symbol for one side of a Polymarket market slug."""
    suffix = f"_{side}.POLYMARKET"
    name = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    room = 64 - len(suffix)
    if len(name) > room:
        digest = hashlib.sha256(f"{name}:{token}".encode()).hexdigest()[:8].upper()
        name = f"{name[:room - 9].rstrip('_')}_{digest}"
    return name + suffix


def public_quotes(wanted: set[str]) -> list[Quote]:
    """Best bid/ask for wanted symbols from Polymarket's public APIs."""
    found: dict[str, tuple[str, float, float]] = {}  # symbol -> token, vol, days
    for offset in range(0, 500, 100):
        markets = http_json(
            "https://gamma-api.polymarket.com/markets?active=true&closed=false"
            f"&order=volume24hr&ascending=false&limit=100&offset={offset}")
        if not isinstance(markets, list) or not markets:
            break
        for m in markets:
            tokens = m.get("positionIds" if m.get("version") == "v2"
                           else "clobTokenIds") or []
            if isinstance(tokens, str):
                tokens = json.loads(tokens)
            if not m.get("slug") or len(tokens) != 2:
                continue
            days = 999.0
            if m.get("endDate"):
                try:
                    end = datetime.fromisoformat(str(m["endDate"]).replace("Z", "+00:00"))
                    days = (end - datetime.now(timezone.utc)).total_seconds() / 86400
                except ValueError:
                    pass
            for side, token in zip(("YES", "NO"), tokens):
                sym = symbol_for(m["slug"], side, str(token))
                if sym in wanted:
                    found[sym] = (str(token), float(m.get("volume24hr") or 0), days)
        if len(found) == len(wanted):
            break
    if not found:
        return []
    books = http_json("https://clob.polymarket.com/books",
                      [{"token_id": t} for t, _, _ in found.values()])
    by_token = {}
    for doc in books if isinstance(books, list) else []:
        bids = [float(x["price"]) for x in doc.get("bids") or []]
        asks = [float(x["price"]) for x in doc.get("asks") or []]
        if bids and asks:
            by_token[doc["asset_id"]] = (max(bids), min(asks))
    out = []
    for sym, (token, vol, days) in found.items():
        if token in by_token:
            bid, ask = by_token[token]
            out.append(Quote(sym, bid, ask, vol, days))
    return out


def reference_quotes() -> list[Quote]:
    out = []
    for pair in os.environ.get("REFERENCE_PRICES", "").split(","):
        if "=" not in pair:
            continue
        sym, val = pair.split("=", 1)
        mid = float(val)
        if sym.strip() and 0.01 < mid < 0.99:
            out.append(Quote(sym.strip(), mid - 0.005, mid + 0.005,
                             volume_24h=1e9, days_to_end=999.0))
    return out


class Runner:
    def __init__(self) -> None:
        self.base = (os.environ.get("PREDICTED_API_URL")
                     or os.environ.get("CT_API_URL")
                     or "https://api.predicted.gg").rstrip("/")
        self.live = os.environ.get("LIVE_TRADING", "") == "1"
        self.api_key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        self.symbols = [s.strip() for s in
                        os.environ.get("TRADE_SYMBOLS", "").split(",") if s.strip()]
        self.max_daily_loss = float(os.environ.get("MAX_DAILY_LOSS_FRAC", "0.03"))
        self.state_path = Path(os.environ.get(
            "BOT_STATE_PATH", str(Path(__file__).with_name("bot_state.json"))))
        # Epoch-based counter: a restart never reuses a client_order_id.
        self.seq = int(time.time())
        if self.live:
            if not self.api_key:
                raise RuntimeError("LIVE_TRADING=1 requires CT_API_KEY")
            if not COMMIT8_RE.match(self.commit8):
                raise RuntimeError("LIVE_TRADING=1 requires RACE_COMMIT8 (8 hex)")

    def _day_start_equity(self, equity: float) -> float:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        state = {}
        try:
            state = json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            pass
        if state.get("day") != today:
            state = {"day": today, "start_equity": equity}
            try:
                self.state_path.write_text(json.dumps(state))
            except OSError:
                pass
        return float(state["start_equity"])

    def cycle(self) -> None:
        if self.live:
            account = http_json(f"{self.base}/v1/account", api_key=self.api_key)
            equity = float(account.get("equity") or 0)
            pos_doc = http_json(f"{self.base}/v1/positions", api_key=self.api_key)
            positions = {str(p["symbol"]): float(p.get("qty") or 0)
                         for p in pos_doc.get("items", [])}
            # Exact quantity text, so a full close sells precisely what
            # is held instead of a 2-decimal rounding of it.
            qty_text = {str(p["symbol"]): str(p.get("qty") or "0")
                        for p in pos_doc.get("items", [])}
            listed = self._open_symbols()
        else:
            equity = float(os.environ.get("DRY_RUN_EQUITY", "10000"))
            positions, qty_text, listed = {}, {}, set(self.symbols)
        if not math.isfinite(equity) or equity <= 0:
            raise RuntimeError("equity unavailable or non-positive")
        start = self._day_start_equity(equity)
        if equity < start * (1.0 - self.max_daily_loss):
            log(f"daily loss guard: equity {equity:.2f} vs day start {start:.2f}; "
                "no new orders today")
            return

        wanted = set(self.symbols) or listed
        wanted |= {s for s, qty in positions.items() if qty > 0}
        quotes = reference_quotes() or public_quotes(wanted)
        if self.symbols:
            quotes = [q for q in quotes if q.symbol in wanted]
        log(f"equity {equity:.2f}, positions {len(positions)}, quotes {len(quotes)}, "
            f"mode {'LIVE' if self.live else 'DRY-RUN'}")

        for intent in plan_orders(quotes, positions, equity, Config()):
            self.seq += 1
            tag = f"mf1.{self.commit8 or 'dryrun00'}.{self.seq}"
            if intent.side == "buy":
                order = {"client_order_id": tag, "symbol": intent.symbol,
                         "asset_class": "prediction", "side": "buy",
                         "type": "market", "notional": f"{intent.notional:.2f}",
                         "time_in_force": "gtc"}
                desc = f"buy ${intent.notional:.2f}"
            else:
                order = {"client_order_id": tag, "symbol": intent.symbol,
                         "asset_class": "prediction", "side": "sell",
                         "type": "market",
                         "qty": qty_text.get(intent.symbol, f"{intent.qty:.2f}"),
                         "time_in_force": "gtc"}
                desc = f"sell {intent.qty:.2f}"
            if not self.live:
                log(f"DRY-RUN {desc} {intent.symbol} ({intent.reason}) tag={tag}")
                continue
            try:
                accepted = http_json(f"{self.base}/v1/orders", order, self.api_key)
                status = (accepted.get("order") or {}).get("status", "accepted")
                log(f"{desc} {intent.symbol} ({intent.reason}) tag={tag} status={status}")
            except (RuntimeError, OSError) as exc:
                log(f"order refused {intent.symbol}: {exc}")

    def _open_symbols(self) -> set[str]:
        out: set[str] = set()
        cursor = ""
        while True:
            path = "/v1/instruments?asset_class=prediction&resolution_status=open&limit=500"
            if cursor:
                path += f"&cursor={quote(cursor, safe='')}"
            page = http_json(f"{self.base}{path}", api_key=self.api_key)
            out |= {i["symbol"] for i in page.get("items", [])
                    if i.get("tradable") and not i.get("close_only")
                    and i["symbol"].endswith(".POLYMARKET")}
            cursor = page.get("next_cursor") if page.get("has_more") else ""
            if not cursor:
                return out


def main() -> int:
    runner = Runner()
    poll = max(30, int(os.environ.get("POLL_INTERVAL_SEC", "300")))
    while True:
        try:
            runner.cycle()
        except Exception as exc:  # keep the week-long process alive
            log(f"cycle error: {exc}")
        if os.environ.get("ONCE", "") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
