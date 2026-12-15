"""Supervisor systemd independente da aplicação. Uma passagem por disparo do timer."""
import fcntl
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit

import energy

ROOT = os.geteuid() == 0
BASE = Path(__file__).resolve().parent
RUNTIME = (Path("/run") if ROOT else Path(os.environ.get("XDG_RUNTIME_DIR", "/run/user/"+str(os.getuid()))))/"emeca-guardian"
DATA = Path("/var/lib/emeca-guardian") if ROOT else Path.home()/".local/state/emeca-guardian"
CONFIG = Path("/etc/emeca-guardian") if ROOT else Path.home()/".config/emeca-guardian"
SERVICES = {
    "emeca-web-1": ("emeca", "web"),
    "emeca-whatsapp-worker-1": ("emeca", "whatsapp-worker"),
    "emeca-guardian-1": ("emeca", "guardian"),
    "wa-akg-app": ("wa-akg", "app"),
    "wa-akg-db": ("wa-akg", "db"),
}
UNITS = ("systemd-networkd.service", "systemd-resolved.service", "ssh.socket",
         "ssh.service", "cloudflared.service", "docker.service")
FORMAT = ('{{.Name}} {{.State.Status}} {{.Id}} {{.State.ExitCode}} {{.State.FinishedAt}} '
          '{{.HostConfig.NanoCpus}} {{.State.OOMKilled}} {{.HostConfig.RestartPolicy.Name}} '
          '{{index .Config.Labels "com.docker.compose.project"}} '
          '{{index .Config.Labels "com.docker.compose.service"}} '
          '{{with index .State "Health"}}{{.Status}}{{else}}none{{end}}')


def run(*args, timeout=6, stdin=None):
    try:
        p = subprocess.run(args, input=stdin, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=timeout)
        if (p.returncode == 0 or args[:2] in
                {("systemctl", "is-active"), ("docker", "inspect")}):
            return p.stdout.decode(errors="replace").strip()
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def inspect():
    output = run("docker", "inspect", "--format", FORMAT, *SERVICES)
    records = {}
    for line in (output or "").splitlines():
        name, status, ident, code, finished, quota, oom, restart, project, service, health = line.split()
        key = name.lstrip("/")
        if SERVICES.get(key) != (project, service) or not re.fullmatch("[0-9a-f]{64}", ident):
            continue
        records[key] = dict(status=status, id=ident, code=int(code), finished=finished,
                            quota=int(quota), oom=oom=="true", project=project, service=service,
                            restart=restart, health=health)
    return records


def failed(key, r):
    return (key in SERVICES and SERVICES[key] == (r["project"], r["service"])
            and r["status"] == "exited" and 0 < r["code"] < 125 and not r["oom"])


def start(key, record, authorized):
    if not authorized or not failed(key, record) or inspect().get(key) != record:
        return False
    return run("docker", "start", record["id"]) is not None


def allowed(state, key, identity, now):
    entry = state.setdefault(key, {})
    if entry.get("id") != identity:
        entry.update(id=identity, streak=0)
    entry["streak"] += 1
    recent = [t for t in entry.get("attempts", []) if now - t < 3600]
    if entry["streak"] < 3 or len(recent) >= 2 or (recent and now - recent[-1] < 900):
        return False
    entry["attempts"] = recent + [now]
    return True


def recover_unit(unit):
    if unit not in UNITS or unit == "docker.service":
        return False
    if run("systemctl", "is-active", unit) != "failed":
        return False
    if unit.startswith("ssh.") and run("/usr/sbin/sshd", "-t") is None:
        return False
    return run("systemctl", "--no-block", "start", unit) is not None


def ups(value):
    flags = set((value or "").split())
    if "OB" in flags:
        return "critical" if "LB" in flags else "battery"
    return "online" if "OL" in flags else "unknown"


def send(event):
    path = CONFIG/"webhook"
    try:
        if path.is_symlink() or path.stat().st_mode & 0o077 or path.stat().st_uid != os.geteuid():
            return False
        url = urlsplit(path.read_text().strip())
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            return False
        conn = http.client.HTTPSConnection(url.hostname, url.port or 443, timeout=4)
        try:
            conn.request("POST", (url.path or "/")+("?"+url.query if url.query else ""),
                         json.dumps(event), {"Content-Type": "application/json"})
            return 200 <= conn.getresponse().status < 300
        finally:
            conn.close()
    except (OSError, ValueError, http.client.HTTPException):
        return False


def alert(root, alarms, now):
    file = root/"alerts.json"
    data = energy.read(file, dict(open=[], queue=[], next=0))
    new = sorted(alarms)
    changed = data["open"] != new
    if changed:
        data["queue"].append(dict(source="guardian-host" if ROOT else "guardian-user",
                                  at=int(now), opened=sorted(alarms-set(data["open"])),
                                  resolved=sorted(set(data["open"])-alarms)))
        data["open"] = new
        data["queue"] = data["queue"][-32:]
    if data["queue"] and now >= data["next"]:
        for event in data["queue"][:2]:
            if not send(event):
                data["next"] = now + 900
                break
            data["queue"].pop(0)
        changed = True
    if changed:
        energy.store(file, data)
    return len(data["queue"])


def available(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET" if path == "/ready" else "HEAD", path)
        return conn.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def route():
    return any(line.split()[1] == "00000000" and int(line.split()[3], 16) & 1
               for line in Path("/proc/net/route").read_text().splitlines()[1:])


def boot_ok(directory=Path("/boot")):
    return (all((directory/p).is_file() and (directory/p).stat().st_size > 0
                for p in ("vmlinuz", "initrd.img", "grub/grub.cfg"))
            and (directory/"vmlinuz").resolve().name[8:] ==
            (directory/"initrd.img").resolve().name[11:]
            and shutil.disk_usage(directory).free > 150*1024**2)


def profile(state, battery):
    ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    last = state.get("ticks")
    state["ticks"] = ticks
    load = None
    if last and sum(ticks) > sum(last):
        load = 100 * (1 - (sum(ticks[3:5])-sum(last[3:5]))/(sum(ticks)-sum(last)))
    temperature = None
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        if (zone/"type").read_text().strip() == "x86_pkg_temp":
            temperature = int((zone/"temp").read_text())/1000
    return energy.select(state, load, temperature, battery), temperature


def docker_power(records, profile, ledger):
    key = "emeca-guardian-1"
    record = records.get(key)
    old = energy.read(ledger, {})
    if not record or record["status"] != "running":
        return False
    if old and old["id"] != record["id"]:
        energy.store(ledger, {})
        return False
    quota = record["quota"]
    if quota not in (100000000, 50000000, 75000000) or (not old and quota != 100000000):
        return False
    if old and quota not in (old["quota"], old.get("prior"), 100000000):
        return False
    target = {"ECO": 50000000, "BALANCED": 75000000}.get(profile, 100000000)
    if quota != target:
        if target != 100000000:
            energy.store(ledger, dict(id=record["id"], quota=target, prior=quota))
        if run("docker", "update", "--cpus", str(target/1e9), record["id"]) is None:
            return False
        if inspect().get(key, {}).get("quota") != target:
            return False
    if target == 100000000 and old:
        energy.store(ledger, {})
    return True


def snapshot(records):
    key = "emeca-web-1"
    if records.get(key, {}).get("status") != "running":
        return False
    result = run("docker", "exec", "-i", records[key]["id"], "python", "-B", "-",
                 stdin=(BASE/"snapshot.py").read_bytes(), timeout=90)
    return result in {"created", "unchanged"}


def dhcp_renew():
    idx = Path("/sys/class/net/enp2s0/ifindex")
    if not idx.exists() or route():
        return False
    lease = Path("/run/systemd/netif/leases")/str(int(idx.read_text()))
    if not lease.exists() or (idx.parent/"carrier").read_text().strip() != "1":
        return False
    return run("networkctl", "renew", "enp2s0") is not None

def ssh_listening():
    return any(line.split()[1].endswith(":0016") and line.split()[3] == "0A"
               for name in ("tcp", "tcp6") if (path := Path("/proc/net")/name).exists()
               for line in path.read_text().splitlines()[1:])


def host_rw(mountinfo, device):
    """O PID 1 vê o host. A raiz da unidade é somente leitura por construção."""
    roots = [line.split() for line in mountinfo.splitlines()
             if len(line.split()) > 5 and line.split()[4] == "/"]
    if len(roots) != 1:
        return False
    fields = roots[0]
    if fields[2] != device or fields[-3] != "ext4" or fields[-4] != "-":
        return False
    return all("rw" in flags.split(",") and "ro" not in flags.split(",")
               for flags in (fields[5], fields[-1]))


def root_writable():
    try:
        if not ROOT:
            return not (os.statvfs("/").f_flag & os.ST_RDONLY)
        device = os.stat("/").st_dev
        return host_rw(Path("/proc/1/mountinfo").read_text(),
                       f"{os.major(device)}:{os.minor(device)}")
    except (OSError, UnicodeError):
        return False


def crash_evidence(record):
    """Sem histórico do Docker não presumir que a parada foi acidental."""
    from datetime import datetime
    try:
        stamp = int(datetime.fromisoformat(record["finished"]).timestamp())
    except (ValueError, OverflowError, OSError, KeyError):
        return False
    events = run("docker", "events", "--filter", "type=container",
                 "--filter", "container="+record["id"], "--format", "{{.Action}}",
                 "--since", str(stamp-120), "--until", str(stamp+30))
    if not events:
        return False
    actions = events.splitlines()
    return (actions[-1] == "die" and
            not set(actions).intersection({"stop", "kill", "oom", "pause", "destroy", "restart"}))


def recovered(key, original):
    current = inspect().get(key)
    return bool(current and current["id"] == original["id"] and
                current["status"] == "running" and current["health"] not in ("unhealthy", "starting"))



def check_host(state, now, options):
    alarms = set()
    statuses = (run("systemctl", "is-active", *UNITS) or "").splitlines()
    units = dict(zip(UNITS, statuses))
    for unit in UNITS:
        if units.get(unit) != "active":
            if unit != "ssh.service" or units.get("ssh.socket") != "active" or units.get(unit) == "failed":
                alarms.add(unit)
    if not route():
        alarms.add("route")
    if not ssh_listening():
        alarms.add("ssh-port")
    if not boot_ok():
        alarms.add("boot")
    if ROOT and run("grub-script-check", "/boot/grub/grub.cfg") is None:
        alarms.add("grub")
    if (not root_writable() or
            shutil.disk_usage("/").free < 5*1024**3 or
            any(int(p.read_text()) for p in Path("/sys/fs/ext4").glob("*/errors_count"))):
        alarms.add("storage")
    counter = int(Path("/sys/block/sda/device/ioerr_cnt").read_text(), 0)
    if counter > state.setdefault("io", counter):
        alarms.add("io")
    if options.get("tunnel_port") and not available(options["tunnel_port"], "/ready"):
        alarms.add("tunnel")
    if not ROOT and not available(3100, "/"):
        alarms.add("gateway-http")
    supply = "absent"
    if options.get("ups"):
        supply = ups(run("upsc", "ups@localhost", "ups.status"))
        if supply != "online":
            alarms.add("ups-"+supply)
    return alarms, units, supply


def cycle(options, force_backup=False):
    statefile = RUNTIME/"state.json"
    state = energy.read(statefile, {})
    attempts = state.setdefault("attempts", {})
    now = int(time.time())
    alarms, units, supply = check_host(state, now, options)
    mode, temperature = profile(state, supply in {"battery", "critical"})
    if temperature is None or temperature >= 80:
        alarms.add("temperature")
    records = {} if ROOT else inspect()
    actions = []
    maintenance = (CONFIG/"maintenance").exists()
    safe = not maintenance and not alarms.intersection(
        {"storage", "io", "temperature", "ups-critical", "boot", "grub"})
    changes = options.get("recover", [])
    if ROOT:
        for unit in UNITS:
            if units.get(unit) != "failed":
                if unit in attempts:
                    attempts[unit]['streak'] = 0
            elif safe and unit in changes and allowed(attempts, unit, unit, now):
                if recover_unit(unit):
                    actions.append("start-"+unit)
        if "route" not in alarms:
            if "route" in attempts:
                attempts["route"]["streak"] = 0
        elif safe and "dhcp" in changes and allowed(attempts, "route", "renew", now):
            if dhcp_renew():
                actions.append("dhcp-renew")
    else:
        for key in SERVICES:
            record = records.get(key)
            if not record or record["status"] != "running" or record["health"] == "unhealthy":
                alarms.add(key)
            if (record and failed(key, record) and safe and key in changes and
                    record["project"] == "emeca" and record["restart"] == "unless-stopped"):
                if allowed(attempts, key, record["id"]+record["finished"], now):
                    if crash_evidence(record) and start(key, record, True):
                        actions.append(("recovered-" if recovered(key, record) else "check-")+key)
                    else:
                        actions.append("blocked-"+key)
            elif key in attempts:
                attempts[key]["streak"] = 0
        last = energy.read(DATA/"backup.json", {}).get("at", 0)
        due = (force_backup or now-last >= 86400 or
               (supply in ("battery", "critical") and state.get("supply") != supply))
        if due and options.get("backup") and safe and now >= state.get("retry", 0):
            if snapshot(records):
                energy.store(DATA/"backup.json", {"at": now})
                actions.append("backup-verified")
                last = now
            else:
                state["retry"] = now + 3600
        if options.get("backup") and (now-last >= 90000 or now < state.get("retry", 0)):
            alarms.add("backup")
    if alarms - {"ups-battery"} or maintenance or now-state.get("at", now) > 180:
        state["hold"] = now+600
    if ROOT and options.get("delegate_uid"):
        import delegate
        requested = delegate.read(options["delegate_uid"], time.time())
        mode = delegate.limit(mode, requested, temperature, supply in {"battery", "critical"})
    if state.get("hold", 0) > now:
        mode = "RESTORE"
    ledger = (RUNTIME if ROOT else DATA)/"power.json"
    if ROOT:
        if not options.get("cpu") or mode == "RESTORE":
            energy.restore(ledger)
        else:
            if state.get("mode") != mode:
                energy.restore(ledger)
            # ALPM só após nova homologação do disco e autorização temporária.
            valid = 0 < options.get("sata_until", 0) - now <= 86400
            energy.apply(ledger, energy.targets(mode, ledger, options.get("usb", []), valid))
    elif options.get("docker_power") or energy.read(ledger, {}):
        if not options.get("docker_power"):
            mode = "RESTORE"
        if mode == "BALANCED" and state.get("mode") == "PERFORMANCE" and now-state.get("changed", 0) < 300:
            mode = state.get("mode", mode)
        if not docker_power(records, mode, ledger):
            alarms.add("docker-power")
            state["hold"] = now+600
            docker_power(inspect(), "RESTORE", ledger)
            mode = "RESTORE"
        if state.get("mode") != mode and mode != "RESTORE":
            state["changed"] = now
    if actions:
        print("guardian", *actions, flush=True)
    pending = alert(DATA, alarms, now)
    report = state.get("alerts") != sorted(alarms) or state.get("mode") != mode or actions
    state.update(at=now, supply=supply, mode=mode, alerts=sorted(alarms), pending=pending,
                 temperature=temperature, actions=actions)
    energy.store(statefile, state)
    if report or sys.argv[1:] == ["status"]:
        print(json.dumps(dict(profile=mode, alarms=sorted(alarms), pending=pending,
                              actions=actions, ups=supply, temperature=temperature)))
    return int(force_backup and "backup-verified" not in actions)


def restore():
    ledger = (RUNTIME if ROOT else DATA)/"power.json"
    if ROOT:
        energy.restore(ledger)
    elif energy.read(ledger, {}) and not docker_power(inspect(), "RESTORE", ledger):
        raise OSError("rollback pendente")


def main():
    os.umask(0o077)
    RUNTIME.mkdir(mode=0o700, parents=True, exist_ok=True)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (RUNTIME/"lock").open("a") as lock:
        # Os timers podem coincidir. Aguarde a publicação atômica do outro ciclo.
        # TimeoutStartSec do systemd limita inclusive a espera pelo lock.
        fcntl.flock(lock, fcntl.LOCK_EX)
        if sys.argv[1:] == ["restore"]:
            restore()
            return 0
        if sys.argv[1:] == ["safety"]:
            state = energy.read(RUNTIME/"state.json", {})
            if not 0 <= time.time()-state.get("at", 0) <= 180:
                restore()
            return 0
        try:
            options = energy.read(CONFIG/"options.json", {})
            return cycle(options, sys.argv[1:] == ["backup"])
        except Exception as error:
            print("guardian-failure", type(error).__name__, flush=True)
            restore()
            alert(DATA, {"supervisor"}, time.time())
            return 1


if __name__ == "__main__":
    sys.exit(main())

