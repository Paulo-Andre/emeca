"""Pedidos temporários de energia. Nenhuma entrada é executada como comando."""
import os
from pathlib import Path
import stat
import sys

MODES = ("AUTO", "RESTORE", "ECO", "BALANCED", "PERFORMANCE")
LOCKS = Path("/run/lock")
TTL = 180


def path(folder, uid, mode):
    return folder/f"emeca-energy-{uid}-{mode}"


def request(mode, folder=LOCKS):
    uid = os.getuid()
    if mode not in MODES or not uid or os.geteuid() != uid:
        raise ValueError("somente perfil válido e usuário comum")
    marker = path(folder, uid, mode)
    fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        meta = os.fstat(fd)
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != uid or meta.st_nlink != 1
                or meta.st_size or stat.S_IMODE(meta.st_mode) != 0o600):
            raise PermissionError("marcador inválido")
        os.utime(fd, None)
    finally:
        os.close(fd)


def read(uid, now, folder=LOCKS):
    if type(uid) is not int or uid <= 0:
        return None
    recent = []
    for mode in MODES:
        try:
            meta = path(folder, uid, mode).lstat()
        except OSError:
            continue
        if (stat.S_ISREG(meta.st_mode) and meta.st_uid == uid and meta.st_nlink == 1
                and meta.st_size == 0 and stat.S_IMODE(meta.st_mode) == 0o600
                and 0 <= now-meta.st_ctime < TTL):
            recent.append((meta.st_ctime_ns, mode))
    if not recent:
        return None
    recent.sort(reverse=True)
    if len(recent) > 1 and recent[0][0] == recent[1][0]:
        return None
    return recent[0][1]


def limit(mode, requested, temperature, battery):
    if mode == "RESTORE" or requested == "RESTORE" or temperature is None or temperature >= 80:
        return "RESTORE"
    if battery or temperature >= 70:
        return "ECO"
    return requested if requested in MODES[2:] else mode


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1].upper() not in MODES:
        raise SystemExit("Uso: delegate.py AUTO|RESTORE|ECO|BALANCED|PERFORMANCE")
    request(sys.argv[1].upper())
    print("Pedido criado por até 180 s. Confira a aplicação após o próximo ciclo.")

