#!/usr/bin/env python3
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from pywebpush import WebPushException, webpush

DATA = Path(os.environ.get("SPEEDTEST_DATA_DIR", "/home/matt/R510-Speedtest-Results"))
STATE = Path(os.environ.get("PING_STATE_DIR", "/var/lib/ping-web"))
SUBSCRIPTIONS = STATE / "push-subscriptions.json"
ALERT_STATE = STATE / "push-alert-state.json"
PRIVATE_KEY = os.environ.get("VAPID_PRIVATE_KEY", "")
SUBJECT = os.environ.get("VAPID_SUBJECT", "")


def records():
    values = []
    try:
        with (DATA / "results.jsonl").open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            end = stream.tell()
            stream.seek(max(0, end - 65536))
            for raw in reversed(stream.read().splitlines()):
                try:
                    item = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    continue
                if isinstance(item, dict):
                    values.append(item)
                    if len(values) >= 20:
                        break
    except OSError:
        return []
    return values


def timestamp(row):
    value = row.get("recorded_at") or row.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def current_issue(rows):
    if not rows:
        return None
    latest_time = timestamp(rows[0])
    if latest_time:
        age = (datetime.now(timezone.utc) - latest_time).total_seconds()
        if age >= 900:
            return {
                "key": "stale:" + latest_time.isoformat(),
                "title": "R510 speedtest stalled",
                "body": "No new successful speedtest for at least 15 minutes. The R510 collector may be stalled or offline.",
            }
    failed = 0
    oldest = None
    for row in rows[:3]:
        if row.get("ping") is None:
            failed += 1
            oldest = timestamp(row)
        else:
            break
    if failed >= 3:
        started = oldest.isoformat() if oldest else "unknown"
        return {
            "key": "ping:" + started,
            "title": "R510 ping target unavailable",
            "body": "No ping response in three consecutive speedtest checks. Check the R510 connection or test endpoint.",
        }
    return None


def write_state(value):
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = ALERT_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, separators=(",", ":")) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, ALERT_STATE)


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE, 0o700)
    rows = records()
    issue = current_issue(rows)
    try:
        state = json.loads(ALERT_STATE.read_text())
    except (OSError, json.JSONDecodeError):
        state = {}
    if not issue:
        if state.get("alerted_issue_key"):
            state["alerted_issue_key"] = None
            write_state(state)
        print("No speedtest alert condition")
        return
    if state.get("alerted_issue_key") == issue["key"]:
        print("Alert already sent for this outage")
        return
    if not PRIVATE_KEY or not SUBJECT:
        print("VAPID configuration missing; push alert skipped")
        return
    try:
        subscriptions = json.loads(SUBSCRIPTIONS.read_text())
    except (OSError, json.JSONDecodeError):
        subscriptions = {}
    delivered = 0
    expired = []
    payload = json.dumps({**issue, "tag":"r510-speedtest-alert", "url":"/?view=telemetry"})
    for endpoint, subscription in subscriptions.items():
        try:
            webpush(
                subscription_info=subscription,
                data=payload,
                vapid_private_key=PRIVATE_KEY,
                vapid_claims={"sub": SUBJECT},
                ttl=86400,
                timeout=15,
            )
            delivered += 1
        except WebPushException as exc:
            if getattr(exc, "response", None) is not None and exc.response.status_code in (404, 410):
                expired.append(endpoint)
            else:
                print("Push delivery failed for one device: status=%s" % getattr(exc, "status_code", "unknown"))
        except Exception as exc:
            print("Push delivery failed for one device: %s" % type(exc).__name__)
    if expired:
        for endpoint in expired:
            subscriptions.pop(endpoint, None)
        SUBSCRIPTIONS.write_text(json.dumps(subscriptions, separators=(",", ":")) + "\n")
        os.chmod(SUBSCRIPTIONS, 0o600)
    if delivered:
        state["alerted_issue_key"] = issue["key"]
        state["alerted_at"] = datetime.now(timezone.utc).isoformat()
        write_state(state)
        print("Push alert sent to %d device(s): %s" % (delivered, issue["title"]))
    else:
        print("No active push subscribers; alert will retry on the next check")


if __name__ == "__main__":
    main()
