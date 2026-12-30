import threading
import time

from librouteros import connect
from librouteros.query import Key

from monitor.crypto import decrypt_password

REFRESH_SECONDS = 3

_states = {}
_states_lock = threading.Lock()


class _ACState:
    def __init__(self):
        self.lock = threading.Lock()
        self.api = None
        self.time = float("-inf")
        self.counters = {}
        self.rates = {}


def _read_counters(state, ac):
    try:
        if state.api is None:
            state.api = connect(
                host=ac.ip_address,
                username=ac.username,
                password=decrypt_password(ac.encrypted_password),
                port=8728,
                timeout=10,
            )
        rows = state.api.path("interface").select(
            Key("name"), Key("rx-byte"), Key("tx-byte"),
            Key("rx-packet"), Key("tx-packet"),
        )
        return {
            row["name"]: tuple(
                int(row.get(field, 0))
                for field in ("rx-byte", "tx-byte", "rx-packet", "tx-packet")
            )
            for row in rows
            if row.get("name", "").startswith("<pppoe-")
        }
    except Exception:
        # Drop the broken connection so the next request reconnects.
        if state.api is not None:
            try:
                state.api.close()
            except Exception:
                pass
            state.api = None
        raise


def get_live_rates(ac, interface_name):
    """Read the router at most once per REFRESH_SECONDS per AC."""
    with _states_lock:
        state = _states.setdefault(ac.id, _ACState())

    with state.lock:
        age = time.monotonic() - state.time

        if age >= REFRESH_SECONDS:
            if age > 30:  # old sample: take a fresh baseline first
                state.counters = _read_counters(state, ac)
                state.time = time.monotonic()
                time.sleep(1)

            counters = _read_counters(state, ac)
            now = time.monotonic()
            elapsed = now - state.time
            rates = {}

            for name, current in counters.items():
                previous = state.counters.get(name)
                if previous is None:
                    continue
                rx, tx, rx_packets, tx_packets = (
                    max(new - old, 0) / elapsed
                    for new, old in zip(current, previous)
                )
                rates[name] = {
                    "rx_bits_per_second": int(rx * 8),
                    "tx_bits_per_second": int(tx * 8),
                    "rx_packets_per_second": int(rx_packets),
                    "tx_packets_per_second": int(tx_packets),
                }

            state.counters, state.rates, state.time = counters, rates, now

        return state.rates.get(interface_name)