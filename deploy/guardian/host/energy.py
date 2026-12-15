"""Transações reversíveis de energia. Restrito a caminhos selecionados pelo host."""
import errno
import time
import json
from pathlib import Path
import re

CPU = Path("/sys/devices/system/cpu/cpufreq")
USB = Path("/sys/bus/usb/devices")
SATA = Path("/sys/class/scsi_host/host0/link_power_management_policy")


def store(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, sort_keys=True))
    temp.replace(path)


def read(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_bytes())


def select(state, cpu, temperature, battery):
    if temperature is None or temperature >= 80 or cpu is None or not 0 <= cpu <= 100:
        state["quiet"] = 0
        return "RESTORE"
    state["quiet"] = state.get("quiet", 0) + 1 if cpu < 20 else 0
    if battery or temperature >= 70 or state["quiet"] >= 3:
        return "ECO"
    return "PERFORMANCE" if cpu >= 65 else "BALANCED"


# A gravação de scaling_max_freq atualiza uma solicitação de QoS. A política
# efetiva pode continuar mostrando o valor anterior até o trabalho do kernel.
SETTLE = 1.0


def confirm(path, previous, desired):
    deadline = time.monotonic() + SETTLE
    seen = False
    while True:
        current = path.read_text().strip()
        if current not in (previous, desired):
            raise OSError(errno.EBUSY, "mudança externa")
        if current == desired and seen:
            return True
        seen = current == desired
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.015)


def write(path, value):
    stage = "read"
    try:
        old = path.read_text().strip()
        if old == value:
            return
        stage = "write"
        path.write_text(value)
        stage = "confirm"
        if confirm(path, old, value):
            return
        # Mesmo se a leitura ainda mostrar o limite antigo, cancelar o pedido
        # pendente. Nunca desfazer um terceiro valor definido por outro agente.
        stage = "rollback"
        if path.read_text().strip() not in (old, value):
            raise OSError(errno.EBUSY, "mudança externa")
        path.write_text(old)
        if not confirm(path, value, old):
            raise OSError(errno.ETIMEDOUT, "reversão não confirmada")
        stage = "confirm"
        raise OSError(errno.ETIMEDOUT, "limite não confirmado")
    except OSError as exc:
        print("guardian-energy", stage, "errno", exc.errno, flush=True)
        raise


def restore(ledger):
    tx = read(ledger, {})
    pending = {}
    for name, entry in reversed(list(tx.items())):
        path = Path(name)
        try:
            if path.exists() and path.read_text().strip() in entry["managed"]:
                write(path, entry["old"])
        except OSError:
            pending[name] = entry
    if tx:
        store(ledger, pending)
    if pending:
        raise OSError("reversão pendente")


def apply(ledger, targets):
    tx = read(ledger, {})
    if set(tx) - set(map(str, targets)):
        restore(ledger)
        tx = {}
    try:
        for path, new in targets.items():
            current = path.read_text().strip()
            if current == new:
                continue
            key = str(path)
            if key in tx and current not in tx[key]["managed"]:
                raise OSError("mudança externa")
            old = tx.get(key, {}).get("old", current)
            tx[key] = {"old": old, "managed": [current, new]}
            store(ledger, tx)
            write(path, new)
            tx[key]["managed"] = [new]
            store(ledger, tx)
    except Exception:
        restore(ledger)
        raise


def usb_controls(approved, root=USB):
    for item in root.iterdir():
        if not re.fullmatch(r"\d+-\d+(?:\.\d+)*", item.name):
            continue
        identity = ":".join((item/f).read_text().strip() for f in ("idVendor", "idProduct"))
        classes = {p.read_text().strip() for p in root.glob(item.name+":*/bInterfaceClass")}
        # Somente câmeras UVC explicitamente permitidas, sem outros tipos de interface.
        if identity in approved and classes == {"0e"}:
            yield item/"power/control"


def targets(profile, ledger, usb=(), sata=False):
    tx = read(ledger, {})
    result = {}
    for cpu in CPU.glob("policy[0-9]*"):
        if (cpu/"scaling_governor").read_text().strip() != "schedutil":
            raise ValueError("governador inesperado")
        path = cpu/"scaling_max_freq"
        maximum = int(tx.get(str(path), {}).get("old", path.read_text()))
        minimum = int((cpu/"scaling_min_freq").read_text())
        if maximum < minimum:
            raise ValueError("frequência")
        ratio = {"ECO": 70, "BALANCED": 90, "PERFORMANCE": 100}[profile]
        ceiling = maximum if ratio == 100 else maximum * ratio // 10000000 * 100000
        result[path] = str(max(minimum, ceiling))
    if not result:
        raise ValueError("cpufreq indisponível")
    if profile == "ECO":
        if usb:
            result.update({p:"auto" for p in usb_controls(usb)})
        if sata and "/ata1/host0/" in str(Path("/sys/block/sda").resolve()):
            if SATA.read_text().strip() in {"max_performance", "med_power_with_dipm"}:
                result[SATA] = "med_power_with_dipm"
    return result

