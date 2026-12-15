"""Proteção do próximo boot, sem chamar reboot ou modificar grub.cfg."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

import energy

BOOT = Path("/boot")
PROOF = Path("/var/lib/emeca-guardian/known-good.json")


def entry(cfg, release):
    # Aceita apenas o submenu padrão do Ubuntu e entrada normal inequívoca.
    prefix = "gnulinux-"+release+"-advanced-"
    matches = re.findall(r"(?m)^\s*menuentry .*?'("+re.escape(prefix)+r"[\w-]+)' \{", cfg)
    if len(matches) != 1:
        raise ValueError("kernel sem entrada única")
    token = matches[0]
    parent = "gnulinux-advanced-"+token[len(prefix):]
    before, after = cfg.split("'"+token+"'", 1)
    if len(re.findall(r"(?m)^submenu .+?'"+re.escape(parent)+r"' \{", before)) != 1:
        raise ValueError("submenu divergente")
    block = re.split(r"(?m)^\s*\}", after, maxsplit=1)[0]
    for command, filename in (("linux", "vmlinuz-"), ("initrd", "initrd.img-")):
        if not re.search(r"(?m)^\s*"+command+r"\s+/(?:boot/)?"+re.escape(filename+release)+r"(?=\s|$)", block):
            raise ValueError("par incompleto")
    return parent+">"+token


def fingerprint(release):
    proof = {"kernel": release}
    for name in ("vmlinuz-", "initrd.img-"):
        path = BOOT/(name+release)
        if not path.is_file() or path.is_symlink() or path.stat().st_size < 1024**2:
            raise ValueError("imagem inválida")
        with path.open("rb") as stream:
            proof[name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return proof


def command(*args):
    return subprocess.check_output(args, text=True, timeout=45).strip()


def protect(record=False, arm=False):
    if os.geteuid() != 0 or (record and arm):
        raise PermissionError
    cfg = BOOT/"grub/grub.cfg"
    command("grub-script-check", str(cfg))
    release = os.uname().release
    selected = entry(cfg.read_text(), release)
    if command("findmnt", "-n", "-o", "FSTYPE", "-M", "/boot") != "ext4":
        raise ValueError("boot não suportado")
    if record:
        if command("systemctl", "is-system-running") != "running" or not Path("/lib/modules", release).is_dir():
            raise ValueError("boot não validado")
        if PROOF.exists():
            raise FileExistsError("referência já gravada")
        energy.store(PROOF, fingerprint(release))
        return "referência gravada"
    if energy.read(PROOF, {}) != fingerprint(release):
        raise ValueError("referência divergente")
    env = command("grub-editenv", "-", "list")
    if re.search(r"(?m)^(next_entry|prev_entry|initrdfail|recordfail)=.+", env):
        raise ValueError("outra seleção ou falha já registrada")
    if arm:
        command("grub-reboot", selected)
        if "next_entry="+selected not in command("grub-editenv", "-", "list").splitlines():
            raise RuntimeError("seleção não confirmada")
        return "kernel validado selecionado apenas para o próximo boot"
    return "candidato validado, sem mudança"


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] not in (["check"], ["record"], ["arm-once"]):
        raise SystemExit("Escolha check, record ou arm-once")
    print(protect(sys.argv[1] == "record", sys.argv[1] == "arm-once"))

