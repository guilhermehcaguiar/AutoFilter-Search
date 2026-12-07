"""Leitura da base local para a interface. Nenhuma consulta externa acontece aqui.

Monta DataFrames no mesmo formato que `catalogos.normalizar_catalogo` produz
para os CSVs, acrescentando origem e data de atualização de cada registro.
"""

import json
from datetime import datetime

import pandas as pd

from . import banco, precedencia

FONTE_ROTULO = {
    "wega": "Wega online", "tecfil": "Tecfil online", "dyna": "site Dyna",
    "dyna_pdf": "catálogo PDF Dyna 2025", "bosch": "Bosch online",
    "historico": "Base histórica (catálogos PDF)",
}
FILTROS = {"filtro_ar": "Filtro_Ar", "filtro_oleo": "Filtro_Oleo",
           "filtro_combustivel": "Filtro_Combustivel", "filtro_cabine": "Filtro_Cabine"}
POSICAO_ROTULO = {"motorista": "Motorista", "passageiro": "Passageiro", "motorista_passageiro": "Motorista e passageiro",
                  "dianteira": "Dianteira", "traseira": "Traseira", "kit_dianteiro": "Kit dianteiro (par)"}


def tem_dados(con):
    return con.execute("SELECT EXISTS (SELECT 1 FROM aplicacoes WHERE fonte != 'historico' "
                       "AND ausente_desde IS NULL)").fetchone()[0] == 1


def _linhas(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params)]


def _periodo(registros, ano_atual):
    inicios = [r["ano_inicio"] for r in registros if r["ano_inicio"] is not None]
    if not inicios:
        return None, None
    finais = [r["ano_fim"] if r["ano_fim"] is not None else ano_atual
              for r in registros if r["ano_inicio"] is not None]
    return min(inicios), max(finais)


def _quadro(linhas):
    df = pd.DataFrame(linhas)
    if df.empty:
        return df
    df["Ano_Inicio_Int"] = pd.array(df["Ano_Inicio_Int"], dtype="Int64")
    df["Ano_Fim_Int"] = pd.array(df["Ano_Fim_Int"], dtype="Int64")
    df["Periodo_Informado"] = df["Ano_Inicio_Int"].notna()
    df["Ano_Inicio"] = df["Ano_Inicio_Int"].astype("string").fillna("")
    df["Ano_Fim"] = df["Ano_Fim_Int"].astype("string").fillna("")
    return df


def _aplicacoes_filtros(con, tipos):
    marcadores = ",".join("?" * len(tipos))
    return _linhas(con, f"SELECT * FROM aplicacoes WHERE tipo_peca IN ({marcadores}) ORDER BY veiculo_chave, id", tipos)


def _veiculo_filtros(regs, ano_atual):
    r0 = regs[0]
    if r0["fonte"] == "historico":
        versao = f"{r0['versao']} (base histórica)" if r0["versao"] else "Base histórica"
    else:
        versao = " — ".join(v for v in (r0["versao"], r0["motor"]) if v)
    ini, fim = _periodo(regs, ano_atual)
    return {"Nome_Montadora": r0["montadora"], "Nome_Modelo": r0["modelo"], "Classificacao_Modelo": versao,
            "Ano_Inicio_Int": ini, "Ano_Fim_Int": fim,
            "Litragens_Motor": tuple(v for v in r0["litragem"].split(" / ") if v)}


def _fonte_filtros(regs):
    r0 = regs[0]
    return {"Fonte": r0["fonte"], "Fonte_Rotulo": FONTE_ROTULO[r0["fonte"]],
            "Atualizado_em": max(r["ultima_validacao"] for r in regs), "Periodo_Texto": r0["ano_texto"]}


def revisao(con, ano_atual=None):
    ano_atual = ano_atual or datetime.now().year
    linhas = []
    for grupo in precedencia.revisao(_aplicacoes_filtros(con, tuple(FILTROS))):
        regs = grupo.aplicacoes
        linha = {**_veiculo_filtros(regs, ano_atual), **_fonte_filtros(regs)}
        for tipo, coluna in FILTROS.items():
            linha[coluna] = " / ".join(dict.fromkeys(r["produto_codigo"] for r in regs if r["tipo_peca"] == tipo))
        linhas.append(linha)
    return _quadro(linhas)


def cambio(con, ano_atual=None):
    ano_atual = ano_atual or datetime.now().year
    linhas = []
    for grupo in precedencia.cambio(_aplicacoes_filtros(con, ("filtro_cambio",))):
        regs = grupo.aplicacoes
        linhas.append({**_veiculo_filtros(regs, ano_atual),
                       "Filtro_Cambio": " / ".join(dict.fromkeys(r["produto_codigo"] for r in regs)),
                       "Codigo_Cambio": " / ".join(grupo.transmissoes), "Origem_Codigo_Cambio": grupo.origem_transmissao,
                       **_fonte_filtros(regs), "Origem_Codigo_Cambio_Rotulo": grupo.rotulo_origem_transmissao})
    return _quadro(linhas)


def rotulo_encaixe(valor, fonte):
    """A Bosch identifica alguns braços só por número; o rótulo deixa claro que é a nomenclatura dela."""
    if fonte == "bosch" and valor.strip("'").isdigit():
        return "Braço nº " + valor.strip("'")
    return valor


def _opcao_palheta(r, detalhes):
    mm, pol = detalhes.get("medida_mm"), detalhes.get("medida_pol")
    return {"Posicao": r["posicao"], "Codigo": r["produto_codigo"],
            "Codigo_Comercial": detalhes.get("codigo_comercial") or "",
            "Linha": ", ".join(x for x in detalhes.get("linha", []) if x),
            "Encaixe": ", ".join(rotulo_encaixe(x, r["fonte"]) for x in detalhes.get("encaixe", []) if x),
            "Adaptador": ", ".join(x for x in detalhes.get("adaptador", []) if x),
            "Medida": " / ".join(x for x in (mm and f"{mm} mm", pol) if x),
            "Observacoes": "; ".join(detalhes.get("observacoes", []))}


def _grupo_palhetas(grupo):
    r0 = grupo.aplicacoes[0]
    return {"modelo": r0["modelo"], "variante": r0["versao"], "periodo": r0["ano_texto"],
            "fontes": sorted(FONTE_ROTULO[fonte] for fonte in grupo.fontes), "atualizado": grupo.atualizado,
            "opcoes": [{**_opcao_palheta(o.referencia, o.detalhes), "Fontes": o.fontes} for o in grupo.opcoes]}


def palhetas(con, ano_atual=None):
    """Uma linha por aplicação de origem, com o grupo de exibição na primeira linha de cada grupo."""
    ano_atual = ano_atual or datetime.now().year
    divergencias = _linhas(con, "SELECT tipo, chave, resolvida_em FROM divergencias")
    # Mantém a ordem de leitura dos catálogos: por modelo nas fontes oficiais e por veículo no histórico.
    registros = _linhas(con, "SELECT * FROM aplicacoes WHERE tipo_peca = 'palheta' "
                            "ORDER BY CASE WHEN fonte = 'historico' THEN veiculo_chave END, "
                            "montadora_norm, modelo_norm, id")
    grupos = precedencia.palhetas(registros, ano_atual, divergencias)
    linhas = []
    for grupo in grupos:
        ini, fim = grupo.periodo
        cartoes = _grupo_palhetas(grupo)
        # Montadora, modelo e anos são iguais nas linhas do grupo. Os filtros da tela as selecionam juntas.
        for i, r in enumerate(grupo.aplicacoes):
            linhas.append({
                "Nome_Montadora": r["montadora"], "Nome_Modelo": grupo.modelo_base,
                "Classificacao_Modelo": "", "Ano_Inicio_Int": ini, "Ano_Fim_Int": fim, "Litragens_Motor": (),
                "Fonte": r["fonte"], "Fonte_Rotulo": FONTE_ROTULO[r["fonte"]], "Fabricante": grupo.fabricante,
                "Veiculo": r["veiculo_chave"], "Variante": r["versao"], "Modelo_Fonte": r["modelo"],
                "Periodo_Texto": r["ano_texto"], **_opcao_palheta(r, json.loads(r["detalhes"])),
                "Atualizado_em": r["ultima_validacao"], "Grupo_Palhetas": cartoes if i == 0 else None,
            })
    return _quadro(linhas)


def conversoes_tecfil(con):
    """{código Wega normalizado: {'codigos': [...], 'fontes': {...}}} e o conjunto de códigos já consultados."""
    mapa = {}
    for r in con.execute("SELECT codigo_origem_norm, codigo_destino, fonte FROM referencias "
                         "WHERE marca_origem = 'Wega' AND lower(marca_destino) = 'tecfil' AND tipo IN ('equivalente', 'concorrente') "
                         "AND ausente_desde IS NULL ORDER BY fonte"):
        item = mapa.setdefault(r["codigo_origem_norm"], {"codigos": [], "fontes": set()})
        if r["codigo_destino"] not in item["codigos"]:
            item["codigos"].append(r["codigo_destino"])
        item["fontes"].add(r["fonte"])
    consultados = {r[0] for r in con.execute("SELECT item FROM coletas WHERE fonte = 'tecfil'")}
    return mapa, consultados


def situacao_fontes(con):
    """Última execução concluída e a mais recente de cada fonte, para avisos discretos na interface."""
    saida = {}
    for fonte in banco.FONTES:
        ultima = con.execute("SELECT status, terminada_em, atualizada_em, erros FROM execucoes WHERE fonte = ? "
                             "ORDER BY id DESC LIMIT 1", (fonte,)).fetchone()
        concluida = con.execute("SELECT MAX(terminada_em) FROM execucoes WHERE fonte = ? AND status = 'concluida'",
                                (fonte,)).fetchone()[0]
        ativos = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte = ? AND ausente_desde IS NULL",
                             (fonte,)).fetchone()[0]
        saida[fonte] = {"rotulo": FONTE_ROTULO[fonte], "ultima_status": ultima["status"] if ultima else None,
                        "ultima_em": (ultima["terminada_em"] or ultima["atualizada_em"]) if ultima else None,
                        "concluida_em": concluida, "aplicacoes": ativos}
    return saida
