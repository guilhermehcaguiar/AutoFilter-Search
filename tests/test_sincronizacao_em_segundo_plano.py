import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import painel
from integracoes import sincronizar


class SincronizacaoEmSegundoPlanoTest(unittest.TestCase):
    def test_argumentos_fixos_log_e_separacao_do_terminal(self):
        pasta = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data" / "logs"
        self.enterContext(mock.patch.object(sincronizar, "PASTA_LOGS", pasta))
        self.enterContext(mock.patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True))
        self.enterContext(mock.patch.object(subprocess, "CREATE_NO_WINDOW", 134217728, create=True))
        prefixo = [sys.executable, "-m", "integracoes.sincronizar"]

        casos = [
            ("posix", {}, ["--todas"], {"start_new_session": True}),
            ("posix", {"somente_vencidas": True}, ["--vencidas"], {"start_new_session": True}),
            ("nt", {"fonte": "wega"}, ["--fonte", "wega"], {"creationflags": 512 | 134217728}),
        ]
        for sistema, opcoes, argumentos, separado in casos:
            with self.subTest(sistema=sistema, argumentos=argumentos):
                with (
                    mock.patch.object(sincronizar, "os", SimpleNamespace(name=sistema)),
                    mock.patch.object(subprocess, "Popen") as processo,
                ):
                    sincronizar.iniciar_sincronizacao(**opcoes)
                log = processo.call_args.kwargs["stdout"]
                processo.assert_called_once_with(prefixo + argumentos, cwd=sincronizar.RAIZ,
                                                  stdout=log, stderr=log, stdin=subprocess.DEVNULL, **separado)
                self.assertEqual(Path(log.name).parent, pasta)
                self.assertTrue(Path(log.name).match("interface-*.log"))
                self.assertTrue(log.closed)

    def test_fonte_fora_da_lista_nao_inicia_processo(self):
        with mock.patch.object(subprocess, "Popen") as processo:
            with self.assertRaisesRegex(ValueError, "Fonte de sincronização inválida"):
                sincronizar.iniciar_sincronizacao("--restaurar")
        processo.assert_not_called()

    def test_variaveis_desligam_o_disparo_automatico(self):
        self.addCleanup(painel.sincronizacao_automatica.clear)
        casos = [
            ({"AUTOFILTER_SEM_SYNC": "1"}, False),
            ({"AUTOFILTER_BANCO": "outra.sqlite"}, False),
            ({}, True),
        ]
        for ambiente, deve_iniciar in casos:
            with self.subTest(ambiente=ambiente):
                painel.sincronizacao_automatica.clear()
                with (
                    mock.patch.dict(os.environ, ambiente, clear=True),
                    mock.patch.object(painel, "carregar_config", return_value={"geral": {"automatica": True}}),
                    mock.patch.object(painel.base_local, "ler_base", return_value=["wega"]),
                    mock.patch.object(painel, "iniciar_sincronizacao") as iniciar,
                ):
                    painel.sincronizacao_automatica()
                if deve_iniciar:
                    iniciar.assert_called_once_with(somente_vencidas=True)
                else:
                    iniciar.assert_not_called()
