"""Linha de comando da sincronização.

Exemplos:
    python -m integracoes.sincronizar --migrar-historico
    python -m integracoes.sincronizar --fonte dyna --fonte bosch
    python -m integracoes.sincronizar --todas                 # incremental
    python -m integracoes.sincronizar --todas --modo completa
    python -m integracoes.sincronizar --vencidas              # só as fontes com intervalo vencido
    python -m integracoes.sincronizar --cancelar wega
    python -m integracoes.sincronizar --status
    python -m integracoes.sincronizar --restaurar data/backups/<arquivo>.sqlite
"""

import argparse
import json
import logging
import os
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from . import banco, execucao, historico
from .sincronizacao import ORDEM, carregar_config, fontes_vencidas, sincronizar

RAIZ = Path(__file__).resolve().parents[1]
PASTA_LOGS = RAIZ / "data" / "logs"


def iniciar_sincronizacao(fonte=None, *, somente_vencidas=False):
    """Inicia o CLI em segundo plano para uma fonte, todas ou apenas as vencidas."""
    if fonte is not None:
        if somente_vencidas or fonte not in ORDEM:
            raise ValueError("Fonte de sincronização inválida.")
        argumentos = ["--fonte", fonte]
    else:
        argumentos = ["--vencidas"] if somente_vencidas else ["--todas"]

    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    # Fechar ou interromper o Streamlit não interrompe a sincronização.
    separado = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
                if os.name == "nt" else {"start_new_session": True})
    with (PASTA_LOGS / f"interface-{datetime.now():%Y%m%d-%H%M%S}.log").open("ab") as log:
        subprocess.Popen([sys.executable, "-m", "integracoes.sincronizar", *argumentos], cwd=RAIZ,
                         stdout=log, stderr=log, stdin=subprocess.DEVNULL, **separado)


def configurar_logs():
    PASTA_LOGS.mkdir(parents=True, exist_ok=True)
    formato = "%(asctime)s %(levelname)s %(name)s: %(message)s"
    logging.basicConfig(level=logging.INFO, format=formato, handlers=[
        logging.StreamHandler(sys.stderr),
        logging.FileHandler(PASTA_LOGS / f"sincronizacao-{datetime.now():%Y%m}.log", encoding="utf-8"),
    ])


def status(caminho=None):
    if not Path(caminho or banco.CAMINHO_PADRAO).exists():
        return []
    con = banco.conectar_leitura(caminho)
    linhas = []
    for fonte in list(banco.FONTES):
        ultima = con.execute("SELECT * FROM execucoes WHERE fonte = ? ORDER BY id DESC LIMIT 1", (fonte,)).fetchone()
        ultima = dict(ultima) if ultima else None
        if ultima is not None:
            checkpoint = json.loads(ultima["checkpoint"])
            if execucao.TOKEN_POSSE in checkpoint:
                del checkpoint[execucao.TOKEN_POSSE]
                ultima["checkpoint"] = json.dumps(checkpoint, ensure_ascii=False)
        ativos = con.execute("SELECT COUNT(*) FROM aplicacoes WHERE fonte = ? AND ausente_desde IS NULL",
                             (fonte,)).fetchone()[0]
        linhas.append({"fonte": fonte, "aplicacoes_ativas": ativos, "ultima_execucao": ultima})
    con.close()
    return linhas


def main(argv=None):
    parser = argparse.ArgumentParser(description="Sincroniza os catálogos digitais com a base local.")
    parser.add_argument("--fonte", action="append", choices=ORDEM)
    parser.add_argument("--todas", action="store_true")
    parser.add_argument("--vencidas", action="store_true")
    parser.add_argument("--cancelar", choices=ORDEM, metavar="FONTE",
                        help="cancela a última atualização em andamento ou retomável da fonte")
    parser.add_argument("--modo", choices=["incremental", "completa"], default="incremental")
    parser.add_argument("--sem-retomar", action="store_true", help="ignora execuções interrompidas")
    parser.add_argument("--forcar", action="store_true", help="aceita queda grande no volume coletado")
    parser.add_argument("--migrar-historico", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--restaurar", type=Path, help="substitui a base por um backup ou uma base exportada")
    parser.add_argument("--exportar", type=Path, help="grava uma cópia da base para levar a outra máquina")
    parser.add_argument("--banco", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.cancelar:
        caminho = args.banco or banco.CAMINHO_PADRAO
        id_execucao = None
        if Path(caminho).is_file():
            with closing(banco.conectar(caminho)) as con:
                id_execucao = execucao.cancelar(con, args.cancelar)
        if id_execucao is None:
            print(f"Nenhuma execução cancelável para {args.cancelar}.")
        else:
            print(f"Execução {id_execucao} de {args.cancelar} cancelada.")
        return 0
    configurar_logs()

    if args.restaurar or args.exportar:
        try:
            if args.restaurar:
                banco.restaurar_backup(args.restaurar, args.banco)
                print(f"Base restaurada a partir de {args.restaurar}.")
            else:
                print(f"Base exportada para {banco.exportar(args.exportar, args.banco)}.")
        except ValueError as exc:
            print(f"Erro: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.status:
        print(json.dumps(status(args.banco), ensure_ascii=False, indent=2, default=str))
        return 0
    resultados = []
    if args.migrar_historico:
        resultados.append({"fonte": "historico", "resumo": historico.migrar(args.banco)})
    config = carregar_config()
    fontes = ORDEM if args.todas else (args.fonte or [])
    if args.vencidas:
        con = banco.conectar(args.banco)
        fontes = fontes_vencidas(con, config)
        con.close()
    falhas = 0
    for fonte in fontes:
        resultado = sincronizar(fonte, args.modo, retomar=not args.sem_retomar, forcar=args.forcar,
                                caminho=args.banco, config=config)
        resultados.append(resultado)
        falhas += resultado.get("status") in ("falhou", "rejeitada")
    if any(r.get("fonte") in ("dyna", "dyna_pdf", "historico") for r in resultados):
        con = banco.conectar(args.banco)
        historico.detectar_divergencias(con)
        con.close()
    print(json.dumps(resultados, ensure_ascii=False, indent=2, default=str))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
