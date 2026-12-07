"""Armazenamento local (SQLite) dos catálogos sincronizados.

Fluxo: adaptador → área temporária (staging) → validação → promoção atômica.
Registros que deixam de aparecer numa fonte nunca são apagados: recebem
`ausente_desde` e continuam consultáveis. Cada promoção é precedida de backup.
"""

import hashlib
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CAMINHO_PADRAO = RAIZ / "data" / "catalogo.sqlite"
PASTA_BACKUPS = RAIZ / "data" / "backups"
BACKUPS_MANTIDOS = 10

FONTES = {
    # codigo: (nome, papel, tipo, url)
    "wega": ("Wega — catálogo online", "principal_filtros", "api", "https://www.wegamotors.com/"),
    "tecfil": ("Tecfil — catálogo online", "complementar_filtros", "api", "https://catalogo.tecfil.com.br/"),
    "dyna": ("Dyna — catálogo online", "principal_palhetas", "api", "https://dyna.com.br/"),
    "dyna_pdf": ("Dyna — catálogo PDF oficial", "principal_palhetas", "pdf",
                 "https://dyna.com.br/wp-content/uploads/2025/05/Copia-de-Dyna-Catalago-2025-v11.pdf"),
    "bosch": ("Bosch — catálogo online de palhetas", "complementar_palhetas", "api",
              "https://www.boschwiperblades.com/xc/pt-br"),
    "historico": ("Base histórica (PDFs 2021–2024)", "historico", "csv", "data/*.csv"),
}

ESQUEMA = """
CREATE TABLE IF NOT EXISTS fontes (
    codigo TEXT PRIMARY KEY, nome TEXT NOT NULL, papel TEXT NOT NULL,
    tipo TEXT NOT NULL, url TEXT
);
CREATE TABLE IF NOT EXISTS execucoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fonte TEXT NOT NULL REFERENCES fontes(codigo),
    modo TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('executando','coletada','concluida','falhou','interrompida','rejeitada')),
    iniciada_em TEXT NOT NULL, atualizada_em TEXT NOT NULL, terminada_em TEXT,
    checkpoint TEXT NOT NULL DEFAULT '{}', resumo TEXT NOT NULL DEFAULT '{}',
    erros TEXT NOT NULL DEFAULT '[]', requisicoes INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS staging (
    execucao_id INTEGER NOT NULL REFERENCES execucoes(id),
    tipo TEXT NOT NULL CHECK (tipo IN ('produto','aplicacao','referencia')),
    chave TEXT NOT NULL, dados TEXT NOT NULL,
    PRIMARY KEY (execucao_id, tipo, chave)
);
CREATE TABLE IF NOT EXISTS escopo (
    execucao_id INTEGER NOT NULL REFERENCES execucoes(id),
    veiculo_chave TEXT NOT NULL,
    PRIMARY KEY (execucao_id, veiculo_chave)
);
CREATE TABLE IF NOT EXISTS produtos (
    fonte TEXT NOT NULL REFERENCES fontes(codigo),
    codigo TEXT NOT NULL, codigo_norm TEXT NOT NULL,
    categoria TEXT, descricao TEXT, linha TEXT, especificacoes TEXT NOT NULL DEFAULT '{}', url TEXT,
    primeira_coleta TEXT NOT NULL, ultima_atualizacao TEXT NOT NULL, ultima_validacao TEXT NOT NULL,
    ausente_desde TEXT, hash TEXT NOT NULL,
    PRIMARY KEY (fonte, codigo_norm)
);
CREATE TABLE IF NOT EXISTS aplicacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fonte TEXT NOT NULL REFERENCES fontes(codigo),
    chave TEXT NOT NULL, veiculo_chave TEXT NOT NULL,
    montadora TEXT NOT NULL, montadora_norm TEXT NOT NULL,
    modelo TEXT NOT NULL, modelo_norm TEXT NOT NULL,
    versao TEXT NOT NULL DEFAULT '', motor TEXT NOT NULL DEFAULT '', litragem TEXT NOT NULL DEFAULT '',
    ano_inicio INTEGER, ano_fim INTEGER, ano_texto TEXT NOT NULL DEFAULT '',
    transmissao TEXT NOT NULL DEFAULT '', categoria_veiculo TEXT NOT NULL DEFAULT '',
    tipo_peca TEXT NOT NULL, posicao TEXT NOT NULL DEFAULT '',
    produto_codigo TEXT NOT NULL, produto_codigo_norm TEXT NOT NULL,
    detalhes TEXT NOT NULL DEFAULT '{}', url TEXT,
    primeira_coleta TEXT NOT NULL, ultima_atualizacao TEXT NOT NULL, ultima_validacao TEXT NOT NULL,
    ausente_desde TEXT, hash TEXT NOT NULL,
    UNIQUE (fonte, chave)
);
CREATE INDEX IF NOT EXISTS ix_aplicacoes_veiculo ON aplicacoes (tipo_peca, montadora_norm, modelo_norm);
CREATE INDEX IF NOT EXISTS ix_aplicacoes_produto ON aplicacoes (produto_codigo_norm);
CREATE INDEX IF NOT EXISTS ix_aplicacoes_fonte_veiculo ON aplicacoes (fonte, veiculo_chave);
CREATE TABLE IF NOT EXISTS referencias (
    fonte TEXT NOT NULL REFERENCES fontes(codigo),
    marca_origem TEXT NOT NULL, codigo_origem TEXT NOT NULL, codigo_origem_norm TEXT NOT NULL,
    marca_destino TEXT NOT NULL, codigo_destino TEXT NOT NULL, codigo_destino_norm TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('equivalente','oem','concorrente')),
    detalhes TEXT NOT NULL DEFAULT '{}',
    primeira_coleta TEXT NOT NULL, ultima_atualizacao TEXT NOT NULL, ultima_validacao TEXT NOT NULL,
    ausente_desde TEXT, hash TEXT NOT NULL,
    PRIMARY KEY (fonte, marca_origem, codigo_origem_norm, marca_destino, codigo_destino_norm)
);
CREATE INDEX IF NOT EXISTS ix_referencias_origem ON referencias (marca_origem, codigo_origem_norm);
CREATE TABLE IF NOT EXISTS divergencias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL, fonte TEXT NOT NULL, chave TEXT NOT NULL, descricao TEXT NOT NULL,
    detectada_em TEXT NOT NULL, resolvida_em TEXT,
    UNIQUE (tipo, fonte, chave)
);
CREATE TABLE IF NOT EXISTS coletas (
    fonte TEXT NOT NULL, item TEXT NOT NULL, coletado_em TEXT NOT NULL,
    PRIMARY KEY (fonte, item)
);
"""

CAMPOS = {
    "produto": ["fonte", "codigo", "codigo_norm", "categoria", "descricao", "linha", "especificacoes", "url"],
    "aplicacao": ["fonte", "chave", "veiculo_chave", "montadora", "montadora_norm", "modelo", "modelo_norm",
                  "versao", "motor", "litragem", "ano_inicio", "ano_fim", "ano_texto", "transmissao",
                  "categoria_veiculo", "tipo_peca", "posicao", "produto_codigo", "produto_codigo_norm",
                  "detalhes", "url"],
    "referencia": ["fonte", "marca_origem", "codigo_origem", "codigo_origem_norm", "marca_destino",
                   "codigo_destino", "codigo_destino_norm", "tipo", "detalhes"],
}
OBRIGATORIOS = {
    "produto": ["fonte", "codigo", "codigo_norm"],
    "aplicacao": ["fonte", "chave", "veiculo_chave", "montadora", "modelo", "tipo_peca", "produto_codigo"],
    "referencia": ["fonte", "marca_origem", "codigo_origem", "marca_destino", "codigo_destino", "tipo"],
}
TABELA = {"produto": "produtos", "aplicacao": "aplicacoes", "referencia": "referencias"}
CHAVE = {
    "produto": ["fonte", "codigo_norm"],
    "aplicacao": ["fonte", "chave"],
    "referencia": ["fonte", "marca_origem", "codigo_origem_norm", "marca_destino", "codigo_destino_norm"],
}
JSON_CAMPOS = {"especificacoes", "detalhes"}


class PromocaoRejeitada(ValueError):
    """A coleta ficou abaixo do volume mínimo para publicação."""


def agora():
    return datetime.now().isoformat(timespec="seconds")


def conectar(caminho=None):
    caminho = Path(caminho or CAMINHO_PADRAO)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(ESQUEMA)
    con.executemany("INSERT INTO fontes (codigo, nome, papel, tipo, url) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(codigo) DO UPDATE SET nome=excluded.nome, papel=excluded.papel, "
                    "tipo=excluded.tipo, url=excluded.url",
                    [(k, *v) for k, v in FONTES.items()])
    con.commit()
    return con


def uri_somente_leitura(caminho):
    return Path(caminho).absolute().as_uri() + "?mode=ro"


def conectar_leitura(caminho=None):
    """Conexão somente leitura: não grava nada e não disputa a trava com uma sincronização em curso."""
    con = sqlite3.connect(uri_somente_leitura(caminho or CAMINHO_PADRAO), uri=True, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def chave_staging(tipo, registro):
    return "\x1f".join(str(registro[c]) for c in CHAVE[tipo])


def normalizar_registro(tipo, registro):
    """Valida campos obrigatórios e devolve o registro com JSON serializado."""
    faltantes = [c for c in OBRIGATORIOS[tipo] if registro.get(c) in (None, "")]
    if faltantes:
        raise ValueError(f"{tipo} sem {', '.join(faltantes)}: {registro}")
    saida = {}
    for campo in CAMPOS[tipo]:
        valor = registro.get(campo)
        if campo in JSON_CAMPOS:
            valor = json.dumps(valor or {}, ensure_ascii=False, sort_keys=True)
        elif valor is None and campo not in ("ano_inicio", "ano_fim", "url", "categoria", "descricao", "linha"):
            valor = ""
        saida[campo] = valor
    for campo in ("ano_inicio", "ano_fim"):
        if campo in saida and saida[campo] is not None:
            saida[campo] = int(saida[campo])
    return saida


def hash_registro(registro):
    return hashlib.sha1(json.dumps(registro, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@contextmanager
def transacao(con):
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.execute("COMMIT")
    except BaseException:
        con.rollback()
        raise


def fazer_backup(con, motivo, pasta=None):
    pasta = Path(pasta or PASTA_BACKUPS)
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"catalogo-{datetime.now():%Y%m%d-%H%M%S}-{motivo}.sqlite"
    with closing(sqlite3.connect(destino)) as alvo:
        con.backup(alvo)
    antigos = sorted(pasta.glob("catalogo-*.sqlite"))[:-BACKUPS_MANTIDOS]
    for arquivo in antigos:
        arquivo.unlink()
    return destino


def validar_arquivo_base(arquivo):
    """Abre somente leitura e confirma que é uma base do catálogo íntegra; devolve a conexão."""
    arquivo = Path(arquivo)
    if not arquivo.is_file():
        raise ValueError(f"Arquivo não encontrado: {arquivo}")
    con = None
    try:
        con = conectar_leitura(arquivo)
        tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        integridade = con.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        if con is not None:
            con.close()
        raise ValueError(f"{arquivo.name} não é uma base SQLite válida: {exc}") from exc
    if not {"aplicacoes", "execucoes", "referencias"} <= tabelas:
        con.close()
        raise ValueError(f"{arquivo.name} não é uma base do catálogo (tabelas ausentes)")
    if integridade != "ok":
        con.close()
        raise ValueError(f"{arquivo.name} está corrompida: {integridade}")
    return con


def exportar(destino, caminho=None):
    """Cópia consistente da base (pode rodar com o sistema aberto), para levar a outra máquina."""
    destino = Path(destino)
    if destino.exists():
        raise ValueError(f"{destino} já existe; escolha outro nome")
    origem = conectar_leitura(caminho)
    alvo = sqlite3.connect(destino)
    with alvo:
        origem.backup(alvo)
    alvo.close()
    origem.close()
    return destino


def restaurar_backup(arquivo, caminho=None):
    """Substitui a base atual pelo backup indicado (a base atual vira um novo backup).

    Também serve para importar uma base exportada de outra máquina."""
    caminho = Path(caminho or CAMINHO_PADRAO)
    origem = validar_arquivo_base(arquivo)
    if caminho.exists():
        atual = conectar(caminho)
        fazer_backup(atual, "antes-de-restaurar", Path(caminho).parent / "backups")
        atual.close()
    destino = sqlite3.connect(caminho)
    with destino:
        origem.backup(destino)
    destino.close()
    origem.close()


def promover(con, execucao_id, fonte, escopo_completo, minimo_relativo=0.5, forcar=False, pasta_backup=None,
             ao_publicar=None, *, token=None):
    """Valida o staging e o publica nas tabelas finais, numa única transação.

    escopo_completo: o staging representa a fonte inteira; o que não apareceu
    recebe `ausente_desde`. Caso contrário, só são avaliadas as ausências dos
    veículos listados na tabela `escopo` desta execução.
    `ao_publicar` pode gravar o desfecho com o resumo dentro da mesma transação.
    """
    from . import execucao

    estados = ("coletada", "executando")
    # A migração histórica existente valida o token em seu desfecho transacional.
    validar_token = token is not None or fonte != "historico" or ao_publicar is None
    token_atual = execucao.verificar_posse(con, execucao_id, fonte, token, estados, validar_token=validar_token)

    resumo = {}
    con.commit()  # o staging precisa estar gravado antes do backup e da transação de promoção
    momento = agora()
    contagem = {r["tipo"]: r["n"] for r in con.execute(
        "SELECT tipo, COUNT(*) n FROM staging WHERE execucao_id = ? GROUP BY tipo", (execucao_id,))}
    if escopo_completo and not forcar:
        for tipo, tabela in TABELA.items():
            ativos = con.execute(f"SELECT COUNT(*) FROM {tabela} WHERE fonte = ? AND ausente_desde IS NULL",
                                 (fonte,)).fetchone()[0]
            novos = contagem.get(tipo, 0)
            if ativos >= 50 and novos < ativos * minimo_relativo:
                raise PromocaoRejeitada(f"Importação de {fonte} rejeitada: {novos} {tipo}s coletados contra {ativos} "
                                       f"ativos (abaixo de {minimo_relativo:.0%}). Use --forcar após conferir a fonte.")
    backup = fazer_backup(con, f"antes-{fonte}", pasta_backup)
    resumo["backup"] = str(backup)
    with transacao(con):
        execucao.verificar_posse(con, execucao_id, fonte, token_atual, estados)
        for tipo, tabela in TABELA.items():
            chave = CHAVE[tipo]
            novos = alterados = inalterados = 0
            linhas = con.execute("SELECT dados FROM staging WHERE execucao_id = ? AND tipo = ?",
                                 (execucao_id, tipo)).fetchall()
            for linha in linhas:
                dados = json.loads(linha["dados"])
                # Nomes de coluna nunca vêm do conteúdo: só os campos conhecidos do tipo.
                registro = {c: dados.get(c) for c in CAMPOS[tipo]}
                assinatura = hash_registro(registro)
                onde = " AND ".join(f"{c} = ?" for c in chave)
                existente = con.execute(f"SELECT hash FROM {tabela} WHERE {onde}",
                                        [registro[c] for c in chave]).fetchone()
                if existente is None:
                    colunas = list(registro) + ["primeira_coleta", "ultima_atualizacao", "ultima_validacao", "hash"]
                    con.execute(f"INSERT INTO {tabela} ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})",
                                list(registro.values()) + [momento, momento, momento, assinatura])
                    novos += 1
                elif existente["hash"] != assinatura:
                    sets = ", ".join(f"{c} = ?" for c in registro)
                    con.execute(f"UPDATE {tabela} SET {sets}, ultima_atualizacao = ?, ultima_validacao = ?, "
                                f"ausente_desde = NULL, hash = ? WHERE {onde}",
                                list(registro.values()) + [momento, momento, assinatura] + [registro[c] for c in chave])
                    alterados += 1
                else:
                    con.execute(f"UPDATE {tabela} SET ultima_validacao = ?, ausente_desde = NULL WHERE {onde}",
                                [momento] + [registro[c] for c in chave])
                    inalterados += 1
            # Ausências: o que não veio nesta coleta é marcado, nunca excluído.
            # A comparação é pela chave do registro (a mesma usada no staging), não por horário.
            chave_sql = " || char(31) || ".join(chave)
            nao_vistos = (f"{chave_sql} NOT IN (SELECT chave FROM staging WHERE execucao_id = ? AND tipo = ?)")
            if escopo_completo:
                ausentes = con.execute(
                    f"UPDATE {tabela} SET ausente_desde = ? WHERE fonte = ? AND ausente_desde IS NULL AND {nao_vistos}",
                    (momento, fonte, execucao_id, tipo)).rowcount
            elif tipo == "aplicacao":
                ausentes = con.execute(
                    f"UPDATE aplicacoes SET ausente_desde = ? WHERE fonte = ? AND ausente_desde IS NULL AND {nao_vistos} "
                    "AND veiculo_chave IN (SELECT veiculo_chave FROM escopo WHERE execucao_id = ?)",
                    (momento, fonte, execucao_id, tipo, execucao_id)).rowcount
            else:
                ausentes = 0
            resumo[tipo] = {"novos": novos, "alterados": alterados, "inalterados": inalterados, "ausentes": ausentes}
        con.execute("DELETE FROM staging WHERE execucao_id = ?", (execucao_id,))
        con.execute("DELETE FROM escopo WHERE execucao_id = ?", (execucao_id,))
        if ao_publicar is not None:
            ao_publicar(resumo)
    return resumo


def registrar_divergencia(con, tipo, fonte, chave, descricao):
    con.execute("INSERT INTO divergencias (tipo, fonte, chave, descricao, detectada_em) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(tipo, fonte, chave) DO UPDATE SET descricao = excluded.descricao",
                (tipo, fonte, chave, descricao, agora()))
