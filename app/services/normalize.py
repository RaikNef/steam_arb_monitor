from __future__ import annotations

import html
import re
from typing import Any


def normalize_item_name(name: str | None) -> str:
    if not name:
        return ""
    value = html.unescape(name).replace("\xa0", " ")
    value = value.replace("&#39;", "'")
    value = re.sub(r"\s+", " ", value).strip()
    return value


def normalized_key(name: str | None) -> str:
    return normalize_item_name(name).casefold()


def parse_int_like(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    digits = re.sub(r"[^\d-]", "", str(value))
    if digits in {"", "-"}:
        return None
    return int(digits)


def parse_money_like(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (int, float)):
        return float(value)

    raw = str(value).strip().replace("\xa0", "")
    if not raw:
        return None

    clean = re.sub(r"[^\d,\.\-]", "", raw)
    if clean in {"", "-", ".", ","}:
        return None

    if "," in clean and "." in clean:
        if clean.rfind(",") > clean.rfind("."):
            clean = clean.replace(".", "").replace(",", ".")
        else:
            clean = clean.replace(",", "")
    elif clean.count(",") > 0:
        if clean.count(",") > 1:
            clean = clean.replace(",", "")
        else:
            left, right = clean.split(",", 1)
            if len(right) == 3 and left:
                clean = left + right
            else:
                clean = left + "." + right
    elif clean.count(".") > 1:
        clean = clean.replace(".", "")

    try:
        return float(clean)
    except ValueError:
        return None


def _looks_like_integer_amount(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    if isinstance(value, float):
        return False
    text = str(value).strip().replace(" ", "").replace(" ", "")
    return bool(re.fullmatch(r"-?\d+", text))


def scale_milli_price(value: Any, currency: str = "USD") -> float | None:
    """
    Normalizes marketplace integer prices into decimal prices.

    market.csgo.com uses integer amounts where 1 RUB = 100 and 1 USD/EUR = 1000.
    WAXPEER listings are also exposed as milli-USD style integers in the mass-info flow.
    If the upstream value is already a decimal float/string, leave it unchanged.
    """
    if value is None:
        return None

    parsed = parse_money_like(value)
    if parsed is None:
        return None

    factor = 100.0 if (currency or "USD").upper() == "RUB" else 1000.0
    if _looks_like_integer_amount(value):
        return round(parsed / factor, 4)
    return round(parsed, 4)


def is_probably_exact_item_name(query: str) -> bool:
    q = normalize_item_name(query)
    return any(token in q for token in ("|", "(", "★", "StatTrak", "Souvenir"))
