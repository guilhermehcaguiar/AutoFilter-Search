"""Resolve a visão do veículo a partir dos registros de aplicação do catálogo."""

import json
from dataclasses import dataclass

from .normalizacao import chave_modelo, modelo_base, normalizar_texto

FONTE_PRINCIPAL = {"revisao": "wega", "cambio": "wega", "palhetas": "dyna_pdf"}
FONTES_PALHETAS = {"Dyna": (FONTE_PRINCIPAL["palhetas"], "dyna", "historico"), "Bosch": ("bosch",)}
_FABRICANTES_PALHETAS = {fonte: fabricante for fabricante, fontes in FONTES_PALHETAS.items() for fonte in fontes}
_ORDEM_FONTES_PALHETAS = {fonte: i for i, fonte in enumerate(_FABRICANTES_PALHETAS)}
_ORDEM_POSICAO = {posicao: i for i, posicao in enumerate(
    ("motorista", "passageiro", "motorista_passageiro", "dianteira", "kit_dianteiro", "traseira"))}
_ORIGEM_TRANSMISSAO = "catálogo PDF Wega 2023–2024"


@dataclass(frozen=True)
class GrupoFiltros:
    aplicacoes: tuple[dict, ...]
    transmissoes: tuple[str, ...] = ()
    origem_transmissao: str = ""
    rotulo_origem_transmissao: str = ""


@dataclass(frozen=True)
class OpcaoPalheta:
    referencia: dict
    fontes: tuple[str, ...]
    detalhes: dict


@dataclass(frozen=True)
class GrupoPalhetas:
    fabricante: str
    modelo_base: str
    periodo: tuple[int | None, int | None]
    aplicacoes: tuple[dict, ...]
    fontes: tuple[str, ...]
    atualizado: str
    opcoes: tuple[OpcaoPalheta, ...]


def _modelo_gravado(registro):
    return registro["montadora_norm"], registro["modelo_norm"]


def _chave_cobertura(registro):
    return (*_modelo_gravado(registro), registro["tipo_peca"], registro["produto_codigo_norm"])


def _periodos_sobrepostos(a, b):
    inicio_a, inicio_b = a["ano_inicio"], b["ano_inicio"]
    if inicio_a is None or inicio_b is None:
        return inicio_a is None and inicio_b is None
    fim_a, fim_b = a["ano_fim"], b["ano_fim"]
    return (fim_a is None or inicio_b <= fim_a) and (fim_b is None or inicio_a <= fim_b)


def _grupos_filtros(registros, modulo):
    fonte_principal = FONTE_PRINCIPAL[modulo]
    online, historicos, cobertura = {}, {}, {}
    for r in registros:
        if r["fonte"] == fonte_principal and r["ausente_desde"] is None:
            online.setdefault(r["veiculo_chave"], []).append(r)
            cobertura.setdefault(_chave_cobertura(r), []).append(r)
        elif r["fonte"] == "historico":
            historicos.setdefault(r["veiculo_chave"], []).append(r)

    exclusivos = []
    for grupo in historicos.values():
        if any(not any(_periodos_sobrepostos(r, atual) for atual in cobertura.get(_chave_cobertura(r), ()))
               for r in grupo):
            exclusivos.append(grupo)
    return online.values(), historicos.values(), exclusivos


def revisao(registros):
    """Agrupa dicts de aplicação dos filtros de revisão por veículo e fonte, com a Wega primeiro."""
    online, _, exclusivos = _grupos_filtros(registros, "revisao")
    return [GrupoFiltros(tuple(grupo)) for grupo in (*online, *exclusivos)]


def cambio(registros):
    """Agrupa dicts de aplicação de câmbio e resolve a transmissão pelo modelo e código do filtro."""
    online, historicos, exclusivos = _grupos_filtros(registros, "cambio")
    transmissoes = {}
    for grupo in historicos:
        if grupo[0]["transmissao"]:
            for r in grupo:
                chave = (*_modelo_gravado(r), r["produto_codigo_norm"])
                transmissoes.setdefault(chave, set()).add(r["transmissao"])

    grupos = []
    for grupo in online:
        modelo = _modelo_gravado(grupo[0])
        codigos = {t for r in grupo for t in transmissoes.get((*modelo, r["produto_codigo_norm"]), ())}
        if codigos:
            grupos.append(GrupoFiltros(tuple(grupo), tuple(sorted(codigos)), "historico", _ORIGEM_TRANSMISSAO))
        else:
            grupos.append(GrupoFiltros(tuple(grupo)))
    for grupo in exclusivos:
        transmissao = grupo[0]["transmissao"]
        grupos.append(GrupoFiltros(tuple(grupo), (transmissao,) if transmissao else (), "historico"))
    return grupos


def _base_palheta(registro):
    return registro["montadora_norm"], chave_modelo(registro["modelo"], registro["montadora"])


def _selecionar_palhetas(registros, divergencias):
    fonte_pdf = FONTE_PRINCIPAL["palhetas"]
    oficiais, historicos, codigos_pdf = [], [], {}
    for r in registros:
        fonte = r["fonte"]
        if fonte == "historico":
            historicos.append(r)
        elif fonte in _FABRICANTES_PALHETAS and r["ausente_desde"] is None:
            oficiais.append(r)
            if fonte == fonte_pdf:
                codigos_pdf.setdefault(_base_palheta(r), set()).add(r["produto_codigo_norm"])

    ocultos = {d["chave"] for d in divergencias
               if d["tipo"] == "montadora_divergente" and d["resolvida_em"] is None}
    # O site da Dyna só é filtrado onde o PDF cobre o modelo: lá, código só do site é divergência.
    # Onde o PDF não cobre, o site é a única referência Dyna e entra inteiro.
    selecionados = [r for r in oficiais if r["fonte"] != "dyna" or _base_palheta(r) not in codigos_pdf
                    or r["produto_codigo_norm"] in codigos_pdf[_base_palheta(r)]]
    # O histórico só entra para modelos sem cobertura de nenhuma fonte Dyna atual (PDF ou site).
    cobertos = {_base_palheta(r) for r in oficiais if _FABRICANTES_PALHETAS[r["fonte"]] == "Dyna"}
    selecionados.extend(r for r in historicos if _base_palheta(r) not in cobertos
                        and "|".join(_modelo_gravado(r)) not in ocultos)
    return selecionados


def _opcao_palheta(registros):
    detalhes = {}
    for r in registros:
        dados = json.loads(r["detalhes"])
        for campo in ("linha", "encaixe", "adaptador", "observacoes"):
            if valores := [valor for valor in dados.get(campo, []) if valor]:
                detalhes.setdefault(campo, valores)
        if codigo := dados.get("codigo_comercial"):
            detalhes.setdefault("codigo_comercial", codigo)
        # A medida em milímetros e polegadas vem da mesma aplicação.
        if (dados.get("medida_mm") or dados.get("medida_pol")) and "medida_mm" not in detalhes:
            detalhes["medida_mm"] = dados.get("medida_mm")
            detalhes["medida_pol"] = dados.get("medida_pol")
    return OpcaoPalheta(registros[0], _fontes(registros), detalhes)


def _fontes(registros):
    return tuple(dict.fromkeys(r["fonte"] for r in registros))


def _opcoes_palhetas(registros):
    por_opcao = {}
    for r in registros:
        chave = r["posicao"], r["produto_codigo"]
        por_opcao.setdefault(chave, []).append(r)
    ordem = sorted(por_opcao, key=lambda chave: (_ORDEM_POSICAO.get(chave[0], 99), chave[1]))
    return tuple(_opcao_palheta(por_opcao[chave]) for chave in ordem)


def palhetas(registros, ano_atual, divergencias=()):
    """Devolve grupos prontos por fabricante, modelo, período e variante.

    Recebe dicts de aplicacoes (detalhes em JSON) e, opcionalmente, de divergencias.
    Cada grupo conserva as aplicações aceitas e cada opção identifica suas fontes.
    Usa ano_atual como limite para períodos com início e sem fim informado.
    """
    selecionados = _selecionar_palhetas(registros, divergencias)
    por_prioridade = sorted(selecionados, key=lambda r: _ORDEM_FONTES_PALHETAS[r["fonte"]])
    nomes = {}
    for r in por_prioridade:
        nomes.setdefault(_base_palheta(r), modelo_base(r["modelo"]))

    grupos = {}
    for r in selecionados:
        base = _base_palheta(r)
        fabricante = _FABRICANTES_PALHETAS[r["fonte"]]
        inicio = r["ano_inicio"]
        fim = (ano_atual if r["ano_fim"] is None else r["ano_fim"]) if inicio is not None else None
        # As aplicações do grupo pertencem à mesma seleção de montadora, modelo e ano na tela.
        chave = (fabricante, r["montadora"], base, normalizar_texto(r["modelo"]), (inicio, fim), r["versao"])
        grupos.setdefault(chave, []).append(r)

    resultado = []
    for (fabricante, _, base, _, periodo, _), aplicacoes in grupos.items():
        ordenadas = sorted(aplicacoes, key=lambda r: _ORDEM_FONTES_PALHETAS[r["fonte"]])
        resultado.append(GrupoPalhetas(fabricante, nomes[base], periodo, tuple(aplicacoes), _fontes(ordenadas),
                                       max(r["ultima_validacao"] for r in aplicacoes), _opcoes_palhetas(ordenadas)))
    return resultado
