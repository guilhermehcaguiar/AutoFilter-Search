"""Interface lendo a base local, montada com trechos reais dos catálogos (tests/fixtures)."""

import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from streamlit.testing.v1 import AppTest

from integracoes import banco, bosch, dyna_pdf, execucao, sincronizacao, wega
from integracoes.normalizacao import normalizar_codigo

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"


def montar_base(caminho):
    with mock.patch.object(banco, "PASTA_BACKUPS", Path(caminho).parent / "backups"):
        con = banco.conectar(caminho)

        def coleta(fonte):
            momento = banco.agora()
            eid = con.execute("INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
                              "VALUES (?, 'completa', 'executando', ?, ?)", (fonte, momento, momento)).lastrowid
            return sincronizacao.Coleta(con, eid, fonte, {})

        def concluir(c, completo=True):
            banco.promover(con, c.execucao_id, c.fonte, escopo_completo=completo)
            con.execute("UPDATE execucoes SET status='concluida', terminada_em=? WHERE id=?",
                        (banco.agora(), c.execucao_id))
            con.commit()

        c = coleta("dyna_pdf")
        aplicacoes, produtos, _ = dyna_pdf.interpretar((FIXTURES / "dyna_pdf_trecho.txt").read_text(encoding="utf-8"))
        dyna_pdf.AdaptadorDynaPDF(None, {}, con).gravar(c, aplicacoes, produtos, "pdf")
        concluir(c)

        c = coleta("bosch")
        mercado = json.loads((FIXTURES / "bosch_mercado_gol.json").read_text())
        pecas = json.loads((FIXTURES / "bosch_pecas_gol.json").read_text())
        textos = json.loads((FIXTURES / "bosch_textos_sc.json").read_text())
        bosch.AdaptadorBosch(None, {}, con).gravar(c, mercado, pecas, textos)
        concluir(c)

        c = coleta("wega")
        veiculo = {"linha": "Leve", "categoria": "Passeio", "montadora": "Volkswagen", "modelo": "Gol",
                   "versao": "(Comfortline / Connect / Highline / MSI / Trendline) - AT. / MT.",
                   "motor": "1.6 - Total Flex - 8V - 104 cv", "ano": "16 -- 22",
                   "params": {"CodModelo": "A88660"}, "identidade": ("A88660", "16 -- 22", "1.6")}
        adaptador = wega.AdaptadorWega(None, {}, con)
        adaptador.gravar_veiculo(c, veiculo, wega.ler_pecas((FIXTURES / "wega_veiculo.html").read_text()))
        for i, codigo in enumerate(("WFC-538", "WFC-539", "WFC-540"), 1):
            c.aplicacao(montadora="Fiat", modelo=f"Câmbio teste {i}", veiculo_chave=f"cambio{i}",
                        tipo_peca="filtro_cambio", produto_codigo=codigo, anos=(2016, 2022))
        concluir(c, completo=False)

        c = coleta("tecfil")
        c.referencia(marca_origem="Wega", codigo_origem="WO-545", marca_destino="Tecfil",
                     codigo_destino="PSL560", tipo="equivalente")
        c.referencia(marca_origem="Wega", codigo_origem="WFC-538", marca_destino="Tecfil",
                     codigo_destino="TEC538", tipo="equivalente")
        concluir(c, completo=False)
        # FAP-7007 consultado sem equivalência; FCI-1630 nunca consultado.
        con.execute("INSERT INTO coletas VALUES ('tecfil', ?, ?)", (normalizar_codigo("WO-545"), banco.agora()))
        con.execute("INSERT INTO coletas VALUES ('tecfil', ?, ?)", (normalizar_codigo("FAP-7007"), banco.agora()))
        con.execute("INSERT INTO coletas VALUES ('tecfil', ?, ?)", (normalizar_codigo("WFC-539"), banco.agora()))
        con.commit()
        con.close()


class AppBaseLocalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.TemporaryDirectory()
        cls.caminho = Path(cls.pasta.name) / "base.sqlite"
        montar_base(cls.caminho)

    @classmethod
    def tearDownClass(cls):
        cls.pasta.cleanup()

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(self.caminho), "AUTOFILTER_SEM_SYNC": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def consultar(self, botao, selecoes):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        at.button(botao).click().run()
        for campo, valor in selecoes:
            widget = at.selectbox(campo)
            self.assertIn(valor, widget.options)
            widget.select(valor).run()
            self.assertFalse(at.exception)
        return at

    def test_palhetas_dyna_e_bosch_para_o_mesmo_veiculo(self):
        at = self.consultar("btn_palh", [("sel_montadora", "Volkswagen"), ("sel_modelo", "Gol"),
                                         ("sel_ano", "2010"), ("sel_versao", "Versão Única / Padrão")])
        legendas = " ".join(c.value for c in at.caption)
        self.assertNotIn("Fonte:", legendas)
        html = " ".join(h.proto.body for h in at.get("html"))
        self.assertIn("Gol V", html)
        self.assertIn('class="pal-periodo">08 / 12', html)
        self.assertIn("S522", html)        # Dyna motorista
        self.assertIn("3397004918", html)  # Bosch motorista S 22
        self.assertIn("550 mm", html)

    def test_palhetas_sem_cobertura_bosch_e_diferenciada(self):
        at = self.consultar("btn_palh", [("sel_montadora", "Ford"), ("sel_modelo", "Ka"),
                                         ("sel_ano", "2000"), ("sel_versao", "Versão Única / Padrão")])
        legendas = " ".join(c.value for c in at.caption)
        self.assertIn("Sem aplicação Bosch para este veículo e ano", legendas)
        html = " ".join(h.proto.body for h in at.get("html"))
        self.assertIn("053", html)
        self.assertIn("Encaixe: S", html)

    def test_revisao_wega_com_situacao_tecfil(self):
        at = self.consultar("btn_rev", [("sel_montadora", "Volkswagen"), ("sel_modelo", "Gol"), ("sel_ano", "2018")])
        versao = at.selectbox("sel_versao")
        versao.select(versao.options[1]).run()
        html = " ".join(h.proto.body for h in at.get("html"))
        self.assertIn("FAP-7007", html)
        self.assertIn("TECFIL: PSL560", html)
        self.assertIn("Tecfil: não há equivalente", html)
        self.assertIn("Tecfil não conferido", html)
        legendas = " ".join(c.value for c in at.caption)
        self.assertNotIn("Fonte:", legendas)
        self.assertIn("Motor: 1.6 L", legendas)

    def test_cambio_mostra_os_tres_estados_tecfil_no_cartao_do_filtro(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        at.button("btn_cam").click().run()
        at.selectbox("sel_montadora").select("Fiat").run()
        for i, mensagem in enumerate(('class="filter-tecfil">⇄ TECFIL: TEC538',
                                      'class="filter-nota">Tecfil: não há equivalente',
                                      'class="filter-nota tecfil-pendente"'), 1):
            with self.subTest(modelo=i):
                at.selectbox("sel_modelo").select(f"Câmbio teste {i}").run()
                at.selectbox("sel_ano").select("2018").run()
                at.selectbox("sel_versao").select("Versão Única / Padrão").run()
                self.assertFalse(at.exception)
                cards, = [el.proto.body for el in at.get("html") if 'class="result-grid"' in el.proto.body]
                filtro, transmissao = cards.split('<div class="filter-type">Transmissão</div>')
                self.assertIn(mensagem, filtro)
                self.assertNotIn("Tecfil", transmissao)

    def test_resumo_e_observacoes_usam_html_com_texto_de_catalogo_escapado(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        caminho = pasta / "teste.sqlite"
        texto_catalogo = "<Teste>\n\n[Manual](https://example.invalid/manual) ![Foto](https://example.invalid/foto)"
        with closing(banco.conectar(caminho)) as con:
            ciclo = execucao.iniciar(con, "wega", "incremental")
            coleta = sincronizacao.Coleta(con, ciclo.id, "wega", ciclo.checkpoint)
            coleta.aplicacao(montadora="Fiat", modelo=texto_catalogo, versao=texto_catalogo, veiculo_chave="teste",
                             tipo_peca="filtro_oleo", produto_codigo="WO-1", anos=(2016, 2022))
            ciclo.registrar("coletada", checkpoint=coleta.checkpoint)
            banco.promover(con, ciclo.id, "wega", escopo_completo=False, pasta_backup=pasta / "backups",
                           token=ciclo.token)
        self.enterContext(mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(caminho)}))
        at = self.consultar("btn_rev", [("sel_montadora", "Fiat"), ("sel_modelo", texto_catalogo),
                                       ("sel_ano", "2018"), ("sel_versao", texto_catalogo)])
        for marcador in ('class="summary-bar"', "Observações / Aplicação:"):
            with self.subTest(bloco=marcador):
                bloco, = [el.proto.body for el in at.get("html") if marcador in el.proto.body]
                self.assertIn(texto_catalogo.replace("<Teste>", "&lt;Teste&gt;"), bloco)
                self.assertNotIn("<a ", bloco)
                self.assertNotIn("<img ", bloco)
                self.assertFalse(any(marcador in el.value for el in at.markdown))

    def test_cancelamento_suprime_o_aviso_da_fonte_na_consulta(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        caminho = banco.exportar(pasta / "teste.sqlite", self.caminho)
        self.enterContext(mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(caminho)}))
        with closing(banco.conectar(caminho)) as con:
            ciclo = execucao.iniciar(con, "wega", "incremental")
            ciclo.registrar("interrompida")
            at = self.consultar("btn_rev", [("sel_montadora", "Volkswagen"), ("sel_modelo", "Gol"), ("sel_ano", "2018")])
            versao = at.selectbox("sel_versao")
            versao.select(versao.options[1]).run()
            aviso = "A última atualização de Wega"
            self.assertTrue(any(aviso in el.value for el in at.warning))
            self.assertEqual(execucao.cancelar(con, "wega"), ciclo.id)
            at.run()
            self.assertFalse(at.exception)
            self.assertFalse(any(aviso in el.value for el in at.warning))

    def test_painel_de_atualizacao_na_tela_inicial(self):
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        self.assertIn("sync_todas", [b.key for b in at.button])
        tabela = at.dataframe[0].value
        self.assertIn("catálogo PDF Dyna 2025", list(tabela["Fonte"]))


if __name__ == "__main__":
    unittest.main()
