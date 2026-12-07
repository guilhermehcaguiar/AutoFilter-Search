"""Normalização para busca e comparação. Os valores originais nunca são alterados."""

import csv
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from catalogos import converter_ano, extrair_litragens

ALIASES = Path(__file__).resolve().parents[1] / "data" / "aliases_montadoras.csv"
ALIASES_MODELOS = Path(__file__).resolve().parents[1] / "data" / "aliases_modelos.csv"


def sem_acentos(texto):
    return unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()


def normalizar_texto(texto):
    """'Série 3 (E90)' -> 'serie 3 e90'."""
    return re.sub(r"[^a-z0-9]+", " ", sem_acentos(texto).lower()).strip()


def normalizar_codigo(codigo):
    """Chave de busca: 'WO-120', 'wo 120' e 'WO120' -> 'WO120'.

    Zeros à esquerda e barras são mantidos ('053', 'AKX-35163/C' -> 'AKX35163/C').
    """
    texto = sem_acentos(codigo).upper().replace("\xa0", " ")
    return re.sub(r"[\s\-\u2010\u2011\u2012\u2013\u2014._]+", "", texto)


@lru_cache(maxsize=1)
def _aliases():
    tabela = {}
    if ALIASES.is_file():
        with ALIASES.open(encoding="utf-8-sig", newline="") as arquivo:
            for linha in csv.DictReader(arquivo, delimiter=";"):
                tabela[normalizar_texto(linha["Alias"])] = linha["Montadora"].strip()
    return tabela


def montadora_canonica(nome):
    """Nome de exibição único para a montadora, conforme data/aliases_montadoras.csv."""
    nome = str(nome).strip()
    canonica = _aliases().get(normalizar_texto(nome))
    if canonica:
        return canonica
    if nome.isupper() and len(nome) > 3:
        return nome.title()
    return nome


def chave_montadora(nome):
    return normalizar_texto(montadora_canonica(nome))


def periodo(texto):
    """Interpreta '16 -- 22', '2005 -->', '--', '2005 - 2011', '1998 -', '97 / 01', '16 / -'.

    Devolve (inicio, fim, vigente). Ano ausente vira None, sem presumir valores.
    """
    texto = str(texto or "").strip().replace("-->", "--")
    unico = re.fullmatch(r"\d{2}|\d{4}", texto)
    if unico:
        ano = converter_ano(texto)
        return ano, ano, False
    m = re.fullmatch(r"(\d{2}|\d{4})\s*(?:--|/|-|–|—)\s*(\d{2}|\d{4})?\s*-?", texto)
    if not m:
        return None, None, False
    inicio = converter_ano(m[1])
    fim = converter_ano(m[2]) if m[2] else None
    if inicio is None or (fim is not None and fim < inicio):
        return None, None, False
    return inicio, fim, fim is None


def litragem(motor):
    valores = extrair_litragens(motor)
    return " / ".join(valores)


ROMANOS = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii"}


def modelo_base(nome):
    """Modelo sem geração/variante, para agrupar fontes que nomeiam o mesmo carro de formas diferentes.

    Só agrupa a seleção do veículo: cada aplicação continua exibindo o nome da sua fonte.
    'Gol VI palhetas Slim Blade' -> 'Gol'; 'Astra / Astra SW' -> 'Astra'; 'Onix/Turbo modelo novo' -> 'Onix';
    'CrossFox mondelo antigo' -> 'CrossFox'; 'Panda \'03' -> 'Panda'; 'Série 3 (E90)' -> 'Série 3'.
    """
    texto = re.sub(r"\(.*?\)", " ", str(nome))
    texto = texto.split("|")[0].split("/")[0].strip()
    texto = re.split(r"(?i)\s+(?:palhetas?|com|c/|bra[cç]o|modelo|mondelo|mod\.|conex[aã]o|importad[oa]|conv\.)(?=\s|$)",
                     texto)[0]
    texto = re.sub(r"\s+'\d{2}\b", " ", texto)
    palavras = []
    for palavra in texto.split():
        if normalizar_texto(palavra) in ROMANOS and palavras:
            break
        palavras.append(palavra)
    # Código de chassi no fim do nome (Mercedes "Classe C W203", "Classe B B200"): é geração, não modelo.
    while len(palavras) > 1 and re.fullmatch(r"[A-Z]\d{3}|S\d{5}", palavras[-1]):
        palavras.pop()
    return " ".join(palavras).strip(" -/") or str(nome).strip()


@lru_cache(maxsize=1)
def _aliases_modelos():
    if not ALIASES_MODELOS.exists():
        return {}
    with ALIASES_MODELOS.open(encoding="utf-8", newline="") as arquivo:
        return {(chave_montadora(l["Montadora"]), _chave(l["Modelo"])): _chave(l["Mesmo modelo que"])
                for l in csv.DictReader(arquivo, delimiter=";")}


def _chave(nome):
    # Grafias sistemáticas entre catálogos (só na chave; a tela mostra o nome de cada fonte):
    # Bosch "C-Class"/"GLA-Class" × Dyna "Classe C"/"GLA"; Bosch "3 Series" × Dyna "Série 3".
    texto = re.sub(r"(?i)^classe\s+", "", str(nome).strip())
    texto = re.sub(r"^([A-Za-z]{1,3})-Class\b", r"\1", texto)
    texto = re.sub(r"^(\d)\s+Series\b", r"Série \1", texto)
    return normalizar_texto(modelo_base(texto)).replace(" ", "")


def chave_modelo(nome, montadora=None):
    """Chave de agrupamento: modelo base sem acentos, caixa e espaços ('HB20 S' == 'HB20S').

    Com a montadora: tira o nome da marca repetido no modelo ('Fiat Coupé' == 'Coupé') e aplica
    data/aliases_modelos.csv (grafias erradas de um catálogo, revisadas uma a uma)."""
    chave = _chave(nome)
    if montadora is None:
        return chave
    marca = chave_montadora(montadora)
    prefixo = marca.replace(" ", "")
    if chave.startswith(prefixo) and len(chave) > len(prefixo):
        chave = chave[len(prefixo):]
    return _aliases_modelos().get((marca, chave), chave)
