import json
import logging
from functools import wraps
import time
from django.http import JsonResponse
from .models import ApiActivityLog, BlockedIP

logger = logging.getLogger(__name__)


def _caller_ip(request):
    # Behind a proxy or tunnel, the real address arrives in a header.
    forwarded = (
        request.headers.get("CF-Connecting-IP")
        or request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    )
    return (forwarded or request.META.get("REMOTE_ADDR") or "")[:45]


def log_api_call(view):
    """Save who called an API, when, and the result. The key is never saved."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        started = time.perf_counter()
        if BlockedIP.objects.filter(ip_address=_caller_ip(request) or None).exists():
            response = JsonResponse({"error": "Access blocked."}, status=403)
        else:
            response = view(request, *args, **kwargs)
        duration_ms = int((time.perf_counter() - started) * 1000)
        try:
            count = 0
            if response.status_code == 200:
                count = json.loads(response.content).get("count", 1)
            params = request.GET.copy()
            params.pop("key", None)  # never save the API key

            if request.headers.get("X-API-Key"):
                key_sent_by = "Header"
            elif request.GET.get("key"):
                key_sent_by = "URL"
            else:
                key_sent_by = "None"
            ApiActivityLog.objects.create(
                endpoint=request.path[:200],  # path only, so no ?key=
                ip_address=_caller_ip(request),
                status_code=response.status_code,
                clients_returned=count,
                user_agent=request.headers.get("User-Agent", "")[:200],
                duration_ms=duration_ms,
                size_kb=len(response.content) / 1024.0,
                parameters="&".join(f"{k}={v}" for k, v in params.items()),
                key_sent_by=key_sent_by,
            )
        except Exception:
            logger.exception("Could not save the API activity log")
        return response
    return wrapper