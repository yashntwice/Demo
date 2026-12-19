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


def sample_geometry(coordinates, count=8, segment_seconds=None, steps=()):
    """Prefer driving maneuvers near each weather sampling target."""
    distances = [0.0]
    for first, second in zip(coordinates, coordinates[1:]):
        distances.append(distances[-1] + distance_km(first, second))
    cumulative_seconds = [0.0]
    if segment_seconds and len(segment_seconds) == len(distances) - 1 and all(
        isinstance(seconds, (int, float)) and math.isfinite(seconds) and seconds >= 0
        for seconds in segment_seconds
    ):
        for seconds in segment_seconds:
            cumulative_seconds.append(cumulative_seconds[-1] + seconds)

    maneuvers = {}
    if steps and distances[-1] > 0:
        vertices = {}
        for index, coordinate_pair in enumerate(coordinates):
            vertices.setdefault(tuple(coordinate_pair), []).append(index)
        spacing = distances[-1] / (count - 1)
        step_start_km = 0
        for step in steps:
            maneuver = step.get("maneuver", {})
            matches = vertices.get(tuple(maneuver.get("location", ())), ())
            if matches and maneuver.get("type") not in ("depart", "arrive", "notification", "new name"):
                vertex = min(matches, key=lambda index: abs(distances[index] - step_start_km))
                distance = distances[vertex]
                slot = round(distance / spacing)
                if 0 < slot < count - 1:
                    previous = maneuvers.get(slot)
                    target = slot * spacing
                    if previous is None or abs(distance - target) < abs(distances[previous[0]] - target):
                        maneuvers[slot] = (vertex, step)
            step_start_km += step.get("distance", 0) / 1000

    samples = []
    index = 1
    for part in range(count):
        target = distances[-1] * part / (count - 1)
        checkpoint = {"checkpoint_kind": "FORECAST_POINT"}
        if part == 0:
            checkpoint["checkpoint_kind"] = "ORIGIN"
        elif part == count - 1:
            checkpoint["checkpoint_kind"] = "DESTINATION"
        elif part in maneuvers:
            vertex, step = maneuvers[part]
            target = distances[vertex]
            checkpoint["checkpoint_kind"] = "MANEUVER"
            checkpoint["checkpoint_name"] = step.get("name") or step.get("ref") or step["maneuver"]["type"].replace("_", " ").capitalize()
        while index < len(distances) - 1 and distances[index] < target:
            index += 1
        width = distances[index] - distances[index - 1]
        fraction = (target - distances[index - 1]) / width if width else 0
        first, second = coordinates[index - 1], coordinates[index]
        point = {"longitude": first[0] + fraction * (second[0] - first[0]),
                 "latitude": first[1] + fraction * (second[1] - first[1]),
                 "distance_km": round(target, 3), **checkpoint}
        if part in maneuvers:
            point["longitude"], point["latitude"] = coordinates[maneuvers[part][0]]
        if cumulative_seconds[-1] > 0:
            elapsed = cumulative_seconds[index - 1] + fraction * segment_seconds[index - 1]
            if part == count - 1:
                elapsed = cumulative_seconds[-1]
            point["travel_fraction"] = elapsed / cumulative_seconds[-1]
        samples.append(point)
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
