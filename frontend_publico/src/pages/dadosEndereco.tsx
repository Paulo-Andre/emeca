import "../components/css/formulario.css";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import ProgressBar from "./progressBar";
import { getCookie } from "../components/services/api";
import type { SetDados } from "../components/useState_SalvandoDados/salvandoDadosUseState";
import { salvaDados } from "../components/useState_SalvandoDados/salvandoDadosUseState";

const campos = [
  ["rua", "Rua", 255],
  ["bairro", "Bairro", 100],
  ["cidade", "Cidade", 100],
  ["estado", "Estado", 50],
] as const;
type Campo = typeof campos[number][0];
type Props = {
  dado: SetDados;
  setDados: React.Dispatch<React.SetStateAction<SetDados>>;
  editados: React.RefObject<Set<string>>;
};

const indisponivel = "Consulta indisponível. Preencha o endereço manualmente.";
const invalido = "Informe os 8 dígitos do CEP.";

export default function DadosEndereco({ dado, setDados, editados }: Props) {
  const navigate = useNavigate();
  const [aviso, setAviso] = useState("");
  const consulta = useRef<AbortController | null>(null);
  useEffect(() => () => consulta.current?.abort(), []);

  async function buscar(cep: string) {
    const controle = new AbortController();
    consulta.current = controle;
    setAviso("Consultando CEP…");
    const prazo = window.setTimeout(() => {
      controle.abort();
      setAviso(indisponivel);
    }, 7000);
    controle.signal.addEventListener("abort", () => window.clearTimeout(prazo), { once: true });

    try {
      const resposta = await fetch("/matricula-online/cep/", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": getCookie("csrftoken") },
        body: JSON.stringify({ cep }),
        signal: controle.signal,
        redirect: "error",
      });
      if (controle.signal.aborted) return;
      if (resposta.status === 404) {
        setAviso("CEP não encontrado. Preencha o endereço manualmente.");
        return;
      }
      if (!resposta.ok) throw new Error();
      const endereco = await resposta.json();
      if (controle.signal.aborted) return;
      const preencher: Partial<Record<Campo, string>> = {};
      for (const [campo] of campos) {
        if (typeof endereco[campo] !== "string") throw new Error();
        if (!editados.current.has(campo)) preencher[campo] = endereco[campo];
      }
      setDados((anterior) => anterior.cep.replace("-", "") === cep
        ? { ...anterior, ...preencher } : anterior);
      setAviso("CEP localizado. Confira e complete o endereço.");
    } catch {
      if (!controle.signal.aborted) setAviso(indisponivel);
    } finally {
      window.clearTimeout(prazo);
    }
  }

  function alterarCep(valor: string) {
    consulta.current?.abort();
    const digitos = valor.trim().replace("-", "");
    const formatoValido = /^(?:[0-9]{0,8}|[0-9]{5}-[0-9]{0,3})$/.test(valor.trim());
    const cep = formatoValido ? digitos.replace(/^(\d{5})(\d+)/, "$1-$2") : valor;
    const limpar: Partial<Record<Campo, string>> = {};
    for (const [campo] of campos) {
      if (!editados.current.has(campo)) limpar[campo] = "";
    }
    setDados((anterior) => ({ ...anterior, ...limpar, cep }));
    setAviso(formatoValido ? "" : invalido);
    if (formatoValido && digitos.length === 8) void buscar(digitos);
  }

  function campoEndereco([campo, rotulo, limite]: typeof campos[number]) {
    return (
      <div className="field" key={campo}>
        <label htmlFor={campo}>{rotulo} *</label>
        <input id={campo} name={campo} value={dado[campo]} required maxLength={limite}
          onChange={(e) => {
            editados.current.add(campo);
            salvaDados(e, setDados);
          }} />
      </div>
    );
  }

  const tamanho = [dado.rua, dado.numero, dado.complemento]
    .map((parte) => parte.trim()).filter(Boolean).join(", ").toUpperCase().length;
  const longo = tamanho > 255;
  return (
    <div className="formulario-page">
      <div className="formulario-container">
        <header className="formulario-header">
          <div className="header-brand">
            <img src={import.meta.env.BASE_URL + "logo_escola.svg"} alt="Logo" className="header-logo" />
            <div className="header-text">
              <h1>Ficha de Matrícula</h1>
              <p>Endereço</p>
            </div>
          </div>
          <ProgressBar etapaAtual={5} />
        </header>

        <div className="form-card">
          <form className="endereco-matricula" onSubmit={(e) => {
            e.preventDefault();
            if (!longo) navigate("/HistoricoDaCrianca");
          }}>
            <div className="section-title">A. Endereço</div>
            <div className="form-grid">
              <div className="field">
                <label htmlFor="cep">CEP *</label>
                <input id="cep" name="cep" required inputMode="numeric" autoComplete="postal-code"
                  placeholder="00000-000" pattern="[0-9]{5}-[0-9]{3}" value={dado.cep}
                  aria-describedby="aviso-cep" aria-invalid={aviso === invalido}
                  onChange={(e) => alterarCep(e.target.value)}
                  onBlur={(e) => { if (!e.target.validity.valid) setAviso(invalido); }}
                  onInvalid={() => setAviso(invalido)} />
                <small id="aviso-cep" role="status">{aviso}</small>
              </div>
              {campoEndereco(campos[0])}
              <div className="field">
                <label htmlFor="numero">Número</label>
                <input id="numero" name="numero" value={dado.numero} maxLength={30}
                  onChange={(e) => salvaDados(e, setDados)} />
              </div>
              <div className="field">
                <label htmlFor="complemento">Complemento</label>
                <input id="complemento" name="complemento" value={dado.complemento} maxLength={150}
                  onChange={(e) => salvaDados(e, setDados)} />
              </div>
              {campos.slice(1).map(campoEndereco)}
              <div className="field">
                <label htmlFor="situacaoCasa">Situação da casa *</label>
                <select id="situacaoCasa" name="situacaoCasa" required value={dado.situacaoCasa}
                  onChange={(e) => salvaDados(e, setDados)}>
                  <option value="">Selecione</option>
                  <option value="PROPRIA">Própria</option>
                  <option value="ALUGADA">Alugada</option>
                  <option value="CEDIDA">Cedida</option>
                  <option value="OCUPACAO">Ocupação</option>
                  <option value="OUTRO">Outro</option>
                </select>
              </div>
            </div>
            {longo && <p role="alert">Rua, número e complemento juntos podem ter até 255 caracteres.</p>}
            <div className="form-actions">
              <button type="button" className="btn-next btn-back" onClick={() => navigate(-1)}>Voltar</button>
              <button type="submit" className="btn-next">Próximo</button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
