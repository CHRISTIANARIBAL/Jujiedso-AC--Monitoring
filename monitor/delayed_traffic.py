import hmac
import json
import os
from datetime import datetime, timedelta, timezone as dt_timezone
import re
from difflib import SequenceMatcher
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_exempt
from django.core.cache import cache
from django.core import signing
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, Http404
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.db.models import Avg
from .models import PPPoEClient, PPPoETrafficHistory
from .api_logging import log_api_call

EMBED_SALT = "traffic-embed-v1"
DELAY_MINUTES = 5  # change to 10 if you prefer

# range: (hours shown, seconds per graph point)
RANGES = {"1h": (1, 60), "6h": (6, 300), "24h": (24, 900)}

def _word_score(word, name):
    """1.0 if the word is in the name, otherwise similarity of the closest part."""
    if word in name:
        return 1.0

    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(word)
    best = 0.0
    for size in (len(word) - 1, len(word), len(word) + 1):
        for start in range(max(len(name) - size, 0) + 1):
            matcher.set_seq1(name[start:start + size])
            if matcher.quick_ratio() > best:
                best = max(best, matcher.ratio())
    return best


def smart_match(query, clients, limit=20):
    """clients: (username, mac) pairs. Best matches first."""
    words = query.lower().split()
    mac_query = re.sub(r"[^0-9a-f]", "", query.lower()) if re.search("[:-]", query) else ""
    scores = {}

    for username, mac in clients:
        name = (username or "").lower()
        if not name:
            continue

        if mac_query and mac_query in (mac or "").lower().replace(":", ""):
            score = 2.0
        else:
            parts = [_word_score(word, name) for word in words]
            if min(parts) < 0.7:  # lower = more forgiving
                continue
            score = sum(parts) / len(parts)

        scores[username] = max(score, scores.get(username, 0))

    return sorted(
        scores,
        key=lambda u: (-scores[u], u.lower().find(words[0]) < 0, u.lower()),
    )[:limit]

@login_required
def traffic_page(request):
    return render(request, "monitor/traffic.html", {"delay": DELAY_MINUTES})

@login_required
@require_GET
def traffic_search(request):
    query = request.GET.get("q", "").strip()[:50]
    if len(query) < 3:
        return JsonResponse({"results": []})

    clients = cache.get_or_set(
        "traffic_search_clients",
        lambda: list(PPPoEClient.objects.values_list("username", "mac_address")),
        60,
    )
    return JsonResponse({"results": smart_match(query, clients)})
def build_traffic(username, range_name):
    """The delayed traffic of one client."""
    hours, step = RANGES.get(range_name, RANGES["1h"])
    end = timezone.now() - timedelta(minutes=DELAY_MINUTES)

    rows = PPPoETrafficHistory.objects.filter(
        client__username=username,
        timestamp__gt=end - timedelta(hours=hours),
        timestamp__lte=end,
    ).values_list("timestamp", "rx_bits_per_second", "tx_bits_per_second")

    buckets = {}
    for timestamp, rx, tx in rows.iterator():
        key = int(timestamp.timestamp()) // step * step
        total = buckets.setdefault(key, [0, 0, 0])
        total[0] += tx  # router TX = client download
        total[1] += rx  # router RX = client upload
        total[2] += 1

    points = [
        [key * 1000, round(down / n / 1e6, 2), round(up / n / 1e6, 2)]
        for key, (down, up, n) in sorted(buckets.items())
    ]
    return {"points": points, "until": end.isoformat()}


@login_required
@require_GET
def traffic_data(request):
    username = request.GET.get("username", "")
    data = build_traffic(username, request.GET.get("range"))
    data["embed_path"] = reverse(
        "traffic_embed", args=[signing.dumps(username, salt=EMBED_SALT)]
    )
    return JsonResponse(data)

@log_api_call
@require_GET
def traffic_api(request):
    expected = os.getenv("TRAFFIC_API_KEY", "")
    given = request.headers.get("X-API-Key", "")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        return JsonResponse({"error": "Invalid API key."}, status=401)

    username = request.GET.get("username", "").strip()
    if not username or not PPPoEClient.objects.filter(username=username).exists():
        return JsonResponse({"error": "Client not found."}, status=404)

    data = build_traffic(username, request.GET.get("range"))
    return JsonResponse({
        "username": username,
        "delayed_minutes": DELAY_MINUTES,
        "until": data["until"],
        "points": [
            {"time": datetime.fromtimestamp(t / 1000, tz=dt_timezone.utc).isoformat(),
             "download_mbps": down, "upload_mbps": up}
            for t, down, up in data["points"]
        ],
    })


def _username_from_token(token):
    try:
        return signing.loads(token, salt=EMBED_SALT)
    except signing.BadSignature:
        raise Http404("Invalid link.")


@xframe_options_exempt  # lets other systems show it in an <iframe>
@require_GET
def traffic_embed(request, token):
    return render(request, "monitor/traffic_embed.html", {
        "username": _username_from_token(token),
        "delay": DELAY_MINUTES,
    })


@require_GET
def traffic_embed_data(request, token):
    username = _username_from_token(token)
    data = build_traffic(username, request.GET.get("range"))
    response = JsonResponse({"username": username, "delayed_minutes": DELAY_MINUTES, **data})
    response["Access-Control-Allow-Origin"] = "*"  # lets other websites read it
    return response

def build_all_traffic():
    """Average traffic of every client over 5 minutes, ending DELAY_MINUTES ago."""
    end = timezone.now() - timedelta(minutes=DELAY_MINUTES)

    rows = (
        PPPoETrafficHistory.objects.filter(
            timestamp__gt=end - timedelta(minutes=5),
            timestamp__lte=end,
        )
        .values("client__username", "ac__name")
        .annotate(rx=Avg("rx_bits_per_second"), tx=Avg("tx_bits_per_second"))
        .order_by("client__username")
    )

    clients = [
        {
            "username": row["client__username"],
            "ac": row["ac__name"],
            "download_mbps": round(row["tx"] / 1e6, 2),
            "upload_mbps": round(row["rx"] / 1e6, 2),
        }
        for row in rows
    ]
    return {"until": end.isoformat(), "count": len(clients), "clients": clients}

@log_api_call
@require_GET
def traffic_api_all(request):
    expected = os.getenv("TRAFFIC_API_KEY", "")
    given = request.headers.get("X-API-Key") or request.GET.get("key", "")
    if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
        return JsonResponse({"error": "Invalid API key."}, status=401)

    # Built at most once a minute, however often it is called.
    return JsonResponse(cache.get_or_set("traffic_all", build_all_traffic, 60))