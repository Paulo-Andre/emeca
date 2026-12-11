"""Administração de contas com reautenticação e preservação de registros."""
import time

from django import forms
from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import PasswordChangeView
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, Q
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters

from .access_control import GRUPO_ADMIN, GRUPO_GRANULAR, GRUPOS_EMECA, ROTULOS_PERFIS, atribuir_perfis, usuario_tem_modulo
from .models import ControleContaEMECA, PerfilAcessoEMECA
from .security_rate_limit import consumir_limite, limpar_limite

User = get_user_model()
PRIVILEGIADOS = {"administracao", "usuarios"}
PERFIS = {
    "administrador": ("Administrador", ["administracao"]),
    "secretaria": ("Secretaria", ["secretaria", "matriculas", "declaracoes", "historico"]),
    "professor": ("Professor", ["boletins"]),
    "atendimento": ("Atendimento", ["whatsapp"]),
    "site": ("Gestão do site", ["site"]),
}


class DadosConta(forms.ModelForm):
    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def clean_username(self):
        nome = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=nome).exclude(pk=self.instance.pk).exists():
            raise ValidationError("Este nome de usuário já está em uso.")
        if nome.casefold() in {"paulo", "secretaria"} and self.instance.username.casefold() != nome.casefold():
            raise ValidationError("Este nome de usuário é reservado.")
        return nome


class SenhaNova(forms.Form):
    password1 = forms.CharField(max_length=128, strip=False)
    password2 = forms.CharField(max_length=128, strip=False)
    exigir_troca = forms.BooleanField(required=False)


def modulos_conta(usuario):
    grupos = {grupo.name for grupo in usuario.groups.all()}
    if usuario.is_superuser or GRUPO_ADMIN in grupos:
        return {"administracao"}
    modulos = {chave for chave, nome in GRUPOS_EMECA.items() if nome in grupos}
    if "secretaria" in modulos and GRUPO_GRANULAR not in grupos:
        modulos.update(("matriculas", "declaracoes"))
    return modulos


def modulos_delegaveis(ator):
    if ator.is_superuser:
        return set(GRUPOS_EMECA)
    if usuario_tem_modulo(ator, "administracao"):
        return set(GRUPOS_EMECA) - PRIVILEGIADOS
    return modulos_conta(ator) - PRIVILEGIADOS


def pode_alterar(ator, alvo, *, delegaveis=None, modulos=None):
    if (alvo.pk == ator.pk or alvo.is_superuser or alvo.username.casefold() == "paulo"):
        return False
    if ator.is_superuser:
        return True
    if alvo.is_staff or alvo.user_permissions.exists():
        return False
    grupos_privilegiados = getattr(alvo, "tem_permissoes_de_grupo", None)
    if grupos_privilegiados is None:
        grupos_privilegiados = alvo.groups.filter(permissions__isnull=False).exists()
    return not grupos_privilegiados and (
        (modulos_conta(alvo) if modulos is None else modulos)
        <= (modulos_delegaveis(ator) if delegaveis is None else delegaveis)
    )


def conta_protegida(alvo):
    return alvo.username.casefold() in {"paulo", "secretaria"} or alvo.is_superuser


def auditar(ator, alvo, acao, codigo=CHANGE):
    LogEntry.objects.create(
        user=ator, content_type=ContentType.objects.get_for_model(alvo),
        object_id=str(alvo.pk), object_repr=str(alvo)[:200],
        action_flag=codigo, change_message=acao,
    )


def aplicar_senha(request, alvo):
    form = SenhaNova(request.POST)
    if not form.is_valid():
        raise ValidationError("Informe a nova senha e confirme a digitação.")
    senha = form.cleaned_data["password1"]
    if senha != form.cleaned_data["password2"]:
        raise ValidationError("As senhas devem ser iguais.")
    validate_password(senha, user=alvo)
    alvo.set_password(senha)


def opcoes_perfil():
    opcoes = {chave: {"nome": nome, "modulos": modulos} for chave, (nome, modulos) in PERFIS.items()}
    for perfil in PerfilAcessoEMECA.objects.all():
        opcoes[f"p:{perfil.pk}"] = {"nome": perfil.nome, "modulos": perfil.modulos}
    return opcoes


def selecao_modulos(request, ator):
    modulos = set(request.POST.getlist("perfis"))
    if not modulos <= modulos_delegaveis(ator):
        raise ValidationError("A seleção contém módulos que você não pode delegar.")
    return modulos


def tem_registros_vinculados(usuario):
    for relacao in usuario._meta.related_objects:
        if relacao.related_model is ControleContaEMECA or relacao.many_to_many:
            continue
        try:
            dado = getattr(usuario, relacao.get_accessor_name())
        except ObjectDoesNotExist:
            continue
        if relacao.one_to_one or dado.exists():
            return True
    return False


REAUTENTICACAO_SEGUNDOS = 300
CHAVE_REAUTENTICACAO = "emeca_reautenticacao_usuarios"


def reautenticacao_ate(request, ator):
    registro = request.session.get(CHAVE_REAUTENTICACAO)
    if isinstance(registro, dict) and registro.get("ator") == ator.pk:
        validade = registro.get("ate", 0)
        if isinstance(validade, int) and validade > time.time():
            return validade
    return 0


def exigir_reautenticacao(request, ator):
    if reautenticacao_ate(request, ator):
        return
    permitido, _ = consumir_limite("gerenciar_contas", ator.pk, 8, 300)
    if not permitido:
        raise ValidationError("Aguarde alguns minutos antes de tentar confirmar novamente.")
    senha = request.POST.get("senha_admin", "")
    if not senha or len(senha) > 128 or not ator.check_password(senha):
        raise ValidationError("Confirme sua senha atual para concluir esta operação crítica.")
    limpar_limite("gerenciar_contas", ator.pk)
    request.session[CHAVE_REAUTENTICACAO] = {
        "ator": ator.pk, "ate": int(time.time()) + REAUTENTICACAO_SEGUNDOS,
    }


def executar(request, ator, acao):
    if acao == "perfil":
        nome = " ".join(request.POST.get("nome_perfil", "").split())
        if not 2 <= len(nome) <= 60 or PerfilAcessoEMECA.objects.filter(nome__iexact=nome).exists():
            raise ValidationError("Informe um nome de perfil único de 2 a 60 caracteres.")
        modulos = selecao_modulos(request, ator)
        if PRIVILEGIADOS & modulos:
            exigir_reautenticacao(request, ator)
        perfil = PerfilAcessoEMECA.objects.create(nome=nome, modulos=sorted(modulos))
        auditar(ator, perfil, "Criou perfil reutilizável", ADDITION)
        return
    if acao not in {"novo", "editar", "senha", "estado", "excluir"}:
        raise ValidationError("Escolha uma ação válida.")
    novo = acao == "novo"
    alvo = User() if novo else get_object_or_404(User.objects.select_for_update(), pk=request.POST.get("usuario_id"))
    if not novo and not pode_alterar(ator, alvo):
        raise ValidationError("Esta conta está protegida ou fora das suas permissões.")
    if acao in {"estado", "excluir"} and conta_protegida(alvo):
        raise ValidationError("Esta conta deve permanecer ativa e preservada.")
    if acao != "editar":
        exigir_reautenticacao(request, ator)
    if acao == "excluir":
        if request.POST.get("confirmar") != alvo.username or alvo.is_active:
            raise ValidationError("Desative a conta e confirme seu nome de usuário antes de excluir.")
        if tem_registros_vinculados(alvo):
            raise ValidationError("A conta possui registros associados. Mantenha a conta desativada para preservá-los.")
        auditar(ator, alvo, "Excluiu conta sem registros associados", DELETION)
        alvo.delete()
        return
    if acao == "estado":
        ativo = request.POST.get("ativo") == "1"
        alvo.is_active = ativo
        alvo.save(update_fields=["is_active"])
        auditar(ator, alvo, "Ativou conta" if ativo else "Desativou conta")
        return
    if acao in {"novo", "editar"}:
        nome_original = alvo.username
        form = DadosConta(request.POST, instance=alvo)
        if not form.is_valid():
            raise ValidationError([erro for erros in form.errors.values() for erro in erros])
        alvo = form.save(commit=False)
        if nome_original.casefold() == "secretaria" and alvo.username != nome_original:
            raise ValidationError("Preserve o nome de usuário da conta secretaria.")
        modulos = selecao_modulos(request, ator)
        if acao == "editar" and (PRIVILEGIADOS & (modulos - modulos_conta(alvo))):
            exigir_reautenticacao(request, ator)
        chave_perfil = request.POST.get("perfil", "")
        perfil = opcoes_perfil().get(chave_perfil)
    if acao in {"novo", "senha"}:
        aplicar_senha(request, alvo)
    alvo.save()
    controle, _ = ControleContaEMECA.objects.get_or_create(usuario=alvo)
    if acao in {"novo", "editar"}:
        atribuir_perfis(alvo, modulos)
        controle.perfil = chave_perfil if perfil and modulos == set(perfil["modulos"]) else ""
    if acao in {"novo", "senha"}:
        controle.exigir_troca_senha = request.POST.get("exigir_troca") == "1"
    controle.save()
    auditar(ator, alvo, {
        "novo": "Criou conta", "editar": "Atualizou dados e módulos", "senha": "Redefiniu a senha",
    }[acao], ADDITION if novo else CHANGE)


@sensitive_post_parameters("senha_admin", "password1", "password2", "password")
@never_cache
def gerenciar_acessos(request):
    if not usuario_tem_modulo(request.user, "usuarios"):
        return HttpResponseForbidden("Acesso negado.")
    if request.method == "POST":
        ator = request.user
        try:
            with transaction.atomic():
                executar(request, ator, request.POST.get("acao", ""))
        except ValidationError as erro:
            messages.error(request, " ".join(erro.messages))
        except IntegrityError:
            messages.error(request, "A alteração conflitou com outro registro. Atualize a lista e tente novamente.")
        else:
            messages.success(request, "Alteração administrativa registrada.")
        return redirect("gerenciar_acessos")
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET", "POST"])

    filtros = {nome: request.GET.get(nome, "").strip()[:150] for nome in ("q", "perfil", "modulo", "situacao")}
    base = User.objects.all()
    permissoes_de_grupo = User.groups.through.objects.filter(
        user_id=OuterRef("pk"), group__permissions__isnull=False,
    )
    busca = (base.annotate(tem_permissoes_de_grupo=Exists(permissoes_de_grupo))
             .prefetch_related("groups", "user_permissions")
             .select_related("controle_conta_emeca").order_by("username"))
    if filtros["q"]:
        q = filtros["q"]
        busca = busca.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(email__icontains=q))
    if filtros["situacao"] in {"ativos", "inativos"}:
        busca = busca.filter(is_active=filtros["situacao"] == "ativos")
    opcoes = opcoes_perfil()
    itens = []
    for usuario in busca:
        modulos = modulos_conta(usuario)
        controle = getattr(usuario, "controle_conta_emeca", None)
        perfil = controle.perfil if controle else ""
        if modulos == {"administracao"}:
            perfil = "administrador"
        if filtros["perfil"] and filtros["perfil"] != (perfil or "personalizado"):
            continue
        if filtros["modulo"] and filtros["modulo"] not in modulos and "administracao" not in modulos:
            continue
        itens.append((usuario, modulos, perfil))
    pagina = Paginator(itens, 30).get_page(request.GET.get("pagina"))
    query = request.GET.copy()
    query.pop("pagina", None)
    total = base.count()
    ativos = base.filter(is_active=True).count()
    delegaveis = modulos_delegaveis(request.user)
    pagina.object_list = [
        {
            "usuario": usuario, "modulos": modulos, "perfil": opcoes.get(perfil, {}).get("nome", "Personalizado"),
            "edita": pode_alterar(request.user, usuario, delegaveis=delegaveis, modulos=modulos),
            "protege": conta_protegida(usuario),
            "dados": {"id": usuario.pk, "username": usuario.username, "first_name": usuario.first_name,
                      "last_name": usuario.last_name, "email": usuario.email, "perfil": perfil, "modulos": sorted(modulos)},
        }
        for usuario, modulos, perfil in pagina
    ]
    return render(request, "registration/user_access.html", {
        "usuarios_acesso": pagina, "query": query.urlencode(), "filtros": filtros, "opcoes_perfil": opcoes,
        "modulos_editaveis": [(chave, rotulo) for chave, rotulo in ROTULOS_PERFIS if chave in delegaveis],
        "modulos": ROTULOS_PERFIS, "total": total, "ativos": ativos, "inativos": total - ativos,
        "administradores": base.filter(Q(is_superuser=True) | Q(groups__name=GRUPO_ADMIN)).distinct().count(),
        "abrir_novo": request.GET.get("novo") == "1",
        "reautenticacao_ate": reautenticacao_ate(request, request.user),
    })


class TrocaSenhaObrigatoria(PasswordChangeView):
    template_name = "registration/troca_senha_emeca.html"
    success_url = reverse_lazy("entrada")

    @transaction.atomic
    def form_valid(self, form):
        response = super().form_valid(form)
        ControleContaEMECA.objects.filter(usuario=self.request.user).update(exigir_troca_senha=False)
        return response


def cadastro_conta(request):
    if not usuario_tem_modulo(request.user, "usuarios"):
        return HttpResponseForbidden("Acesso negado.")
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    return redirect(reverse("gerenciar_acessos") + "?novo=1")
