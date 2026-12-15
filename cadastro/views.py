import json
import logging
from sqlite3 import SQLITE_BUSY, SQLITE_LOCKED
from uuid import UUID
from django.core.exceptions import ValidationError
from django.db import OperationalError, transaction
from django.utils.crypto import constant_time_compare, salted_hmac
from django.http import JsonResponse, FileResponse, HttpResponseNotFound
from django.views.decorators.csrf import ensure_csrf_cookie
from .models import ProtocoloMatricula, matricula
from .validacao import cpf_digitado

logger = logging.getLogger(__name__)
from django.conf import settings
from pathlib import Path
from site_publico.services import pagina_publica_required


@pagina_publica_required("matricula")
def cadastrar(request):
    if request.method == 'POST':
        if request.content_type != "application/json":
            return JsonResponse(
                {"status": "erro", "mensagem": "Conteúdo deve ser JSON."},
                status=415,
            )

        tamanho = request.META.get("CONTENT_LENGTH")
        if tamanho and int(tamanho) > 256 * 1024:
            return JsonResponse(
                {"status": "erro", "mensagem": "Dados enviados excedem o limite permitido."},
                status=413,
            )

        chave_bruta = request.headers.get("Idempotency-Key")
        try:
            chave = UUID(chave_bruta) if chave_bruta else None
        except ValueError:
            return JsonResponse({"status": "erro", "mensagem": "Protocolo de envio inválido."}, status=400)

        try:
            dados = json.loads(request.body.decode("utf-8"))
            if not isinstance(dados, dict):
                return JsonResponse(
                    {"status": "erro", "mensagem": "Formato de dados inválido."},
                    status=400,
                )

            if any(valor is not None and not isinstance(valor, str) for valor in dados.values()):
                return JsonResponse(
                    {"status": "erro", "mensagem": "Os campos da matrícula devem ser preenchidos como texto."},
                    status=400,
                )
            dados = {campo: valor or "" for campo, valor in dados.items()}
            nome_aluno = dados.get("nomeDoAluno", "").strip()
            if not nome_aluno:
                return JsonResponse(
                    {"status": "erro", "mensagem": "Informe o nome do aluno."},
                    status=400,
                )
            

            # Os registros antigos já trazem o número no campo rua.
            endereco = ", ".join(parte for campo in ("rua", "numero", "complemento")
                                 if (parte := dados.get(campo, "").strip()))
            nova_matricula = matricula(

                # ================= ALUNO =================
                nomeDoAluno=nome_aluno.upper(),
                nacionaliadeAluno=dados.get('nacionalidadeAluno', '').strip().upper(),
                natularidadeAluno=dados.get('naturalidadeAluno', '').strip().upper(),
                ufAluno=dados.get('ufAluno', '').strip().upper(),
                dataNascimentoAluno=dados.get('dataNascimentoAluno') or None,
                sexoDoAluno=dados.get('sexoDoAluno', '').strip().upper(),
                racaCorDoAluno=dados.get('racaCorDoAluno', '').upper(),
                cartaoSusDoAluno=dados.get('cartaoSusDoAluno'),
                cpfDoAluno=dados.get('cpfDoAluno'),
                rgAluno=dados.get('rgAluno'),
                orgaoEmissorAluno=dados.get('orgaoEmissorAluno', '').strip().upper(),
                dataExpedicaoAluno=dados.get('dataExpedicaoAluno') or None,
                numeroNisAluno=dados.get('numeroNisAluno'),

                cepAluno=dados.get('cepAluno'),

                laudoAluno=dados.get('possuiLaudoAluno', '').upper(),
                recebeBeneficioAluno=dados.get('recebeBeneficioAluno', '').upper(),
                alergiaAluno=dados.get('alergiaAluno', '').upper(),
                temIrmaosEscola=dados.get('temIrmaosEscola', '').upper(),
                nomeIrmao=dados.get('nomeIrmao', '').strip().upper(),

                descricaoLaudo=dados.get('descricaoLaudo', '').strip().upper(),
                descricaoBeneficio=dados.get('descricaoBeneficio', '').strip().upper(),
                descricaoAlergia=dados.get('descricaoAlergia', '').strip().upper(),
                escolaAnteriorAluno=dados.get('escolaAnteriorAluno', '').strip().upper(),

                # ================= PAI =================
                nomePai=dados.get('nomePai', '').strip().upper(),
                nacionalidadePai=dados.get('nacionalidadePai', '').strip().upper(),
                natularidadePai=dados.get('naturalidadePai', '').strip().upper(),
                ufPai=dados.get('ufPai', '').strip().upper(),
                dataDeNascimentoPai=dados.get('dataDeNascimentoPai') or None,
                cpfPai=dados.get('cpfPai'),
                rgPai=dados.get('rgPai'),
                orgaoEmissorPai=dados.get('orgaoEmissorPai', '').strip().upper(),
                dataExpedicaoPai=dados.get('dataExpedicaoPai') or None,
                profissaoPai=dados.get('profissaoPai', '').strip().upper(),
                telefonePai=dados.get('telefonePai'),
                whatsappPai=dados.get('whatsappPai'),

                # ================= MÃE =================
                nomeMae=dados.get('nomeMae', '').strip().upper(),
                nacionalidadeMae=dados.get('nacionalidadeMae', '').strip().upper(),
                natularidadeMae=dados.get('naturalidadeMae', '').strip().upper(),
                ufMae=dados.get('ufMae', '').strip().upper(),
                dataDeNascimentoMae=dados.get('dataDeNascimentoMae') or None,
                cpfMae=dados.get('cpfMae'),
                rgMae=dados.get('rgMae'),
                orgaoEmissorMae=dados.get('orgaoEmissorMae', '').strip().upper(),
                dataExpedicaoMae=dados.get('dataExpedicaoMae') or None,
                profissaoMae=dados.get('profissaoMae', '').strip().upper(),
                telefoneMae=dados.get('telefoneMae'),
                whatsappMae=dados.get('whatsappMae'),

                # ================= RESPONSÁVEL =================
                tipoResponsavel=dados.get('tipoResponsavel', '').upper(),
                nomeResponsavel=dados.get('nomeResponsavel', '').strip().upper(),
                parentesco=dados.get('parentesco', '').strip().upper(),
                cpfResponsavel=dados.get('cpfResponsavel'),
                rgResponsavel=dados.get('rgResponsavel'),
                orgaoEmissorResponsavel=dados.get('orgaoEmissorResponsavel', '').strip().upper(),
                dataExpedicaoResponsavel=dados.get('dataExpedicaoResponsavel') or None,
                profissaoResponsavel=dados.get('profissaoResponsavel', '').strip().upper(),
                telefoneResponsavel=dados.get('telefoneResponsavel'),
                whatsappResponsavel=dados.get('whatsappResponsavel'),

                # ================= ENDEREÇO =================
                rua=endereco.upper(),
                bairro=dados.get('bairro', '').strip().upper(),
                cidade=dados.get('cidade', '').strip().upper(),
                estado=dados.get('estado', '').strip().upper(),
                cep=dados.get('cep'),
                situacaoCasa=dados.get('situacaoCasa', '').upper(),
                estadoCivilPais=dados.get('estadoCivilPais', '').upper(),

                # ================= EMERGÊNCIA =================
                nomeEmergencia1=dados.get('nomeEmergencia1', '').strip().upper(),
                telefoneEmergencia1=dados.get('telefoneEmergencia1'),
                nomeEmergencia2=dados.get('nomeEmergencia2', '').strip().upper(),
                telefoneEmergencia2=dados.get('telefoneEmergencia2'),
                nomeEmergencia3=dados.get('nomeEmergencia3', '').strip().upper(),
                telefoneEmergencia3=dados.get('telefoneEmergencia3'),

                # ================= HISTÓRICO =================
                problemaSaude=dados.get('problemaSaude', '').upper(),
                problemaSaudeQual=dados.get('problemaSaudeQual', '').strip().upper(),
                tratamentoSaude=dados.get('tratamentoSaude', '').upper(),
                tratamentoSaudeQual=dados.get('tratamentoSaudeQual', '').strip().upper(),
                necessidadeEspecial=dados.get('necessidadeEspecial', '').upper(),
                necessidadeEspecialQual=dados.get('necessidadeEspecialQual', '').strip().upper(),
                medicamento=dados.get('medicamento', '').upper(),
                medicamentoQual=dados.get('medicamentoQual', '').strip().upper(),
                internado=dados.get('internado', '').upper(),
                internadoMotivo=dados.get('internadoMotivo', '').strip().upper(),
                atendimentoEspecializado=dados.get('atendimentoEspecializado', '').upper(),
                atendimentoEspecializadoMotivo=dados.get('atendimentoEspecializadoMotivo', '').strip().upper(),
                salaRecurso=dados.get('salaRecurso', '').upper(),
                salaRecursoMotivo=dados.get('salaRecursoMotivo', '').strip().upper(),
                tipoDeParto=dados.get('tipoDeParto', '').strip().upper(),
                gestacao=dados.get('gestacao', '').upper(),
                gestacaoMotivo=dados.get('gestacaoMotivo', '').strip().upper(),
                cras=dados.get('cras', '').upper(),
                crasMotivo=dados.get('crasMotivo', '').strip().upper(),
                visitaSocial=dados.get('visitaSocial', '').upper(),
                visitaSocialMotivo=dados.get('visitaSocialMotivo', '').strip().upper(),
                conselhoTutelar=dados.get('conselhoTutelar', '').upper(),
                conselhoTutelarMotivo=dados.get('conselhoTutelarMotivo', '').strip().upper(),
                atendimentoDomiciliar=dados.get('atendimentoDomiciliar', '').upper(),
                atendimentoDomiciliarMotivo=dados.get('atendimentoDomiciliarMotivo', '').strip().upper(),
                trasporteEscolar=dados.get('transporteEscolar', '').upper(),
                trasporteEscolarMotivo=dados.get('transporteEscolarMotivo', '').strip().upper(),
            )
            for nome in ("cpfDoAluno", "cpfPai", "cpfMae", "cpfResponsavel"):
                cpf = (getattr(nova_matricula, nome) or "").strip()
                if cpf and not cpf_digitado(cpf):
                    raise ValidationError({nome: ["CPF inválido."]})
            nova_matricula.full_clean()

            with transaction.atomic():
                if chave is not None:
                    assinatura = salted_hmac(
                        "cadastro.protocolo_matricula",
                        json.dumps(dados, sort_keys=True, ensure_ascii=False),
                        algorithm="sha256",
                    ).hexdigest()
                    protocolo, criado = ProtocoloMatricula.objects.get_or_create(
                        chave=chave, defaults={"resumo": assinatura},
                    )
                    if not criado:
                        if not constant_time_compare(assinatura, protocolo.resumo):
                            return JsonResponse({
                                "status": "erro",
                                "mensagem": "Este protocolo já foi usado com dados diferentes.",
                            }, status=409)
                        return JsonResponse({"status": "sucesso"}, status=201)
                nova_matricula.save()

            return JsonResponse({"status": "sucesso"}, status=201)

        except (json.JSONDecodeError, UnicodeDecodeError):
            return JsonResponse(
                {"status": "erro", "mensagem": "JSON inválido."},
                status=400,
            )
        except ValidationError as erro:
            campos = [
                matricula._meta.get_field(nome).verbose_name
                for nome in getattr(erro, "message_dict", {}) if nome != "__all__"
            ]
            mensagem = "Revise os campos destacados na ficha."
            if campos:
                mensagem = "Revise os campos: " + ", ".join(map(str, campos)) + "."
            return JsonResponse({"status": "erro", "mensagem": mensagem}, status=400)
        except OperationalError as erro:
            codigo = getattr(erro.__cause__, "sqlite_errorcode", 0)
            if (codigo & 255) not in (SQLITE_BUSY, SQLITE_LOCKED):
                raise
            logger.warning("Banco ocupado no envio da matrícula. Código SQLite %s.", codigo)
            return JsonResponse({
                "status": "erro", "mensagem": "Envio temporariamente indisponível. Tente novamente.",
            }, status=503, headers={"Retry-After": "2"})

    return JsonResponse({"status": "erro"}, status=405)



@ensure_csrf_cookie
@pagina_publica_required("matricula")
def matricula_publica(request):
    """Entrega o frontend público de matrícula incorporado ao mesmo site."""
    index_path = Path(settings.BASE_DIR) / "frontend_publico" / "dist" / "index.html"
    if not index_path.exists():
        return HttpResponseNotFound(
            "Frontend público ainda não foi compilado. Execute: "
            "cd frontend_publico && npm ci && npm run build"
        )
    return FileResponse(index_path.open("rb"), content_type="text/html; charset=utf-8")
