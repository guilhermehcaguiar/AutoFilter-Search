"""Interface de leitura para as telas de consulta de peças."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import pandas as pd
import streamlit as st

import base_local
import catalogos
from integracoes.normalizacao import normalizar_codigo


@dataclass(frozen=True)
class FonteAplicacao:
    rotulo: str
    atualizado_em: str | None
    origem_transmissao: str = ""


@dataclass(frozen=True)
class CatalogoConsultavel:
    """Dados de um módulo e informações sobre a leitura.

    Os dados mantêm as colunas de seleção Nome_Montadora, Nome_Modelo,
    Ano_Inicio_Int, Ano_Fim_Int, Periodo_Informado, Classificacao_Modelo
    e Litragens_Motor, além das colunas de peças de cada módulo.
    """

    modulo: str
    origem: Literal["base_local", "csv"]
    dados: pd.DataFrame | None = None
    fontes: dict = field(default_factory=dict)
    avisos: tuple[str, ...] = ()
    erro: str | None = None

    def fonte_aplicacao(self, aplicacao):
        if rotulo := aplicacao.get("Fonte_Rotulo"):
            origem_transmissao = aplicacao.get("Origem_Codigo_Cambio_Rotulo", "") if self.modulo == "cambio" else ""
            return FonteAplicacao(rotulo, aplicacao.get("Atualizado_em"), origem_transmissao)
        return None

    def grupos_palhetas(self, selecao):
        """Agrupa a seleção por fabricante quando há opções detalhadas."""
        if self.modulo != "palhetas" or self.origem != "base_local":
            return None
        return {fabricante: grupos.dropna().tolist() for fabricante, grupos in
                selecao.groupby("Fabricante", sort=False)["Grupo_Palhetas"]}


@st.cache_data
def _normalizar_csv(conteudo, nome, ano_atual, complemento):
    return catalogos.normalizar_catalogo(conteudo, nome, ano_atual, complemento)


def consultar_catalogo(modulo, pasta):
    """Consulta o módulo na base local, com fallback para os CSVs dos PDFs."""
    ano_atual = datetime.now().year
    dados = base_local.ler_base("modulo", modulo, ano_atual)
    if dados is not None:
        fontes = base_local.ler_base("situacao") or {}
        return CatalogoConsultavel(modulo, "base_local", dados, fontes)

    try:
        dados = catalogos.consultar_csv(modulo, pasta, ano_atual, normalizar=_normalizar_csv)
    except ValueError as exc:
        return CatalogoConsultavel(modulo, "csv", erro=str(exc))
    return CatalogoConsultavel(modulo, "csv", dados, avisos=tuple(dados.attrs["avisos"]))


@dataclass(frozen=True)
class ConversoesTecfil:
    referencias: dict[str, tuple[str, ...]] = field(default_factory=dict)
    consultados: set[str] | None = None
    aviso: str | None = None

    def buscar(self, codigo):
        """Retorna as referências e o estado da verificação, quando disponível."""
        if self.consultados is None:
            chave = str(codigo).replace("\xa0", "").strip().upper()
            return " / ".join(self.referencias.get(chave, ())), None

        chaves = [normalizar_codigo(c) for c in str(codigo).split(" / ")]
        encontrados = dict.fromkeys(c for chave in chaves for c in self.referencias.get(chave, ()))
        return " / ".join(encontrados), all(chave in self.consultados for chave in chaves)


@st.cache_data
def _ler_conversoes_csv(conteudo):
    return catalogos.ler_conversoes(conteudo)


def consultar_conversoes_tecfil(modulo, pasta):
    """Lê as equivalências Tecfil e o estado das consultas aos códigos Wega."""
    dados = base_local.ler_base("tecfil") if modulo in ("revisao", "cambio") else None
    if dados is not None:
        mapa, consultados = dados
        return ConversoesTecfil({chave: tuple(item["codigos"]) for chave, item in mapa.items()}, consultados)

    try:
        referencias = catalogos.consultar_conversoes_csv(pasta, ler=_ler_conversoes_csv)
    except ValueError as exc:
        return ConversoesTecfil(aviso=str(exc))
    return ConversoesTecfil({chave: (codigos,) for chave, codigos in referencias.items()})
