"""Instalação separada para systemd do usuário e gerenciador do sistema."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parent
NAME = "emeca-guardian"
FILES = ("guardian.py", "energy.py", "snapshot.py", "boot.py", "delegate.py")


def units(code, system):
    settings = """ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ReadWritePaths=/run/emeca-guardian /var/lib/emeca-guardian
StateDirectory=emeca-guardian
StateDirectoryMode=0700
RuntimeDirectory=emeca-guardian
RuntimeDirectoryMode=0700
RuntimeDirectoryPreserve=yes
""" if system else ""
    for action, interval in (("", 60), ("safety", 90)):
        name = NAME + ("-"+action if action else "")
        yield name+".service", f"""[Unit]
Description=EMECA Guardian {action or 'supervisor'}
After=local-fs.target
StartLimitIntervalSec=300
StartLimitBurst=6

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -BEs "{code}/guardian.py" {action}
Restart=on-failure
RestartSec=45s
TimeoutStartSec=125
NoNewPrivileges=yes
UMask=0077
Nice=10
IOSchedulingClass=idle
CPUQuota=20%
MemoryMax=96M
TasksMax=40
TimerSlackNSec=50000000
{settings}"""
        yield name+".timer", f"""[Unit]
Description=EMECA Guardian {action or 'supervisor'} timer

[Timer]
OnActiveSec=15s
OnUnitInactiveSec={interval}s
AccuracySec=4s

[Install]
WantedBy=timers.target
"""


def command(system, *args):
    subprocess.run(["systemctl", *([] if system else ["--user"]), *args], check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scope", choices=["system", "user"])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--recover", action="store_true")
    parser.add_argument("--cpu", action="store_true")
    parser.add_argument("--docker-power", action="store_true")
    args = parser.parse_args()
    system = args.scope == "system"
    if args.apply and system != (os.geteuid() == 0):
        parser.error("Use administrador somente para system")
    if (system and args.docker_power) or (not system and args.cpu):
        parser.error("Perfil incompatível com o escopo")
    os.umask(0o077)
    code = Path("/usr/local/lib/emeca-guardian") if system else Path.home()/".local/lib/emeca-guardian"
    base = Path("/etc") if system else Path.home()/".config"
    folder = base/NAME
    manager = base/"systemd"/("system" if system else "user")
    config = {"backup": not system, "docker_power": args.docker_power, "cpu": args.cpu,
              "ups": False, "recover": [], "tunnel_port": 20241}
    if args.recover:
        config["recover"] = (["systemd-networkd.service", "systemd-resolved.service",
                              "ssh.socket", "ssh.service", "cloudflared.service", "dhcp"]
                             if system else ["emeca-guardian-1", "emeca-web-1", "emeca-whatsapp-worker-1"])
    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for name, content in units(code, system):
            file = Path(tmp)/name
            file.write_text(content)
            files[name] = file
        subprocess.run(["systemd-analyze", *([] if system else ["--user"]),
                        "verify", "--man=no", *map(str, files.values())], check=True)
        if not args.apply:
            print("Unidades validadas", args.scope)
            return
        if any(p.exists() or p.is_symlink() for p in [code, folder, *(manager/n for n in files)]):
            raise SystemExit("Instalação existente. Nenhum arquivo substituído.")
        for directory in (code, folder, manager):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in FILES:
            shutil.copyfile(SOURCE/name, code/name)
        if not system:
            shutil.copyfile(SOURCE/"ops.py", code/"ops.py")
            (code/"ops.py").chmod(0o700)
        (folder/"options.json").write_text(json.dumps(config, indent=2)+"\n")
        for name, file in files.items():
            shutil.copyfile(file, manager/name)
            (manager/name).chmod(0o644)
        command(system, "daemon-reload")
        command(system, "enable", "--now", NAME+"-safety.timer", NAME+".timer")
        command(system, "start", NAME+".service")


if __name__ == "__main__":
    main()

