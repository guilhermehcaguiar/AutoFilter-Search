"""Adaptador Wega (fonte principal de filtros de revisão e de câmbio).

Endpoints observados em 06/12/2026 (docs/integracoes/wega.md):
- admin-ajax.php?action=wega_search&search=busca-avancada  -> aplicações por categoria/montadora
- admin-ajax.php?action=busca_avancada                       -> opções em cascata (montadoras)
- /busca-veiculo/?CodModelo=...                              -> peças de um veículo, por categoria
- admin-ajax.php?action=wega_search_produto                  -> conversões (OEM, Tecfil...)
- /produto/?cod=...                                          -> especificações técnicas
"""

import html
import re
from urllib.parse import parse_qs, urlsplit

from .http import ErroFonte
from .normalizacao import chave_montadora, normalizar_codigo, normalizar_texto, sem_acentos
from .renovacao import itens_para_coletar
from .sincronizacao import AdaptadorBase

BASE = "https://www.wegamotors.com"
AJAX = BASE + "/wp-admin/admin-ajax.php"
CATEGORIAS = ["Passeio", "SUVs / Pick-Ups / Jipes", "Utilitários / VUCs"]
TIPOS = {
    "FILTRO DO AR": "filtro_ar", "FILTRO DE AR": "filtro_ar",
    "FILTRO DO OLEO": "filtro_oleo", "FILTRO DE OLEO": "filtro_oleo",
    "FILTRO DE COMBUSTIVEL": "filtro_combustivel", "FILTRO DO COMBUSTIVEL": "filtro_combustivel",
    "FILTRO COMBUSTIVEL": "filtro_combustivel",
    "FILTRO DE CABINE": "filtro_cabine", "FILTRO DA CABINE": "filtro_cabine", "FILTRO CABINE": "filtro_cabine",
    "FILTRO DO AR CONDICIONADO": "filtro_cabine", "FILTRO DE AR CONDICIONADO": "filtro_cabine",
    "FILTRO CAMBIO AUTOMATICO": "filtro_cambio", "FILTRO DE CAMBIO AUTOMATICO": "filtro_cambio",
    "FILTRO DO CAMBIO AUTOMATICO": "filtro_cambio", "FILTRO DE CAMBIO": "filtro_cambio",
}
RE_BLOCO_APLIC = re.compile(r'<ul class="conteudo[^"]*">(.*?)</ul>', re.S)
RE_LI = re.compile(r"<li[^>]*>(.*?)</li>", re.S)
RE_PECA = re.compile(r'<ul class="conteudo_veiculo2[^"]*">\s*<li>([^<]*)</li>\s*'
                     r'<li><a href="[^"]*[?&]cod=([^&"]+)[^"]*">([^<]*)</a></li>\s*<li>([^<]*)</li>', re.S)
RE_ESPEC = re.compile(r'<li class="tit">(.*?)</li>\s*<li class="desc"[^>]*>(.*?)</li>', re.S)


def _texto(fragmento):
    return html.unescape(re.sub(r"<[^>]+>", "", fragmento)).strip()


def tipo_peca(categoria):
    return TIPOS.get(re.sub(r"\s+", " ", sem_acentos(categoria).upper()).strip())


def ler_aplicacoes(resposta):
    """Linhas da busca avançada: devolve dicts com os parâmetros do link busca-veiculo."""
    if not isinstance(resposta, dict) or not resposta.get("success") or not isinstance(resposta.get("data"), str):
        raise ErroFonte("Wega: busca avançada sem dados válidos")
    linhas = []
    for bloco in RE_BLOCO_APLIC.findall(resposta["data"]):
        celulas = RE_LI.findall(bloco)
        if len(celulas) < 7:
            continue
        link = re.search(r'href="([^"]+busca-veiculo[^"]+)"', bloco)
        if not link:
            continue
        url = html.unescape(link[1])
        # A URL tem espaços e barras sem codificação; os valores vêm separados por '&'.
        params = {k: v[0] for k, v in parse_qs(urlsplit(url.replace(" ", "%20")).query).items()}
        linha, categoria, marca, modelo, versao, motor, ano = (_texto(c) for c in celulas[:7])
        if not params.get("CodModelo") or not marca or not modelo:
            continue
        linhas.append({"linha": linha, "categoria": categoria, "montadora": marca, "modelo": modelo,
                       "versao": versao, "motor": motor, "ano": ano, "params": params,
                       "identidade": (params["CodModelo"], params.get("ano", ano), params.get("motor", motor))})
    return linhas


def ler_pecas(pagina):
    """Peças de uma página busca-veiculo: [(categoria, código, período)]."""
    if "PRODUTOS" not in pagina or "conteudo_veiculo" not in pagina:
        raise ErroFonte("Wega: página de veículo sem a tabela de produtos")
    sem_comentarios = re.sub(r"<!--.*?-->", "", pagina, flags=re.S)
    return [(_texto(cat), _texto(texto) or html.unescape(cod), _texto(ano))
            for cat, cod, texto, ano in RE_PECA.findall(sem_comentarios)]


def ler_especificacoes(pagina):
    return {_texto(k): _texto(v) for k, v in RE_ESPEC.findall(pagina) if _texto(k)}


class AdaptadorWega(AdaptadorBase):
    fonte = "wega"

    def _ajax(self, **params):
        return self.cliente.get_json(AJAX, params=params, headers={"Referer": BASE + "/catalogo/",
                                                                   "X-Requested-With": "XMLHttpRequest"})

    def listar(self, coleta):
        aplicacoes, completas = [], set()
        categorias = [c for c in CATEGORIAS if self.atende(c)]
        for categoria in categorias:
            # A cascada devolve "Utilitários / VUCs", mas a busca só aceita a grafia sem acento
            # ("Utilitarios / VUCs", a mesma que aparece nos resultados). Tenta as duas.
            grafias = list(dict.fromkeys([categoria, sem_acentos(categoria)]))
            erro = None
            for grafia in grafias:
                try:
                    aplicacoes += ler_aplicacoes(self._ajax(action="wega_search", search="busca-avancada",
                                                            countrie="br", lang="PT", categoria=grafia, montadora="",
                                                            modelo="", descricao_modelo="", motor="", ano=""))
                    erro = None
                    break
                except ErroFonte as exc:
                    erro = exc
            if erro is None:
                completas.add(normalizar_texto(categoria))
                continue
            coleta.aviso(f"Categoria {categoria}: {erro}; consultando por montadora")
            try:
                opcoes = self._ajax(action="busca_avancada", campo="ZAR_CATEG", valor=categoria, lang="PT",
                                    ZAU_PAISES="br", ZAR_CATEG=categoria)
                montadoras = opcoes.get("data") if isinstance(opcoes, dict) else None
                if (not isinstance(montadoras, list) or not opcoes.get("success", True) or not montadoras
                        or any(not isinstance(marca, str) or not marca.strip() for marca in montadoras)):
                    raise ErroFonte("lista de montadoras inválida")
            except ErroFonte as exc:
                coleta.aviso(f"Categoria {categoria} indisponível: {exc}")
                continue
            completa = True
            for marca in montadoras:
                try:
                    aplicacoes += ler_aplicacoes(self._ajax(action="wega_search", search="busca-avancada",
                                                            countrie="br", lang="PT", categoria=categoria,
                                                            montadora=marca, modelo="", descricao_modelo="",
                                                            motor="", ano=""))
                except ErroFonte as exc:
                    completa = False
                    coleta.aviso(f"{categoria} / {marca}: {exc}")
            if completa:
                completas.add(normalizar_texto(categoria))
        if not aplicacoes:
            raise ErroFonte("Wega: nenhuma lista de aplicações disponível")
        return aplicacoes, completas

    def coletar(self, coleta, modo):
        lista, categorias_completas = self.listar(coleta)
        por_veiculo = {}
        for a in lista:
            por_veiculo.setdefault(coleta.chave_veiculo(a["identidade"]), a)
        coleta.checkpoint["veiculos_listados"] = len(por_veiculo)

        lote = self.config.get("lote_renovacao", 800)
        alvo = itens_para_coletar(self.con, self.fonte, por_veiculo, modo, lote)
        codigos_vistos = set(coleta.checkpoint.get("codigos", []))
        for chave in alvo:
            if coleta.ja_feito(chave):
                continue
            veiculo = por_veiculo[chave]
            try:
                pagina = self.cliente.get(BASE + "/busca-veiculo/", params=veiculo["params"]).text
                pecas = ler_pecas(pagina)
            except ErroFonte as exc:
                coleta.aviso(f"Veículo {veiculo['montadora']} {veiculo['modelo']} ({chave}): {exc}")
                continue
            codigos_vistos.update(self.gravar_veiculo(coleta, veiculo, pecas))
            coleta.checkpoint["codigos"] = sorted(codigos_vistos)
            coleta.feito(chave)
        coleta.salvar()
        self._coletar_produtos(coleta, modo, codigos_vistos)

        # Só uma listagem completa confirma ausências. Na retomada, a listagem atual
        # também invalida escopos gravados para veículos omitidos por uma falha.
        conhecidos = {}
        for chave, categoria in self.con.execute(
                "SELECT DISTINCT veiculo_chave, categoria_veiculo FROM aplicacoes "
                "WHERE fonte = 'wega' AND ausente_desde IS NULL"):
            if chave not in por_veiculo:
                conhecidos.setdefault(chave, set()).add(normalizar_texto(categoria))
        a_preservar = []
        for chave, categorias in conhecidos.items():
            if categorias <= categorias_completas:
                coleta.escopo(chave)
            else:
                a_preservar.append(chave)
        coleta.remover_escopo(a_preservar)

    def gravar_veiculo(self, coleta, veiculo, pecas):
        """Registra o veículo e as peças extraídas da página. Devolve os códigos de filtros."""
        chave = coleta.chave_veiculo(veiculo["identidade"])
        url = BASE + "/busca-veiculo/?" + "&".join(f"{k}={v}" for k, v in veiculo["params"].items())
        codigos_filtros = set()
        for categoria, codigo, ano_peca in pecas:
            tipo = tipo_peca(categoria) or "outro"
            if tipo != "outro":
                codigos_filtros.add(codigo)
            coleta.aplicacao(
                veiculo_chave=chave, montadora=veiculo["montadora"], modelo=veiculo["modelo"],
                versao=veiculo["versao"], motor=veiculo["motor"], ano_texto=ano_peca, ano_alternativo=veiculo["ano"],
                categoria_veiculo=veiculo["categoria"], tipo_peca=tipo, produto_codigo=codigo,
                detalhes={"categoria_original": categoria, "linha": veiculo["linha"],
                          "codigo_modelo": veiculo["params"]["CodModelo"], "montadora_original": veiculo["montadora"]},
                url=url)
        coleta.escopo(chave)
        return codigos_filtros

    def _coletar_produtos(self, coleta, modo, codigos_vistos):
        todos = set(codigos_vistos)
        todos.update(r[0] for r in self.con.execute(
            "SELECT DISTINCT produto_codigo FROM aplicacoes WHERE fonte = 'wega' AND ausente_desde IS NULL "
            "AND tipo_peca LIKE 'filtro_%'"))
        categorias = dict(self.con.execute(
            "SELECT produto_codigo_norm, tipo_peca FROM aplicacoes WHERE fonte = 'wega' GROUP BY produto_codigo_norm"))
        alvo = itens_para_coletar(self.con, self.fonte, (f"produto:{c}" for c in sorted(todos)), modo,
                                 self.config.get("lote_produtos", 400), self.config.get("max_produtos_por_execucao"))
        oem = {chave_montadora(r[0]) for r in self.con.execute("SELECT DISTINCT montadora FROM aplicacoes")} | {"oem"}
        for item in alvo:
            if coleta.ja_feito(item):
                continue
            codigo = item.split(":", 1)[1]
            try:
                detalhe = self._ajax(action="wega_search_produto", search=codigo, countrie="br", lang="PT")
                dados = detalhe.get("data") if isinstance(detalhe, dict) else None
                if not isinstance(dados, dict):
                    raise ErroFonte("detalhe sem dados")
                espec = {}
                if self.config.get("especificacoes", True):  # medidas: desligadas na oficina (só referências)
                    espec = ler_especificacoes(self.cliente.get(BASE + "/produto/", params={"cod": codigo,
                                                                                           "countrie": "br"}).text)
            except ErroFonte as exc:
                coleta.aviso(f"Produto {codigo}: {exc}")
                continue
            self.gravar_produto(coleta, codigo, dados, espec, categorias.get(normalizar_codigo(codigo)), oem)
            coleta.feito(item)

    def gravar_produto(self, coleta, codigo, dados, especificacoes, categoria, montadoras_oem):
        """Registra as especificações e conversões já obtidas para o código."""
        coleta.produto(codigo=codigo, categoria=categoria, descricao=especificacoes.get("Descrição Técnica"),
                       especificacoes=especificacoes, url=f"{BASE}/produto/?cod={codigo}&countrie=br")
        for conv in dados.get("conversoes") or []:
            marca = str(conv.get("Marca") or "").strip()
            destino = str(conv.get("Código Concorrente") or "").strip()
            if not marca or not destino:
                continue
            if normalizar_texto(marca) == "wega":
                tipo = "equivalente"
            else:
                tipo = "oem" if chave_montadora(marca) in montadoras_oem else "concorrente"
            coleta.referencia(marca_origem="Wega", codigo_origem=codigo, marca_destino=marca,
                              codigo_destino=destino, tipo=tipo,
                              detalhes={"codigo_wega_informado": conv.get("Código Wega")})
