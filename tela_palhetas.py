"""Apresentação das palhetas e dos avisos de procedência nas telas de consulta."""

import re
from calendar import monthrange
from datetime import datetime
from html import escape

import streamlit as st

from integracoes import consulta
from integracoes.precedencia import FONTES_PALHETAS

NOTA_PALHETAS = ("Dyna é a referência principal; Bosch é uma alternativa. "
                 "Códigos de marcas diferentes não são intercambiáveis.")
AVISO_OPCOES_PALHETAS = ("Há mais de uma opção. Antes de escolher, "
                         "confira geração, braço do limpador e a peça instalada.")
DICA_HISTORICO = "“Base histórica” indica dados de um catálogo antigo. Confira a peça instalada."


def texto_md(valor):
    """Escapa Markdown em textos vindos das fontes antes de st.caption (evita links/imagens injetados)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|<>~])", r"\\\1", str(valor))


def interpretar_data(iso):
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def data_br(iso):
    data = interpretar_data(iso)
    return data.strftime("%d/%m/%Y") if data else "—"


def html_tecfil(codigo, tecfil):
    """Referência Tecfil de um código Wega, diferenciando ausência de equivalência e falta de verificação."""
    referencias, verificada = tecfil.buscar(codigo)
    if referencias:
        return f'<div class="filter-tecfil">⇄ TECFIL: {escape(referencias)}</div>'
    if verificada:
        return '<div class="filter-nota">Tecfil: não há equivalente</div>'
    return '<div class="filter-nota tecfil-pendente"><span aria-hidden="true">⚠</span> Tecfil não conferido</div>'


def aviso_fonte(catalogo, fontes):
    """Avisa quando a consulta ainda usa dados de uma atualização anterior."""
    for fonte in dict.fromkeys(fontes):
        info = catalogo.fontes.get(fonte)
        if not info or info.get("ultima_cancelada") or info["ultima_status"] not in ("falhou", "rejeitada", "interrompida"):
            continue
        aviso = f"A última atualização de {texto_md(info['rotulo'])} não foi concluída."
        if info["concluida_em"]:
            st.warning(f"{aviso} Exibindo os dados de {data_br(info['concluida_em'])}.")
        elif info["aplicacoes"]:
            st.warning(f"{aviso} Exibindo os dados anteriores.")


def mostrar_fonte(rotulo, atualizado_em=None, origem_transmissao=""):
    """Só alertas sobre o dado (a origem não é exibida): base histórica e data com mais de 6 meses."""
    alertas = []
    if consulta.FONTE_ROTULO["historico"] in rotulo or "catálogo antigo" in rotulo:
        alertas.append("Dado de catálogo antigo: confira a peça instalada.")
    data = interpretar_data(atualizado_em)
    if data:
        hoje = datetime.now().date()
        indice_mes = hoje.year * 12 + hoje.month - 1
        ano, mes = divmod(indice_mes - 6, 12)
        mes += 1
        limite = hoje.replace(year=ano, month=mes, day=min(hoje.day, monthrange(ano, mes)[1]))
        if data.date() < limite:
            alertas.append(":orange-badge[Dados com mais de 6 meses]")
    if alertas:
        st.caption(" · ".join(alertas))


ESTILO_PALHETAS = """
<style>
.pal-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 205px), 1fr)); gap: .7rem; margin-bottom: 1.6rem; }
.pal-card { background: linear-gradient(#1d2230, #161b27); color: var(--ink); border: 1px solid var(--border-2); border-radius: var(--r-lg);
  padding: .95rem 1.05rem 1rem; transition: transform .2s var(--ease), border-color .2s var(--ease); }
.pal-card:hover { transform: translateY(-2px); border-color: #2ecc7180; }
.pal-card.bosch { background: transparent; border-style: dashed; }
.pal-card.bosch .pal-badge { background: transparent; border: 1px solid var(--border-2); color: var(--ink-soft); }
.pal-fabricante { display: flex; align-items: center; gap: 10px; margin: 1.6rem 0 .9rem; padding-bottom: .7rem; border-bottom: 1px solid var(--border);
  font: 800 1.5rem/1 var(--display); font-stretch: 106%; letter-spacing: -.02em; color: var(--ink); }
.pal-fabricante::before { content: ""; width: 18px; height: 2px; background: var(--green); }
.pal-grupo { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem; margin: .8rem 0 .2rem; color: var(--ink);
  font: 700 1.05rem/1.2 var(--display); font-stretch: 104%; overflow-wrap: anywhere; }
.pal-grupo .pal-op { font: 700 .7rem/1 var(--display); font-stretch: 112%; letter-spacing: .16em; text-transform: uppercase; color: var(--green); }
.pal-periodo { font: 700 .8rem/1 var(--display); font-variant-numeric: tabular-nums; color: var(--green);
  border: 1px solid #2ecc7166; border-radius: 6px; padding: .3rem .5rem; }
.pal-pos { font: 700 .68rem/1.35 var(--display); font-stretch: 112%; letter-spacing: .14em; text-transform: uppercase; color: var(--green); }
.pal-card.bosch .pal-pos { color: var(--green); }
.pal-cod { font: 800 1.65rem/1.08 var(--display); font-stretch: 104%; letter-spacing: -.01em; margin: .4rem 0 .25rem; color: var(--ink); overflow-wrap: anywhere; }
.pal-num { font-size: .8rem; font-variant-numeric: tabular-nums; color: var(--ink-soft); margin: -.05rem 0 .35rem; }
.pal-card.bosch .pal-num { color: var(--ink-soft); }
.pal-det { font-size: .84rem; line-height: 1.4; color: var(--ink-soft); }
.pal-card.bosch .pal-det { color: var(--ink-soft); }
.pal-obs { font-size: .8rem; margin-top: .4rem; color: var(--amber); }
.pal-card.bosch .pal-obs { color: var(--amber); }
</style>
"""


def _cartao_palheta(op, fabricante):
    comercial = op.get("Codigo_Comercial")
    # Na Bosch, o código comercial (ex.: AF 22) é o impresso na caixa; o número de 10 dígitos vem abaixo.
    principal, secundario = (comercial, f"Nº Bosch {op['Codigo']}") if comercial else (op["Codigo"], "")
    detalhes = [x for x in (op.get("Linha"), op.get("Medida"),
                            op.get("Encaixe") and f"Encaixe: {op['Encaixe']}",
                            op.get("Adaptador") and f"Adaptador: {op['Adaptador']}") if x]
    obs = f'<div class="pal-obs">{escape(op["Observacoes"])}</div>' if op.get("Observacoes") else ""
    posicao = consulta.POSICAO_ROTULO.get(op["Posicao"], op["Posicao"] or "Posição não informada")
    return (f'<div class="pal-card {escape(fabricante.lower())}">'
            f'<span class="pal-badge">{escape(fabricante.upper())}</span>'
            f'<div class="pal-pos">{escape(posicao)}</div>'
            f'<div class="pal-cod">{escape(str(principal))}</div>'
            + (f'<div class="pal-num">{escape(secundario)}</div>' if secundario else "") +
            f'<div class="pal-det">{escape(" · ".join(detalhes))}</div>{obs}</div>')


def mostrar_titulo_palhetas(modelo, periodo, numero, total):
    periodo = periodo or "Ano não informado"
    st.html(f'<h4 class="pal-grupo"><span class="pal-op">Opção {numero} de {total}</span> {escape(modelo)} '
            f'<span class="pal-periodo">{escape(periodo)}</span></h4>')


def _mostrar_grupo(grupo, fabricante, numero, total):
    modelo = " · ".join(x for x in (grupo["modelo"], grupo["variante"]) if x)
    mostrar_titulo_palhetas(modelo, grupo["periodo"], numero, total)
    mostrar_fonte(" e ".join(grupo["fontes"]), grupo["atualizado"])
    st.html('<div class="pal-grid">'
            + "".join(_cartao_palheta(o, fabricante) for o in grupo["opcoes"]) + "</div>")


def mostrar_palhetas(catalogo, selecao):
    """Opções Dyna (principal) e Bosch (complementar) para o veículo selecionado."""
    por_fabricante = catalogo.grupos_palhetas(selecao)
    if por_fabricante is None:
        return False
    total = sum(len(grupos) for grupos in por_fabricante.values())
    if total > 1:
        st.info(AVISO_OPCOES_PALHETAS)
    if por_fabricante.get("Bosch"):
        st.caption("A Bosch usa números para identificar alguns braços. Confira o número no catálogo Bosch.")

    st.html(ESTILO_PALHETAS)
    numero = 0
    for fabricante, fontes in FONTES_PALHETAS.items():
        st.html(f'<h3 class="pal-fabricante">{escape(fabricante)}</h3>')
        grupos = por_fabricante.get(fabricante, [])
        if not grupos:
            aviso_fonte(catalogo, fontes)
            situacoes = [catalogo.fontes.get(f, {}) for f in fontes if f != "historico"]
            ausente = not any(s.get("aplicacoes") or s.get("concluida_em") for s in situacoes)
            if ausente:
                st.info(f"Catálogo {fabricante} ainda não sincronizado nesta máquina. "
                        "Use Atualizar todas no menu inicial.")
            else:
                st.caption(f"Sem aplicação {fabricante} para este veículo e ano no catálogo oficial.")
            continue

        aviso_fonte(catalogo, (f for grupo in grupos for op in grupo["opcoes"] for f in op["Fontes"]))
        visiveis = max(0, 3 - numero)
        for grupo in grupos[:visiveis]:
            numero += 1
            _mostrar_grupo(grupo, fabricante, numero, total)
        restantes = grupos[visiveis:]
        if restantes:
            with st.expander(f"Mais opções {fabricante} ({len(restantes)})"):
                for grupo in restantes:
                    numero += 1
                    _mostrar_grupo(grupo, fabricante, numero, total)
    return True
