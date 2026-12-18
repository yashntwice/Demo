"""Pure notification decisions and message formatting."""

from risk_engine import freshness_status


RISK_RANK = {"SAFE": 0, "AT_RISK": 1, "LIKELY_MISSED": 2}


def is_minor_jitter(prev_delay_mins, new_delay_mins):
    return abs(new_delay_mins - prev_delay_mins) <= 3


def should_send_alert(prev_risk, new_risk, prev_delay_mins, new_delay_mins, feed_timestamp_iso, now):
    if freshness_status(feed_timestamp_iso or None, now) == "STALE":
        return False, "STALE_FEED_HELD"
    delay_change = new_delay_mins - prev_delay_mins
    if is_minor_jitter(prev_delay_mins, new_delay_mins):
        return False, "JITTER_SUPPRESSED"
    if RISK_RANK[new_risk] > RISK_RANK[prev_risk]:
        return True, "RISK_WORSENED"
    if prev_risk == new_risk == "AT_RISK" and delay_change >= 15:
        return True, "AT_RISK_DELAY_INCREASED"
    if prev_risk != "SAFE" and new_risk == "SAFE":
        return True, "RECOVERED_TO_SAFE"
    return False, "NO_ALERT_CHANGE"


def format_alert(trip, alert):
    junction = trip["leg1"]["junction"]
    risk = alert["risk_state"]
    # SNS requires a subject shorter than 100 characters, without line breaks.
    subject = f"FogGuard Rail | {risk} | {junction}"[:99]
    message = "\n".join([
        f"Trip: {trip['trip_id']}",
        f"Trains: {trip['leg1']['train_no']} -> {trip['leg2']['train_no']}",
        f"Junction: {junction}",
        f"Updated delay: {alert['delay_mins']} min",
        f"Effective buffer remaining: {alert['effective_buffer_mins']} min",
        f"Risk state: {risk}",
        f"Data freshness: {alert['data_freshness']}",
        f"Reason: {alert['reason'].replace('_', ' ').capitalize()}",
        f"Alert ID: {alert['alert_id']}",
    ])
    return subject, message
