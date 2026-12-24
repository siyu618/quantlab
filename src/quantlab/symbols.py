"""Security symbol normalization helpers (independent of the data provider)."""

from __future__ import annotations


def normalize_symbol(symbol: str) -> str:
    """Normalize a user symbol (``sh600519``, ``510300.SH``, ``1``) to 6 digits."""
    text = str(symbol).strip().upper()
    for suffix in (".SH", ".SZ", ".BJ", ".SS"):
        if text.endswith(suffix):
            text = text[: -len(suffix)]
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix) and text[len(prefix) :].isdigit():
            text = text[len(prefix) :]
    if not text.isdigit():
        raise ValueError(f"invalid security symbol: {symbol!r}")
    text = text.zfill(6)
    if len(text) != 6:
        raise ValueError(f"invalid security symbol: {symbol!r}")
    return text


def normalize_symbols(symbols: list[str] | None) -> list[str]:
    if not symbols:
        return []
    return [normalize_symbol(s) for s in symbols]


def stock_exchange(symbol: str) -> str:
    s = normalize_symbol(symbol)
    if s.startswith(("4", "8", "92")):
        return "BJ"
    if s.startswith(("6", "9", "5")):
        return "SH"
    if s.startswith(("0", "2", "3")):
        return "SZ"
    raise ValueError(f"cannot infer exchange for symbol {symbol!r}")


def sina_stock_symbol(symbol: str) -> str:
    s = normalize_symbol(symbol)
    return f"{stock_exchange(s).lower()}{s}"


def sina_etf_symbol(symbol: str) -> str:
    s = normalize_symbol(symbol)
    if s.startswith("5"):
        return f"sh{s}"
    if s.startswith("1"):
        return f"sz{s}"
    raise ValueError(f"cannot infer exchange for ETF symbol {symbol!r}")


def sina_index_symbol(symbol: str) -> str:
    raw = str(symbol).strip().lower()
    if raw.startswith(("sh", "sz")) and raw[2:].isdigit():
        return raw
    s = normalize_symbol(raw)
    if s.startswith(("399", "980", "159")):
        return f"sz{s}"
    return f"sh{s}"
