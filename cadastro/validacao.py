import re


def cpf_valido(digitos):
    if not re.fullmatch(r"[0-9]{11}", digitos) or len(set(digitos)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(digitos[i]) * (tamanho + 1 - i) for i in range(tamanho))
        resto = (soma * 10) % 11
        if (resto if resto < 10 else 0) != int(digitos[tamanho]):
            return False
    return True


def cpf_digitado(valor):
    """Aceita o CPF com ou sem a máscara usada nos formulários."""
    if not re.fullmatch(r"(?:[0-9]{11}|[0-9]{3}\.[0-9]{3}\.[0-9]{3}-[0-9]{2})", valor):
        return None
    digitos = valor.replace(".", "").replace("-", "")
    return digitos if cpf_valido(digitos) else None
