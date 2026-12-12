from django.contrib.auth.models import Group

GRUPO_ADMIN = "EMECA - Administração"
GRUPO_SECRETARIA = "EMECA - Secretaria"
GRUPO_HISTORICO = "EMECA - Histórico"
GRUPO_BOLETINS = "EMECA - Boletins"
GRUPO_SITE = "EMECA - Site"
GRUPO_WHATSAPP = "EMECA - WhatsApp"
GRUPO_GRANULAR = "EMECA - Módulos configurados"

GRUPOS_EMECA = {
    "administracao": GRUPO_ADMIN,
    "secretaria": GRUPO_SECRETARIA,
    "matriculas": "EMECA - Matrículas",
    "declaracoes": "EMECA - Declarações",
    "usuarios": "EMECA - Gerenciamento de usuários",
    "historico": GRUPO_HISTORICO,
    "boletins": GRUPO_BOLETINS,
    "site": GRUPO_SITE,
    "whatsapp": GRUPO_WHATSAPP,
}

ROTULOS_PERFIS = [
    ("secretaria", "Secretaria"),
    ("matriculas", "Matrículas"),
    ("declaracoes", "Declarações"),
    ("historico", "Histórico Escolar"),
    ("boletins", "Boletins"),
    ("site", "Gestão do Site"),
    ("whatsapp", "WhatsApp"),
    ("usuarios", "Gerenciamento de usuários"),
    ("administracao", "Administração completa"),
]


def nomes_grupos_usuario(user):
    if not getattr(user, "is_authenticated", False):
        return set()
    if user.is_superuser:
        return {GRUPO_ADMIN}
    return set(user.groups.filter(name__in=[*GRUPOS_EMECA.values(), GRUPO_GRANULAR]).values_list("name", flat=True))


def usuario_tem_modulo(user, modulo, *, strict=True):
    return _permitido(user, modulo, nomes_grupos_usuario(user), strict)


def acessos_da_requisicao(request):
    # O mapa só vive durante esta requisição, nunca na sessão ou no cache compartilhado.
    from django.conf import settings
    user = getattr(request, "user", None)
    if not hasattr(request, "_acessos_emeca"):
        grupos = nomes_grupos_usuario(user)
        strict = getattr(settings, "EMECA_RBAC_STRICT", True)
        request._acessos_emeca = {
            chave: _permitido(user, chave, grupos, strict) for chave in GRUPOS_EMECA
        }
    return request._acessos_emeca


def _permitido(user, modulo, grupos, strict):
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser:
        return True

    if GRUPO_ADMIN in grupos:
        return True

    grupo_esperado = GRUPOS_EMECA.get(modulo)
    if grupo_esperado and grupo_esperado in grupos:
        return True
    if modulo in {"matriculas", "declaracoes"} and GRUPO_SECRETARIA in grupos and GRUPO_GRANULAR not in grupos:
        return True

    # Compatibilidade de transição. Em produção o padrão é strict=True;
    # a migração inclui todos os usuários existentes no grupo Administração.
    if not strict and not grupos:
        return True
    return False


def atribuir_perfis(user, perfis):
    selecionados = set(perfis or [])
    grupos = Group.objects.filter(name__in=GRUPOS_EMECA.values())
    user.groups.remove(*grupos)

    nomes = [GRUPOS_EMECA[chave] for chave in selecionados if chave in GRUPOS_EMECA]
    if "administracao" in selecionados:
        nomes = [GRUPO_ADMIN]
    novos = [Group.objects.get_or_create(name=nome)[0] for nome in [*nomes, GRUPO_GRANULAR]]
    user.groups.add(*novos)
