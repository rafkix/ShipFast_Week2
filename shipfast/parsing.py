"""Strict parsers for the ShipFast export."""
import datetime as dt
import re
from decimal import Decimal

TASHKENT = dt.timezone(dt.timedelta(hours=5))
STAMP = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]|\d{2}\.\d{2}\.\d{4} |\d{2}/\d{2}/\d{4} )"
    r"(\d{2}:\d{2}(?::\d{2})?)(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?"
)


def parse_amount(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        value = format(value, "f") if isinstance(value, Decimal) else str(value)
        if not re.fullmatch(r"-?\d+(?:\.\d{1,2})?", value):
            raise ValueError(value)
    if not isinstance(value, str):
        raise ValueError(value)
    if value.strip().lower() in {"", "-", "n/a", "na", "null", "none"}:
        return None
    number = re.sub(r"\s|\$|so'm|som|UZS|USD|KZT", "", value, flags=re.I)
    sign = "-" if number.startswith("-") else ""
    number = number.removeprefix("-")
    fraction = ""
    if "." in number and "," in number:
        decimal = number[max(number.rfind("."), number.rfind(","))]
        number, fraction = number.split(decimal, 1)
        if not re.fullmatch(r"\d{1,2}", fraction):
            raise ValueError(value)
    elif re.fullmatch(r"\d+[.,]\d{1,2}", number):
        number, fraction = re.split(r"[.,]", number)
    if not re.fullmatch(r"\d+|\d{1,3}(?:[.,]\d{3})+", number):
        raise ValueError(value)
    whole = number.replace(".", "").replace(",", "")
    return Decimal(f"{sign}{whole}.{fraction:0<2}")


def parse_date(value) -> dt.date | None:
    s = "" if value is None else str(value).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return dt.date.fromisoformat(s)
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", s):
        return dt.datetime.strptime(s, "%d.%m.%Y").date()
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", s):
        return dt.datetime.strptime(s, "%m/%d/%Y").date()
    raise ValueError(value)


def parse_datetime(value) -> dt.datetime | None:
    s = "" if value is None else str(value).strip()
    if not s:
        return None
    if re.fullmatch(r"\d{9,11}", s):
        return dt.datetime(1970, 1, 1, 5) + dt.timedelta(seconds=int(s))
    match = STAMP.fullmatch(s)
    if not match:
        raise ValueError(value)
    day, clock, zone = match.groups()
    stamp = dt.datetime.combine(parse_date(day[:-1]), dt.time.fromisoformat(clock + (zone or "")))
    if stamp.tzinfo:
        try:
            stamp = stamp.astimezone(TASHKENT).replace(tzinfo=None)
        except OverflowError as exc:
            raise ValueError(value) from exc
    return stamp


def parse_weight(value) -> float | None:
    s = "" if value is None else str(value).strip().lower()
    if not s:
        return None
    match = re.fullmatch(r"(-?\d+(?:[.,]\d+)?)\s*(kg|g)?", s)
    if not match:
        raise ValueError(value)
    weight = Decimal(match[1].replace(",", "."))
    return float(round(weight / 1000 if match[2] == "g" else weight, 3))


def normalize_phone(value) -> str | None:
    digits = re.sub(r"\D", "", str(value))
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    if len(digits) == 9 or (len(digits) == 10 and digits.startswith("8")):
        return "+998" + digits[-9:]
    return None
