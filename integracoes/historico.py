"""Migração da base histórica (CSVs extraídos dos PDFs) para o banco local.

Os CSVs não são alterados. Cada linha vira uma aplicação da fonte `historico`,
com os valores originais preservados. Problemas conhecidos são registrados em
`divergencias` e sinalizados no registro, sem excluir dados.
"""

import json
import re
from pathlib import Path

from catalogos import ler_csv, normalizar_catalogo

from . import banco, execucao
from .sincronizacao import Coleta

DADOS = Path(__file__).resolve().parents[1] / "data"
FILTROS = {"Filtro_Ar": "filtro_ar", "Filtro_Oleo": "filtro_oleo",
           "Filtro_Combustivel": "filtro_combustivel", "Filtro_Cabine": "filtro_cabine"}
PALHETAS = {"Palheta_Motorista": "motorista", "Palheta_Passageiro": "passageiro", "Palheta_Traseira": "traseira"}
ORIGEM = {"catalogo.csv": "PDF Wega linha leve 2023–2024", "cambio.csv": "PDF Wega câmbio automático 2023–2024",
          "palhetas.csv": "PDF Dyna (edições 2021/2025)", "conversao.csv": "Tabela Wega × Tecfil"}


def _ano(valor):
    return None if valor is None or str(valor) in ("<NA>", "nan") else int(valor)


def _registro_base(arquivo, row, versao):
    ini, fim = _ano(row["Ano_Inicio_Int"]), _ano(row["Ano_Fim_Int"])
    suspeitas = []
    # Anos de um dígito (ex.: '1', '7') vêm de extração truncada: não são convertidos em 2001, 2007.
    if re.fullmatch(r"\d", str(row["Ano_Inicio"]).strip()):
        suspeitas.append(f"ano inicial '{row['Ano_Inicio']}' truncado no PDF")
        ini = fim = None
    if "..." in " ".join(str(v) for v in row.values()):
        suspeitas.append("texto truncado na extração do PDF")
    identidade = (arquivo, row["Nome_Montadora"], row["Nome_Modelo"], versao,
                  str(row["Ano_Inicio"]), str(row["Ano_Fim"]))
    return {
        "identidade_veiculo": identidade, "montadora": row["Nome_Montadora"], "modelo": row["Nome_Modelo"],
        "versao": versao, "anos": (ini, fim), "litragens": row.get("Litragens_Motor") or (),
        "ano_texto": " / ".join(v for v in (str(row["Ano_Inicio"]), str(row["Ano_Fim"])) if v),
        "url": ORIGEM[arquivo],
    }, suspeitas


def importar(con, coleta, pasta=DADOS):
    cilindradas = (pasta / "cilindradas.csv").read_bytes() if (pasta / "cilindradas.csv").is_file() else b""
    for arquivo in ("catalogo.csv", "cambio.csv", "palhetas.csv"):
        caminho = pasta / arquivo
        if not caminho.is_file():
            coleta.aviso(f"{arquivo} não encontrado")
            continue
        df = normalizar_catalogo(caminho.read_bytes(), arquivo, complemento=cilindradas if arquivo == "catalogo.csv" else b"")
        for aviso in df.attrs.get("avisos", []):
            coleta.aviso(f"{arquivo}: {aviso}")
        for _, row in df.iterrows():
            row = row.to_dict()
            versao = row["Classificacao_Modelo"]
            base, suspeitas = _registro_base(arquivo, row, versao)
            if arquivo == "catalogo.csv":
                pecas = [(tipo, row[col], "", {}) for col, tipo in FILTROS.items()]
            elif arquivo == "cambio.csv":
                pecas = [("filtro_cambio", c.strip(), "", {}) for c in row["Filtro_Cambio"].split(" / ")]
                base["transmissao"] = row["Codigo_Cambio"]
            else:
                encaixe = row["Tipo_Gancho"]
                pecas = [("palheta", row[col], posicao, {"encaixe": [encaixe] if encaixe else []})
                         for col, posicao in PALHETAS.items()]
            for tipo, codigo, posicao, extra in pecas:
                codigo = str(codigo).replace("\xa0", " ").strip()
                if not codigo or codigo.upper() in ("NAN", "NONE", "N/A"):
                    continue
                coleta.aplicacao(**base, tipo_peca=tipo, posicao=posicao, produto_codigo=codigo,
                                 detalhes={**extra, "arquivo": arquivo, "suspeitas": suspeitas, "valor_original": codigo})
    conversoes = pasta / "conversao.csv"
    if conversoes.is_file():
        for _, row in ler_csv(conversoes.read_bytes(), "conversao.csv").iterrows():
            wega = row["Codigo_Wega"].replace("\xa0", "").strip()
            tecfil = row["Codigo_Tecfil"].replace("\xa0", "").strip()
            if wega and tecfil and tecfil.upper() not in ("N/A", "NONE"):
                coleta.referencia(marca_origem="Wega", codigo_origem=wega, marca_destino="Tecfil",
                                  codigo_destino=tecfil, tipo="equivalente",
                                  detalhes={"tipo_filtro": row["Tipo_Filtro"], "arquivo": "conversao.csv"})


def detectar_divergencias(con, *, confirmar=True):
    """Sinaliza palhetas históricas cujo modelo só existe sob outra montadora nas fontes oficiais."""
    oficiais = {}
    for r in con.execute("SELECT DISTINCT montadora_norm, modelo_norm FROM aplicacoes "
                         "WHERE fonte IN ('dyna', 'dyna_pdf') AND ausente_desde IS NULL"):
        oficiais.setdefault(r["modelo_norm"], set()).add(r["montadora_norm"])
    total = 0
    for r in con.execute("SELECT DISTINCT montadora, montadora_norm, modelo, modelo_norm FROM aplicacoes "
                         "WHERE fonte = 'historico' AND tipo_peca = 'palheta'").fetchall():
        outras = oficiais.get(r["modelo_norm"], set())
        if outras and r["montadora_norm"] not in outras:
            banco.registrar_divergencia(
                con, "montadora_divergente", "historico", f"{r['montadora_norm']}|{r['modelo_norm']}",
                f"{r['montadora']} {r['modelo']}: no catálogo Dyna oficial o modelo pertence a "
                f"{', '.join(sorted(outras))}. Provável erro de extração do PDF; ocultado na consulta.")
            total += 1
    for r in con.execute("SELECT DISTINCT montadora, modelo, ano_texto, detalhes FROM aplicacoes "
                         "WHERE fonte = 'historico' AND detalhes LIKE '%truncad%'").fetchall():
        banco.registrar_divergencia(con, "dado_truncado", "historico", f"{r['montadora']}|{r['modelo']}|{r['ano_texto']}",
                                    f"{r['montadora']} {r['modelo']} ({r['ano_texto']}): "
                                    + "; ".join(json.loads(r["detalhes"]).get("suspeitas", [])))
        total += 1
    if confirmar:
        con.commit()
    return total


def migrar(caminho=None, pasta=DADOS):
    con = banco.conectar(caminho)
    try:
        ciclo = execucao.iniciar(con, "historico", "completa", retomar=False)
        if ciclo is None:
            return execucao.ignorada("historico")
        coleta = Coleta(con, ciclo.id, "historico", ciclo.checkpoint)
        importar(con, coleta, pasta)
        ciclo.registrar("coletada", checkpoint=coleta.checkpoint, erros=coleta.erros)

        def concluir(resumo):
            resumo["divergencias"] = detectar_divergencias(con, confirmar=False)
            ciclo.registrar("concluida", resumo=resumo, confirmar=False)

        return banco.promover(con, ciclo.id, "historico", escopo_completo=True, minimo_relativo=0.9,
                              ao_publicar=concluir)
    except execucao.ExecucaoSubstituida:
        return execucao.ignorada("historico")
    finally:
        con.close()
