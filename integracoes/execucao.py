"""Ciclo persistido de uma execução de catálogo."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from . import banco

EXECUCAO_ABANDONADA = timedelta(minutes=30)
TOKEN_POSSE = "token_posse"
DESFECHOS = {
    "executando": {"coletada", "falhou", "interrompida"},
    "coletada": {"concluida", "falhou", "rejeitada", "sem_alteracoes"},
}


class ExecucaoSubstituida(RuntimeError):
    """Outra sincronização assumiu a execução ou iniciou uma mais recente."""


def ignorada(fonte):
    return {"fonte": fonte, "status": "ignorada", "motivo": "já existe uma sincronização em andamento"}


def _atualizar(con, id_execucao, campos, estado_anterior, token):
    # Os nomes das colunas são definidos por este módulo. Os valores são vinculados.
    alteradas = con.execute(
        f"UPDATE execucoes SET {', '.join(f'{campo} = ?' for campo in campos)} "
        "WHERE id = ? AND status = ? AND id = (SELECT MAX(id) FROM execucoes AS recente "
        "WHERE recente.fonte = execucoes.fonte) AND json_extract(checkpoint, '$.cancelada') IS NOT 1"
        " AND json_extract(checkpoint, ?) IS ?",
        [*campos.values(), id_execucao, estado_anterior, f"$.{TOKEN_POSSE}", token]).rowcount
    if alteradas != 1:
        raise ExecucaoSubstituida(f"Execução {id_execucao} substituída")


def verificar_posse(con, id_execucao, fonte, token, estados, *, validar_token=True):
    linha = con.execute(
        "SELECT status, json_extract(checkpoint, ?) AS token FROM execucoes "
        "WHERE id = ? AND fonte = ? AND id = (SELECT MAX(id) FROM execucoes WHERE fonte = ?) "
        "AND json_extract(checkpoint, '$.cancelada') IS NOT 1",
        (f"$.{TOKEN_POSSE}", id_execucao, fonte, fonte)).fetchone()
    if linha is None or linha["status"] not in estados or (validar_token and linha["token"] != token):
        raise ExecucaoSubstituida(f"Execução {id_execucao} substituída")
    return linha["token"]


def _dados_progresso(checkpoint, erros, requisicoes, token):
    campos = {"atualizada_em": banco.agora()}
    if checkpoint is not None:
        dados = dict(checkpoint)
        if token is not None:
            dados[TOKEN_POSSE] = token
        campos["checkpoint"] = json.dumps(dados, ensure_ascii=False)
    if erros is not None:
        campos["erros"] = json.dumps(erros, ensure_ascii=False)
    if requisicoes is not None:
        campos["requisicoes"] = requisicoes
    return campos


def salvar_checkpoint(con, id_execucao, checkpoint, erros, *, token):
    _atualizar(con, id_execucao, _dados_progresso(checkpoint, erros, None, token), "executando", token)
    con.commit()


@dataclass
class Execucao:
    con: sqlite3.Connection
    id: int
    checkpoint: dict
    token: str
    retomada: bool = False
    ja_coletada: bool = False
    _estado: str = "executando"

    def registrar(self, desfecho, *, checkpoint=None, erros=None, requisicoes=None, resumo=None, confirmar=True):
        """Persiste a transição. Na promoção, a transação também publica o catálogo."""
        fase = "coletada" if self._estado == "executando" and self.ja_coletada else self._estado
        if desfecho not in DESFECHOS.get(fase, ()):
            raise RuntimeError(f"Transição inválida de {self._estado} para {desfecho}")

        if desfecho == "coletada":
            checkpoint = {**(self.checkpoint if checkpoint is None else checkpoint), "coleta_concluida": True}
        campos = _dados_progresso(checkpoint, erros, requisicoes, self.token)
        if desfecho == "sem_alteracoes":
            resumo = {"sem_alteracoes": True}
            desfecho = "concluida"
        campos["status"] = desfecho
        if desfecho in {"concluida", "falhou", "rejeitada"}:
            campos["terminada_em"] = campos["atualizada_em"]
        if resumo is not None:
            campos["resumo"] = json.dumps(resumo, ensure_ascii=False)
        _atualizar(self.con, self.id, campos, self._estado, self.token)
        if confirmar:
            self.con.commit()
            self._estado = desfecho
        return resumo


def iniciar(con, fonte, modo, retomar=True):
    """Reserva uma execução em uma transação curta. Retorna None quando a fonte está ocupada."""
    with banco.transacao(con):
        limite = (datetime.now() - EXECUCAO_ABANDONADA).isoformat(timespec="seconds")
        em_andamento = con.execute(
            "SELECT 1 FROM execucoes WHERE fonte = ? AND status = 'executando' AND atualizada_em >= ? LIMIT 1",
            (fonte, limite)).fetchone()
        if em_andamento:
            return None
        anterior = _ultima_retomavel(con, fonte, limite) if retomar else None
        momento = banco.agora()
        token = uuid4().hex
        if anterior is not None:
            checkpoint = json.loads(anterior["checkpoint"])
            token_anterior = checkpoint.get(TOKEN_POSSE)
            if anterior["modo"] == modo:
                checkpoint[TOKEN_POSSE] = token
                if anterior["status"] == "coletada":
                    checkpoint["coleta_concluida"] = True
                campos = _dados_progresso(checkpoint, None, None, token)
                campos["status"] = "executando"
                _atualizar(con, anterior["id"], campos, anterior["status"], token_anterior)
                coletada = checkpoint.get("coleta_concluida", False)
                return Execucao(con, anterior["id"], checkpoint, token, retomada=True, ja_coletada=coletada)
            _atualizar(con, anterior["id"], {"status": "interrompida", "terminada_em": momento},
                       anterior["status"], token_anterior)
        checkpoint = {TOKEN_POSSE: token}
        id_execucao = con.execute(
            "INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em, checkpoint) "
            "VALUES (?, ?, 'executando', ?, ?, ?)", (fonte, modo, momento, momento, json.dumps(checkpoint))).lastrowid
        return Execucao(con, id_execucao, checkpoint, token)


def _ultima_retomavel(con, fonte, limite):
    return con.execute(
        "SELECT * FROM execucoes WHERE fonte = ? AND (status IN ('interrompida','falhou','coletada') "
        "OR (status = 'executando' AND atualizada_em < ?)) AND id = (SELECT MAX(id) FROM execucoes WHERE fonte = ?) "
        "AND json_extract(checkpoint, '$.cancelada') IS NOT 1",
        (fonte, limite, fonte)).fetchone()


def _cancelar(con, linha):
    if linha is None:
        return None
    checkpoint = json.loads(linha["checkpoint"])
    checkpoint.update(cancelada=True, cancelada_em=banco.agora())
    con.execute("UPDATE execucoes SET status = 'interrompida', checkpoint = ? WHERE id = ?",
                (json.dumps(checkpoint, ensure_ascii=False), linha["id"]))
    con.execute("DELETE FROM staging WHERE execucao_id = ?", (linha["id"],))
    con.execute("DELETE FROM escopo WHERE execucao_id = ?", (linha["id"],))
    return linha["id"]


def cancelar(con, fonte):
    """Cancela a última execução da fonte se estiver em andamento ou puder ser retomada."""
    with banco.transacao(con):
        linha = con.execute(
            "SELECT id, checkpoint FROM execucoes WHERE fonte = ? AND id = "
            "(SELECT MAX(id) FROM execucoes WHERE fonte = ?) AND "
            "status IN ('executando','coletada','falhou','interrompida') "
            "AND json_extract(checkpoint, '$.cancelada') IS NOT 1",
            (fonte, fonte)).fetchone()
        return _cancelar(con, linha)


def converter_cancelamento_manual(con, id_execucao):
    """Converte uma rejeição marcada manualmente como cancelada, preservando seus erros."""
    with banco.transacao(con):
        linha = con.execute(
            "SELECT id, checkpoint FROM execucoes WHERE id = ? AND status = 'rejeitada' "
            "AND instr(erros, ?) > 0", (id_execucao, "Cancelada manualmente")).fetchone()
        return _cancelar(con, linha)
