"""Adaptador do catálogo PDF oficial da Dyna (aplicações por posição e medidas).

O PDF mais recente é descoberto pela biblioteca de mídia pública do site. A
conversão usa `pdftotext -layout` (poppler-utils). O arquivo só é reprocessado
quando seu conteúdo muda (SHA-256).
"""

import hashlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .http import ErroFonte
from .normalizacao import normalizar_codigo
from .sincronizacao import AdaptadorBase

MIDIA = "https://dyna.com.br/wp-json/wp/v2/media"
HOSTS_PERMITIDOS = {"dyna.com.br", "www.dyna.com.br"}


def url_permitida(url):
    """O endereço do PDF vem de uma resposta externa: só HTTPS no site oficial da Dyna."""
    partes = urlsplit(str(url))
    return partes.scheme == "https" and partes.hostname in HOSTS_PERMITIDOS
RE_LINHA = re.compile(r"^(?P<modelo>\S.*?)\s{2,}(?P<ini>\d{2}|-)\s*/\s*(?P<fim>\d{2}|-)\s{2,}(?P<resto>\S.*)$")
RE_PRODUTO = re.compile(r"^\s*(?P<codigo>[A-Z0-9]{2,6}(?: [A-Z])?)\s+(?P<aplic>[DT](?:/[DT])?)\s+(?P<mm>\d{3}(?:/\d{3})?)\s+"
                        r"(?P<pol>\d{2}(?:,\d)?[”\"]?(?:/\d{2}(?:,\d)?[”\"]?)?)\s+(?P<emb>Par|Peça|Kit)\b\s*(?P<principais>.*)$")
LEVE = ["conexao", "convencional", "dx", "slim_mp", "slim_m", "slim_p", "hib_m", "hib_p", "traseira", "engate_traseira"]
PESADA = ["conexao", "convencional", "dx", "slim_m", "slim_p"]
COLUNAS_PECA = {  # coluna: (posição, linha)
    "convencional": ("motorista_passageiro", "Convencional"), "dx": ("motorista_passageiro", "DX"),
    "slim_mp": ("motorista_passageiro", "Slim Blade"), "slim_m": ("motorista", "Slim Blade"),
    "slim_p": ("passageiro", "Slim Blade"), "hib_m": ("motorista", "Híbrida"), "hib_p": ("passageiro", "Híbrida"),
    "traseira": ("traseira", "Traseira"),
}


def vazio(valor):
    return valor is None or valor.strip() in ("", "-", "–")


def dividir_por_posicao(linha, inicio, posicoes):
    """Distribui as palavras de `linha[inicio:]` entre as colunas cujas posições iniciais são conhecidas."""
    celulas = [[] for _ in posicoes]
    for m in re.finditer(r"\S+", linha[inicio:]):
        x = m.start() + inicio
        indice = min(range(len(posicoes)), key=lambda i: abs(posicoes[i] - x))
        celulas[indice].append(m.group())
    return [" ".join(c) for c in celulas]


def completar_celulas(celulas, total):
    """Separa células coladas por um único espaço ('H614 205/R12', '053/15E S / Dyna').

    Divide, da direita para a esquerda, no primeiro espaço de cada célula composta,
    enquanto faltarem colunas. Devolve None se não fechar o total esperado.
    """
    celulas = list(celulas)
    for indice in range(len(celulas) - 1, -1, -1):
        if len(celulas) == total:
            break
        if " " in celulas[indice]:
            esquerda, direita = celulas[indice].split(" ", 1)
            celulas[indice:indice + 1] = [esquerda, direita]
    return celulas if len(celulas) == total else None


def interpretar(texto):
    """Converte o texto do PDF em aplicações e produtos. Devolve (aplicacoes, produtos, avisos)."""
    aplicacoes, produtos, avisos = [], {}, []
    for numero_pagina, pagina in enumerate(texto.split("\f"), 1):
        linhas = pagina.splitlines()
        if "HÍBRIDA" in pagina and "CONEXÃO" in pagina:
            layout, categoria = LEVE, "Linha leve"
        elif "CONEXÃO" in pagina and "LINHA PESADA" in pagina:
            layout, categoria = PESADA, "Linha pesada"
        else:
            # Páginas de ônibus têm duas tabelas lado a lado e ficam fora do escopo (ver docs/integracoes/dyna.md).
            layout = None
        for linha in linhas:
            m = RE_PRODUTO.match(linha)
            if m and "CÓDIGO" not in linha:
                produtos[normalizar_codigo(m["codigo"])] = {
                    "codigo": m["codigo"], "aplicacao": {"D": "Dianteira", "T": "Traseira", "D/T": "Dianteira/Traseira"}.get(m["aplic"], m["aplic"]),
                    "mm": m["mm"], "polegadas": m["pol"].replace("”", '"'), "embalagem": m["emb"],
                    "principais_aplicacoes": m["principais"].strip()}
        if layout is None:
            continue
        # Posições das colunas, a partir das linhas bem formadas desta página.
        boas, posicoes = [], None
        for linha in linhas:
            m = RE_LINHA.match(linha.rstrip())
            if m:
                partes = list(re.finditer(r"\S+(?: \S+)*", linha[m.start("resto"):]))
                if len(partes) == len(layout):
                    boas.append([p.start() + m.start("resto") for p in partes])
        if boas:
            posicoes = [sorted(col)[len(col) // 2] for col in zip(*boas)]
        marca, anterior_vazia, ultima = None, True, None
        for linha in linhas:
            limpa = linha.rstrip()
            if not limpa.strip():
                anterior_vazia = True
                continue
            m = RE_LINHA.match(limpa)
            if m:
                celulas = re.split(r"\s{2,}", m["resto"].strip())
                if len(celulas) < len(layout):
                    celulas = completar_celulas(celulas, len(layout)) or celulas
                if len(celulas) != len(layout):
                    if posicoes and len(layout) > 1:
                        celulas = dividir_por_posicao(limpa, m.start("resto"), posicoes)
                    else:
                        celulas = celulas[:len(layout)] + [""] * (len(layout) - len(celulas))
                if marca is None:
                    avisos.append(f"Página {numero_pagina}: linha sem montadora ignorada: {limpa[:60]}")
                    continue
                ultima = {"pagina": numero_pagina, "categoria": categoria, "montadora": marca,
                          "modelo": m["modelo"].strip(), "ini": m["ini"], "fim": m["fim"],
                          **dict(zip(layout, celulas))}
                aplicacoes.append(ultima)
                anterior_vazia = False
                continue
            if not linha.startswith(" ") and len(limpa) <= 40:
                if anterior_vazia:
                    marca = limpa.strip()
                elif ultima is not None and ultima["modelo"].endswith("/"):
                    ultima["modelo"] += " " + limpa.strip()  # nome de modelo quebrado em duas linhas
            anterior_vazia = False
    return aplicacoes, produtos, avisos


class AdaptadorDynaPDF(AdaptadorBase):
    fonte = "dyna_pdf"

    def escopo_completo(self, modo):
        return True

    def localizar_pdf(self):
        if self.config.get("url"):
            return self.config["url"]
        midias = self.cliente.get_json(MIDIA, params={"mime_type": "application/pdf", "search": "catal",
                                                      "per_page": 50, "_fields": "date,source_url"})
        catalogos = [m for m in midias if re.search(r"(?i)cat[aá]l[oa]go", m.get("source_url", ""))]
        if not catalogos:
            raise ErroFonte("Dyna: nenhum catálogo PDF publicado na biblioteca de mídia")
        return max(catalogos, key=lambda m: m["date"])["source_url"]

    def baixar_pdf(self, url):
        """Baixa o PDF seguindo redirecionamentos só dentro da lista de endereços permitidos.

        A lista vale para cada salto: um redirecionamento para fora do site oficial é recusado
        antes de qualquer requisição ao novo endereço."""
        for _ in range(4):
            resposta = self.cliente.get(url, aceitar=(200, 301, 302, 303, 307, 308), redirecionar=False)
            if resposta.status_code == 200:
                return resposta.content
            destino = urljoin(url, resposta.headers.get("Location", ""))
            if not url_permitida(destino):
                raise ErroFonte("Dyna: o catálogo PDF redirecionou para fora do site oficial; download recusado")
            url = destino
        raise ErroFonte("Dyna: redirecionamentos demais ao baixar o catálogo PDF")

    def coletar(self, coleta, modo):
        if not shutil.which("pdftotext"):
            raise ErroFonte("pdftotext não encontrado: instale poppler-utils para ler o catálogo PDF da Dyna")
        url = self.localizar_pdf()
        if not url_permitida(url):
            raise ErroFonte("Dyna: endereço do catálogo PDF fora do site oficial; download recusado")
        conteudo = self.baixar_pdf(url)
        if not conteudo.startswith(b"%PDF"):
            raise ErroFonte("Dyna: o arquivo baixado não é um PDF")
        assinatura = hashlib.sha256(conteudo).hexdigest()
        anterior = self.con.execute("SELECT coletado_em FROM coletas WHERE fonte = 'dyna_pdf' AND item = ?",
                                    (f"pdf:{assinatura}",)).fetchone()
        coleta.checkpoint.update({"url": url, "sha256": assinatura})
        if anterior and modo != "completa":
            coleta.marcar_sem_alteracoes()
            return
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "catalogo.pdf"
            arquivo.write_bytes(conteudo)
            resultado = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(arquivo), "-"],
                                       capture_output=True, timeout=120, check=False)
        if resultado.returncode != 0:
            raise ErroFonte("Dyna: falha ao converter o PDF")
        aplicacoes, produtos, avisos = interpretar(resultado.stdout.decode("utf-8", "replace"))
        if len(aplicacoes) < 500:
            raise ErroFonte(f"Dyna: apenas {len(aplicacoes)} aplicações reconhecidas no PDF; formato pode ter mudado")
        for aviso in avisos[:50]:
            coleta.aviso(aviso)
        self.gravar(coleta, aplicacoes, produtos, url)
        coleta.feito(f"pdf:{assinatura}")

    def gravar(self, coleta, aplicacoes, produtos, url):
        """Registra o catálogo a partir das tabelas extraídas por `interpretar`."""
        for p in produtos.values():
            coleta.produto(codigo=p["codigo"], categoria="palheta",
                           descricao=p["principais_aplicacoes"], especificacoes=p, url=url)
        for a in aplicacoes:
            if not self.atende(a["categoria"]):
                continue
            marca, modelo = a["montadora"], a["modelo"]
            ano_texto, anos, invalido = coleta.periodo_pdf(marca, modelo, a["ini"], a["fim"], a["pagina"])
            veiculo = coleta.chave_veiculo((marca, modelo, a["ini"], a["fim"]))
            for coluna, (posicao, linha_produto) in COLUNAS_PECA.items():
                valor = a.get(coluna)
                if vazio(valor):
                    continue
                # Uma célula pode trazer alternativas separadas por '/', como '205/R12'.
                codigos = [c.strip() for c in valor.split("/") if not vazio(c)]
                engates_traseiros = [e.strip() for e in (a.get("engate_traseira") or "").split("/")]
                for ordem, codigo in enumerate(codigos):
                    if posicao == "traseira":
                        # '053/15E' com 'S / Dyna': cada alternativa tem seu engate.
                        encaixe = (engates_traseiros[ordem] if len(engates_traseiros) == len(codigos)
                                   else a.get("engate_traseira"))
                    else:
                        encaixe = a.get("conexao")
                    medida = produtos.get(normalizar_codigo(codigo), {})
                    coleta.aplicacao(
                        veiculo_chave=veiculo, montadora=marca, modelo=modelo, anos=anos, ano_texto=ano_texto,
                        categoria_veiculo=a["categoria"], tipo_peca="palheta", coluna_pdf=coluna,
                        posicao=posicao, produto_codigo=codigo,
                        detalhes={"linha": [linha_produto], "encaixe": [] if vazio(encaixe) else [encaixe],
                                  "medida_mm": medida.get("mm"), "medida_pol": medida.get("polegadas"),
                                  "embalagem": medida.get("embalagem"), "pagina": a["pagina"],
                                  "periodo_invalido": ano_texto if invalido else None, "montadora_original": marca},
                        url=url)
