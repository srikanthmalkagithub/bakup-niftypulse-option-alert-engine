"""Kite-backed market data service with validation and safe parsing."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Mapping

from app.config import MarketConfig
from app.models.market_data import MarketSnapshot, OHLC, OptionQuote, SpotQuote
from app.services.live_market_state import LiveMarketState
from app.utils.helpers import option_symbol, quote_key, round_to_step
from app.utils.validators import ensure_mapping, ensure_ohlc, to_float, to_int

logger = logging.getLogger(__name__)


@dataclass
class MarketDataService:
    config: MarketConfig

    def __post_init__(self) -> None:
        try:
            from kiteconnect import KiteConnect
        except ImportError as exc:
            raise RuntimeError("kiteconnect package is required for MarketDataService") from exc

        self._kite = KiteConnect(api_key=self.config.api_key)
        self._kite.set_access_token(self.config.access_token)
        self._instrument_rows: list[Mapping[str, Any]] | None = None
        self._symbol_expiry_map: Dict[str, date] | None = None

    def _option_symbols_for_spot(self, spot: float) -> tuple[str, str]:
        atm = round_to_step(spot, self.config.strike_step)
        call_symbol = option_symbol(self.config.expiry_code, atm + self.config.strike_step, "CE")
        put_symbol = option_symbol(self.config.expiry_code, atm - self.config.strike_step, "PE")
        return call_symbol, put_symbol

    def build_option_watchlist(self, spot: float, expiry_code: str | None = None) -> List[str]:
        atm = round_to_step(spot, self.config.strike_step)
        strikes = [
            atm + i * self.config.strike_step
            for i in range(-self.config.strikes_each_side, self.config.strikes_each_side + 1)
        ]

        code = expiry_code or self.config.expiry_code
        instruments: List[str] = []
        for strike in strikes:
            instruments.append(
                quote_key(self.config.options_exchange, option_symbol(code, strike, "CE"))
            )
            instruments.append(
                quote_key(self.config.options_exchange, option_symbol(code, strike, "PE"))
            )
        return instruments

    def _merge_option_keys(self, base_keys: List[str], extra_symbols: List[str] | None = None) -> List[str]:
        merged: list[str] = []
        seen: set[str] = set()

        for key in base_keys:
            if key and key not in seen:
                merged.append(key)
                seen.add(key)

        for symbol in extra_symbols or []:
            if not symbol or symbol == "-":
                continue
            key = quote_key(self.config.options_exchange, symbol)
            if key not in seen:
                merged.append(key)
                seen.add(key)

        return merged

    def _safe_ohlc(self, raw: Mapping[str, object], name: str) -> OHLC:
        mapped = ensure_mapping(raw, name)
        ensure_ohlc(mapped, name)
        return OHLC(
            open=to_float(mapped["open"], f"{name}.open"),
            high=to_float(mapped["high"], f"{name}.high"),
            low=to_float(mapped["low"], f"{name}.low"),
            close=to_float(mapped["close"], f"{name}.close"),
        )

    def _parse_spot(self, payload: Mapping[str, object]) -> SpotQuote:
        ohlc = self._safe_ohlc(ensure_mapping(payload.get("ohlc"), "spot.ohlc"), "spot.ohlc")
        return SpotQuote(
            symbol=self.config.underlying_symbol,
            last_price=to_float(payload.get("last_price"), "spot.last_price"),
            ohlc=ohlc,
            quote_time=self._to_datetime(payload.get("timestamp")) or self._to_datetime(payload.get("last_trade_time")),
        )

    def _parse_option(
        self,
        symbol: str,
        payload: Mapping[str, object],
        expiry: date | None = None,
    ) -> OptionQuote:
        ohlc = self._safe_ohlc(ensure_mapping(payload.get("ohlc"), f"{symbol}.ohlc"), f"{symbol}.ohlc")
        return OptionQuote(
            symbol=symbol,
            last_price=to_float(payload.get("last_price"), f"{symbol}.last_price"),
            oi=to_int(payload.get("oi", 0), f"{symbol}.oi"),
            ohlc=ohlc,
            expiry=expiry,
            quote_time=self._to_datetime(payload.get("timestamp")) or self._to_datetime(payload.get("last_trade_time")),
        )

    def _parse_option_response(self, option_resp: Mapping[str, object]) -> Dict[str, OptionQuote]:
        all_options: Dict[str, OptionQuote] = {}
        for key, payload in option_resp.items():
            _, symbol = key.split(":", 1)
            try:
                all_options[symbol] = self._parse_option(
                    symbol,
                    ensure_mapping(payload, f"option.{symbol}"),
                    expiry=self._expiry_for_symbol(symbol),
                )
            except ValueError as exc:
                logger.warning("Skipping malformed option payload for %s: %s", symbol, exc)
        return all_options

    def _load_nifty_option_rows(self) -> list[Mapping[str, Any]]:
        if self._instrument_rows is not None:
            return self._instrument_rows

        rows = self._kite.instruments(self.config.options_exchange)
        filtered: list[Mapping[str, Any]] = []

        for row in rows:
            if row.get("name") != "NIFTY":
                continue
            if row.get("instrument_type") not in {"CE", "PE"}:
                continue
            if not row.get("tradingsymbol"):
                continue
            filtered.append(row)

        self._instrument_rows = filtered
        logger.info("Loaded %d NIFTY option instruments for auto symbol resolution", len(filtered))
        return filtered

    def instrument_token_map(self) -> Dict[str, int]:
        mapping: Dict[str, int] = {}
        for row in self._load_nifty_option_rows():
            symbol = str(row.get("tradingsymbol", "")).strip()
            token = row.get("instrument_token")
            if symbol and token is not None:
                mapping[symbol] = int(token)
        return mapping

    def streaming_instrument_map(self, mode: str) -> Dict[str, int]:
        mapping = self.instrument_token_map()
        spot_rows = self._kite.instruments("NSE")
        for row in spot_rows:
            if str(row.get("tradingsymbol", "")).strip() != "NIFTY 50":
                continue
            token = row.get("instrument_token")
            if token is not None:
                mapping[self.config.underlying_symbol] = int(token)
            break
        return mapping

    def _load_symbol_expiry_map(self) -> Dict[str, date]:
        if self._symbol_expiry_map is not None:
            return self._symbol_expiry_map

        rows = self._load_nifty_option_rows()
        mapping: Dict[str, date] = {}
        for row in rows:
            symbol = str(row.get("tradingsymbol", "")).strip()
            expiry = self._to_date(row.get("expiry"))
            if symbol and expiry is not None:
                mapping[symbol] = expiry

        self._symbol_expiry_map = mapping
        return mapping

    def _expiry_for_symbol(self, symbol: str) -> date | None:
        return self._load_symbol_expiry_map().get(symbol)

    @staticmethod
    def _to_date(value: Any) -> date | None:
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        if isinstance(value, str):
            try:
                return datetime.fromisoformat(value).date()
            except ValueError:
                return None
        return None

    @staticmethod
    def _to_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            return value
        if isinstance(value, str):
            raw = value.strip()
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    return datetime.strptime(raw, fmt)
                except ValueError:
                    continue
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                return None
        return None

    def _resolve_symbol(self, strike: int, option_type: str) -> tuple[str, str] | None:
        rows = self._load_nifty_option_rows()
        today = date.today()

        candidates: list[tuple[date, str]] = []
        for row in rows:
            if row.get("instrument_type") != option_type:
                continue

            row_strike = row.get("strike")
            if row_strike is None:
                continue

            if int(float(row_strike)) != int(strike):
                continue

            expiry = self._to_date(row.get("expiry"))
            if expiry is None or expiry < today:
                continue

            symbol = str(row["tradingsymbol"])
            candidates.append((expiry, symbol))

        if not candidates:
            return None

        nearest_expiry, symbol = min(candidates, key=lambda item: item[0])
        expiry_code = nearest_expiry.strftime("%d%b").upper()
        return symbol, expiry_code

    @staticmethod
    def _next_tuesday(from_date: date) -> date:
        # Monday=0, Tuesday=1, ... Sunday=6
        days_ahead = (1 - from_date.weekday()) % 7
        return from_date + timedelta(days=days_ahead)

    @staticmethod
    def _symbols_for_strike_and_type(
        rows: list[Mapping[str, Any]],
        strike: int,
        option_type: str,
        today: date,
    ) -> Dict[date, str]:
        by_expiry: Dict[date, str] = {}
        for row in rows:
            if row.get("instrument_type") != option_type:
                continue

            row_strike = row.get("strike")
            if row_strike is None or int(float(row_strike)) != int(strike):
                continue

            expiry = MarketDataService._to_date(row.get("expiry"))
            if expiry is None or expiry < today:
                continue

            symbol = str(row.get("tradingsymbol", "")).strip()
            if symbol:
                by_expiry[expiry] = symbol

        return by_expiry

    def _pick_preferred_expiry(self, expiries: list[date], today: date) -> date:
        target_tuesday = self._next_tuesday(today)

        # Prefer this week's expiry window first (today -> upcoming Tuesday).
        # If Tuesday is a holiday, expiry may appear on Monday (or previous trading day).
        same_week_candidates = sorted([d for d in expiries if today <= d <= target_tuesday])
        if same_week_candidates:
            tuesday_in_week = [d for d in same_week_candidates if d.weekday() == 1]
            if tuesday_in_week:
                return tuesday_in_week[0]
            return same_week_candidates[-1]

        # Next preference: future Tuesday expiries.
        tuesday_expiries = sorted([d for d in expiries if d.weekday() == 1 and d > target_tuesday])
        if tuesday_expiries:
            return tuesday_expiries[0]

        # Final fallback: nearest available expiry in instruments.
        logger.warning(
            "No Tuesday-aligned expiry found for current strike pair. Falling back to nearest available expiry."
        )
        return min(expiries)

    def _auto_resolve_candidate_symbols(self, spot: float) -> tuple[str, str, str, date | None] | None:
        atm = round_to_step(spot, self.config.strike_step)
        call_strike = atm + self.config.strike_step
        put_strike = atm - self.config.strike_step
        today = date.today()
        rows = self._load_nifty_option_rows()

        ce_by_expiry = self._symbols_for_strike_and_type(rows, call_strike, "CE", today)
        pe_by_expiry = self._symbols_for_strike_and_type(rows, put_strike, "PE", today)

        common_expiries = sorted(set(ce_by_expiry.keys()) & set(pe_by_expiry.keys()))
        if not common_expiries:
            # Keep old behavior as fallback if no matching expiry pair found.
            call = self._resolve_symbol(call_strike, "CE")
            put = self._resolve_symbol(put_strike, "PE")
            if not call or not put:
                return None
            call_symbol, call_expiry = call
            put_symbol, _ = put
            return call_symbol, put_symbol, call_expiry, self._expiry_for_symbol(call_symbol)

        selected_expiry = self._pick_preferred_expiry(common_expiries, today)
        call_symbol = ce_by_expiry[selected_expiry]
        put_symbol = pe_by_expiry[selected_expiry]
        chosen_expiry = selected_expiry.strftime("%d%b").upper()
        return call_symbol, put_symbol, chosen_expiry, selected_expiry

    def fetch_snapshot(
        self,
        include_watchlist: bool = False,
        extra_symbols: List[str] | None = None,
    ) -> MarketSnapshot:
        """Fetch spot + nearest OTM CE/PE option quotes for strategy evaluation."""
        spot_resp = self._kite.quote([self.config.underlying_symbol])
        if self.config.underlying_symbol not in spot_resp:
            raise ValueError(f"Spot quote missing for {self.config.underlying_symbol}")

        spot = self._parse_spot(ensure_mapping(spot_resp[self.config.underlying_symbol], "spot.payload"))

        call_symbol, put_symbol = self._option_symbols_for_spot(spot.last_price)
        requested_expiry = self.config.expiry_code

        base_option_keys = [
            quote_key(self.config.options_exchange, call_symbol),
            quote_key(self.config.options_exchange, put_symbol),
        ]

        if include_watchlist:
            base_option_keys = self.build_option_watchlist(spot.last_price, expiry_code=requested_expiry)

        option_keys = self._merge_option_keys(base_option_keys, extra_symbols)
        option_resp = self._kite.quote(option_keys)
        all_options = self._parse_option_response(option_resp)

        if call_symbol not in all_options or put_symbol not in all_options:
            resolved = self._auto_resolve_candidate_symbols(spot.last_price)
            if resolved:
                call_symbol, put_symbol, detected_expiry, detected_expiry_date = resolved
                logger.warning(
                    "Configured EXPIRY_CODE=%s did not match live instruments. Auto-resolved to %s (%s)",
                    requested_expiry,
                    detected_expiry,
                    detected_expiry_date.isoformat() if detected_expiry_date else "unknown-date",
                )

                resolved_keys = [
                    quote_key(self.config.options_exchange, call_symbol),
                    quote_key(self.config.options_exchange, put_symbol),
                ]
                option_keys = self._merge_option_keys(resolved_keys, extra_symbols)
                option_resp = self._kite.quote(option_keys)
                all_options = self._parse_option_response(option_resp)

        if call_symbol not in all_options or put_symbol not in all_options:
            raise ValueError(
                "Candidate option quotes not found for current spot. "
                f"Configured EXPIRY_CODE={requested_expiry}. "
                "Check broker instrument availability."
            )

        return self._snapshot_from_parts(spot, all_options, call_symbol, put_symbol)

    def build_snapshot_from_live_state(
        self,
        live_state: LiveMarketState,
        include_watchlist: bool = False,
        extra_symbols: List[str] | None = None,
        strategy_name: str | None = None,
        bucket_start: datetime | None = None,
        bucket_end: datetime | None = None,
    ) -> MarketSnapshot | None:
        bucket_end = bucket_end or datetime.now()
        bucket_start = bucket_start or (bucket_end - timedelta(seconds=1))

        spot_bar = live_state.build_micro_bar(self.config.underlying_symbol, bucket_start, bucket_end)
        if spot_bar is None:
            return None

        spot = SpotQuote(
            symbol=self.config.underlying_symbol,
            last_price=spot_bar.close,
            ohlc=OHLC(
                open=spot_bar.open,
                high=spot_bar.high,
                low=spot_bar.low,
                close=spot_bar.close,
            ),
            quote_time=spot_bar.last_event_time,
        )

        call_symbol, put_symbol = self._option_symbols_for_spot(spot.last_price)
        option_symbols = [call_symbol, put_symbol]
        if include_watchlist:
            option_symbols = [key.split(":", 1)[1] for key in self.build_option_watchlist(spot.last_price)]
        option_symbols = self._merge_option_symbols(option_symbols, extra_symbols)

        all_options: Dict[str, OptionQuote] = {}
        for symbol in option_symbols:
            bar = live_state.build_micro_bar(symbol, bucket_start, bucket_end)
            if bar is None:
                continue
            all_options[symbol] = OptionQuote(
                symbol=symbol,
                last_price=bar.close,
                oi=bar.oi,
                ohlc=OHLC(
                    open=bar.open,
                    high=bar.high,
                    low=bar.low,
                    close=bar.close,
                ),
                expiry=self._expiry_for_symbol(symbol),
                quote_time=bar.last_event_time,
                bid_price=bar.bid_price,
                ask_price=bar.ask_price,
            )

        if call_symbol not in all_options or put_symbol not in all_options:
            resolved = self._auto_resolve_candidate_symbols(spot.last_price)
            if resolved:
                call_symbol, put_symbol, _, _ = resolved

        if call_symbol not in all_options or put_symbol not in all_options:
            return None

        return self._snapshot_from_parts(spot, all_options, call_symbol, put_symbol)

    def _merge_option_symbols(self, base_symbols: List[str], extra_symbols: List[str] | None = None) -> List[str]:
        merged: list[str] = []
        seen: set[str] = set()

        for symbol in base_symbols:
            if symbol and symbol not in seen:
                merged.append(symbol)
                seen.add(symbol)

        for symbol in extra_symbols or []:
            if symbol and symbol != "-" and symbol not in seen:
                merged.append(symbol)
                seen.add(symbol)

        return merged

    def _snapshot_from_parts(
        self,
        spot: SpotQuote,
        all_options: Dict[str, OptionQuote],
        call_symbol: str,
        put_symbol: str,
    ) -> MarketSnapshot:
        return MarketSnapshot(
            index_name=self.config.underlying_symbol,
            options_exchange=self.config.options_exchange,
            spot=spot,
            call=all_options[call_symbol],
            put=all_options[put_symbol],
            all_options=all_options,
        )
