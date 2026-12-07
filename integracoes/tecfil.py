"""Adaptador Tecfil (referências cruzadas Wega → Tecfil).

Usa a consulta de referência do catálogo público (API Ideia2001). Só grava
equivalências que o próprio catálogo Tecfil declara para a marca WEGA.
Nunca usa a busca por placa (protegida por reCAPTCHA) nem caminhos /render/.
"""

import base64
import json
import re

from .http import ErroFonte
from .normalizacao import normalizar_codigo
from .renovacao import itens_para_coletar
from .sincronizacao import AdaptadorBase

SITE = "https://catalogo.tecfil.com.br/"
API = "https://catalogoexpresso.com.br/ideia2001/api/v2/consulta"
RE_CHAVE = re.compile(r'chavePerfil\\*"\s*:\s*\\*"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})')


def _rotacionar(texto, deslocamentos):
    for k in reversed(deslocamentos):
        corte = len(texto) - k
        texto = texto[corte:] + texto[:corte]
    return texto


def decodificar(texto):
    """Reverte a codificação das respostas (mesmo procedimento do JavaScript do catálogo)."""
    texto = texto.strip()
    if texto[:1] in "{[":
        return json.loads(texto)
    try:
        a, b, c = base64.b64decode(texto).decode("utf-8").split("<!1!>")
        bruto = _rotacionar(_rotacionar(b, json.loads(c)), json.loads(a))
        return json.loads(base64.b64decode(bruto).decode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise ErroFonte("Tecfil: resposta em formato não reconhecido") from exc


def filtro(chave, descricao, codigo=None):
    partes = [f"{chave}<!2!>{descricao}"]
    if codigo is not None:
        partes.append(f"cod{chave}<!2!>{codigo}")
    return "<!1!>".join(partes)


class AdaptadorTecfil(AdaptadorBase):
    fonte = "tecfil"

    def chave_perfil(self):
        pagina = self.cliente.get(SITE).text
        m = RE_CHAVE.search(pagina)
        if not m:
            raise ErroFonte("Tecfil: chave pública do catálogo não encontrada na página")
        return m[1]

    def consulta(self, chave, **params):
        resposta = self.cliente.get(API, params={"chavePerfil": chave, "idm": "pt", "tabAtiva": "0", **params})
        dados = decodificar(resposta.text)
        if not isinstance(dados, dict) or not isinstance(dados.get("data"), list):
            raise ErroFonte("Tecfil: resposta sem lista de dados")
        return dados["data"]

    def coletar(self, coleta, modo):
        chave = self.chave_perfil()
        codigos = {r[0] for r in self.con.execute(
            "SELECT DISTINCT produto_codigo FROM aplicacoes WHERE fonte IN ('wega', 'historico') "
            "AND tipo_peca LIKE 'filtro_%'")}
        if not codigos:
            raise ErroFonte("Tecfil: nenhum código Wega na base local; sincronize a Wega primeiro")
        por_norm = {}
        for codigo in sorted(codigos):
            por_norm.setdefault(normalizar_codigo(codigo), codigo)
        alvo = itens_para_coletar(self.con, self.fonte, sorted(por_norm), modo, self.config.get("lote_renovacao", 400))
        for norm in alvo:
            if coleta.ja_feito(norm):
                continue
            codigo = por_norm[norm]
            try:
                linhas = self.consulta(chave, idConsulta="PESQUISA", tipoRetorno="REFERENCIA",
                                       filtros=filtro("NumeroProdutoReferencia", codigo),
                                       limit="20", offset="0", ordenacao="")
            except ErroFonte as exc:
                coleta.aviso(f"Referência {codigo}: {exc}")
                continue
            self.gravar_referencias(coleta, codigo, linhas)
            coleta.feito(norm)

    def gravar_referencias(self, coleta, codigo, linhas):
        """Registra as equivalências da resposta para o código Wega consultado."""
        norm = normalizar_codigo(codigo)
        for linha in linhas:
            marca = str(linha.get("DescricaoFabricanteReferencia") or "").strip().upper()
            informado = str(linha.get("NumeroProdutoReferencia") or "")
            tecfil = str(linha.get("NumeroProdutoTecFil") or "").strip()
            if marca != "WEGA" or normalizar_codigo(informado) != norm or not tecfil:
                continue
            coleta.referencia(marca_origem="Wega", codigo_origem=codigo, marca_destino="Tecfil",
                              codigo_destino=tecfil, tipo="equivalente",
                              detalhes={"descricao": linha.get("DescricaoProduto"), "codigo_wega_informado": informado,
                                        "codigo_produto_tecfil": linha.get("CodigoProduto")})
            coleta.produto(codigo=tecfil, categoria=linha.get("DescricaoProduto"), url=SITE)
