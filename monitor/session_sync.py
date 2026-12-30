from django.utils import timezone
from .models import *
from .mikrotik_collector import get_connection_info
from librouteros.query import Key


def sync_ac_sessions(ac, mikrotik_sessions=None, api=None):
    if mikrotik_sessions is None:
        raise ValueError("mikrotik_sessions is required")

    current_users = {}

    pppoe_interfaces = []

    if api is not None:
        pppoe_interfaces = list(
            api.path("interface", "pppoe-server").select(
                "name",
                "user",
                "service",
                "interface",
            )
        )

    connection_map = {}

    for row in pppoe_interfaces:
        username = row.get("user")
        interface = row.get("interface")

        if username and interface:
            connection_map[username] = interface

    for session in mikrotik_sessions:
        username = session.get("name")
        mac = session.get("caller-id")

        if not username:
            continue

        connection_interface = connection_map.get(username)
        connection_type, connection_name = get_connection_info(
            connection_interface
        )

        current_users[username] = {
            "ip_address": session.get("address"),
            "mac_address": mac,
            "connection_type": connection_type,
            "connection_name": connection_name,
            "connection_interface": connection_interface,
        }

    database_sessions = {
        session.username: session
        for session in PPPoESession.objects.filter(
            ac=ac,
            active=True,
        )
    }
    # Load every matching client in one query.
    clients = {
        (client.username, client.mac_address): client
        for client in PPPoEClient.objects.filter(
            ac=ac, username__in=current_users
        ).order_by("last_seen", "id")
    }
    now = timezone.now()
    seen_clients, new_sessions, changed_sessions = [], [], []

    for username, data in current_users.items():
        if data["mac_address"]:
            mac = data["mac_address"].strip().upper()
            client = clients.get((username, mac))
            fields = {
                "connection_type": data["connection_type"],
                "connection_name": data["connection_name"],
                "connection_interface": data["connection_interface"],
            }
            if client is None:
                PPPoEClient.objects.create(
                    username=username, mac_address=mac, ac=ac, **fields
                )
            else:
                for field, value in fields.items():
                    setattr(client, field, value)
                client.last_seen = now
                seen_clients.append(client)

        session = database_sessions.get(username)
        if session is None:
            new_sessions.append(PPPoESession(
                username=username,
                ac=ac,
                ip_address=data["ip_address"],
                mac_address=data["mac_address"],
                connected_at=now,
                active=True,
            ))
        elif (session.ip_address, session.mac_address) != (
            data["ip_address"], data["mac_address"]
        ):
            session.ip_address = data["ip_address"]
            session.mac_address = data["mac_address"]
            changed_sessions.append(session)

    PPPoEClient.objects.bulk_update(
        seen_clients,
        ["connection_type", "connection_name", "connection_interface", "last_seen"],
        batch_size=200,
    )
    PPPoESession.objects.bulk_create(new_sessions)
    PPPoESession.objects.bulk_update(
        changed_sessions, ["ip_address", "mac_address"], batch_size=200
    )
    PPPoESession.objects.filter(pk__in=[
        session.pk for username, session in database_sessions.items()
        if username not in current_users
    ]).update(active=False, disconnected_at=now)
    update_disconnected_flags(api, ac)
    return len(current_users)

def update_disconnected_flags(api, ac):
    """Remember which online clients are limited to 1k/1k (disconnected)."""
    disconnected, normal = set(), set()

    for queue in api.path("queue", "simple").select(Key("name"), Key("max-limit")):
        name = queue.get("name", "")
        if not (name.startswith("<pppoe-") and name.endswith(">")):
            continue

        limit = str(queue.get("max-limit", "")).replace(" ", "").lower()
        target = disconnected if limit in ("1000/1000", "1k/1k") else normal
        target.add(name[len("<pppoe-"):-1])

    clients = PPPoEClient.objects.filter(ac=ac)
    clients.filter(username__in=disconnected, is_disconnected=False).update(is_disconnected=True)
    clients.filter(username__in=normal, is_disconnected=True).update(is_disconnected=False)