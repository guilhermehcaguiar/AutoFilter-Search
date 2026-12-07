"""Testes da camada de integração com trechos reais dos catálogos (tests/fixtures).

Nenhum teste acessa a internet: as fontes são simuladas com respostas gravadas.
"""

import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import requests

from integracoes import banco, bosch, consulta, dyna, dyna_pdf, execucao, historico, renovacao, sincronizacao, tecfil, wega
from integracoes import sincronizar as cli
from integracoes.http import ClienteHTTP, ErroFonte
from integracoes.normalizacao import (chave_modelo, chave_montadora, modelo_base, montadora_canonica, normalizar_codigo,
                                      normalizar_texto, periodo)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(nome):
    return (FIXTURES / nome).read_text(encoding="utf-8")


def dados_dyna_site():
    # Recorte sintético da árvore WordPress. Cobre termos de ano, modelo, alias e códigos com zeros.
    termos = {i: {"id": i, "name": nome, "parent": i - 1} for i, nome in enumerate(
        ("Automóveis", "FORD", "Ka", "2015 - 2020"), 1)}
    termos.update({i: {"id": i, "name": f"Modelo {i}", "parent": 2} for i in range(5, 101)})
    produtos = [{"id": i, "title": {"rendered": codigo}, "link": f"https://dyna.com.br/produto/{i}",
                 "filtro-de-pesquisa": [3, 4] if i < 2 else [5], "aplicacao": [10]}
                for i, codigo in enumerate(["053", "999"] + [f"S-{n}" for n in range(18)])]
    return produtos, termos


class RespostaFalsa:
    def __init__(self, status=200, corpo=b"", cabecalhos=None):
        self.status_code = status
        self.headers = cabecalhos or {}
        self.raw = mock.Mock()
        self.raw.read = mock.Mock(return_value=corpo)
        self._content = corpo
        self.encoding = "utf-8"

    @property
    def content(self):
        return self._content

    @property
    def text(self):
        return self._content.decode("utf-8")

    def json(self):
        return json.loads(self._content)


class SessaoFalsa:
    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.headers = {}
        self.chamadas = []

    def get(self, url, **kwargs):
        self.chamadas.append((url, kwargs.get("params")))
        resposta = self.respostas.pop(0)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta


def cliente(respostas):
    return ClienteHTTP(requisicoes_por_segundo=0, sessao=SessaoFalsa(respostas), dormir=lambda s: None)


class BaseTemporaria(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = Path(self.pasta.name) / "teste.sqlite"
        self.backups = Path(self.pasta.name) / "backups"
        patcher = mock.patch.object(banco, "PASTA_BACKUPS", self.backups)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.con = banco.conectar(self.caminho)

    def tearDown(self):
        self.con.close()
        self.pasta.cleanup()

    def execucao(self, fonte):
        momento = banco.agora()
        eid = self.con.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                               "VALUES (?, 'completa', 'executando', ?, ?)", (fonte, momento, momento)).lastrowid
        return sincronizacao.Coleta(self.con, eid, fonte, {})


class NormalizacaoTest(unittest.TestCase):
    def test_codigos_preservam_zeros_e_barras(self):
        self.assertEqual(normalizar_codigo("WO-120"), normalizar_codigo("wo 120"))
        self.assertEqual(normalizar_codigo("053"), "053")
        self.assertEqual(normalizar_codigo("AKX-35163/C"), "AKX35163/C")
        self.assertEqual(normalizar_codigo("AKX1593/CF‐2"), "AKX1593/CF2")

    def test_periodos_das_quatro_fontes_sem_inventar_anos(self):
        self.assertEqual(periodo("16 -- 22"), (2016, 2022, False))
        self.assertEqual(periodo("2005 -->"), (2005, None, True))
        self.assertEqual(periodo("--"), (None, None, False))
        self.assertEqual(periodo("2005 - 2011"), (2005, 2011, False))
        self.assertEqual(periodo("16 / -"), (2016, None, True))
        self.assertEqual(periodo("09 / 06"), (None, None, False))  # invertido no PDF Dyna 2025
        self.assertEqual(periodo("-/-"), (None, None, False))

    def test_montadoras_e_modelos_de_fontes_diferentes(self):
        self.assertEqual(montadora_canonica("VW (VOLKSWAGEN)"), "Volkswagen")
        self.assertEqual(chave_montadora("GM/Chevrolet"), chave_montadora("CHEVROLET"))
        self.assertEqual(montadora_canonica("Reunault"), "Renault")
        self.assertEqual(modelo_base("Gol VI palhetas Slim Blade"), "Gol")
        self.assertEqual(modelo_base("Gol (com palhetas flat blade)"), "Gol")
        self.assertEqual(modelo_base("Série 3 (E90)"), "Série 3")
        self.assertEqual(modelo_base("New City Hatch"), "New City Hatch")
        # Mesmo carro com grafias de catálogos diferentes; carrocerias e versões distintas continuam separadas.
        mesmos = [(("C-Class", "Mercedes-Benz"), ("Classe C W203", "Mercedes-Benz")),
                  (("GLA-Class", "Mercedes-Benz"), ("GLA conexão TL2", "Mercedes-Benz")),
                  (("3 Series Coupé", "BMW"), ("Série 3 Coupè (E36)", "BMW")),
                  (("Fiat Coupé", "Fiat"), ("Coupé", "Fiat")),
                  (("Panorana", "Fiat"), ("Panorama", "Fiat"))]
        for a, b in mesmos:
            self.assertEqual(chave_modelo(*a), chave_modelo(*b), (a, b))
        diferentes = [(("Hilux SW4", "Toyota"), ("Hilux", "Toyota")),
                      (("Civic Hatchback", "Honda"), ("Civic", "Honda")),
                      (("Kaptur", "Renault"), ("Captur", "Renault"))]
        for a, b in diferentes:
            self.assertNotEqual(chave_modelo(*a), chave_modelo(*b), (a, b))
        self.assertEqual(modelo_base("Classe C W203"), "Classe C")  # a tela mantém o nome da fonte


class RegistrosDasFontesTest(BaseTemporaria):
    def test_aplicacao_deriva_chaves_litragem_e_periodo_alternativo(self):
        coleta = self.execucao("wega")
        coleta.aplicacao(identidade_veiculo=("A1", "16 -- 22", "1.6"), montadora="VW (VOLKSWAGEN)",
                         modelo="Gol VI", motor="1.6 Total Flex", ano_texto="?", ano_alternativo="16 -- 22",
                         tipo_peca="filtro_oleo", produto_codigo="WO-120")
        banco.promover(self.con, coleta.execucao_id, "wega", escopo_completo=False)
        r = self.con.execute("SELECT chave, veiculo_chave, montadora, montadora_norm, modelo_norm, litragem, "
                             "ano_inicio, ano_fim, ano_texto, produto_codigo_norm FROM aplicacoes").fetchone()
        self.assertEqual(tuple(r), ("A1|16 -- 22|1.6|filtro_oleo|WO120", "A1|16 -- 22|1.6", "Volkswagen",
                                    "volkswagen", "gol vi", "1.6", 2016, 2022, "?", "WO120"))

    def test_tecfil_grava_apenas_referencias_wega_para_o_codigo_consultado(self):
        coleta = self.execucao("tecfil")
        linhas = tecfil.decodificar(fixture("tecfil_referencia_WFC-538.txt"))["data"]
        adaptador = tecfil.AdaptadorTecfil(None, {}, self.con)
        adaptador.gravar_referencias(coleta, "WFC-539", linhas)
        adaptador.gravar_referencias(coleta, "WFC-538", linhas)
        banco.promover(self.con, coleta.execucao_id, "tecfil", escopo_completo=False)
        referencias = self.con.execute("SELECT codigo_origem_norm, codigo_destino_norm FROM referencias").fetchall()
        self.assertEqual([tuple(r) for r in referencias], [("WFC538", "FCA1555")])

    def test_categorias_fora_do_escopo_nao_sao_coletadas(self):
        aplicacoes, produtos, _ = dyna_pdf.interpretar(fixture("dyna_pdf_trecho.txt"))
        aplicacoes[0] = {**aplicacoes[0], "categoria": "Linha pesada"}
        coleta = self.execucao("dyna_pdf")
        dyna_pdf.AdaptadorDynaPDF(None, {"categorias": ["Linha leve"]}, None).gravar(coleta, aplicacoes, produtos, "pdf")
        banco.promover(self.con, coleta.execucao_id, "dyna_pdf", escopo_completo=True)
        self.assertEqual({r[0] for r in self.con.execute("SELECT categoria_veiculo FROM aplicacoes")}, {"Linha leve"})
        self.assertTrue(bosch.AdaptadorBosch(None, {}, None).atende("Caminhões"))  # sem lista: todas
        self.assertFalse(bosch.AdaptadorBosch(None, {"categorias": ["Automóveis"]}, None).atende("Caminhões"))

    def test_bosch_deduplica_e_traduz_restricoes(self):
        mercado = json.loads(fixture("bosch_mercado_gol.json"))
        pecas = json.loads(fixture("bosch_pecas_gol.json"))
        textos = json.loads(fixture("bosch_textos_sc.json"))
        coleta = self.execucao("bosch")
        with mock.patch.object(coleta, "aplicacao", wraps=coleta.aplicacao) as gravar:
            bosch.AdaptadorBosch(None, {}, self.con).gravar(coleta, mercado, pecas, textos)
        banco.promover(self.con, coleta.execucao_id, "bosch", escopo_completo=True)
        registros = self.con.execute("SELECT montadora, detalhes FROM aplicacoes").fetchall()
        self.assertEqual(len(registros), gravar.call_count)
        self.assertTrue(registros)
        self.assertTrue(all(r["montadora"] == "Volkswagen" for r in registros))
        detalhes = [json.loads(r["detalhes"]) for r in registros]
        self.assertTrue(all(d["medida_mm"] for d in detalhes))
        self.assertTrue(all("Código Bosch" not in o for d in detalhes for o in d["observacoes"]))


    def test_linhas_publicadas_preservam_todos_os_campos_de_catalogo(self):
        coleta = self.execucao("wega")
        adaptador = wega.AdaptadorWega(cliente([
            RespostaFalsa(corpo=fixture("wega_veiculo.html").encode()),
            RespostaFalsa(corpo=fixture("wega_detalhe_WFC-538.json").encode()),
            RespostaFalsa(corpo=fixture("wega_produto.html").encode()),
        ]), {"max_produtos_por_execucao": 1}, self.con)
        adaptador.listar = lambda _: (wega.ler_aplicacoes(json.loads(fixture("wega_busca.json")))[:1], {"passeio"})
        adaptador.coletar(coleta, "completa")
        banco.promover(self.con, coleta.execucao_id, "wega", escopo_completo=False)

        coleta = self.execucao("bosch")
        mercado = json.loads(fixture("bosch_mercado_gol.json"))
        pecas = json.loads(fixture("bosch_pecas_gol.json"))
        textos = json.loads(fixture("bosch_textos_sc.json"))
        bosch.AdaptadorBosch(None, {}, self.con).gravar(coleta, mercado, pecas, textos)
        banco.promover(self.con, coleta.execucao_id, "bosch", escopo_completo=True)

        coleta = self.execucao("dyna_pdf")
        aplicacoes, produtos, _ = dyna_pdf.interpretar(fixture("dyna_pdf_trecho.txt"))
        dyna_pdf.AdaptadorDynaPDF(None, {}, self.con).gravar(coleta, aplicacoes, produtos, "pdf")
        banco.promover(self.con, coleta.execucao_id, "dyna_pdf", escopo_completo=True)

        coleta = self.execucao("dyna")
        produtos, termos = dados_dyna_site()
        nomes = {tax: {} for tax in dyna.ATRIBUTOS}
        nomes["aplicacao"][10] = "Traseiro"
        dyna.AdaptadorDyna(None, {}, self.con).gravar(coleta, produtos, termos, nomes)
        banco.promover(self.con, coleta.execucao_id, "dyna", escopo_completo=True)

        # Assinaturas capturadas antes da refatoração. Incluem conteúdo, chaves e hashes persistidos.
        esperados = {
            "wega": "4caa5efa9c06697939b26c9349e3a65568de2740468874ca3c09c09c0d130f31",
            "bosch": "90c357c6321c18eb2f4628dd494164ee3d5621411392641708b5bb0d2f6d4153",
            "dyna_pdf": "932a56f5f4a4b26f3062fa9c2a5bf695a268ec9d1809cadb3fa534c4535e8244",
            "dyna": "dd62136445eb42a5664c9da998a76fb6038bd787ebc07c15938175f10be7387c",
        }
        for fonte, esperado in esperados.items():
            with self.subTest(fonte=fonte):
                registros = {}
                for tipo, tabela in banco.TABELA.items():
                    colunas = ", ".join(banco.CAMPOS[tipo] + ["hash", "ausente_desde"])
                    ordem = ", ".join(banco.CHAVE[tipo])
                    registros[tabela] = [tuple(linha) for linha in self.con.execute(
                        f"SELECT {colunas} FROM {tabela} WHERE fonte = ? ORDER BY {ordem}", (fonte,))]
                serializado = json.dumps(registros, ensure_ascii=False, sort_keys=True)
                self.assertEqual(hashlib.sha256(serializado.encode()).hexdigest(), esperado)


class ClienteHTTPTest(unittest.TestCase):
    def test_retenta_falhas_temporarias_com_backoff(self):
        esperas = []
        c = ClienteHTTP(requisicoes_por_segundo=0, dormir=esperas.append, sessao=SessaoFalsa([
            requests.ConnectionError(), RespostaFalsa(503), RespostaFalsa(200, b'{"ok": 1}')]))
        self.assertEqual(c.get_json("https://exemplo.test/a"), {"ok": 1})
        self.assertEqual(esperas, [2.0, 4.0])

    def test_nao_retenta_erro_definitivo_e_nao_expoe_query(self):
        c = cliente([RespostaFalsa(403)])
        with self.assertRaises(ErroFonte) as erro:
            c.get("https://exemplo.test/consulta", params={"chavePerfil": "segredo"})
        self.assertNotIn("segredo", str(erro.exception))
        self.assertEqual(len(c.sessao.chamadas), 1)

    def test_identificacao_honesta(self):
        self.assertIn("AutoFilter-Search-sync", cliente([]).sessao.headers["User-Agent"])
        self.assertNotIn("Mozilla", cliente([]).sessao.headers["User-Agent"])

    def test_limite_de_requisicoes_por_host(self):
        esperas, relogio = [], iter([0.0, 0.0, 0.2, 0.2])
        c = ClienteHTTP(requisicoes_por_segundo=1, dormir=esperas.append, relogio=lambda: next(relogio),
                        sessao=SessaoFalsa([RespostaFalsa(200), RespostaFalsa(200)]))
        c.get("https://a.test/1")
        c.get("https://a.test/2")
        self.assertAlmostEqual(esperas[0], 0.8)

    def test_json_invalido(self):
        with self.assertRaises(ErroFonte):
            cliente([RespostaFalsa(200, b"<html>")]).get_json("https://a.test/")


class AdaptadoresTest(unittest.TestCase):
    def test_wega_aplicacoes_pecas_e_especificacoes(self):
        linhas = wega.ler_aplicacoes(json.loads(fixture("wega_busca.json")))
        self.assertEqual(len(linhas), 2)
        self.assertEqual(linhas[0]["montadora"], "Volkswagen")
        self.assertTrue(linhas[0]["params"]["CodModelo"])
        pecas = wega.ler_pecas(fixture("wega_veiculo.html"))
        tipos = {wega.tipo_peca(c) for c, _, _ in pecas}
        self.assertTrue({"filtro_ar", "filtro_oleo"} <= tipos)
        espec = wega.ler_especificacoes(fixture("wega_produto.html"))
        self.assertEqual(espec["Rosca"], "M20x1,5-6H")

    def test_wega_pagina_sem_tabela_e_rejeitada(self):
        with self.assertRaises(ErroFonte):
            wega.ler_pecas("<html>erro</html>")
        with self.assertRaises(ErroFonte):
            wega.ler_aplicacoes({"success": False, "data": "Erro ao consultar a API de busca avançada."})

    def test_wega_cambio_tem_conversao_tecfil(self):
        detalhe = json.loads(fixture("wega_detalhe_WFC-538.json"))["data"]
        marcas = {c["Marca"]: c["Código Concorrente"] for c in detalhe["conversoes"]}
        self.assertEqual(marcas["Tecfil"], "FCA1555")

    def test_tecfil_decodifica_resposta_real(self):
        dados = tecfil.decodificar(fixture("tecfil_referencia_WFC-538.txt"))
        linha = dados["data"][0]
        self.assertEqual((linha["NumeroProdutoTecFil"], linha["DescricaoFabricanteReferencia"]), ("FCA1555", "WEGA"))
        with self.assertRaises(ErroFonte):
            tecfil.decodificar("não é base64")

    def test_dyna_pdf_posicoes_engates_e_medidas(self):
        aplicacoes, produtos, _ = dyna_pdf.interpretar(fixture("dyna_pdf_trecho.txt"))
        por_modelo = {(a["modelo"], a["ini"]): a for a in aplicacoes}
        ka = por_modelo[("Ka", "97")]
        self.assertEqual((ka["traseira"], ka["engate_traseira"]), ("053/15E", "S / Dyna"))
        city = por_modelo[("New City Hatch", "22")]
        self.assertEqual((city["hib_p"], city["traseira"], city["engate_traseira"]), ("H614", "205/R12", "2"))
        i3 = por_modelo[("i3", "16")]
        self.assertEqual((i3["traseira"], i3["engate_traseira"]), ("205", "1"))
        self.assertEqual(produtos["S504"]["mm"], "530/450")

    def test_dyna_paginacao_estavel_e_completa(self):
        def cliente_com(paginas, total):
            c = mock.Mock()
            def get(url, params):
                self.assertEqual((params["orderby"], params["order"]), ("id", "asc"))
                corpo = json.dumps(paginas[params["page"] - 1]).encode()
                return RespostaFalsa(corpo=corpo, cabecalhos={"X-WP-Total": str(total),
                                                              "X-WP-TotalPages": str(len(paginas))})
            c.get.side_effect = get
            return c
        completo = dyna.AdaptadorDyna(cliente_com([[{"id": 1}, {"id": 2}], [{"id": 3}]], 3), {}, None)
        self.assertEqual([i["id"] for i in completo.paginas("filtro-de-pesquisa")], [1, 2, 3])
        # Página repetida e item pulado (o defeito da ordenação por nome): a importação é recusada.
        falho = dyna.AdaptadorDyna(cliente_com([[{"id": 1}, {"id": 2}], [{"id": 2}]], 3), {}, None)
        with self.assertRaises(ErroFonte):
            falho.paginas("filtro-de-pesquisa")

    def test_dyna_termos_por_id_inclui_ancestrais(self):
        arvore = {2806: 0, 2811: 2806, 2812: 2811, 2813: 2812}
        c = mock.Mock()
        def get(url, params):
            ids = [int(i) for i in params["include"].split(",")]
            corpo = [{"id": i, "name": str(i), "parent": arvore[i]} for i in ids if i in arvore]
            return RespostaFalsa(corpo=json.dumps(corpo).encode())
        c.get.side_effect = get
        termos = dyna.AdaptadorDyna(c, {}, None).termos_por_id({2813})
        self.assertEqual(set(termos), set(arvore))
        with self.assertRaises(ErroFonte):  # termo pedido e não devolvido: recusa em vez de árvore parcial
            dyna.AdaptadorDyna(c, {}, None).termos_por_id({2813, 9999})

    def test_wega_categoria_com_acento_usa_grafia_aceita_pela_busca(self):
        busca = json.loads(fixture("wega_busca.json"))
        pedidas = []
        def ajax(**params):
            pedidas.append(params.get("categoria"))
            if params["categoria"] == "Utilitários / VUCs":  # o site recusa a grafia acentuada
                raise ErroFonte("Wega: busca avançada sem dados válidos")
            return busca
        adaptador = wega.AdaptadorWega(None, {"categorias": ["Utilitários / VUCs"]}, None)
        adaptador._ajax = ajax
        coleta = mock.Mock()
        lista, completas = adaptador.listar(coleta)
        self.assertTrue(lista)
        self.assertEqual(completas, {normalizar_texto("Utilitários / VUCs")})
        self.assertEqual(pedidas, ["Utilitários / VUCs", "Utilitarios / VUCs"])
        coleta.aviso.assert_not_called()


class SegurancaTest(unittest.TestCase):
    def test_pdf_dyna_recusa_redirecionamento_para_fora_do_site(self):
        base = "https://dyna.com.br/wp-content/uploads/2025/05/catalogo.pdf"
        sessao = SessaoFalsa([RespostaFalsa(302, cabecalhos={"Location": "https://exemplo.test/x.pdf"})])
        adaptador = dyna_pdf.AdaptadorDynaPDF(ClienteHTTP(0, sessao=sessao, dormir=lambda s: None), {}, None)
        with self.assertRaises(ErroFonte):
            adaptador.baixar_pdf(base)
        self.assertEqual([u for u, _ in sessao.chamadas], [base])  # o endereço externo nunca é pedido
        sessao = SessaoFalsa([RespostaFalsa(301, cabecalhos={"Location": "/wp-content/uploads/2025/06/novo.pdf"}),
                              RespostaFalsa(200, b"%PDF-1.7")])
        adaptador = dyna_pdf.AdaptadorDynaPDF(ClienteHTTP(0, sessao=sessao, dormir=lambda s: None), {}, None)
        self.assertEqual(adaptador.baixar_pdf(base), b"%PDF-1.7")
        self.assertEqual(sessao.chamadas[1][0], "https://dyna.com.br/wp-content/uploads/2025/06/novo.pdf")

    def test_pdf_dyna_so_do_site_oficial_em_https(self):
        self.assertTrue(dyna_pdf.url_permitida("https://dyna.com.br/wp-content/uploads/2025/05/x.pdf"))
        for url in ("http://dyna.com.br/x.pdf", "https://dyna.com.br.exemplo.test/x.pdf",
                    "https://192.168.0.10/x.pdf", "file:///etc/passwd", "https://exemplo.test/dyna.com.br/x.pdf"):
            self.assertFalse(dyna_pdf.url_permitida(url), url)

    def test_markdown_de_fonte_externa_e_escapado(self):
        import painel
        texto = painel.texto_md("Gol [clique](http://exemplo.test) ![x](http://exemplo.test/i.png)")
        self.assertNotIn("](", texto.replace("\\]", ""))
        self.assertIn("\\[clique\\]", texto)

    def test_promocao_ignora_colunas_desconhecidas_no_staging(self):
        with tempfile.TemporaryDirectory() as pasta:
            with mock.patch.object(banco, "PASTA_BACKUPS", Path(pasta) / "b"):
                con = banco.conectar(Path(pasta) / "t.sqlite")
                momento = banco.agora()
                eid = con.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                                  "VALUES ('bosch', 'completa', 'executando', ?, ?)", (momento, momento)).lastrowid
                registro = banco.normalizar_registro("produto", {"fonte": "bosch", "codigo": "X", "codigo_norm": "X"})
                registro["descricao = 'x', hash"] = "injetado"
                con.execute("INSERT INTO staging VALUES (?, 'produto', 'k', ?)", (eid, json.dumps(registro)))
                banco.promover(con, eid, "bosch", escopo_completo=False)
                self.assertEqual(con.execute("SELECT codigo, descricao FROM produtos").fetchone()[:], ("X", None))
                con.close()


class BancoTest(BaseTemporaria):
    def aplicacao(self, coleta, codigo, veiculo="v1", **extra):
        coleta.aplicacao(chave=f"{veiculo}|{codigo}", veiculo_chave=veiculo, montadora="Volkswagen",
                         modelo="Gol", tipo_peca="filtro_oleo", produto_codigo=codigo, **extra)

    def test_wega_so_reconcilia_categoria_com_listagem_completa(self):
        respostas = json.loads(fixture("wega_busca.json"))
        utilitarios = "Utilitários / VUCs"
        for falha_montadora in (False, True):
            with self.subTest(falha_montadora=falha_montadora):
                anterior = self.execucao("wega")
                self.aplicacao(anterior, "WO-ANTIGO", "passeio", categoria_veiculo="Passeio")
                self.aplicacao(anterior, "WO-UTIL", "util", categoria_veiculo="Utilitarios / VUCs")
                banco.promover(self.con, anterior.execucao_id, "wega", escopo_completo=False)
                coleta = self.execucao("wega")
                coleta.escopo("util")  # escopo de ausência que pode ter ficado de uma tentativa anterior
                http = cliente([RespostaFalsa(corpo=fixture("wega_veiculo.html").encode())]
                               * len(wega.ler_aplicacoes(respostas)))
                adaptador = wega.AdaptadorWega(http, {"categorias": ["Passeio", utilitarios]}, self.con)

                def ajax(**params):
                    if params["action"] == "busca_avancada":
                        if falha_montadora:
                            return {"success": True, "data": ["Volkswagen", "Ford"]}
                        raise ErroFonte("montadoras indisponíveis")
                    if params["categoria"] == "Passeio" or params.get("montadora") == "Volkswagen":
                        return respostas
                    raise ErroFonte("listagem indisponível")

                with mock.patch.object(adaptador, "_ajax", side_effect=ajax) as requisitar, \
                     mock.patch.object(adaptador, "_coletar_produtos"):
                    adaptador.coletar(coleta, "completa")
                if falha_montadora:
                    self.assertTrue(any(c.kwargs.get("montadora") == "Ford" for c in requisitar.call_args_list))
                banco.promover(self.con, coleta.execucao_id, "wega", escopo_completo=False)
                ausencias = dict(self.con.execute(
                    "SELECT veiculo_chave, ausente_desde FROM aplicacoes WHERE veiculo_chave IN ('passeio', 'util')"))
                self.assertIsNotNone(ausencias["passeio"])
                self.assertIsNone(ausencias["util"])

    def test_promocao_idempotente_e_sem_exclusao(self):
        c1 = self.execucao("dyna")
        self.aplicacao(c1, "WO-120")
        self.aplicacao(c1, "WO-130")
        r1 = banco.promover(self.con, c1.execucao_id, "dyna", escopo_completo=True)
        self.assertEqual(r1["aplicacao"]["novos"], 2)
        c2 = self.execucao("dyna")
        self.aplicacao(c2, "WO-120")
        self.aplicacao(c2, "WO-130")
        r2 = banco.promover(self.con, c2.execucao_id, "dyna", escopo_completo=True)
        self.assertEqual(r2["aplicacao"], {"novos": 0, "alterados": 0, "inalterados": 2, "ausentes": 0})
        c3 = self.execucao("dyna")
        self.aplicacao(c3, "WO-120", ano_texto="alterado")
        r3 = banco.promover(self.con, c3.execucao_id, "dyna", escopo_completo=True, minimo_relativo=0)
        self.assertEqual((r3["aplicacao"]["alterados"], r3["aplicacao"]["ausentes"]), (1, 1))
        total = self.con.execute("SELECT COUNT(*), SUM(ausente_desde IS NOT NULL) FROM aplicacoes").fetchone()
        self.assertEqual(tuple(total), (2, 1))  # a aplicação ausente continua na base
        self.assertTrue(list(self.backups.glob("*.sqlite")))

    def test_queda_brusca_de_volume_e_rejeitada(self):
        c1 = self.execucao("bosch")
        for i in range(60):
            self.aplicacao(c1, f"P{i}")
        banco.promover(self.con, c1.execucao_id, "bosch", escopo_completo=True)
        c2 = self.execucao("bosch")
        self.aplicacao(c2, "P1")
        with self.assertRaises(ValueError):
            banco.promover(self.con, c2.execucao_id, "bosch", escopo_completo=True)
        ativos = self.con.execute("SELECT COUNT(*) FROM aplicacoes WHERE ausente_desde IS NULL").fetchone()[0]
        self.assertEqual(ativos, 60)

    def test_escopo_parcial_so_marca_veiculos_revisitados(self):
        c1 = self.execucao("wega")
        self.aplicacao(c1, "A", veiculo="v1")
        self.aplicacao(c1, "B", veiculo="v2")
        banco.promover(self.con, c1.execucao_id, "wega", escopo_completo=False)
        c2 = self.execucao("wega")
        c2.escopo("v1")  # v1 revisitado sem peças; v2 não revisitado
        banco.promover(self.con, c2.execucao_id, "wega", escopo_completo=False)
        estados = dict(self.con.execute("SELECT veiculo_chave, ausente_desde IS NOT NULL FROM aplicacoes"))
        self.assertEqual(estados, {"v1": 1, "v2": 0})

    def test_registro_incompleto_e_recusado(self):
        coleta = self.execucao("dyna")
        with self.assertRaises(ValueError):
            coleta.aplicacao(chave="x", veiculo_chave="x", montadora="", modelo="Gol", tipo_peca="palheta",
                             produto_codigo="S1")

    def test_restaurar_backup(self):
        c1 = self.execucao("dyna")
        self.aplicacao(c1, "WO-120")
        r = banco.promover(self.con, c1.execucao_id, "dyna", escopo_completo=True)
        self.con.close()
        banco.restaurar_backup(r["backup"], self.caminho)
        self.con = banco.conectar(self.caminho)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes").fetchone()[0], 0)


class AdaptadorQueFalha(sincronizacao.AdaptadorBase):
    fonte = "bosch"
    falhar_apos = None
    tamanho_lote = 5

    def escopo_completo(self, modo):
        return True

    def coletar(self, coleta, modo):
        for i in range(self.tamanho_lote):
            if coleta.ja_feito(str(i)):
                continue
            if self.falhar_apos is not None and i == self.falhar_apos:
                raise ErroFonte("fonte fora do ar")
            coleta.aplicacao(chave=str(i), veiculo_chave=str(i), montadora="Fiat", modelo="Uno",
                             tipo_peca="palheta", produto_codigo=f"S{i}")
            coleta.feito(str(i))


class SincronizacaoTest(BaseTemporaria):
    def rodar(self, falhar_apos):
        AdaptadorQueFalha.falhar_apos = falhar_apos
        with mock.patch.object(sincronizacao, "_adaptador", lambda f, c, conf, con: AdaptadorQueFalha(c, conf, con)):
            return sincronizacao.sincronizar("bosch", caminho=self.caminho, cliente=cliente([]), config={})

    def test_falha_isolada_e_retomada(self):
        r1 = self.rodar(falhar_apos=3)
        self.assertEqual(r1["status"], "falhou")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes").fetchone()[0], 0)  # nada publicado
        r2 = self.rodar(falhar_apos=None)
        self.assertEqual(r2["status"], "concluida")
        self.assertEqual(r2["execucao"], r1["execucao"])  # mesma execução, retomada do checkpoint
        self.assertEqual(r2["resumo"]["aplicacao"]["novos"], 5)

    def test_falha_de_backup_no_cli_preserva_coleta_e_continua_as_fontes(self):
        indisponivel = self.caminho.parent / "bloqueio"
        indisponivel.touch()
        fazer_backup = banco.fazer_backup

        def backup(con, motivo, pasta=None):
            return fazer_backup(con, motivo, indisponivel if motivo == "antes-wega" else pasta)

        fontes = ["wega", "bosch"]
        with mock.patch.object(sincronizacao, "_adaptador", side_effect=lambda f, c, conf, con:
                               AdaptadorQueFalha(c, conf, con)), \
             mock.patch.object(AdaptadorQueFalha, "falhar_apos", None), \
             mock.patch.object(sincronizacao, "ClienteHTTP", return_value=cliente([])), \
             mock.patch.object(cli, "configurar_logs"), mock.patch.object(cli, "carregar_config", return_value={}), \
             mock.patch.object(cli, "ORDEM", fontes), mock.patch.object(cli, "fontes_vencidas", return_value=fontes):
            for selecao in ("--todas", "--vencidas"):
                with self.subTest(selecao=selecao), mock.patch.object(banco, "fazer_backup", side_effect=backup), \
                     redirect_stdout(io.StringIO()) as saida:
                    self.assertEqual(cli.main([selecao, "--banco", str(self.caminho)]), 1)
                    wega_falhou, bosch_ok = json.loads(saida.getvalue())
                    self.assertEqual([wega_falhou["status"], bosch_ok["status"]], ["falhou", "concluida"])
                    self.assertTrue(wega_falhou["retomavel"])
            id_falha = wega_falhou["execucao"]
            linha = self.con.execute("SELECT status, checkpoint, erros FROM execucoes WHERE id = ?", (id_falha,)).fetchone()
            self.assertEqual(linha["status"], "falhou")
            self.assertTrue(json.loads(linha["checkpoint"])["coleta_concluida"])
            self.assertIn("Publicação interrompida", linha["erros"])
            self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging WHERE execucao_id = ?", (id_falha,)).fetchone()[0], 5)
            self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte = 'wega'").fetchone()[0], 0)
            with mock.patch.object(AdaptadorQueFalha, "coletar") as coletar:
                resultado = sincronizacao.sincronizar("wega", caminho=self.caminho, config={})
            coletar.assert_not_called()
            self.assertEqual((resultado["execucao"], resultado["status"]), (id_falha, "concluida"))
            self.assertEqual(resultado["resumo"]["aplicacao"]["novos"], 5)

    def test_sincronizador_trata_cancelamento_durante_coleta_como_interrupcao(self):
        def cancelar_durante_coleta(adaptador, coleta, modo):
            coleta.produto(codigo="S1")
            coleta.feito("primeiro")
            outra = banco.conectar(self.caminho)
            try:
                self.assertEqual(execucao.cancelar(outra, "bosch"), coleta.execucao_id)
            finally:
                outra.close()
            coleta.produto(codigo="S2")

        with mock.patch.object(AdaptadorQueFalha, "coletar", cancelar_durante_coleta):
            r = self.rodar(falhar_apos=None)
        self.assertEqual(r["status"], "interrompida")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 0)
        status, erros = self.con.execute("SELECT status, erros FROM execucoes").fetchone()
        self.assertEqual((status, json.loads(erros)), ("interrompida", []))

    def test_falha_dentro_da_publicacao_reverte_as_gravacoes_e_permite_retomada(self):
        with mock.patch.object(renovacao, "registrar_coletas", side_effect=sqlite3.OperationalError("falha simulada")):
            falha = self.rodar(falhar_apos=None)
        self.assertEqual(falha["status"], "falhou")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 5)
        resultado = self.rodar(falhar_apos=None)
        self.assertEqual((resultado["execucao"], resultado["status"]), (falha["execucao"], "concluida"))

    def test_fonte_desabilitada_e_concorrencia(self):
        r = sincronizacao.sincronizar("bosch", caminho=self.caminho, config={"fontes": {"bosch": {"habilitada": False}}})
        self.assertEqual(r["status"], "desabilitada")
        momento = banco.agora()
        self.con.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                         "VALUES ('bosch', 'incremental', 'executando', ?, ?)", (momento, momento))
        self.con.commit()
        r = sincronizacao.sincronizar("bosch", caminho=self.caminho, config={})
        self.assertEqual(r["status"], "ignorada")

    def test_interrupcao_mantem_checkpoint_retomavel(self):
        def interromper(adaptador, coleta, modo):
            coleta.feito("primeiro")
            raise KeyboardInterrupt

        with mock.patch.object(AdaptadorQueFalha, "coletar", interromper):
            with self.assertRaises(KeyboardInterrupt):
                self.rodar(falhar_apos=None)
        linha = self.con.execute("SELECT id, status, checkpoint, terminada_em FROM execucoes").fetchone()
        self.assertEqual(linha["status"], "interrompida")
        self.assertEqual(json.loads(linha["checkpoint"])["feitos"], ["primeiro"])
        self.assertIsNone(linha["terminada_em"])
        self.assertEqual(self.rodar(falhar_apos=None)["execucao"], linha["id"])

    def test_rejeicao_registra_desfecho_e_preserva_publicacao(self):
        with mock.patch.object(AdaptadorQueFalha, "tamanho_lote", 60):
            self.assertEqual(self.rodar(falhar_apos=None)["status"], "concluida")
        r = self.rodar(falhar_apos=None)
        self.assertEqual(r["status"], "rejeitada")
        linha = self.con.execute("SELECT status, terminada_em, erros FROM execucoes WHERE id = ?",
                                 (r["execucao"],)).fetchone()
        self.assertEqual(linha["status"], "rejeitada")
        self.assertIsNotNone(linha["terminada_em"])
        self.assertEqual(json.loads(linha["erros"]), [r["erro"]])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes WHERE ausente_desde IS NULL").fetchone()[0],
                         60)

    def test_retomada_sem_alteracoes_conclui_sem_promover_nem_coletar(self):
        ciclo = execucao.iniciar(self.con, "bosch", "incremental")
        ciclo.registrar("coletada", checkpoint={"sem_alteracoes": True}, requisicoes=2)
        with mock.patch.object(AdaptadorQueFalha, "coletar") as coletar, mock.patch.object(banco, "promover") as promover:
            r = self.rodar(falhar_apos=None)
        coletar.assert_not_called()
        promover.assert_not_called()
        self.assertEqual((r["status"], r["execucao"], r["resumo"]), ("concluida", ciclo.id, {"sem_alteracoes": True}))
        status, resumo, requisicoes = self.con.execute("SELECT status, resumo, requisicoes FROM execucoes").fetchone()
        self.assertEqual((status, json.loads(resumo), requisicoes), ("concluida", r["resumo"], 2))

    def test_exportar_e_importar_base_com_validacao(self):
        self.con.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                         "VALUES ('wega', 'completa', 'concluida', 'x', 'x')")
        self.con.commit()
        pasta = Path(self.pasta.name)
        copia = banco.exportar(pasta / "para-notebook.sqlite", self.caminho)
        with self.assertRaises(ValueError):  # nunca sobrescreve um arquivo existente
            banco.exportar(copia, self.caminho)
        outra = pasta / "notebook" / "catalogo.sqlite"
        outra.parent.mkdir()
        banco.conectar(outra).close()
        banco.restaurar_backup(copia, outra)
        con = banco.conectar_leitura(outra)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM execucoes").fetchone()[0], 1)
        con.close()
        # Arquivo inexistente, que não é SQLite ou que não é uma base do catálogo: recusado sem tocar na base.
        (pasta / "texto.sqlite").write_text("não é banco")
        vazio = pasta / "vazio.sqlite"
        sqlite3.connect(vazio).close()
        for invalido in (pasta / "nao-existe.sqlite", pasta / "texto.sqlite", vazio):
            with self.assertRaises(ValueError, msg=invalido):
                banco.restaurar_backup(invalido, outra)
        con = banco.conectar_leitura(outra)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM execucoes").fetchone()[0], 1)
        con.close()

    def test_limite_por_execucao_prioriza_nunca_coletados(self):
        self.con.executemany("INSERT INTO coletas (fonte, item, coletado_em) VALUES ('wega', ?, ?)",
                             [("a", "2026-01-01"), ("b", "2026-02-01")])
        todos = ["b", "a", "c", "c", "d"]
        self.assertEqual(renovacao.itens_para_coletar(self.con, "wega", todos, "completa", 10, 3), ["c", "d", "a"])
        self.assertEqual(renovacao.itens_para_coletar(self.con, "wega", todos, "incremental", 1), ["c", "d", "a"])
        self.assertEqual(renovacao.itens_para_coletar(self.con, "wega", todos, "incremental", 1, 1), ["c"])
        self.assertEqual(renovacao.itens_para_coletar(self.con, "wega", todos, "completa", 1), ["c", "d", "a", "b"])

    def test_status_le_durante_sincronizacao_em_curso(self):
        self.con.commit()
        escritor = sqlite3.connect(self.caminho, timeout=0)
        escritor.execute("BEGIN IMMEDIATE")  # simula a sincronização segurando a trava de escrita
        escritor.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                         "VALUES ('wega', 'completa', 'executando', 'x', 'x')")
        try:
            linhas = cli.status(self.caminho)
            leitura = banco.conectar_leitura(self.caminho)
            with mock.patch.object(sincronizacao.shutil, "which", return_value="/usr/bin/pdftotext"):
                self.assertEqual(sincronizacao.fontes_vencidas(leitura, {}), sincronizacao.ORDEM)
            with mock.patch.object(sincronizacao.shutil, "which", return_value=None):  # Windows sem Poppler
                self.assertNotIn("dyna_pdf", sincronizacao.fontes_vencidas(leitura, {}))
            with self.assertRaises(sqlite3.OperationalError):
                leitura.execute("INSERT INTO fontes (codigo, nome, papel, tipo, url) VALUES ('x','x','x','x','x')")
            leitura.close()
        finally:
            escritor.rollback()
            escritor.close()
        self.assertEqual([l["fonte"] for l in linhas], list(banco.FONTES))


class ExecucaoTest(BaseTemporaria):
    def test_retomada_de_abandono_impede_gravacoes_do_dono_anterior(self):
        anterior = execucao.iniciar(self.con, "bosch", "incremental")
        coleta = sincronizacao.Coleta(self.con, anterior.id, "bosch", anterior.checkpoint)
        coleta.produto(codigo="S1")
        coleta.salvar()
        self.con.execute("UPDATE execucoes SET atualizada_em = ? WHERE id = ?", ("2000-01-01", anterior.id))
        self.con.commit()

        concorrente = banco.conectar(self.caminho)
        self.addCleanup(concorrente.close)
        atual = execucao.iniciar(concorrente, "bosch", "incremental")
        self.assertEqual(atual.id, anterior.id)
        self.assertNotEqual(atual.token, anterior.token)
        checkpoint = concorrente.execute("SELECT checkpoint FROM execucoes").fetchone()[0]
        self.assertEqual(json.loads(checkpoint)[execucao.TOKEN_POSSE], atual.token)
        situacao = next(linha for linha in cli.status(self.caminho) if linha["fonte"] == "bosch")
        self.assertNotIn(execucao.TOKEN_POSSE, json.loads(situacao["ultima_execucao"]["checkpoint"]))

        for gravar in (lambda: coleta.produto(codigo="S2"), lambda: coleta.escopo("v1"), coleta.salvar,
                       lambda: anterior.registrar("coletada")):
            with self.subTest(gravar=gravar), self.assertRaises(execucao.ExecucaoSubstituida):
                gravar()
        self.con.rollback()
        atual.registrar("coletada")
        with mock.patch.object(banco, "fazer_backup") as backup, self.assertRaises(execucao.ExecucaoSubstituida):
            banco.promover(self.con, anterior.id, "bosch", escopo_completo=False, token=anterior.token)
        backup.assert_not_called()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM escopo").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM produtos").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT status FROM execucoes").fetchone()[0], "coletada")

    def test_promocao_confere_posse_denovo_apos_o_backup(self):
        ciclo = execucao.iniciar(self.con, "bosch", "incremental")
        coleta = sincronizacao.Coleta(self.con, ciclo.id, "bosch", ciclo.checkpoint)
        coleta.produto(codigo="teste")
        ciclo.registrar("coletada", checkpoint=coleta.checkpoint)
        concorrente = banco.conectar(self.caminho)
        self.addCleanup(concorrente.close)

        def assumir_durante_backup(*_):
            atual = execucao.iniciar(concorrente, "bosch", "incremental")
            self.assertEqual(atual.id, ciclo.id)
            self.assertNotEqual(atual.token, ciclo.token)
            return self.backups / "teste.sqlite"

        concluir = mock.Mock()
        with mock.patch.object(banco, "fazer_backup", side_effect=assumir_durante_backup):
            with self.assertRaises(execucao.ExecucaoSubstituida):
                banco.promover(self.con, ciclo.id, "bosch", escopo_completo=False,
                               token=ciclo.token, ao_publicar=concluir)
        concluir.assert_not_called()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM produtos").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 1)

    def test_cli_cancela_a_execucao_da_fonte_e_nao_a_retoma(self):
        for fonte, desfecho in (("wega", "falhou"), ("bosch", "executando")):
            with self.subTest(fonte=fonte):
                ciclo = execucao.iniciar(self.con, fonte, "incremental")
                coleta = sincronizacao.Coleta(self.con, ciclo.id, fonte, ciclo.checkpoint)
                coleta.produto(codigo="teste")
                coleta.escopo("veiculo")
                coleta.salvar()
                if desfecho == "falhou":
                    ciclo.registrar("falhou")
                with redirect_stdout(io.StringIO()) as saida:
                    self.assertEqual(cli.main(["--cancelar", fonte, "--banco", str(self.caminho)]), 0)
                self.assertIn(f"Execução {ciclo.id} de {fonte} cancelada.", saida.getvalue())
                linha = self.con.execute("SELECT * FROM execucoes WHERE id = ?", (ciclo.id,)).fetchone()
                dados = json.loads(linha["checkpoint"])
                self.assertEqual(linha["status"], "interrompida")
                self.assertIs(dados["cancelada"], True)
                self.assertRegex(dados["cancelada_em"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
                for tabela in ("staging", "escopo"):
                    self.assertEqual(self.con.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0], 0)
                self.assertIsNone(execucao.cancelar(self.con, fonte))
                novo = execucao.iniciar(self.con, fonte, "incremental")
                self.assertNotEqual(novo.id, ciclo.id)
                self.assertFalse(novo.retomada)

    def test_conversao_de_cancelamento_manual_e_idempotente_e_limitada_ao_id(self):
        antigo = self.execucao("wega")
        antigo.produto(codigo="S1")
        antigo.escopo("v1")
        outro = self.execucao("bosch")
        self.con.executemany("UPDATE execucoes SET status = 'rejeitada', erros = ? WHERE id = ?",
                             [('["Cancelada manualmente pelo operador"]', antigo.execucao_id),
                              ('["Volume insuficiente"]', outro.execucao_id)])
        self.con.commit()
        self.assertIsNone(execucao.converter_cancelamento_manual(self.con, outro.execucao_id))
        self.assertEqual(execucao.converter_cancelamento_manual(self.con, antigo.execucao_id), antigo.execucao_id)
        sql = "SELECT status, checkpoint, erros FROM execucoes WHERE id = ?"
        linha = self.con.execute(sql, (antigo.execucao_id,)).fetchone()
        self.assertEqual(linha["status"], "interrompida")
        self.assertTrue(json.loads(linha["checkpoint"])["cancelada"])
        self.assertEqual(json.loads(linha["erros"]), ["Cancelada manualmente pelo operador"])
        self.assertIsNone(execucao.converter_cancelamento_manual(self.con, antigo.execucao_id))
        self.assertEqual(self.con.execute(sql, (antigo.execucao_id,)).fetchone(), linha)
        self.assertEqual(self.con.execute(sql, (outro.execucao_id,)).fetchone()["status"], "rejeitada")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM escopo").fetchone()[0], 0)

    def test_mudanca_de_modo_interrompe_a_anterior_e_inicia_sem_checkpoint(self):
        anterior = execucao.iniciar(self.con, "wega", "incremental")
        with self.assertRaises(RuntimeError):
            anterior.registrar("concluida")
        anterior.registrar("falhou", checkpoint={"feitos": ["v1"]})
        atual = execucao.iniciar(self.con, "wega", "completa")
        self.assertNotEqual(atual.id, anterior.id)
        self.assertEqual(atual.checkpoint, {execucao.TOKEN_POSSE: atual.token})
        linhas = self.con.execute("SELECT modo, status, terminada_em FROM execucoes ORDER BY id").fetchall()
        self.assertEqual([r[:2] for r in linhas], [("incremental", "interrompida"), ("completa", "executando")])
        self.assertIsNotNone(linhas[0]["terminada_em"])

    def test_promocao_perde_a_reserva_e_reverte_publicacao(self):
        anterior = execucao.iniciar(self.con, "bosch", "completa")
        coleta = sincronizacao.Coleta(self.con, anterior.id, "bosch", anterior.checkpoint)
        coleta.aplicacao(identidade_veiculo="v1", montadora="Fiat", modelo="Uno",
                         tipo_peca="palheta", posicao="motorista", produto_codigo="S1")
        anterior.registrar("coletada", checkpoint=coleta.checkpoint)

        concorrente = banco.conectar(self.caminho)
        self.addCleanup(concorrente.close)
        atual = execucao.iniciar(concorrente, "bosch", "completa")
        self.assertEqual(atual.id, anterior.id)
        self.assertTrue(atual.ja_coletada)
        with self.assertRaises(execucao.ExecucaoSubstituida):
            banco.promover(self.con, anterior.id, "bosch", escopo_completo=True,
                           token=anterior.token,
                           ao_publicar=lambda resumo: anterior.registrar("concluida", resumo=resumo, confirmar=False))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes").fetchone()[0], 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM staging").fetchone()[0], 1)
        banco.promover(concorrente, atual.id, "bosch", escopo_completo=True,
                       token=atual.token,
                       ao_publicar=lambda resumo: atual.registrar("concluida", resumo=resumo, confirmar=False))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT status FROM execucoes").fetchone()[0], "concluida")


class HistoricoEConsultaTest(BaseTemporaria):
    def test_migracao_preserva_base_e_sinaliza_divergencias(self):
        self.con.close()
        resumo = historico.migrar(self.caminho)
        self.con = banco.conectar(self.caminho)
        self.assertGreater(resumo["aplicacao"]["novos"], 8000)
        # Ano '2' do CSV de câmbio não vira 2002: fica como não informado e é sinalizado.
        audi = self.con.execute("SELECT ano_inicio, detalhes FROM aplicacoes WHERE fonte='historico' "
                                "AND tipo_peca='filtro_cambio' AND montadora='Audi' AND modelo='A3' LIMIT 1").fetchone()
        self.assertIsNone(audi["ano_inicio"])
        self.assertIn("truncado", audi["detalhes"])
        referencias = self.con.execute("SELECT COUNT(*) FROM referencias WHERE fonte='historico'").fetchone()[0]
        self.assertEqual(referencias, 200)

    def test_palhetas_site_dyna_nao_contradiz_pdf(self):
        coleta = self.execucao("dyna_pdf")
        aplicacoes, produtos, _ = dyna_pdf.interpretar(fixture("dyna_pdf_trecho.txt"))
        dyna_pdf.AdaptadorDynaPDF(None, {}, self.con).gravar(coleta, aplicacoes, produtos, "pdf")
        banco.promover(self.con, coleta.execucao_id, "dyna_pdf", escopo_completo=True)
        coleta = self.execucao("dyna")
        for codigo in ("053", "999"):  # 053 está no PDF para o Ka; 999 só no site
            coleta.aplicacao(identidade_veiculo="t", montadora="Ford", modelo="Ka", ano_texto="2015 - 2020",
                             categoria_veiculo="Automóveis", tipo_peca="palheta", posicao="traseira",
                             produto_codigo=codigo)
        banco.promover(self.con, coleta.execucao_id, "dyna", escopo_completo=True)
        site = consulta.palhetas(self.con, 2026)
        site = site[site["Fonte"] == "dyna"]
        self.assertEqual(list(site["Codigo"]), ["053"])

    def test_palhetas_dyna_e_bosch_lado_a_lado(self):
        coleta = self.execucao("dyna_pdf")
        aplicacoes, produtos, _ = dyna_pdf.interpretar(fixture("dyna_pdf_trecho.txt"))
        dyna_pdf.AdaptadorDynaPDF(None, {}, self.con).gravar(coleta, aplicacoes, produtos, "pdf")
        banco.promover(self.con, coleta.execucao_id, "dyna_pdf", escopo_completo=True)
        coleta = self.execucao("bosch")
        mercado = json.loads(fixture("bosch_mercado_gol.json"))
        pecas, textos = json.loads(fixture("bosch_pecas_gol.json")), json.loads(fixture("bosch_textos_sc.json"))
        bosch.AdaptadorBosch(None, {}, self.con).gravar(coleta, mercado, pecas, textos)
        banco.promover(self.con, coleta.execucao_id, "bosch", escopo_completo=True)

        df = consulta.palhetas(self.con, 2026)
        ka = df[(df["Nome_Modelo"] == "Ka") & (df["Posicao"] == "traseira")]
        self.assertTrue({("053", "S"), ("15E", "Dyna")} <= set(zip(ka["Codigo"], ka["Encaixe"])))
        self.assertTrue(any("530/450 mm" in m for m in df[df["Codigo"] == "S504"]["Medida"]))
        # 'Gol V' (Dyna) e 'Gol' (Bosch) caem no mesmo modelo base, cada um com seus próprios códigos.
        gol = df[(df["Nome_Montadora"] == "Volkswagen") & (df["Nome_Modelo"] == "Gol")]
        self.assertEqual(set(gol["Fabricante"]), {"Dyna", "Bosch"})
        self.assertTrue(gol[gol["Fabricante"] == "Bosch"]["Medida"].str.contains("mm").all())
        self.assertIn("Gol V", set(gol[gol["Fabricante"] == "Dyna"]["Modelo_Fonte"]))

    def test_historico_divergente_fica_oculto_mas_preservado(self):
        coleta = self.execucao("historico")
        coleta.aplicacao(chave="h1", veiculo_chave="h1", montadora="Renault", modelo="Panamera",
                         tipo_peca="palheta", produto_codigo="S465")
        banco.promover(self.con, coleta.execucao_id, "historico", escopo_completo=True)
        coleta = self.execucao("dyna_pdf")
        coleta.aplicacao(chave="d1", veiculo_chave="d1", montadora="Porsche", modelo="Panamera",
                         tipo_peca="palheta", produto_codigo="S465", anos=(2013, None))
        banco.promover(self.con, coleta.execucao_id, "dyna_pdf", escopo_completo=True)
        self.assertEqual(historico.detectar_divergencias(self.con), 1)
        df = consulta.palhetas(self.con, 2026)
        self.assertEqual(set(df["Nome_Montadora"]), {"Porsche"})
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM aplicacoes WHERE montadora='Renault'").fetchone()[0], 1)

    def test_revisao_oculta_historico_repetido_e_mostra_historico_exclusivo(self):
        coleta = self.execucao("wega")
        for tipo, codigo in (("filtro_oleo", "WO-120"), ("filtro_ar", "FAP-7007")):
            coleta.aplicacao(chave=f"w|{tipo}", veiculo_chave="w", montadora="Volkswagen", modelo="Gol",
                             versao="Trendline", motor="1.6 - Total Flex", anos=(2016, 2022),
                             tipo_peca=tipo, produto_codigo=codigo)
        banco.promover(self.con, coleta.execucao_id, "wega", escopo_completo=False)
        coleta = self.execucao("historico")
        for chave, codigo in (("h1", "WO120"), ("h2", "WO-999")):
            coleta.aplicacao(chave=chave, veiculo_chave=chave, montadora="Volkswagen", modelo="Gol",
                             versao="antiga", anos=(1999, 2005), tipo_peca="filtro_oleo", produto_codigo=codigo)
        banco.promover(self.con, coleta.execucao_id, "historico", escopo_completo=True)
        df = consulta.revisao(self.con, 2026)
        self.assertEqual(sorted(df["Fonte"]), ["historico", "historico", "wega"])
        self.assertEqual(set(df[df["Fonte"] == "historico"]["Filtro_Oleo"]), {"WO120", "WO-999"})
        self.assertIn("(base histórica)", df[df["Fonte"] == "historico"]["Classificacao_Modelo"].iloc[0])
        self.assertEqual(df[df["Fonte"] == "wega"]["Filtro_Oleo"].iloc[0], "WO-120")


if __name__ == "__main__":
    unittest.main()
