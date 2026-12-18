"""Pure calculations for a single railway connection."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta


TRANSFER_MINUTES = {"fast": 10, "standard": 15, "heavy_luggage": 25}
MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class RiskResult:
    predicted_arrival: datetime
    effective_buffer_mins: int
    risk_state: str


def resolve_base_transfer_mins(profile: str, override: int | None = None) -> int:
    if not isinstance(profile, str) or profile not in TRANSFER_MINUTES:
        raise ValueError("transfer_profile must be fast, standard, or heavy_luggage")
    if override is None:
        return TRANSFER_MINUTES[profile]
    return _nonnegative_minutes(override, "base_transfer_mins")


def _nonnegative_minutes(value: int, field: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{field} must be a nonnegative integer")
    return value


def parse_timestamp(value: str | datetime) -> datetime:
    """Read an offset-aware ISO timestamp or datetime and normalize it to UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value.astimezone(UTC)


def calculate_risk(
    scheduled_arrival: str | datetime,
    scheduled_departure: str | datetime,
    current_delay_mins: int,
    base_transfer_mins: int,
    fog_margin_mins: int,
) -> RiskResult:
    if type(current_delay_mins) is not int:
        raise ValueError("current_delay_mins must be an integer")
    transfer = _nonnegative_minutes(base_transfer_mins, "base_transfer_mins")
    fog_margin = _nonnegative_minutes(fog_margin_mins, "fog_margin_mins")
    predicted = parse_timestamp(scheduled_arrival) + timedelta(minutes=current_delay_mins)
    departure = parse_timestamp(scheduled_departure)
    buffer = departure - predicted - timedelta(minutes=transfer + fog_margin)

    if buffer > 15 * MINUTE:
        state = "SAFE"
    elif buffer >= timedelta(0):
        state = "AT_RISK"
    else:
        state = "LIKELY_MISSED"
    return RiskResult(predicted, buffer // MINUTE, state)


def freshness_status(last_feed_timestamp: str | datetime | None, now: str | datetime) -> str:
    if last_feed_timestamp is None:
        return "STALE"
    age = parse_timestamp(now) - parse_timestamp(last_feed_timestamp)
    if age < 10 * MINUTE:
        return "FRESH"
    if age <= 25 * MINUTE:
        return "DELAYED_FEED"
    return "STALE"


def trip_risk_fields(trip, delay):
    # DynamoDB returns Number attributes as Decimal. Transfer minutes are stored as integers.
    result = calculate_risk(
        trip["leg1"]["scheduled_arrival_iso"],
        trip["leg2"]["scheduled_departure_iso"],
        delay,
        int(trip["base_transfer_mins"]),
        int(trip["fog_margin_mins"]),
    )
    return {
        "current_delay_mins": delay,
        "predicted_arrival_iso": result.predicted_arrival.isoformat(),
        "effective_buffer_mins": result.effective_buffer_mins,
        "risk_state": result.risk_state,
    }
