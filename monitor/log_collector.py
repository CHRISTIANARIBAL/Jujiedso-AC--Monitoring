import hashlib
import re
from datetime import timedelta, datetime
from django.utils import timezone
from monitor.websocket_utils import broadcast_pppoe_event
from django.db import IntegrityError, transaction
from monitor.models import PPPoESession, PPPoEEvent, PPPoEClient

IGNORED_USERS = {
    "Dave",
    "inasagan01rupentan",
    "poblacion06tabudlongn",
    "telecomadmin",
    "admin",
}
IGNORED_MACS = {
    "70:28:0A:68:DA:1A",
    "70:28:0A:68:DA:1B",
    "3C:52:A1:76:24:5F",
    "D4:7E:A9:68:AB:1A",
    "3C:67:8C:39:E9:7F ",
    "70:28:0A:68:DA:1C",
}
def normalize_mac(mac):
    if not mac:
        return None
    return mac.strip().upper()


def parse_log_timestamp(timestamp):
    if not timestamp:
        return timezone.now()

    if isinstance(timestamp, datetime):
        if timezone.is_naive(timestamp):
            return timezone.make_aware(
                timestamp,
                timezone.get_current_timezone()
            )
        return timestamp

    try:
        parsed_datetime = datetime.strptime(
            timestamp,
            "%Y-%m-%d %H:%M:%S"
        )
        return timezone.make_aware(
            parsed_datetime,
            timezone.get_current_timezone()
        )
    except (ValueError, TypeError):
        return timezone.now()


def make_log_hash(ac, timestamp, topics, message):
    raw = (
        f"{ac.id}|"
        f"{timestamp}|"
        f"{topics}|"
        f"{message}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()

def build_active_lookup(active_users):
    lookup = {}
    for user in active_users:
        mac = normalize_mac(user.get("caller-id"))
        if not mac:
            continue
        lookup[mac] = {
            "username": user.get("name"),
            "ip_address": user.get("address"),
            "session_id": user.get("session-id"),
        }
    return lookup

def extract_mac(message):
    if not message:
        return None
    pattern = (
        r"\b"
        r"[0-9A-Fa-f]{2}"
        r"(?::[0-9A-Fa-f]{2}){5}"
        r"\b"
    )
    match = re.search(pattern, message)
    if not match:
        return None
    return normalize_mac(match.group(0))

def extract_username(message):
    if not message:
        return None
    match = re.search(r"<pppoe-(.+?)>:\s*(?:authenticated|connected|disconnected|terminating)", message, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    patterns = [
        r"user\s+(.+?)\s+authentication failed",
        r"user\s+(.+?)\s+logged in",
        r"user\s+(.+?)\s+logged out",
    ]
    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return None

def get_event_type(topics, message):
    if not message:
        return PPPoEEvent.OTHER
    message_lower = message.lower()
    if "authentication failed" in message_lower:
        return PPPoEEvent.AUTH_FAILURE
    if re.search(r"<pppoe-.+?>:\s*authenticated", message, re.IGNORECASE):
        return PPPoEEvent.LOGIN
    if re.search(r"<pppoe-.+?>:\s*connected", message, re.IGNORECASE):
        return PPPoEEvent.CONNECTION
    if re.search(r"<pppoe-.+?>:\s*disconnected", message, re.IGNORECASE):
        return PPPoEEvent.LOGOUT
    if "logged out" in message_lower:
        return PPPoEEvent.LOGOUT
    if "logged in" in message_lower:
        return PPPoEEvent.LOGIN
    if "connection established" in message_lower:
        return PPPoEEvent.CONNECTION
    return PPPoEEvent.OTHER

def find_previous_session(ac, mac):
    if not mac:
        return None
    return (PPPoESession.objects.filter(ac=ac, mac_address__iexact=mac).order_by("-connected_at").first())

def find_client_by_mac(ac, mac):
    if not mac:
        return None
    return (PPPoEClient.objects.filter(ac=ac, mac_address__iexact=mac).order_by("-last_seen").first())

def broadcast_event(event):
    broadcast_pppoe_event({
        "event": event.event_type,
        "username": event.username,
        "mac": event.mac_address,
        "ip": event.ip_address,
        "ac": event.ac.name if event.ac else None,
        "timestamp": event.timestamp.isoformat() if event.timestamp else None,
        "message": event.raw_message,
    })

def create_event_once(**event_data):
    """
    Create an event only if its unique log_hash has not already been stored.
    Return the event if created, or None if another worker already stored it.
    """
    try:
        with transaction.atomic():
            event = PPPoEEvent.objects.create(**event_data)
        return event
    except IntegrityError:
        # The unique log_hash constraint prevents duplicate events.
        return None
    
def process_logs(ac, logs, active_lookup):
    created_count = 0
    logs = sorted(logs, key=lambda log: parse_log_timestamp(log.get("time")))
    recent_logins = {}
    recent_logouts = {}

    # One query for all stored hashes instead of one per log line.
    hashes = [
        make_log_hash(ac, log.get("time"), log.get("topics", ""), log.get("message", ""))
        for log in logs
        if "pppoe" in log.get("topics", "").lower()
    ]
    known_hashes = set(
        PPPoEEvent.objects.filter(log_hash__in=hashes)
        .values_list("log_hash", flat=True)
    )

    # One query for the usernames of all MACs.
    macs = {extract_mac(log.get("message", "")) for log in logs} - {None}
    client_usernames = {
        mac.upper(): name
        for mac, name in PPPoEClient.objects.filter(ac=ac, mac_address__in=macs)
        .order_by("last_seen")
        .values_list("mac_address", "username")
    }

    for log in logs:
        topics = log.get("topics", "")
        message = log.get("message", "")
        timestamp = log.get("time")

        if "pppoe" not in topics.lower():
            continue
        if ("system" in topics.lower() and "account" in topics.lower()):
            continue

        log_hash = make_log_hash(ac, timestamp, topics, message)
        if log_hash in known_hashes:
            continue

        mac = extract_mac(message)
        username = extract_username(message)
        if username in IGNORED_USERS:
            continue
        if mac in IGNORED_MACS:
            continue
        event_type = get_event_type(topics, message)
        if (event_type == PPPoEEvent.LOGIN and message.startswith("<pppoe-") and message.endswith(": authenticated")):
            continue
        if (event_type == PPPoEEvent.CONNECTION and message.startswith("<pppoe-") and message.endswith(": connected")):
            continue
        if (event_type == PPPoEEvent.LOGOUT and message.startswith("<pppoe-") and message.endswith(": disconnected")):
            continue
        event_timestamp = parse_log_timestamp(timestamp)
        ip_address = None
        if mac and mac in active_lookup:
            active_user = active_lookup[mac]
            username = active_user.get("username")
            ip_address = active_user.get("ip_address")

        if username and not mac:
            for lookup_mac, active_user in active_lookup.items():
                if (active_user.get("username") == username):
                    mac = lookup_mac
                    ip_address = active_user.get("ip_address")
                    break

        if username and not mac:
            previous_session = (PPPoESession.objects.filter( ac=ac,username=username).order_by("-connected_at").first())
            if previous_session:
                mac = previous_session.mac_address
                ip_address = (previous_session.ip_address)
        if username and not mac:
            client = (
                PPPoEClient.objects.filter(mac_address__iexact=mac).first() )
            if client:
                username = client.username
            if mac and not username:
                username = client_usernames.get(mac)
        if event_type == PPPoEEvent.AUTH_FAILURE:
            event = create_event_once(
                username=username,
                ac=ac,
                event_type=event_type,
                ip_address=ip_address,
                mac_address=mac,
                raw_message=message,
                timestamp=event_timestamp,
                log_hash=log_hash,
            )
            if event is None:
                continue
            broadcast_event(event)
            created_count += 1
            continue

        if event_type in (
            PPPoEEvent.LOGIN,
            PPPoEEvent.CONNECTION,
        ):
            if not username:
                event = create_event_once(
                    username=None,
                    ac=ac,
                    event_type=event_type,
                    ip_address=ip_address,
                    mac_address=mac,
                    raw_message=message,
                    timestamp=event_timestamp,
                    log_hash=log_hash,
                )
                if event is None:
                    continue
                broadcast_event(event)
                created_count += 1

                continue

            if event_type == PPPoEEvent.CONNECTION:
                previous_login = recent_logins.get(username)
                if previous_login:
                    difference = (event_timestamp - previous_login["timestamp"])
                    if (difference >= timedelta(seconds=0) and difference <= timedelta(seconds=2)):
                        continue

            if event_type == PPPoEEvent.LOGIN:
                recent_logins[username] = {
                    "timestamp": event_timestamp,
                    "mac": mac,
                }
                event = create_event_once(
                    username=username,
                    ac=ac,
                    event_type=PPPoEEvent.LOGIN,
                    ip_address=ip_address,
                    mac_address=mac,
                    raw_message=message,
                    timestamp=event_timestamp,
                    log_hash=log_hash,
                )
                if event is None:
                    continue
                broadcast_event(event)
                created_count += 1

                continue
        # LOGOUT
        if event_type == PPPoEEvent.LOGOUT:
            if not username:
                event = create_event_once(
                    username=None,
                    ac=ac,
                    event_type=event_type,
                    ip_address=ip_address,
                    mac_address=mac,
                    raw_message=message,
                    timestamp=event_timestamp,
                    log_hash=log_hash,
                )
                if event is None:
                    continue
                broadcast_event(event)
                created_count += 1

                continue

            previous_logout = recent_logouts.get(username)
            if previous_logout:
                difference = (event_timestamp - previous_logout["timestamp"])
                if (difference >= timedelta(seconds=0) and difference <= timedelta(seconds=2)):
                    continue
            # Record logout
            recent_logouts[username] = {
                "timestamp": event_timestamp,
                "mac": mac,
            }
            event = create_event_once(
                username=username,
                ac=ac,
                event_type=PPPoEEvent.LOGOUT,
                ip_address=ip_address,
                mac_address=mac,
                raw_message=message,
                timestamp=event_timestamp,
                log_hash=log_hash,
            )
            if event is None:
                continue
            broadcast_event(event)
            created_count += 1

            continue

        if event_type == PPPoEEvent.OTHER:
            if (username and "terminating" in message.lower()):
                continue
            event = create_event_once(
                username=username,
                ac=ac,
                event_type=event_type,
                ip_address=ip_address,
                mac_address=mac,
                raw_message=message,
                timestamp=event_timestamp,
                log_hash=log_hash,
            )
            if event is None:
                continue
            broadcast_event(event)
            created_count += 1

    return created_count
