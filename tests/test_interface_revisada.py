"""Estados da interface que precisam ser distinguíveis no balcão."""

import unittest
from datetime import datetime
from unittest import mock

from streamlit.testing.v1 import AppTest

import painel
from catalogo_consulta import ConversoesTecfil
from tela_palhetas import html_tecfil


class InterfaceRevisadaTest(unittest.TestCase):
    def test_tres_estados_tecfil_e_escape_da_referencia(self):
        tecfil = ConversoesTecfil({"WO545": ("<PSL560>",)}, {"WO545", "FAP7007"})
        confirmada = html_tecfil("WO-545", tecfil)
        ausente = html_tecfil("FAP-7007", tecfil)
        pendente = html_tecfil("FCI-1630", tecfil)
        self.assertIn('class="filter-tecfil"', confirmada)
        self.assertIn("&lt;PSL560&gt;", confirmada)
        self.assertNotIn("<PSL560>", confirmada)
        self.assertIn('class="filter-nota">Tecfil: não há equivalente', ausente)
        self.assertIn('class="filter-nota tecfil-pendente"', pendente)
        self.assertIn("⚠", pendente)
        self.assertIn("Tecfil não conferido", pendente)
        self.assertEqual(html_tecfil("FCI-1630", ConversoesTecfil()), pendente)

    def test_metadados_selo_de_idade_e_escape_do_markdown(self):
        class DataFixa(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 7)

        with mock.patch("tela_palhetas.datetime", DataFixa):
            at = AppTest.from_string('''
from tela_palhetas import mostrar_fonte
mostrar_fonte("<Wega>", "2026-06-06", "catálogo PDF [Wega](arquivo)")
mostrar_fonte("Bosch", "2026-06-07")
mostrar_fonte("Dyna")
''').run()
        self.assertFalse(at.exception)
        # A origem não é exibida; só o alerta de data antiga aparece.
        self.assertEqual([c.value for c in at.caption], [":orange-badge[Dados com mais de 6 meses]"])

    def test_painel_bloqueia_disparos_e_atualiza_a_situacao(self):
        agora = datetime.now().replace(microsecond=0)
        situacao = {"bosch": {"rotulo": "Bosch", "aplicacoes": 7, "concluida_em": None,
                              "ultima_status": "executando", "ultima_em": agora.isoformat()}}
        with (
            mock.patch.object(painel, "_controle_atualizacao", return_value=painel.ControleAtualizacao()),
            mock.patch.object(painel.base_local, "ler_base", return_value=situacao),
            mock.patch.object(painel, "status", return_value=[
                {"fonte": "bosch", "ultima_execucao": {"iniciada_em": agora.isoformat()}},
            ]),
            mock.patch.object(painel, "iniciar_sincronizacao") as iniciar,
        ):
            at = AppTest.from_string("import painel\npainel.painel_atualizacao()").run()
            self.assertFalse(at.exception)
            self.assertTrue(at.button("sync_uma").disabled)
            self.assertTrue(at.button("sync_todas").disabled)
            self.assertIn(f"Iniciada às {agora:%H:%M} — pode continuar consultando", at.info[0].value)
            self.assertEqual(at.dataframe[0].value["Situação"].tolist(), ["Em andamento"])
            self.assertFalse(at.button("sync_situacao").disabled)
            painel._solicitar_atualizacao()
            iniciar.assert_not_called()

            situacao["bosch"]["ultima_status"] = "rejeitada"
            at.button("sync_situacao").click().run()
            self.assertFalse(at.button("sync_todas").disabled)
            self.assertEqual(at.dataframe[0].value["Situação"].tolist(),
                             ["Dados recusados por inconsistência — mantidos os anteriores"])
            self.assertEqual(at.dataframe[0].value["Usada para"].tolist(), ["Palhetas alternativas"])
            self.assertEqual(at.dataframe[0].value["Aplicações (registros)"].tolist(), [7])

            at.button("sync_todas").click().run()
            self.assertFalse(at.exception)
            self.assertTrue(at.button("sync_uma").disabled)
            self.assertTrue(at.button("sync_todas").disabled)
            painel._solicitar_atualizacao("bosch")
            iniciar.assert_called_once_with()

    def test_palhetas_agrupadas_recolhem_extras_e_escapam_texto(self):
        at = AppTest.from_string('''
from types import SimpleNamespace
from tela_palhetas import mostrar_palhetas

def grupo(fonte):
    return {
        "modelo": "<Modelo>", "variante": "<Versão>", "periodo": "<2020>",
        "fontes": ["<Fonte>"], "atualizado": None,
        "opcoes": [{"Posicao": "<Posição>", "Codigo": "<Código>", "Fontes": [fonte],
                    "Encaixe": "<Encaixe>", "Observacoes": "<Observação>"}],
    }

catalogo = SimpleNamespace(
    grupos_palhetas=lambda _: {"Dyna": [grupo("dyna_pdf")] * 4, "Bosch": [grupo("bosch")]},
    fontes={"bosch": {"rotulo": "<Bosch>", "ultima_status": "falhou", "concluida_em": "2026-06-06"}},
)
mostrar_palhetas(catalogo, None)
''').run()
        self.assertFalse(at.exception)
        self.assertIn("confira geração, braço do limpador e a peça instalada", at.info[0].value)
        self.assertEqual(sum("A Bosch usa números" in c.value for c in at.caption), 1)
        self.assertEqual([e.label for e in at.expander], ["Mais opções Dyna (1)", "Mais opções Bosch (1)"])
        html = " ".join(h.proto.body for h in at.get("html"))
        self.assertEqual(html.count("<style>"), 1)
        for texto in ["Modelo", "Versão", "2020", "Posição", "Código", "Encaixe", "Observação"]:
            with self.subTest(texto=texto):
                self.assertIn(f"&lt;{texto}&gt;", html)
                self.assertNotIn(f"<{texto}>", html)
        self.assertIn("Opção 5 de 5", html)
        self.assertIn('class="pal-badge">DYNA', html)
        self.assertIn('class="pal-badge">BOSCH', html)
        self.assertFalse(any("Fonte:" in c.value for c in at.caption))
        self.assertIn(r"\<Bosch\>", at.warning[0].value)
