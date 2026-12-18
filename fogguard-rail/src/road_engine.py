"""Prototype visibility risk and distance calculations for the FogSafe README."""

import math


LEVELS = {"LOW": 0, "MODERATE": 1, "HIGH": 2, "VERY_HIGH": 3}


def visibility_risk(metres):
    if isinstance(metres, bool) or not isinstance(metres, (int, float)) or not math.isfinite(metres) or metres < 0:
        return "INSUFFICIENT_DATA"
    if metres > 1000:
        return "LOW"
    if metres >= 500:
        return "MODERATE"
    if metres >= 200:
        return "HIGH"
    return "VERY_HIGH"


def coordinate(value):
    if not isinstance(value, dict):
        raise ValueError("Location must contain latitude and longitude")
    result = {}
    for key, limit in (("latitude", 90), ("longitude", 180)):
        number = value.get(key)
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number) or abs(number) > limit:
            raise ValueError(f"Invalid {key}")
        result[key] = float(number)
    return result


def distance_km(first, second):
    lat1, lat2 = map(math.radians, (first[1], second[1]))
    dlat = lat2 - lat1
    dlon = math.radians(second[0] - first[0])
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(a)))


def sample_geometry(coordinates, count=8):
    """Sample by distance along returned road geometry, preserving endpoints."""
    distances = [0.0]
    for first, second in zip(coordinates, coordinates[1:]):
        distances.append(distances[-1] + distance_km(first, second))
    samples = []
    index = 1
    for part in range(count):
        target = distances[-1] * part / (count - 1)
        while index < len(distances) - 1 and distances[index] < target:
            index += 1
        width = distances[index] - distances[index - 1]
        fraction = (target - distances[index - 1]) / width if width else 0
        first, second = coordinates[index - 1], coordinates[index]
        samples.append({"longitude": first[0] + fraction * (second[0] - first[0]),
                        "latitude": first[1] + fraction * (second[1] - first[1]),
                        "distance_km": round(target, 3)})
    return samples


def exposure(samples):
    levels = [sample["weather"]["risk_state"] for sample in samples]
    known = [level for level in levels if level in LEVELS]
    return {
        "risk_state": max(known, key=LEVELS.get) if len(known) == len(levels) and known else "INSUFFICIENT_DATA",
        "known_worst_risk": max(known, key=LEVELS.get) if known else "INSUFFICIENT_DATA",
        "coverage_fraction": len(known) / len(levels) if levels else 0,
        "high_risk_sample_fraction": sum(level in ("HIGH", "VERY_HIGH") for level in levels) / len(levels) if levels else 0,
    }
