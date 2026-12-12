from .access_control import acessos_da_requisicao


def acessos_emeca(request):
    return {"acessos_emeca": acessos_da_requisicao(request)}
