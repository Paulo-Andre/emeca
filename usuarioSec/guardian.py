"""Painel administrativo somente leitura. A coleta nunca é disparada por uma requisição."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

STATE = Path("/run/guardian/state.json")
LABELS = {
    "disk": "Pouco espaço livre", "ext4": "Erro registrado pelo EXT4",
    "io": "Contador de E/S aumentou desde a referência",
    "thermal": "Temperatura elevada da CPU", "memory": "Memória acima de 90%",
    "sensor": "Sensor indisponível", "web": "Secretaria sem resposta esperada",
    "gateway": "Gateway sem resposta esperada", "delay": "Atraso na coleta",
    "history": "Falha na leitura do histórico do Guardian",
}


def instant(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc)


def snapshot():
    now = time.time()
    try:
        if STATE.stat().st_size > 32768:
            return None
        data = json.loads(STATE.read_bytes())
        if data["interval"] not in (30, 90) or not 0 <= now - data["at"] <= data["interval"] + 30:
            return None
        metrics = data["metrics"]
        if not all(isinstance(metrics[key], bool) for key in ("web", "gateway")):
            return None
        if not 0 <= data["success"] <= data["samples"] or data["samples"] < 1:
            return None
        data["availability"] = round(100 * data["success"] / data["samples"], 2)
        data["uptime"] = int(metrics["uptime"]) // 3600
        data["updated"] = instant(data["at"])
        data["start"] = instant(data["since"])
        data["reverted"] = data["hold"] > now
        smart = data["reference"].get("smart")
        if smart:
            smart["date"] = instant(smart["at"])
            smart["stale"] = not 0 <= now - smart["at"] <= 86400
        for event in data["events"]:
            event["label"] = LABELS[event["key"]]
            event["opened"] = instant(event["start"])
            event["closed"] = instant(event["end"]) if event["end"] else None
        data["open_count"] = sum(not e["end"] for e in data["events"])
        return data
    except (ValueError, OSError, TypeError, OverflowError, RecursionError, AttributeError, KeyError):
        return None


@never_cache
@login_required
@require_GET
def guardian(request):
    if not (request.user.is_active and request.user.is_superuser):
        raise PermissionDenied
    return render(request, "registration/guardian.html", {"g": snapshot()})
