import json
import unittest

from integracoes import precedencia


def aplicacao(fonte, veiculo, codigo, **campos):
    return {
        "fonte": fonte, "veiculo_chave": veiculo, "produto_codigo": codigo,
        "produto_codigo_norm": codigo.replace("-", ""), "ausente_desde": None,
        "montadora": "Volkswagen", "montadora_norm": "volkswagen", "modelo": "Gol", "modelo_norm": "gol",
        "transmissao": "", "tipo_peca": "filtro_oleo", "ano_inicio": None, "ano_fim": None, **campos,
    }


def palheta(fonte, codigo, detalhes=None, **campos):
    return aplicacao(fonte, fonte, codigo, **{
        "tipo_peca": "palheta", "posicao": "motorista", "ano_inicio": 2008, "ano_fim": 2012,
        "ano_texto": "08 / 12", "versao": "", "ultima_validacao": "2025-02-01",
        "detalhes": json.dumps(detalhes or {}), **campos,
    })


class PrecedenciaTest(unittest.TestCase):
    def test_revisao_prioriza_wega_e_preserva_linha_historica_com_codigo_exclusivo(self):
        oleo = aplicacao("wega", "online", "WO-120")
        ar = aplicacao("wega", "online", "FAP-7007", tipo_peca="filtro_ar")
        repetido = aplicacao("historico", "repetido", "WO120")
        misto = aplicacao("historico", "misto", "WO120")
        exclusivo = aplicacao("historico", "misto", "WO-999")
        mesmo_codigo_outro_modelo = aplicacao("historico", "outro", "WO120", modelo="Polo", modelo_norm="polo")
        grupos = precedencia.revisao([repetido, misto, oleo, ar, exclusivo, mesmo_codigo_outro_modelo])
        self.assertEqual([g.aplicacoes for g in grupos], [(oleo, ar), (misto, exclusivo), (mesmo_codigo_outro_modelo,)])

    def test_revisao_ignora_wega_ausente_e_outra_fonte(self):
        ausente = aplicacao("wega", "online", "WO120", ausente_desde="2025-03-01")
        outra = aplicacao("dyna", "outra", "WO120")
        historico = aplicacao("historico", "antigo", "WO120")
        self.assertEqual([g.aplicacoes for g in precedencia.revisao([ausente, outra, historico])], [(historico,)])

    def test_revisao_exige_o_mesmo_tipo_e_periodo_sobreposto_para_cada_codigo(self):
        oleo = aplicacao("wega", "online", "WO120", ano_inicio=2010, ano_fim=2012)
        ar = aplicacao("wega", "online", "FA20", tipo_peca="filtro_ar", ano_inicio=2015)
        sobreposto = aplicacao("historico", "repetido", "WO120", ano_inicio=2008, ano_fim=2010)
        antigo = aplicacao("historico", "antigo", "WO120", ano_inicio=1999, ano_fim=2005)
        incerto = aplicacao("historico", "incerto", "WO120")
        oleo_misto = aplicacao("historico", "misto", "WO120", ano_inicio=2010, ano_fim=2012)
        ar_misto = aplicacao("historico", "misto", "FA20", tipo_peca="filtro_ar", ano_inicio=2010, ano_fim=2012)
        outro_tipo = aplicacao("historico", "outro", "WO120", tipo_peca="filtro_cabine", ano_inicio=2010)
        ar_vigente = aplicacao("historico", "vigente", "FA20", tipo_peca="filtro_ar", ano_inicio=2020, ano_fim=2021)
        registros = [oleo, ar, sobreposto, antigo, incerto, oleo_misto, ar_misto, outro_tipo, ar_vigente]
        self.assertEqual([g.aplicacoes for g in precedencia.revisao(registros)],
                         [(oleo, ar), (antigo,), (incerto,), (oleo_misto, ar_misto), (outro_tipo,)])

    def test_cambio_so_oculta_periodos_conhecidos_que_se_sobrepoem_ou_ambos_desconhecidos(self):
        online = aplicacao("wega", "online", "WFC538", tipo_peca="filtro_cambio")
        historico = aplicacao("historico", "hist", "WFC538", tipo_peca="filtro_cambio", transmissao="AL4")
        for anos_online, anos_historico, oculto in [
            ((None, None), (None, None), True),
            ((None, None), (2010, 2011), False),
            ((2010, 2013), (2012, 2015), True),
            ((2010, 2013), (2014, 2015), False),
            ((2010, 2013), (None, None), False),
        ]:
            with self.subTest(online=anos_online, historico=anos_historico):
                atual = dict(online, ano_inicio=anos_online[0], ano_fim=anos_online[1])
                antigo = dict(historico, ano_inicio=anos_historico[0], ano_fim=anos_historico[1])
                grupos = precedencia.cambio([atual, antigo])
                self.assertEqual([g.aplicacoes for g in grupos], [(atual,)] if oculto else [(atual,), (antigo,)])
                self.assertEqual(grupos[0].transmissoes, ("AL4",))

    def test_cambio_completa_transmissao_com_historico_mesmo_quando_linha_fica_oculta(self):
        online = aplicacao("wega", "online", "WFC-538", tipo_peca="filtro_cambio")
        h1 = aplicacao("historico", "h1", "WFC538", tipo_peca="filtro_cambio", transmissao="AL4")
        h2 = aplicacao("historico", "h2", "WFC538", tipo_peca="filtro_cambio", transmissao="AT6")
        h3 = aplicacao("historico", "h3", "WFC-999", tipo_peca="filtro_cambio", transmissao="CVT")
        outro = aplicacao("historico", "h4", "WFC538", tipo_peca="filtro_cambio", transmissao="DSG",
                          modelo="Polo", modelo_norm="polo")
        grupos = precedencia.cambio([h2, h1, h3, online, outro])
        self.assertEqual([g.aplicacoes for g in grupos], [(online,), (h3,), (outro,)])
        self.assertEqual(grupos[0].transmissoes, ("AL4", "AT6"))
        self.assertEqual(grupos[0].origem_transmissao, "historico")
        self.assertEqual(grupos[0].rotulo_origem_transmissao, "catálogo PDF Wega 2023–2024")
        self.assertEqual(grupos[1].transmissoes, ("CVT",))
        self.assertEqual(grupos[1].origem_transmissao, "historico")
        self.assertEqual(grupos[1].rotulo_origem_transmissao, "")

    def test_cambio_sem_correspondencia_fica_sem_transmissao_e_sem_origem(self):
        online = aplicacao("wega", "online", "WFC-538", tipo_peca="filtro_cambio", transmissao="AT6")
        historico = aplicacao("historico", "h1", "WFC538", tipo_peca="filtro_cambio")
        grupo, = precedencia.cambio([online, historico])
        self.assertEqual((grupo.transmissoes, grupo.origem_transmissao, grupo.rotulo_origem_transmissao), ((), "", ""))

    def test_site_filtrado_pelo_pdf_so_onde_o_pdf_cobre_o_modelo(self):
        pdf = palheta("dyna_pdf", "S-522", modelo="Gol V", modelo_norm="gol v")
        site_confirmado = palheta("dyna", "S522", modelo="Gol")
        site_divergente = palheta("dyna", "S999", modelo="Gol")
        outra_base = palheta("dyna", "S522", modelo="Polo", modelo_norm="polo")
        outra_marca = palheta("dyna", "S522", montadora="Ford", montadora_norm="ford")
        pdf_ausente = palheta("dyna_pdf", "S999", ausente_desde="2025-03-01")
        grupos = precedencia.palhetas([pdf, site_confirmado, site_divergente, outra_base, outra_marca, pdf_ausente], 2026)
        # Gol: o PDF cobre, então o código só do site (S999) sai. Polo e Ford: o PDF não cobre,
        # então o site é a referência Dyna e entra.
        self.assertEqual([g.aplicacoes for g in grupos], [(pdf,), (site_confirmado,), (outra_base,), (outra_marca,)])
        self.assertEqual({g.modelo_base for g in grupos}, {"Gol", "Polo"})

    def test_historico_some_quando_so_o_site_dyna_cobre(self):
        site = palheta("dyna", "S700", modelo="Fox", modelo_norm="fox")
        historico = palheta("historico", "S666", modelo="Fox", modelo_norm="fox")
        self.assertEqual([g.aplicacoes for g in precedencia.palhetas([site, historico], 2026)], [(site,)])

    def test_historico_sem_cobertura_dyna_respeita_divergencia_aberta_e_coexiste_com_bosch(self):
        pdf = palheta("dyna_pdf", "S522", modelo="Gol V", modelo_norm="gol v")
        coberto = palheta("historico", "S999", modelo="Gol")
        divergente = palheta("historico", "S888", modelo="Polo", modelo_norm="polo")
        historico = palheta("historico", "S666", modelo="Fox", modelo_norm="fox")
        bosch = palheta("bosch", "S666", modelo="Fox", modelo_norm="fox")
        divergencias = [
            {"tipo": "montadora_divergente", "chave": "volkswagen|polo", "resolvida_em": None},
            {"tipo": "montadora_divergente", "chave": "volkswagen|fox", "resolvida_em": "2025-04-01"},
            {"tipo": "dado_truncado", "chave": "volkswagen|fox", "resolvida_em": None},
        ]
        grupos = precedencia.palhetas([pdf, coberto, divergente, historico, bosch], 2026, divergencias)
        self.assertEqual([g.aplicacoes for g in grupos], [(pdf,), (bosch,), (historico,)])
        self.assertEqual([(g.fabricante, g.opcoes[0].fontes) for g in grupos],
                         [("Dyna", ("dyna_pdf",)), ("Bosch", ("bosch",)), ("Dyna", ("historico",))])

    def test_mescla_os_seis_campos_da_mesma_opcao_com_prioridade_pdf(self):
        pdf = palheta("dyna_pdf", "S522", {"medida_mm": "550", "medida_pol": '22"', "encaixe": ["S"]})
        site = palheta("dyna", "S522", {"linha": ["Slim"], "medida_mm": "999", "encaixe": ["Outro"],
                                        "adaptador": ["A1"], "observacoes": ["Conferir braço"],
                                        "codigo_comercial": "Slim 22"}, ultima_validacao="2025-06-01")
        traseira = palheta("dyna_pdf", "S522", posicao="traseira")
        grupo, = precedencia.palhetas([site, traseira, pdf], 2026)
        self.assertEqual(grupo.fontes, ("dyna_pdf", "dyna"))
        self.assertEqual(grupo.atualizado, "2025-06-01")
        dianteira, ultima = grupo.opcoes
        self.assertEqual(dianteira.referencia, pdf)
        self.assertEqual(dianteira.fontes, ("dyna_pdf", "dyna"))
        self.assertEqual(dianteira.detalhes, {
            "linha": ["Slim"], "medida_mm": "550", "medida_pol": '22"', "encaixe": ["S"],
            "adaptador": ["A1"], "observacoes": ["Conferir braço"], "codigo_comercial": "Slim 22",
        })
        self.assertEqual(ultima.referencia, traseira)
        self.assertEqual(ultima.fontes, ("dyna_pdf",))
        self.assertEqual(json.loads(site["detalhes"])["encaixe"], ["Outro"])

    def test_mesmo_codigo_em_outro_periodo_variante_ou_geracao_fica_em_grupo_proprio(self):
        pdf = palheta("dyna_pdf", "S522", modelo="Gol V", modelo_norm="gol v")
        outro_periodo = palheta("dyna", "S522", modelo="Gol V", modelo_norm="gol v", ano_fim=None)
        outra_variante = palheta("dyna", "S522", modelo="Gol V", modelo_norm="gol v", versao="Rallye")
        outra_geracao = palheta("dyna", "S522", modelo="Gol IV", modelo_norm="gol iv")
        grupos = precedencia.palhetas([pdf, outro_periodo, outra_variante, outra_geracao], 2026)
        self.assertEqual([g.aplicacoes for g in grupos], [(pdf,), (outro_periodo,), (outra_variante,), (outra_geracao,)])
        self.assertEqual([g.periodo for g in grupos], [(2008, 2012), (2008, 2026), (2008, 2012), (2008, 2012)])


if __name__ == "__main__":
    unittest.main()
