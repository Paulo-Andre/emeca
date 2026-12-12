"""Resumo da Secretaria. Nenhuma chamada externa ou mudança de estado de leitura."""
from django.db.models import Count, Max, Q, Sum
from django.urls import reverse
from django.utils import timezone

from cadastro.models import matricula
from historico.integridade import consultas_integridade
from historico.models import Aluno, ConfiguracaoAno, RegistroAcademico
from site_publico.models import BoletimAluno, PeriodoBoletim
from .models import LeituraChatWhatsApp, declaracao
from .sessao_whatsapp import sessao_atual_id


def dados_painel(usuario, acessos):
    hoje = timezone.localdate()
    indicadores, pendencias, recentes = [], [], []
    ano_letivo = nao_lidas = rascunhos = None

    def indicador(nome, icone, rota, valor, detalhe):
        indicadores.append({
            "nome": nome, "icone": icone, "url": reverse(rota), "valor": valor, "detalhe": detalhe,
        })

    for modulo, modelo, nome, icone, rota, detalhe, evento in (
        ("matriculas", matricula, "Matrículas", "users-round", "dashboard", "Fichas cadastradas", "Matrícula cadastrada"),
        ("declaracoes", declaracao, "Declarações", "file-text", "telaDeclaracao", "Cadastros disponíveis", "Cadastro para declaração"),
    ):
        if acessos[modulo]:
            dados = modelo.objects.aggregate(total=Count("pk"), ultima=Max("criado_em"))
            indicador(nome, icone, rota, dados["total"], detalhe)
            if dados["ultima"]:
                recentes.append((dados["ultima"], evento, reverse(rota), icone))

    if acessos["historico"]:
        if (ConfiguracaoAno.objects.filter(ano=hoje.year).exists()
                or RegistroAcademico.objects.filter(ano=hoje.year).exists()):
            ano_letivo = hoje.year
        indicador("Histórico Escolar", "graduation-cap", "historico:inicio", Aluno.objects.count(), "Alunos cadastrados")
        consultas = consultas_integridade({})
        for tipo, nome in (
            ("incompletos", "Cadastros incompletos"), ("sem_notas", "Anos sem notas"),
            ("sem_matriz", "Sem matriz curricular"), ("duplicados", "Nomes duplicados"),
            ("invalidos", "Nomes inválidos"),
        ):
            pendencias.append((nome, consultas[tipo].count(), reverse("historico:integridade_dados") + "?tipo=" + tipo))

    if acessos["boletins"]:
        dados = BoletimAluno.objects.aggregate(total=Count("pk"), pendentes=Count("pk", filter=Q(periodo__publicado=False)))
        rascunhos = dados["pendentes"]
        indicador("Boletins", "notebook-tabs", "site_publico:gestao_boletins", dados["total"], "Boletins individuais")
        periodo = PeriodoBoletim.objects.order_by("-atualizado_em", "-pk").first()
        if periodo:
            recentes.append((periodo.atualizado_em, "Período atualizado · " + periodo.turma,
                             reverse("site_publico:gestao_boletim_periodo", args=[periodo.pk]), "notebook-tabs"))
    if acessos["whatsapp"]:
        sessao = sessao_atual_id()
        if sessao:
            leituras = LeituraChatWhatsApp.objects.filter(usuario=usuario, sessao=sessao)
            nao_lidas = leituras.aggregate(total=Sum("nao_lidas"))["total"]

    return {
        "hoje": hoje, "ano_letivo": ano_letivo, "indicadores": indicadores, "pendencias": pendencias,
        "recentes": sorted(recentes, reverse=True), "rascunhos": rascunhos, "nao_lidas": nao_lidas,
        "nome_painel": usuario.first_name.strip() or usuario.get_username(),
    }
