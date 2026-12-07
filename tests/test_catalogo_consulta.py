import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from catalogo_consulta import consultar_catalogo, consultar_conversoes_tecfil
from integracoes import banco
from integracoes.sincronizacao import Coleta


class CatalogoConsultavelTest(unittest.TestCase):
    def setUp(self):
        self.pasta = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.caminho = self.pasta / "base.sqlite"
        self.enterContext(mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(self.caminho)}))

    def gravar_csv(self, nome, conteudo):
        (self.pasta / nome).write_text(conteudo, encoding="utf-8")

    def publicar(self, con, fonte, registrar):
        momento = banco.agora()
        execucao = con.execute(
            "INSERT INTO execucoes (fonte, modo, status, iniciada_em, atualizada_em) "
            "VALUES (?, 'completa', 'executando', ?, ?)", (fonte, momento, momento),
        ).lastrowid
        registrar(Coleta(con, execucao, fonte, {}))
        banco.promover(con, execucao, fonte, escopo_completo=False, pasta_backup=self.pasta / "backups")
        con.execute("UPDATE execucoes SET status = 'concluida', terminada_em = ? WHERE id = ?", (momento, execucao))
        con.commit()

    def test_csv_expoe_colunas_de_selecao_e_avisos(self):
        self.gravar_csv("catalogo.csv", "Fiat;Uno;1.0;2012;2015;FA;FO;FC;FCA\nFiat;Uno;1.0;?;;A;O;C;CA\n")

        catalogo = consultar_catalogo("revisao", self.pasta)

        self.assertEqual(catalogo.origem, "csv")
        self.assertIsNone(catalogo.erro)
        self.assertEqual(catalogo.fontes, {})
        self.assertEqual(len(catalogo.avisos), 1)
        self.assertIn("período inválido", catalogo.avisos[0])
        uno = catalogo.dados.iloc[0]
        self.assertEqual((uno.Nome_Montadora, uno.Nome_Modelo, uno.Classificacao_Modelo), ("Fiat", "Uno", "1.0"))
        self.assertEqual((uno.Ano_Inicio_Int, uno.Ano_Fim_Int, uno.Periodo_Informado), (2012, 2015, True))
        self.assertEqual((uno.Litragens_Motor, uno.Filtro_Oleo), (("1.0",), "FO"))
        self.assertIsNone(catalogo.fonte_aplicacao(uno))

    def test_base_local_tem_preferencia_e_expoe_fonte_e_grupos_de_palhetas(self):
        self.gravar_csv("palhetas.csv", "Fiat;Uno;1.0;2012;2015;001;002;003;U\n")
        with closing(banco.conectar(self.caminho)) as con:
            self.publicar(con, "dyna_pdf", lambda coleta: coleta.aplicacao(
                montadora="Volkswagen", modelo="Gol", ano_texto="2016 / 2020",
                identidade_veiculo=("Volkswagen", "Gol", "2016", "2020"),
                tipo_peca="palheta", produto_codigo="S522", posicao="motorista",
            ))

        catalogo = consultar_catalogo("palhetas", self.pasta)

        self.assertEqual(catalogo.origem, "base_local")
        self.assertEqual(catalogo.dados["Nome_Modelo"].tolist(), ["Gol"])
        self.assertEqual(catalogo.fontes["dyna_pdf"]["ultima_status"], "concluida")
        fonte = catalogo.fonte_aplicacao(catalogo.dados.iloc[0])
        self.assertEqual(fonte.rotulo, "catálogo PDF Dyna 2025")
        grupos = catalogo.grupos_palhetas(catalogo.dados)
        self.assertEqual(grupos["Dyna"][0]["opcoes"][0]["Codigo"], "S522")
        self.assertEqual(catalogo.grupos_palhetas(catalogo.dados.iloc[:0]), {})

        self.gravar_csv("cambio.csv", "Fiat;Uno;2012;2015;1.0;WFC-1;AT1\n")
        cambio = consultar_catalogo("cambio", self.pasta)
        self.assertEqual(cambio.origem, "csv")
        self.assertEqual(cambio.dados["Codigo_Cambio"].tolist(), ["AT1"])

    def test_csv_de_palhetas_preserva_cartoes_originais_e_trata_erro(self):
        self.gravar_csv("palhetas.csv", "Fiat;Uno;1.0;2012;2015;001;002;003;U\n")

        catalogo = consultar_catalogo("palhetas", self.pasta)
        self.assertEqual(catalogo.dados["Palheta_Motorista"].tolist(), ["001"])
        self.assertIsNone(catalogo.grupos_palhetas(catalogo.dados))

        self.gravar_csv("palhetas.csv", "Nome_Modelo;Ano_Inicio\nUno;2012\n")
        invalido = consultar_catalogo("palhetas", self.pasta)
        self.assertIsNone(invalido.dados)
        self.assertIn("Não foi possível carregar palhetas.csv: Colunas ausentes:", invalido.erro)

    def test_conversoes_dos_dois_adaptadores_mantem_o_estado_da_verificacao(self):
        self.gravar_csv("conversao.csv", "Óleo;WO-1;PSL10\nÓleo;WO-1;PSL20\n")
        conversoes = consultar_conversoes_tecfil("revisao", self.pasta)
        self.assertEqual(conversoes.buscar(" wo-1 "), ("PSL10 / PSL20", None))
        self.assertEqual(conversoes.buscar("WO-2"), ("", None))

        with closing(banco.conectar(self.caminho)) as con:
            self.publicar(con, "tecfil", lambda coleta: coleta.referencia(
                marca_origem="Wega", codigo_origem="WO-1", marca_destino="Tecfil",
                codigo_destino="PSL30", tipo="equivalente",
            ))
            con.execute("INSERT INTO coletas VALUES ('tecfil', ?, ?)", ("WO2", banco.agora()))
            con.commit()

        conversoes = consultar_conversoes_tecfil("revisao", self.pasta)
        self.assertEqual(conversoes.buscar("WO-1 / WO-1"), ("PSL30", False))
        self.assertEqual(conversoes.buscar("WO-2"), ("", True))
        self.assertEqual(conversoes.buscar("WO-3"), ("", False))

    def test_cambio_le_conversoes_csv_quando_a_base_local_esta_ausente(self):
        self.gravar_csv("conversao.csv", "Câmbio;WFC-538;TEC538\n")
        conversoes = consultar_conversoes_tecfil("cambio", self.pasta)
        self.assertEqual(conversoes.buscar(" wfc-538 "), ("TEC538", None))
        self.assertEqual(conversoes.buscar("WFC-999"), ("", None))
