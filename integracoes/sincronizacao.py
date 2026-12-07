"""Motor de sincronização: executa um adaptador, guarda em staging e promove.

Uso pela linha de comando:
    python -m integracoes.sincronizar --fonte wega
    python -m integracoes.sincronizar --todas --modo completa
"""

import json
import shutil
import logging
import sqlite3
import tomllib
from pathlib import Path

from . import banco, execucao, renovacao
from .http import ClienteHTTP, ErroFonte
from .normalizacao import litragem, montadora_canonica, normalizar_codigo, normalizar_texto, periodo

LOG = logging.getLogger("integracoes")
CONFIG = Path(__file__).resolve().parents[1] / "data" / "sincronizacao.toml"
ORDEM = ["wega", "tecfil", "dyna", "dyna_pdf", "bosch"]
SALVAR_A_CADA = 25


def carregar_config(caminho=None):
    caminho = Path(caminho or CONFIG)
    if not caminho.is_file():
        return {"geral": {}, "fontes": {}}
    with caminho.open("rb") as arquivo:
        return tomllib.load(arquivo)


class Coleta:
    """Converte os dados do catálogo em registros do staging e mantém o checkpoint."""

    def __init__(self, con, execucao_id, fonte, checkpoint):
        self.con = con
        self.execucao_id = execucao_id
        self.fonte = fonte
        self.checkpoint = checkpoint
        self._token = checkpoint.get(execucao.TOKEN_POSSE)
        self.checkpoint.setdefault("feitos", [])
        self._feitos = set(self.checkpoint["feitos"])
        self.erros = []
        self._pendentes = 0

    def _iniciar_gravacao(self):
        if not self.con.in_transaction:
            self.con.execute("BEGIN IMMEDIATE")
        try:
            execucao.verificar_posse(self.con, self.execucao_id, self.fonte, self._token, ("executando",))
        except execucao.ExecucaoSubstituida:
            self.con.rollback()
            raise

    def _gravar(self, tipo, registro):
        registro = banco.normalizar_registro(tipo, {**registro, "fonte": self.fonte})
        self._iniciar_gravacao()
        self.con.execute("INSERT OR REPLACE INTO staging (execucao_id, tipo, chave, dados) VALUES (?, ?, ?, ?)",
                         (self.execucao_id, tipo, banco.chave_staging(tipo, registro),
                          json.dumps(registro, ensure_ascii=False)))

    def produto(self, *, codigo, categoria=None, descricao=None, linha=None, especificacoes=None, url=None):
        self._gravar("produto", dict(codigo=codigo, codigo_norm=normalizar_codigo(codigo),
                                     categoria=categoria, descricao=descricao, linha=linha,
                                     especificacoes=especificacoes, url=url))

    def chave_veiculo(self, identidade):
        """Monta a chave persistida a partir da identidade fornecida pelo catálogo."""
        if self.fonte == "wega":
            return "|".join(identidade)
        if self.fonte == "dyna":
            return f"dyna:{identidade}"
        if self.fonte == "dyna_pdf":
            marca, modelo, inicio, fim = identidade
            return f"dyna_pdf:{normalizar_texto(marca)}|{normalizar_texto(modelo)}|{inicio}|{fim}"
        if self.fonte == "historico":
            return "|".join(("hist", *identidade))
        return identidade

    def _chave_aplicacao(self, veiculo, tipo, posicao, codigo, codigo_norm, coluna_pdf):
        # Cada fonte mantém o formato de chave das aplicações já publicadas.
        if self.fonte == "wega":
            return f"{veiculo}|{tipo}|{codigo_norm}"
        if self.fonte == "bosch":
            return f"{veiculo}|{posicao}|{codigo}"
        if self.fonte == "dyna":
            return f"{veiculo.removeprefix('dyna:')}|{posicao}|{codigo_norm}"
        if self.fonte == "dyna_pdf":
            return f"{veiculo}|{posicao}|{coluna_pdf}|{codigo_norm}"
        return f"{veiculo}|{tipo}|{posicao}|{codigo_norm}"

    def periodo_pdf(self, montadora, modelo, inicio, fim, pagina):
        """Interpreta o período uma vez por linha do PDF e registra eventual erro de extração."""
        texto = f"{inicio} / {fim}"
        anos = periodo(texto)[:2]
        invalido = anos[0] is None and inicio not in ("-", "")
        if invalido:
            self.aviso(f"Período inválido no PDF: {montadora} {modelo} {texto} "
                       f"(página {pagina}); aplicação mantida como ano não informado")
        return texto, anos, invalido

    def aplicacao(self, *, montadora, modelo, tipo_peca, produto_codigo, identidade_veiculo=None,
                  veiculo_chave=None, chave=None, versao="", motor="", litragens=None, ano_texto="",
                  anos=None, ano_alternativo=None, transmissao="", categoria_veiculo="", posicao="",
                  detalhes=None, url=None, coluna_pdf=None):
        """Registra uma aplicação. Um par explícito em `anos` tem prioridade, mesmo se ambos forem nulos.

        Se o período em texto não tiver início, `ano_alternativo` fornece os anos do veículo.
        """
        if veiculo_chave is None and identidade_veiculo is not None:
            veiculo_chave = self.chave_veiculo(identidade_veiculo)
        codigo_norm = normalizar_codigo(produto_codigo)
        if chave is None and veiculo_chave not in (None, ""):
            chave = self._chave_aplicacao(veiculo_chave, tipo_peca, posicao, produto_codigo, codigo_norm, coluna_pdf)
        if anos is None:
            anos = periodo(ano_texto)[:2]
            if ano_alternativo is not None and anos[0] is None:
                anos = periodo(ano_alternativo)[:2]
            if ano_alternativo is not None and (not ano_texto or ano_texto == "--"):
                ano_texto = ano_alternativo
        canonica = montadora_canonica(montadora) if montadora is not None else None
        self._gravar("aplicacao", dict(
            chave=chave, veiculo_chave=veiculo_chave, montadora=canonica, montadora_norm=normalizar_texto(canonica),
            modelo=modelo, modelo_norm=normalizar_texto(modelo), versao=versao, motor=motor,
            litragem=litragem(motor) if litragens is None else " / ".join(litragens),
            ano_inicio=anos[0], ano_fim=anos[1], ano_texto=ano_texto, transmissao=transmissao,
            categoria_veiculo=categoria_veiculo, tipo_peca=tipo_peca, posicao=posicao,
            produto_codigo=produto_codigo, produto_codigo_norm=codigo_norm, detalhes=detalhes, url=url))

    def referencia(self, *, marca_origem, codigo_origem, marca_destino, codigo_destino, tipo, detalhes=None):
        self._gravar("referencia", dict(marca_origem=marca_origem, codigo_origem=codigo_origem,
                                        codigo_origem_norm=normalizar_codigo(codigo_origem),
                                        marca_destino=marca_destino, codigo_destino=codigo_destino,
                                        codigo_destino_norm=normalizar_codigo(codigo_destino),
                                        tipo=tipo, detalhes=detalhes))

    def escopo(self, veiculo_chave):
        self._iniciar_gravacao()
        self.con.execute("INSERT OR IGNORE INTO escopo (execucao_id, veiculo_chave) VALUES (?, ?)",
                         (self.execucao_id, veiculo_chave))

    def remover_escopo(self, veiculos):
        if veiculos:
            self._iniciar_gravacao()
            self.con.executemany("DELETE FROM escopo WHERE execucao_id = ? AND veiculo_chave = ?",
                                 ((self.execucao_id, chave) for chave in veiculos))

    def ja_feito(self, item):
        return item in self._feitos

    def feito(self, item):
        if item not in self._feitos:
            self._feitos.add(item)
            self.checkpoint["feitos"].append(item)
        self._pendentes += 1
        if self._pendentes >= SALVAR_A_CADA:
            self.salvar()
        else:
            # Libera a trava a cada item: outras fontes e a interface gravam sem esperar o lote.
            # O staging é idempotente (INSERT OR REPLACE), então uma retomada pode repetir itens sem duplicar.
            self.con.commit()

    def aviso(self, mensagem):
        LOG.warning("%s: %s", self.fonte, mensagem)
        if len(self.erros) < 300:
            self.erros.append(mensagem)

    def marcar_sem_alteracoes(self):
        self.checkpoint["sem_alteracoes"] = True

    def salvar(self):
        self._iniciar_gravacao()
        execucao.salvar_checkpoint(self.con, self.execucao_id, self.checkpoint, self.erros, token=self._token)
        self._pendentes = 0


def _adaptador(fonte, cliente, config, con):
    from . import bosch, dyna, dyna_pdf, tecfil, wega
    classes = {"wega": wega.AdaptadorWega, "tecfil": tecfil.AdaptadorTecfil, "dyna": dyna.AdaptadorDyna,
               "dyna_pdf": dyna_pdf.AdaptadorDynaPDF, "bosch": bosch.AdaptadorBosch}
    return classes[fonte](cliente, config, con)


def sincronizar(fonte, modo="incremental", retomar=True, forcar=False, caminho=None, cliente=None, config=None):
    """Executa uma fonte e devolve o resumo. Exceções não afetam outras fontes nem a base publicada."""
    if fonte not in ORDEM:
        raise ValueError(f"Fonte desconhecida: {fonte}")
    config = config if config is not None else carregar_config()
    conf_fonte = config.get("fontes", {}).get(fonte, {})
    if not conf_fonte.get("habilitada", True):
        return {"fonte": fonte, "status": "desabilitada"}
    con = banco.conectar(caminho)
    ciclo = None
    try:
        ciclo = execucao.iniciar(con, fonte, modo, retomar)
        if ciclo is None:
            return execucao.ignorada(fonte)
        if ciclo.retomada:
            LOG.info("%s: retomando execução %s (%d itens já coletados)", fonte, ciclo.id,
                     len(ciclo.checkpoint.get("feitos", [])))
        coleta = Coleta(con, ciclo.id, fonte, ciclo.checkpoint)
        cliente = cliente or ClienteHTTP(requisicoes_por_segundo=conf_fonte.get("requisicoes_por_segundo", 1.0))
        adaptador = _adaptador(fonte, cliente, conf_fonte, con)
        if not ciclo.ja_coletada:
            def registrar_coleta(desfecho):
                ciclo.registrar(desfecho, checkpoint=coleta.checkpoint, erros=coleta.erros,
                                requisicoes=cliente.total_requisicoes)

            try:
                adaptador.coletar(coleta, modo)
            except KeyboardInterrupt:
                registrar_coleta("interrompida")
                raise
            except execucao.ExecucaoSubstituida:
                raise
            except Exception as exc:  # noqa: BLE001 - qualquer falha da fonte fica isolada nela
                coleta.aviso(f"Coleta interrompida: {exc}")
                registrar_coleta("falhou")
                return {"fonte": fonte, "status": "falhou", "erro": str(exc), "execucao": ciclo.id,
                        "retomavel": True}
            registrar_coleta("coletada")

        if coleta.checkpoint.get("sem_alteracoes"):
            resumo = ciclo.registrar("sem_alteracoes", erros=coleta.erros)
        else:
            def concluir(resumo):
                renovacao.registrar_coletas(con, fonte, coleta.checkpoint["feitos"])
                ciclo.registrar("concluida", erros=coleta.erros, resumo=resumo, confirmar=False)

            try:
                resumo = banco.promover(con, ciclo.id, fonte, adaptador.escopo_completo(modo),
                                        minimo_relativo=conf_fonte.get("minimo_relativo", 0.5), forcar=forcar,
                                        ao_publicar=concluir, token=ciclo.token)
            except execucao.ExecucaoSubstituida:
                raise
            except banco.PromocaoRejeitada as exc:
                coleta.aviso(str(exc))
                ciclo.registrar("rejeitada", erros=coleta.erros)
                return {"fonte": fonte, "status": "rejeitada", "erro": str(exc), "execucao": ciclo.id}
            except Exception as exc:  # falhas de backup/publicação preservam a coleta para nova tentativa
                con.rollback()
                coleta.aviso(f"Publicação interrompida: {exc}")
                try:
                    ciclo.registrar("falhou", erros=coleta.erros)
                except sqlite3.Error as erro:
                    LOG.error("%s: não foi possível gravar o desfecho da execução %s: %s", fonte, ciclo.id, erro)
                return {"fonte": fonte, "status": "falhou", "erro": str(exc), "execucao": ciclo.id,
                        "retomavel": True}
        return {"fonte": fonte, "status": "concluida", "execucao": ciclo.id, "resumo": resumo,
                "avisos": len(coleta.erros), "requisicoes": cliente.total_requisicoes}
    except execucao.ExecucaoSubstituida:
        return {"fonte": fonte, "status": "interrompida", "execucao": ciclo.id if ciclo else None}
    finally:
        con.close()


def fontes_vencidas(con, config):
    """Fontes habilitadas cujo intervalo de atualização já passou."""
    from datetime import datetime, timedelta
    vencidas = []
    for fonte in ORDEM:
        conf = config.get("fontes", {}).get(fonte, {})
        if not conf.get("habilitada", True):
            continue
        if fonte == "dyna_pdf" and not shutil.which("pdftotext"):
            # Sem o Poppler (comum no Windows), o PDF não é lido: a máquina usa a base importada
            # em vez de registrar uma falha a cada abertura. A sincronização manual informa o motivo.
            continue
        ultima = con.execute("SELECT MAX(terminada_em) FROM execucoes WHERE fonte = ? AND status = 'concluida'",
                             (fonte,)).fetchone()[0]
        intervalo = timedelta(days=conf.get("intervalo_dias", 7))
        if ultima is None or datetime.fromisoformat(ultima) + intervalo <= datetime.now():
            vencidas.append(fonte)
    return vencidas


class AdaptadorBase:
    fonte = ""

    def __init__(self, cliente, config, con):
        self.cliente = cliente
        self.config = config
        self.con = con

    def coletar(self, coleta, modo):
        raise NotImplementedError

    def escopo_completo(self, modo):
        return False

    def atende(self, categoria):
        """Categoria de veículo dentro do escopo da oficina (`categorias` na configuração; vazio = todas)."""
        categorias = self.config.get("categorias")
        return not categorias or categoria in categorias


__all__ = ["sincronizar", "carregar_config", "fontes_vencidas", "AdaptadorBase", "Coleta", "ErroFonte", "ORDEM"]
