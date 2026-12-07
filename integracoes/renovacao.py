"""Seleção e registro dos itens para a renovação rotativa de cada fonte."""

from . import banco


def itens_para_coletar(con, fonte, todos, modo, lote, maximo=None):
    """Prioriza itens inéditos, seguidos pelos que foram coletados há mais tempo.

    No modo completo, o lote de renovação abrange todos os conhecidos.
    O limite máximo vale para ambos os modos.
    """
    todos = list(dict.fromkeys(todos))
    datas = dict(con.execute("SELECT item, coletado_em FROM coletas WHERE fonte = ?", (fonte,)))
    novos = [item for item in todos if item not in datas]
    conhecidos = sorted((item for item in todos if item in datas), key=datas.__getitem__)
    alvo = novos + (conhecidos if modo == "completa" else conhecidos[:lote])
    return alvo[:maximo] if maximo else alvo


def registrar_coletas(con, fonte, itens):
    """Atualiza as datas dos itens na mesma transação que publica a coleta."""
    momento = banco.agora()
    con.executemany("INSERT INTO coletas (fonte, item, coletado_em) VALUES (?, ?, ?) "
                    "ON CONFLICT(fonte, item) DO UPDATE SET coletado_em = excluded.coletado_em",
                    [(fonte, item, momento) for item in itens])
