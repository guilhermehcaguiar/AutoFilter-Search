"""Relatório de comparação entre a base histórica (PDFs) e os catálogos digitais.

Uso: python -m integracoes.relatorio [--saida docs/relatorio-migracao.md]
"""

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from . import banco
from .normalizacao import chave_modelo

FILTROS = ("filtro_ar", "filtro_oleo", "filtro_combustivel", "filtro_cabine")


def _conjunto(con, sql, params=()):
    return {tuple(r) for r in con.execute(sql, params)}


def comparar_filtros(con, tipos, rotulo):
    marc = ",".join("?" * len(tipos))
    hist = _conjunto(con, f"SELECT montadora_norm, modelo_norm, produto_codigo_norm FROM aplicacoes "
                          f"WHERE fonte='historico' AND tipo_peca IN ({marc})", tipos)
    novo = _conjunto(con, f"SELECT montadora_norm, modelo_norm, produto_codigo_norm FROM aplicacoes "
                          f"WHERE fonte='wega' AND ausente_desde IS NULL AND tipo_peca IN ({marc})", tipos)
    modelos_hist = {(m, mo) for m, mo, _ in hist}
    modelos_novo = {(m, mo) for m, mo, _ in novo}
    codigos_hist = {c for *_, c in hist}
    codigos_novo = {c for *_, c in novo}
    so_hist_modelos = sorted(modelos_hist - modelos_novo)
    linhas = [
        f"### {rotulo}", "",
        "| Indicador | Base histórica | Catálogo online Wega |", "|---|---:|---:|",
        f"| Modelos (montadora + modelo) | {len(modelos_hist)} | {len(modelos_novo)} |",
        f"| Códigos de produto distintos | {len(codigos_hist)} | {len(codigos_novo)} |",
        f"| Pares modelo × código | {len(hist)} | {len(novo)} |", "",
        f"- Modelos em ambas: **{len(modelos_hist & modelos_novo)}**; só no catálogo online (novos): "
        f"**{len(modelos_novo - modelos_hist)}**; só na base histórica: **{len(so_hist_modelos)}** "
        "(continuam consultáveis, marcados como base histórica).",
        f"- Códigos só na base histórica: **{len(codigos_hist - codigos_novo)}**; códigos novos no catálogo online: "
        f"**{len(codigos_novo - codigos_hist)}**.",
        f"- Pares modelo × código confirmados pelas duas fontes: **{len(hist & novo)}**; "
        f"divergentes ou ausentes online: **{len(hist - novo)}**.", "",
    ]
    if so_hist_modelos:
        amostra = ", ".join(f"{m} {mo}" for m, mo in so_hist_modelos[:25])
        linhas += [f"Amostra de modelos só na base histórica (nomes normalizados): {amostra}.", ""]
    return linhas


def comparar_palhetas(con):
    def bases(fontes):
        marc = ",".join("?" * len(fontes))
        return {(r[0], chave_modelo(r[1], r[2])) for r in con.execute(
            f"SELECT DISTINCT montadora_norm, modelo, montadora FROM aplicacoes WHERE fonte IN ({marc}) "
            f"AND tipo_peca='palheta' AND ausente_desde IS NULL", fontes)}
    hist, dyna, bosch_ = bases(("historico",)), bases(("dyna", "dyna_pdf")), bases(("bosch",))
    rest = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte='dyna' AND ausente_desde IS NULL").fetchone()[0]
    pdf = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte='dyna_pdf' AND ausente_desde IS NULL").fetchone()[0]
    bos = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte='bosch' AND ausente_desde IS NULL").fetchone()[0]
    total_hist = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte='historico' AND tipo_peca='palheta'").fetchone()[0]
    medidas = con.execute("SELECT COUNT(*), SUM(json_extract(detalhes,'$.medida_mm') IS NOT NULL) FROM aplicacoes "
                          "WHERE fonte='dyna_pdf' AND ausente_desde IS NULL").fetchone()
    return [
        "### Palhetas", "",
        "| Fonte | Aplicações (posição × código) | Modelos base |", "|---|---:|---:|",
        f"| Base histórica (PDF Dyna antigo) | {total_hist} | {len(hist)} |",
        f"| Dyna — catálogo PDF 2025 v11 | {pdf} | — |",
        f"| Dyna — site (API REST) | {rest} | — |",
        f"| Dyna (PDF + site) | {pdf + rest} | {len(dyna)} |",
        f"| Bosch — catálogo online | {bos} | {len(bosch_)} |", "",
        f"- Modelos base da base histórica cobertos pela Dyna atual: **{len(hist & dyna)}** de {len(hist)}; "
        f"sem cobertura atual (mantidos como histórico): **{len(hist - dyna)}**.",
        f"- Modelos base novos na Dyna atual: **{len(dyna - hist)}**.",
        f"- Modelos base com opções Dyna **e** Bosch: **{len(dyna & bosch_)}**; só Bosch: **{len(bosch_ - dyna)}**; "
        f"só Dyna: **{len(dyna - bosch_)}**.",
        f"- Aplicações Dyna do PDF com medida (mm/pol.): **{medidas[1] or 0}** de {medidas[0]}.", "",
    ]


def comparar_tecfil(con):
    fontes = defaultdict(set)
    for wega_norm, tecfil_norm, fonte in con.execute(
            "SELECT codigo_origem_norm, codigo_destino_norm, fonte FROM referencias WHERE marca_origem='Wega' "
            "AND lower(marca_destino)='tecfil' AND ausente_desde IS NULL"):
        fontes[(wega_norm, tecfil_norm)].add(fonte)
    por_wega = defaultdict(lambda: defaultdict(set))
    for (w, t), fs in fontes.items():
        for f in fs:
            por_wega[w][f].add(t)
    divergentes = [w for w, fs in por_wega.items()
                   if "historico" in fs and (fs.get("tecfil") or fs.get("wega"))
                   and not fs["historico"] & (fs.get("tecfil", set()) | fs.get("wega", set()))]
    contagem = Counter(frozenset(fs) for fs in fontes.values())
    consultados = con.execute("SELECT COUNT(*) FROM coletas WHERE fonte='tecfil'").fetchone()[0]
    codigos_wega = con.execute("SELECT COUNT(DISTINCT produto_codigo_norm) FROM aplicacoes WHERE fonte IN "
                               "('wega','historico') AND tipo_peca LIKE 'filtro_%'").fetchone()[0]
    com_tecfil = len({w for w, _ in fontes})
    return [
        "### Referências cruzadas Wega × Tecfil", "",
        f"- Códigos Wega (filtros) na base: **{codigos_wega}**; consultados no catálogo Tecfil: **{consultados}**; "
        f"com equivalência Tecfil confirmada: **{com_tecfil}** (antes: 194 pela tabela manual).",
        f"- Pares confirmados pelas duas fontes oficiais (catálogo Tecfil e catálogo Wega): "
        f"**{contagem.get(frozenset({'tecfil', 'wega'}), 0) + contagem.get(frozenset({'tecfil', 'wega', 'historico'}), 0)}**.",
        f"- Pares da tabela manual antiga que nenhuma fonte oficial confirmou com o mesmo código: **{len(divergentes)}**"
        + (f" (ex.: {', '.join(sorted(divergentes)[:10])})" if divergentes else "") + ".", "",
    ]


def duplicidades(con):
    linhas = ["### Duplicidades e divergências", ""]
    dup = con.execute("SELECT COUNT(*) FROM (SELECT veiculo_chave FROM aplicacoes WHERE fonte='historico' "
                      "GROUP BY veiculo_chave, tipo_peca, posicao, produto_codigo_norm HAVING COUNT(*) > 1)").fetchone()[0]
    linhas.append("- Linhas idênticas da base histórica (13 duplicatas exatas no catálogo de revisão) são "
                  f"consolidadas em um único registro pela chave da aplicação; duplicatas restantes por chave: {dup}.")
    for tipo, n in con.execute("SELECT tipo, COUNT(*) FROM divergencias WHERE resolvida_em IS NULL GROUP BY tipo"):
        linhas.append(f"- Divergências abertas do tipo `{tipo}`: **{n}** (ver tabela `divergencias`).")
    ausentes = con.execute("SELECT fonte, COUNT(*) FROM aplicacoes WHERE ausente_desde IS NOT NULL GROUP BY fonte").fetchall()
    for fonte, n in ausentes:
        linhas.append(f"- Aplicações de `{fonte}` que deixaram de aparecer na fonte (mantidas, marcadas): **{n}**.")
    return linhas + [""]


def gerar(caminho=None):
    con = banco.conectar_leitura(caminho)
    execucoes = {r["fonte"]: dict(r) for r in con.execute(
        "SELECT fonte, MAX(terminada_em) terminada_em, requisicoes FROM execucoes WHERE status='concluida' GROUP BY fonte")}
    texto = [f"# Relatório de migração e comparação", "",
             f"Gerado em {datetime.now():%d/%m/%Y %H:%M} a partir da base local. As contagens comparam registros "
             "normalizados (montadora e modelo sem acentos/caixa; códigos sem hífens e espaços).", "",
             "| Fonte | Última sincronização concluída |", "|---|---|"]
    texto += [f"| {f} | {e['terminada_em']} |" for f, e in sorted(execucoes.items())] + [""]
    texto += comparar_filtros(con, FILTROS, "Filtros de revisão")
    texto += comparar_filtros(con, ("filtro_cambio",), "Filtros de câmbio automático")
    texto += comparar_palhetas(con) + comparar_tecfil(con) + duplicidades(con)
    con.close()
    return "\n".join(texto)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--saida", type=Path, default=Path("docs/relatorio-migracao.md"))
    parser.add_argument("--banco", type=Path)
    args = parser.parse_args()
    args.saida.write_text(gerar(args.banco), encoding="utf-8")
    print(f"Relatório gravado em {args.saida}")


if __name__ == "__main__":
    main()
