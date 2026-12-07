"""Ponto de leitura da base SQLite para as telas."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from stat import S_ISREG

import streamlit as st

from integracoes import banco, consulta
from integracoes.sincronizacao import fontes_vencidas

_MODULOS = {"revisao": consulta.revisao, "cambio": consulta.cambio, "palhetas": consulta.palhetas}


def _dados_modulo(con, modulo, ano_atual):
    if consulta.tem_dados(con):
        dados = _MODULOS[modulo](con, ano_atual)
        if not dados.empty:
            return dados
    return None


def _situacao_fontes(con):
    con.execute("BEGIN")
    fontes = consulta.situacao_fontes(con)
    for fonte, in con.execute(
            "SELECT fonte FROM execucoes AS e WHERE e.id = (SELECT MAX(id) FROM execucoes WHERE fonte = e.fonte) "
            "AND json_extract(e.checkpoint, '$.cancelada') = 1"):
        fontes[fonte]["ultima_cancelada"] = True
    return fontes


_CONSULTAS = {
    "modulo": _dados_modulo,
    "tecfil": consulta.conversoes_tecfil,
    "situacao": _situacao_fontes,
    "vencidas": fontes_vencidas,
}


def _estado(info):
    return info.st_ino, info.st_size, info.st_mtime_ns


def _assinatura(caminho):
    principal = caminho.stat()
    if not S_ISREG(principal.st_mode):
        return None
    try:
        wal = _estado(Path(f"{caminho}-wal").stat())
    except FileNotFoundError:
        wal = None
    return _estado(principal), wal


def _executar(caminho, operacao, argumentos):
    with closing(banco.conectar_leitura(caminho)) as con:
        return _CONSULTAS[operacao](con, *argumentos)


@st.cache_data(show_spinner=False)
def _consultar_cache(caminho, assinatura, operacao, argumentos):
    return _executar(caminho, operacao, argumentos)


@st.cache_data(show_spinner=False, ttl=60)
def _situacao_cache(caminho, assinatura):
    return _executar(caminho, "situacao", ())


def ler_base(operacao, *argumentos):
    """Lê módulo, conversões, situação das fontes ou pendências. Devolve None sem base utilizável."""
    try:
        configurado = os.environ.get("AUTOFILTER_BANCO", banco.CAMINHO_PADRAO)
        caminho = Path(os.path.realpath(configurado))
        assinatura = _assinatura(caminho)
        if assinatura is None:
            return None
        if operacao == "vencidas":
            return _executar(caminho, operacao, argumentos)
        if operacao == "situacao":
            return _situacao_cache(caminho, assinatura)
        return _consultar_cache(caminho, assinatura, operacao, argumentos)
    except (OSError, sqlite3.Error):
        return None
