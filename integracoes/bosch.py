"""Adaptador Bosch — localizador oficial de palhetas, mercado Brasil (fonte complementar).

Três requisições trazem tudo: a árvore do mercado (montadora > modelo > período >
peças por posição), o catálogo de peças (código comercial, comprimento) e os
textos em português dos códigos de aplicação (adaptadores e restrições).
"""

from .http import ErroFonte
from .sincronizacao import AdaptadorBase

API = "https://app.boschwiperblades.com/api/v1"
MERCADO_BR = "73e9f54c76736b35551cb6045d7d2346442fcb1e"
CABECALHOS = {"Origin": "https://www.boschwiperblades.com", "Referer": "https://www.boschwiperblades.com/",
              "Accept": "application/json"}
POSICOES = {"driverside": "motorista", "passengerside": "passageiro", "rear": "traseira", "set": "kit_dianteiro"}
ENCAIXES = {"Hook": "Gancho"}
CATEGORIAS = {"cars": "Automóveis", "trucks": "Caminhões"}


class AdaptadorBosch(AdaptadorBase):
    fonte = "bosch"

    def escopo_completo(self, modo):
        return True

    def coletar(self, coleta, modo):
        mercado = self.cliente.get_json(f"{API}/markets/{MERCADO_BR}", headers=CABECALHOS)
        pecas = self.cliente.get_json(f"{API}/parts", headers=CABECALHOS)
        textos = self.cliente.get_json(f"{API}/regions/i18n/pt-br", headers=CABECALHOS)
        if not isinstance(mercado, dict) or mercado.get("countryCode") != "BR":
            raise ErroFonte("Bosch: resposta do mercado não corresponde ao Brasil")
        if not isinstance(pecas, dict) or len(pecas) < 500:
            raise ErroFonte("Bosch: catálogo de peças incompleto")
        carros = (mercado.get("vehicles", {}).get("cars") or {}).get("makers") or []
        if self.atende(CATEGORIAS["cars"]) and len(carros) < 20:
            raise ErroFonte(f"Bosch: apenas {len(carros)} montadoras de automóveis")
        self.gravar(coleta, mercado, pecas, textos)

    def gravar(self, coleta, mercado, pecas, textos):
        """Registra os veículos e as peças usadas a partir das três respostas já obtidas."""
        textos = textos if isinstance(textos, dict) else {}
        linhas = mercado.get("productLines") or {}

        usados = set()
        for tipo_veiculo, categoria in CATEGORIAS.items():
            if not self.atende(categoria):
                continue
            montadoras = (mercado.get("vehicles", {}).get(tipo_veiculo) or {}).get("makers") or []
            for montadora in montadoras:
                for modelo in montadora.get("models", []):
                    for p in modelo.get("periods", []):
                        self._gravar_periodo(coleta, categoria, montadora, modelo, p, pecas, linhas, textos, usados)
        for codigo in usados:
            info = pecas.get(codigo, {})
            detalhes = info.get("details") or {}
            linha = info.get("productLine")
            coleta.produto(codigo=codigo, categoria="palheta", descricao=info.get("shortCode"), linha=linha,
                           especificacoes={"codigo_comercial": info.get("shortCode"), "linha": linha,
                                           "classificacao": (linhas.get(linha) or {}).get("classification"),
                                           "comprimentos_mm": detalhes.get("lengths"),
                                           "embalagem": detalhes.get("packaging")})

    def _gravar_periodo(self, coleta, categoria, montadora, modelo, p, pecas, linhas, textos, usados):
        inicio, fim = p.get("from") or {}, p.get("to")
        ano_inicio, ano_fim = inicio.get("year"), (fim or {}).get("year")
        ano_texto = f"{inicio.get('month', 0):02d}/{ano_inicio} – " + (f"{fim['month']:02d}/{fim['year']}" if fim else "")
        anos = ano_inicio, None if ano_fim == 9999 else ano_fim
        versao = (p.get("modelType") or "").strip("[] ")
        vistos = set()
        for item in p.get("partNumbers", []):
            codigo, posicao = item.get("partNumber"), POSICOES.get(item.get("mp"), item.get("mp") or "")
            if not codigo or (posicao, codigo) in vistos:
                continue  # a API repete a mesma peça várias vezes no período
            vistos.add((posicao, codigo))
            usados.add(codigo)
            info = pecas.get(codigo, {})
            comprimentos = (info.get("details") or {}).get("lengths") or []
            codigos_aplicacao = list(dict.fromkeys((item.get("msc") or []) + (item.get("ssc") or [])))
            braco = item.get("specificArmName")
            coleta.aplicacao(
                identidade_veiculo=p["id"], montadora=montadora["name"], modelo=modelo["name"], versao=versao,
                anos=anos, ano_texto=ano_texto, categoria_veiculo=categoria,
                tipo_peca="palheta", posicao=posicao, produto_codigo=codigo,
                detalhes={
                    "codigo_comercial": info.get("shortCode"), "linha": [info.get("productLine")] if info.get("productLine") else [],
                    "classificacao": (linhas.get(info.get("productLine")) or {}).get("classification"),
                    "medida_mm": "/".join(str(c) for c in comprimentos) or None,
                    "medida_pol": "/".join(f"{c / 25.4:.0f}\"" for c in comprimentos) or None,
                    "encaixe": [ENCAIXES.get(braco, braco)] if braco else [],
                    "encaixe_bosch": braco,
                    "observacoes": [textos.get(f"sc.{c}", f"Código Bosch {c}") for c in codigos_aplicacao],
                    "codigos_aplicacao": codigos_aplicacao, "video": item.get("landingPageUrl"),
                    "mes_inicio": inicio.get("month"), "mes_fim": (fim or {}).get("month"),
                    "montadora_original": montadora["name"], "id_modelo": modelo.get("id")},
                url="https://www.boschwiperblades.com/xc/pt-br")
