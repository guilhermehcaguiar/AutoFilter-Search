"""Painel de atualização dos catálogos na tela inicial."""

import os
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import Lock

import pandas as pd
import streamlit as st

import base_local
from integracoes import consulta
from integracoes.execucao import EXECUCAO_ABANDONADA
from integracoes.sincronizacao import ORDEM, carregar_config
from integracoes.sincronizar import iniciar_sincronizacao, status
from tela_palhetas import data_br, interpretar_data, texto_md as texto_md

USADA_PARA = {
    "wega": "Filtros e câmbio",
    "tecfil": "Equivalências",
    "dyna": "Palhetas",
    "dyna_pdf": "Palhetas",
    "bosch": "Palhetas alternativas",
    "historico": "Filtros, câmbio e palhetas",
}
SITUACOES = {
    None: "Nunca atualizada",
    "concluida": "OK",
    "executando": "Em andamento",
    "coletada": "Em andamento · conferindo dados",
    "falhou": "Falha na atualização",
    "rejeitada": "Dados recusados por inconsistência — mantidos os anteriores",
    "interrompida": "Atualização interrompida",
}
PAUSA_ENTRE_FONTES = timedelta(seconds=15)


@dataclass
class ControleAtualizacao:
    trava: Lock = field(default_factory=Lock)
    inicio: datetime | None = None


@st.cache_resource(show_spinner=False)
def _controle_atualizacao():
    return ControleAtualizacao()


def _automatica_ligada(config):
    return (not os.environ.get("AUTOFILTER_SEM_SYNC") and "AUTOFILTER_BANCO" not in os.environ
            and config.get("geral", {}).get("automatica", False))


def _fontes_em_andamento(info):
    ativas = set()
    for fonte, dados in info.items():
        if dados["ultima_status"] in ("executando", "coletada"):
            ultima = interpretar_data(dados.get("ultima_em"))
            if ultima is None or datetime.now(ultima.tzinfo) - ultima < EXECUCAO_ABANDONADA:
                ativas.add(fonte)
    return ativas


def _inicio_recente(controle, info, em_andamento):
    # O processo pode ainda não ter registrado o início ou estar passando à próxima fonte.
    inicio = controle.inicio
    if inicio is None:
        return None
    ultima = max((d.get("ultima_em") or "" for d in info.values()), default="")
    ultima = interpretar_data(ultima)
    if ultima:
        ultima = ultima.astimezone().replace(tzinfo=None) if ultima.tzinfo else ultima
    if datetime.now() - max(inicio, ultima or inicio) < PAUSA_ENTRE_FONTES:
        return inicio
    if not em_andamento:
        controle.inicio = None
    return None


def _hora_inicio(ativas):
    # O resumo do painel contém a última atividade. O leitor do CLI tem a hora real de início.
    try:
        execucoes = status(os.environ.get("AUTOFILTER_BANCO"))
    except (OSError, sqlite3.Error):
        return None
    inicios = [interpretar_data((linha["ultima_execucao"] or {}).get("iniciada_em"))
               for linha in execucoes if linha["fonte"] in ativas]
    return min((d for d in inicios if d), key=lambda d: d.timestamp(), default=None)


def _solicitar_atualizacao(fonte=None, *, somente_vencidas=False):
    controle = _controle_atualizacao()
    with controle.trava:
        info = (base_local.ler_base("situacao") or {}) if not somente_vencidas else {}
        if _fontes_em_andamento(info) or _inicio_recente(controle, info, False):
            return
        if somente_vencidas:
            iniciar_sincronizacao(somente_vencidas=True)
        elif fonte:
            iniciar_sincronizacao(fonte)
        else:
            iniciar_sincronizacao()
        controle.inicio = datetime.now()


@st.cache_resource(show_spinner=False)
def sincronizacao_automatica():
    """Uma vez por processo: atualiza em segundo plano as fontes com intervalo vencido."""
    if _automatica_ligada(config := carregar_config()) and base_local.ler_base("vencidas", config):
        try:
            _solicitar_atualizacao(somente_vencidas=True)
        except OSError:
            st.session_state.sync_erro = True


def _atualizar_pelo_painel(fonte=None):
    try:
        _solicitar_atualizacao(fonte)
    except OSError:
        st.session_state.sync_erro = True
    st.rerun()


def painel_atualizacao():
    with st.expander("Atualização dos catálogos"):
        ativa = _automatica_ligada(carregar_config())
        st.caption("Atualização automática ligada." if ativa else "Atualização automática desligada.")
        info = base_local.ler_base("situacao") or {}
        em_andamento = _fontes_em_andamento(info)
        controle = _controle_atualizacao()
        with controle.trava:
            inicio_recente = _inicio_recente(controle, info, em_andamento)
        ocupado = bool(em_andamento or inicio_recente)
        if ocupado:
            inicio = (_hora_inicio(em_andamento) if em_andamento else None) or inicio_recente
            st.info(f"Iniciada às {inicio:%H:%M} — pode continuar consultando" if inicio
                    else "Atualização em andamento — pode continuar consultando")
        if st.session_state.pop("sync_erro", False):
            st.warning("Não foi possível iniciar a atualização. Tente novamente.")

        if not info:
            st.caption("Esta máquina usa os catálogos em PDF. Use Atualizar todas para baixar os catálogos.")
        else:
            linhas = []
            for fonte, dados in info.items():
                situacao = dados["ultima_status"]
                rotulo = SITUACOES.get(situacao, "Situação desconhecida")
                if situacao in ("executando", "coletada") and fonte not in em_andamento:
                    rotulo = "Atualização interrompida"
                linhas.append({"Fonte": dados["rotulo"], "Usada para": USADA_PARA[fonte],
                               "Aplicações (registros)": dados["aplicacoes"] if fonte != "tecfil" else None,
                               "Última atualização concluída": data_br(dados["concluida_em"]),
                               "Situação": rotulo})
            st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch", column_config={
                "Aplicações (registros)": st.column_config.NumberColumn(format="%d"),
            })
        st.button("Atualizar situação", key="sync_situacao", help="Recarrega o andamento dos catálogos.")
        col1, col2 = st.columns(2)
        with col1:
            fonte = st.selectbox("Fonte", ORDEM, format_func=lambda f: consulta.FONTE_ROTULO[f], key="sync_fonte",
                                 disabled=ocupado)
            if st.button("Atualizar fonte", key="sync_uma", width="stretch", disabled=ocupado):
                _atualizar_pelo_painel(fonte)
        with col2:
            with st.popover("Atualizar todas", width="stretch", disabled=ocupado):
                st.write("A primeira atualização da Wega pode levar algumas horas. Você pode continuar consultando.")
                if st.button("Confirmar atualização de todas", key="sync_todas", disabled=ocupado):
                    _atualizar_pelo_painel()
