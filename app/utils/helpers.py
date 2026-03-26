"""Small utility helpers shared across strategies and services."""

from __future__ import annotations

from datetime import datetime


def round_to_step(value: float, step: int) -> int:
    return int(round(value / step) * step)


def option_symbol(expiry_code: str, strike: int, option_type: str) -> str:
    return f"NIFTY{expiry_code}{strike}{option_type}"


def quote_key(exchange: str, tradingsymbol: str) -> str:
    return f"{exchange}:{tradingsymbol}"


def get_price_change_direction(last_price: float, ohlc_open: float) -> str:
    if last_price > ohlc_open:
        return "UP"
    if last_price < ohlc_open:
        return "DOWN"
    return "FLAT"


def vwap_proxy(last_price: float, high: float, low: float) -> str:
    midpoint = (high + low) / 2
    if last_price > midpoint:
        return "ABOVE"
    if last_price < midpoint:
        return "BELOW"
    return "NEAR"


def parse_option_details(symbol: str) -> tuple[int | None, str | None]:
    if symbol.endswith("CE"):
        option_type = "CE"
    elif symbol.endswith("PE"):
        option_type = "PE"
    else:
        return None, None

    digits = ""
    for char in reversed(symbol[:-2]):
        if char.isdigit():
            digits = char + digits
        elif digits:
            break
    return (int(digits), option_type) if digits else (None, option_type)


def now_local_str() -> str:
    return datetime.now().isoformat(timespec="seconds")
