"""Coleta passiva Linux. Sem socket Docker, comandos, credenciais ou acesso ao banco."""
import http.client
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import time

STATE = Path("/run/guardian/state.json")
HISTORY = Path("/var/lib/guardian/events.json")
REFERENCE = HISTORY.with_name("reference.json")
RAPL = Path("/rapl/intel-rapl:0")
ATTRS = {5, 196, 197, 198, 199}


def number(path, base=10):
    try:
        return int(Path(path).read_text().strip(), base)
    except (OSError, ValueError):
        return None


def load(path):
    try:
        if path.stat().st_size <= 32768:
            data = json.loads(path.read_bytes())
            if isinstance(data, dict):
                return data
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def publish(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, allow_nan=False, separators=(",", ":")))
    tmp.replace(path)


def smart_summary(raw, timestamp):
    passed = raw.get("smart_status", {}).get("passed")
    attrs = {str(row["id"]): int(row["raw"]["value"])
             for row in raw.get("ata_smart_attributes", {}).get("table", [])
             if row["id"] in ATTRS}
    if not isinstance(passed, bool) or not attrs:
        raise ValueError("Leitura SMART incompleta")
    return dict(at=int(timestamp), passed=passed, attrs=attrs,
                temperature=raw.get("temperature", {}).get("current"),
                warning=not passed or any(attrs.values()))


def watts(first, last, limit, duration):
    if not limit or first is None or last is None or not 0 < duration <= 120:
        return None
    if not (0 <= first < limit and 0 <= last < limit):
        return None
    power = (last - first) % limit / duration / 1e6
    return round(power, 2) if 0 < power <= 500 else None


class Policy:
    """Somente altera o intervalo de sondagem. Falhas suspendem a economia."""
    def __init__(self, events=()):
        self.events = list(events)[:32]
        self.active = {e["key"] for e in self.events if not e["end"]}
        self.interval = 30
        self.stable = 0
        self.hold = 0

    def update(self, now, alarms, idle):
        for event in self.events:
            if not event["end"] and event["key"] not in alarms:
                event["end"] = now
        for key in sorted(alarms - self.active):
            self.events.insert(0, dict(key=key, start=now, end=None))
        self.events.sort(key=lambda e: bool(e["end"]))
        del self.events[32:]
        changed = alarms != self.active
        self.active = alarms
        if alarms or not idle:
            if alarms or self.interval == 90:
                self.hold = now + 600
            self.stable = 0
        else:
            self.stable += 1
        self.interval = 90 if self.stable >= 3 and now >= self.hold else 30
        return changed


def probe(address, path, expected):
    conn = http.client.HTTPConnection(address, timeout=3)
    try:
        conn.request("HEAD", path, headers={"Host": os.getenv("PORTAL_HOST", "localhost"),
                                           "X-Forwarded-Proto": "https"})
        response = conn.getresponse()
        return response.status == expected and (
            expected != 302 or response.getheader("Location", "").startswith("/login/"))
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def cpu_sample():
    return [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]


def cpu_usage(old, current):
    if not old:
        return None
    total = sum(current) - sum(old)
    idle = sum(current[3:5]) - sum(old[3:5])
    return round(100 * (1 - idle / total), 1) if total > 0 and 0 <= idle <= total else None


def temperature():
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            if zone.joinpath("type").read_text().strip() in {"x86_pkg_temp", "cpu-thermal"}:
                value = number(zone / "temp")
                if value is not None and 0 < value < 150000:
                    return round(value / 1000, 1)
        except OSError:
            continue


def collect(previous, reference):
    now = time.monotonic()
    ticks, energy = cpu_sample(), number(RAPL / "energy_uj")
    duration = now - previous.get("time", now)
    power = watts(previous.get("energy"), energy, number(RAPL / "max_energy_range_uj"), duration)
    cpu = cpu_usage(previous.get("ticks"), ticks)
    mem = {line.split(":")[0]: int(line.split()[1])
           for line in Path("/proc/meminfo").read_text().splitlines()}
    ram = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
    disk = shutil.disk_usage("/")
    free = round(disk.free / 2**30, 1)
    temp = temperature()
    io = number("/sys/block/sda/device/ioerr_cnt", 0)
    errors = [number(p) for p in Path("/sys/fs/ext4").glob("*/errors_count")]
    ext4 = sum(errors) if errors and None not in errors else None
    web = probe("web:8000", "/secretaria/", 302)
    gateway = probe("wa-akg-app:3000", "/", 200)
    alarms = set()
    if not web:
        alarms.add("web")
    if not gateway:
        alarms.add("gateway")
    if free < 5 or disk.free < disk.total * 0.1:
        alarms.add("disk")
    if ext4:
        alarms.add("ext4")
    baseline_io = reference.get("io")
    if io is not None and baseline_io is not None and io > baseline_io:
        alarms.add("io")
    if temp is not None and temp >= 80:
        alarms.add("thermal")
    if ram >= 90:
        alarms.add("memory")
    if None in (temp, ext4, io, baseline_io) or (power is None and previous):
        alarms.add("sensor")
    if duration > 120:
        alarms.add("delay")
    previous.update(time=now, ticks=ticks, energy=energy)
    metrics = dict(cpu=cpu, ram=ram, free=free, temperature=temp, power=power, io=io,
                   ext4=ext4, web=web, gateway=gateway, period=round(duration),
                   uptime=int(float(Path("/proc/uptime").read_text().split()[0])))
    return metrics, alarms


def expire(signum, frame):
    # PID 1 precisa de um handler explícito para sinais do watchdog.
    os._exit(70 if signum == signal.SIGALRM else 0)


def run():
    signal.signal(signal.SIGALRM, expire)
    signal.signal(signal.SIGTERM, expire)
    history = load(HISTORY)
    history_error = HISTORY.exists() and not history
    try:
        policy = Policy(history.get("events", []))
    except (KeyError, TypeError):
        history_error = True
        policy = Policy()
    previous = {}
    samples = success = 0
    since = int(time.time())
    while True:
        # O Docker recupera exclusivamente este coletor em caso de travamento.
        signal.alarm(18)
        reference = load(REFERENCE)
        metrics, alarms = collect(previous, reference)
        now = int(time.time())
        if history_error:
            alarms.add("history")
        idle = (os.getenv("ECOPOWER", "1") == "1" and
                metrics["cpu"] is not None and metrics["cpu"] < 35 and
                metrics["power"] is not None and metrics["ram"] < 80)
        changed = policy.update(now, alarms, idle)
        if changed and not history_error:
            publish(HISTORY, {"events": policy.events})
        samples += 1
        success += int(metrics["web"])
        publish(STATE, dict(at=now, since=since, samples=samples, success=success,
                            interval=policy.interval, hold=policy.hold,
                            events=policy.events, metrics=metrics, reference=reference))
        signal.alarm(0)
        time.sleep(policy.interval)


if __name__ == "__main__":
    if sys.argv[1:] == ["reference"]:
        source = json.load(sys.stdin)
        smart = smart_summary(source["smart"], source["at"])
        if not 0 < source["watts"] <= 500 or not 0 < source["seconds"] <= 120:
            raise ValueError("Referência inválida")
        publish(REFERENCE, dict(smart=smart, watts=source["watts"], seconds=source["seconds"],
                                io=number("/sys/block/sda/device/ioerr_cnt", 0)))
    else:
        run()
