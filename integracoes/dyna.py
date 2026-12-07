"""Adaptador Dyna — API REST pública do WordPress (fonte principal de palhetas).

Árvore de veículos: taxonomia `filtro-de-pesquisa` (tipo > marca > modelo > anos).
Produtos: post type `produtos`, cada um com os termos de veículo em que se aplica.
"""

import html

from .http import ErroFonte
from .normalizacao import normalizar_texto
from .sincronizacao import AdaptadorBase

API = "https://dyna.com.br/wp-json/wp/v2"
ATRIBUTOS = ["motorista-passageiro", "modelo-de-palheta", "aplicacao", "embalagem",
             "tipo-de-engate", "engate-avulso", "tipo-de-palheta"]
POSICOES = {"motorista": "motorista", "passageiro": "passageiro", "motorista e passageiro": "motorista_passageiro"}


def posicoes_do_produto(atributos):
    if any(normalizar_texto(a) == "traseiro" for a in atributos.get("aplicacao", [])):
        return ["traseira"]
    encontradas = [POSICOES[normalizar_texto(p)] for p in atributos.get("motorista-passageiro", [])
                   if normalizar_texto(p) in POSICOES]
    return encontradas or ["dianteira"]


class AdaptadorDyna(AdaptadorBase):
    fonte = "dyna"

    def escopo_completo(self, modo):
        return True

    def paginas(self, recurso, **params):
        # Ordenação estável por id: a ordem padrão (por nome) tem empates, como centenas de termos
        # "1997 - 2001", e a paginação do WordPress então pula ou repete itens entre as páginas.
        itens, pagina, total = {}, 1, None
        while True:
            resposta = self.cliente.get(f"{API}/{recurso}", params={"per_page": 100, "page": pagina,
                                                                    "orderby": "id", "order": "asc", **params})
            try:
                lote = resposta.json()
            except ValueError as exc:
                raise ErroFonte(f"Dyna: {recurso} não retornou JSON") from exc
            if not isinstance(lote, list):
                raise ErroFonte(f"Dyna: {recurso} com formato inesperado")
            itens.update((item["id"], item) for item in lote)
            if total is None and resposta.headers.get("X-WP-Total", "").isdigit():
                total = int(resposta.headers["X-WP-Total"])
            if pagina >= int(resposta.headers.get("X-WP-TotalPages", 1)):
                break
            pagina += 1
        if total is not None and len(itens) != total:
            raise ErroFonte(f"Dyna: {recurso} incompleto ({len(itens)} de {total}); importação recusada")
        return list(itens.values())

    def termos_por_id(self, ids):
        """Termos de veículo pedidos pelos ids (e seus ancestrais), em blocos de 100.

        A listagem paginada da taxonomia vem em ordem diferente a cada requisição (o site ignora
        `orderby`), o que pula e repete termos. Pedir ids exatos com `include` é determinístico."""
        termos, faltando = {}, set(ids)
        while faltando:
            bloco = sorted(faltando)[:100]
            resposta = self.cliente.get(f"{API}/filtro-de-pesquisa", params={
                "include": ",".join(map(str, bloco)), "per_page": 100, "orderby": "include",
                "_fields": "id,name,parent"})
            try:
                lote = resposta.json()
            except ValueError as exc:
                raise ErroFonte("Dyna: filtro-de-pesquisa não retornou JSON") from exc
            if not isinstance(lote, list):
                raise ErroFonte("Dyna: filtro-de-pesquisa com formato inesperado")
            recebidos = {t["id"]: t for t in lote if t.get("id") in bloco}
            if len(recebidos) != len(bloco):
                raise ErroFonte(f"Dyna: {len(bloco) - len(recebidos)} termos de veículo não retornados")
            termos.update(recebidos)
            faltando -= set(bloco)
            faltando |= {t["parent"] for t in recebidos.values() if t.get("parent")} - set(termos)
        return termos

    def coletar(self, coleta, modo):
        produtos = self.paginas("produtos")
        termos = self.termos_por_id({i for p in produtos for i in p.get("filtro-de-pesquisa", [])})
        nomes = {tax: {t["id"]: html.unescape(t["name"]) for t in self.paginas(tax, _fields="id,name")}
                 for tax in ATRIBUTOS}
        if len(termos) < 100 or len(produtos) < 20:
            raise ErroFonte(f"Dyna: dados incompletos ({len(termos)} termos, {len(produtos)} produtos)")
        self.gravar(coleta, produtos, termos, nomes)

    def gravar(self, coleta, produtos, termos, nomes):
        """Registra os produtos e suas aplicações usando a árvore e os nomes dos atributos."""
        def caminho(termo_id):
            nomes_caminho, atual = [], termos.get(termo_id)
            while atual:
                nomes_caminho.append(atual)
                atual = termos.get(atual["parent"])
            return list(reversed(nomes_caminho))

        for p in produtos:
            codigo = html.unescape(p["title"]["rendered"]).strip()
            atributos = {tax: [nomes[tax].get(i, str(i)) for i in p.get(tax, [])] for tax in ATRIBUTOS}
            coleta.produto(codigo=codigo, categoria="palheta",
                           linha=", ".join(atributos["modelo-de-palheta"]), descricao=", ".join(atributos["tipo-de-palheta"]),
                           especificacoes=atributos, url=p.get("link"))
            ids = set(p.get("filtro-de-pesquisa", []))
            # Usa o termo mais específico: anos (nível 4); modelos sem anos vinculados, sem período.
            folhas = [i for i in ids if len(caminho(i)) == 4]
            modelos_com_ano = {caminho(i)[2]["id"] for i in folhas}
            folhas += [i for i in ids if len(caminho(i)) == 3 and i not in modelos_com_ano]
            for termo_id in folhas:
                niveis = caminho(termo_id)
                tipo, marca, modelo = (html.unescape(n["name"]) for n in niveis[:3])
                if not self.atende(tipo):
                    continue
                anos = html.unescape(niveis[3]["name"]) if len(niveis) == 4 else ""
                for posicao in posicoes_do_produto(atributos):
                    coleta.aplicacao(
                        identidade_veiculo=termo_id, montadora=marca, modelo=modelo, ano_texto=anos,
                        categoria_veiculo=tipo, tipo_peca="palheta", posicao=posicao, produto_codigo=codigo,
                        detalhes={"linha": atributos["modelo-de-palheta"], "tipo": atributos["tipo-de-palheta"],
                                  "encaixe": atributos["tipo-de-engate"], "adaptador": atributos["engate-avulso"],
                                  "embalagem": atributos["embalagem"], "montadora_original": marca},
                        url=p.get("link"))
        coleta.checkpoint["termos"] = len(termos)
