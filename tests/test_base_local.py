import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import base_local
from integracoes import banco


class BaseLocalTest(unittest.TestCase):
    def setUp(self):
        pasta = self.enterContext(tempfile.TemporaryDirectory())
        # O Windows reserva "?" em nomes locais.
        nome = "base revisão #100%.sqlite" if os.name == "nt" else "base revisão #100%?.sqlite"
        self.caminho = Path(pasta) / nome
        self.enterContext(mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(self.caminho)}))

    def test_base_ausente_ou_invalida_degrada_para_none(self):
        self.assertIsNone(base_local.ler_base("situacao"))
        self.assertFalse(self.caminho.exists())
        self.caminho.write_text("Arquivo inválido", encoding="utf-8")
        self.assertIsNone(base_local.ler_base("modulo", "revisao", 2026))
        self.assertIsNone(base_local.ler_base("tecfil"))
        self.assertIsNone(base_local.ler_base("situacao"))
        self.assertIsNone(base_local.ler_base("vencidas", {}))

    def test_conexao_e_somente_leitura_e_fecha_apos_consultar(self):
        banco.conectar(self.caminho).close()
        conectar = sqlite3.connect
        conexoes = []

        def verificar_conexao(*args, **kwargs):
            con = conectar(*args, **kwargs)
            conexoes.append(con)
            self.addCleanup(con.close)
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                con.execute("CREATE TABLE teste (id INTEGER)")
            return con

        with mock.patch.object(base_local.sqlite3, "connect", side_effect=verificar_conexao):
            self.assertIn("wega", base_local.ler_base("situacao"))
        self.assertEqual(len(conexoes), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            conexoes[0].execute("SELECT 1")

    def test_cache_acompanha_wal_e_separa_caminhos(self):
        with closing(banco.conectar(self.caminho)) as con:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            alteracao_principal = self.caminho.stat().st_mtime_ns
            with mock.patch.object(base_local, "_executar", wraps=base_local._executar) as executar:
                self.assertEqual(base_local.ler_base("tecfil"), ({}, set()))
                self.assertEqual(base_local.ler_base("tecfil"), ({}, set()))
                executar.assert_called_once()

                con.execute("INSERT INTO coletas VALUES ('tecfil', ?, ?)", ("WO123", banco.agora()))
                con.commit()
                self.assertEqual(self.caminho.stat().st_mtime_ns, alteracao_principal)
                self.assertEqual(base_local.ler_base("tecfil"), ({}, {"WO123"}))
                self.assertEqual(executar.call_count, 2)

                outro = self.caminho.with_name("outro.sqlite")
                banco.conectar(outro).close()
                with mock.patch.dict(os.environ, {"AUTOFILTER_BANCO": str(outro)}):
                    self.assertEqual(base_local.ler_base("tecfil"), ({}, set()))
                self.assertEqual(executar.call_count, 3)

    def test_cli_exporta_e_valida_arquivo_com_caracteres_reservados_na_uri(self):
        with closing(banco.conectar(self.caminho)) as con:
            with con:
                con.execute("INSERT INTO coletas VALUES ('tecfil', 'WO123', ?)", (banco.agora(),))
        destino = self.caminho.with_name("cópia " + self.caminho.name)
        self.assertEqual(banco.exportar(destino, self.caminho), destino)
        with closing(banco.validar_arquivo_base(destino)) as con:
            self.assertEqual(con.execute("SELECT item FROM coletas").fetchone()[0], "WO123")
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM coletas")
