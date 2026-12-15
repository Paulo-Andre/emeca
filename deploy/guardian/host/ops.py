#!/usr/bin/python3 -IB
"""Operações do Guardian do próprio usuário. Sem sudo ou comandos livres."""
import fcntl
import json
import os
from pathlib import Path
import sys
import time

BASE = Path(__file__).resolve().parent
if __name__ == "__main__":
    if os.geteuid() == 0 or os.getuid() != os.geteuid():
        raise SystemExit("Execute como usuário comum.")
    sys.path.insert(0, str(BASE))

import delegate
import guardian as g


def operator():
    uid = os.getuid()
    if not uid or uid != os.geteuid():
        raise PermissionError
    for path in (BASE, g.CONFIG, g.CONFIG/"options.json", g.RUNTIME):
        info = path.lstat()
        if path.is_symlink() or info.st_uid != uid or info.st_mode & 0o077:
            raise PermissionError


def state():
    return g.energy.read(g.RUNTIME/"state.json", {})


def healthy():
    data = state()
    if not 0 <= time.time()-data.get("at", 0) <= 180:
        raise RuntimeError("Supervisor sem leitura recente.")
    if data.get("alerts") or (g.CONFIG/"maintenance").exists():
        raise RuntimeError("Há um alerta ou manutenção em curso.")


def backup(action):
    if action not in ("verify", "backup"):
        raise ValueError
    record = g.inspect().get("emeca-web-1", {})
    if (record.get("project") != "emeca" or record.get("service") != "web" or
            record.get("status") != "running" or record.get("health") == "unhealthy"):
        raise RuntimeError("Aplicação indisponível ou identidade divergente.")
    result = g.run("docker", "exec", "-i", record["id"], "python", "-B", "-", action,
                   stdin=(BASE/"snapshot.py").read_bytes(), timeout=90)
    expected = {"verified"} if action == "verify" else {"created", "unchanged"}
    if result not in expected:
        raise RuntimeError("Falha na operação de backup. Verifique o armazenamento e a integridade.")
    return result


def status():
    data = state()
    policies = sorted(g.energy.CPU.glob("policy[0-9]*"))
    def read(key):
        return [int((p/key).read_text()) for p in policies]
    return dict(
        leitura_recente=0 <= time.time()-data.get("at", 0) <= 180,
        perfil_docker=data.get("mode"), alertas=data.get("alerts"),
        pedido_cpu=delegate.read(os.getuid(), time.time()) or "AUTO",
        teto_cpu_khz=read("scaling_max_freq"), atual_cpu_khz=read("scaling_cur_freq"),
        ultimo_backup=g.energy.read(g.DATA/"backup.json", {}).get("at"),
        recuperacao=g.energy.read(g.CONFIG/"options.json", {}).get("recover", []),
    )


def execute(args):
    if args == ["status"]:
        return status()
    if len(args) == 2 and args[0] == "profile" and args[1] in delegate.MODES:
        if args[1] not in ("RESTORE", "AUTO"):
            healthy()
        delegate.request(args[1])
        return {"pedido": args[1], "prazo_s": delegate.TTL}
    if args in (["backup"], ["verify"]):
        with (g.RUNTIME/"lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args == ["backup"]:
                healthy()
                if (not g.root_writable() or not g.energy.read(g.CONFIG/"options.json", {}).get("backup")
                        or any(int(p.read_text()) for p in Path("/sys/fs/ext4").glob("*/errors_count"))):
                    raise RuntimeError("Backup suspenso por política de proteção.")
            return {"backup": backup(args[0])}
    raise ValueError


if __name__ == "__main__":
    os.umask(0o077)
    try:
        operator()
        print(json.dumps(execute(sys.argv[1:]), ensure_ascii=False, indent=2))
    except ValueError:
        raise SystemExit("Uso: emeca-guardian status|verify|backup|profile AUTO|ECO|BALANCED|PERFORMANCE|RESTORE")
    except BlockingIOError:
        raise SystemExit("Guardian ocupado. Aguarde o fim da passagem atual.")
    except OSError as err:
        raise SystemExit("Operação indisponível. "+type(err).__name__)
    except RuntimeError as err:
        raise SystemExit(str(err))

