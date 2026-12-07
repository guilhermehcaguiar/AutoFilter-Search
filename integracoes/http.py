"""Cliente HTTP compartilhado pelos adaptadores.

Centraliza limite de requisições por host, timeout, retentativas com backoff,
limite de tamanho de resposta e registro sem dados sensíveis. Nenhum adaptador
deve criar sessões HTTP próprias.
"""

import logging
import threading
import time
from urllib.parse import urlsplit

import requests

LOG = logging.getLogger("integracoes.http")
# Identificação honesta do sincronizador, sem dados pessoais. Não imitar navegadores:
# se uma fonte recusar clientes automatizados, a recusa é respeitada e documentada.
USER_AGENT = "AutoFilter-Search-sync/1.0 (catalogo interno de oficina)"
TAMANHO_MAXIMO = 60 * 1024 * 1024  # a árvore completa da Bosch tem poucos MB
STATUS_TEMPORARIOS = {408, 425, 429, 500, 502, 503, 504}


class ErroFonte(RuntimeError):
    """A fonte externa não respondeu de forma utilizável."""


class ClienteHTTP:
    def __init__(self, requisicoes_por_segundo=1.0, timeout=45, tentativas=4,
                 backoff=2.0, sessao=None, dormir=time.sleep, relogio=time.monotonic):
        self.intervalo = 1.0 / requisicoes_por_segundo if requisicoes_por_segundo > 0 else 0
        self.timeout = timeout
        self.tentativas = tentativas
        self.backoff = backoff
        self.sessao = sessao or requests.Session()
        self.sessao.headers["User-Agent"] = USER_AGENT
        self._dormir = dormir
        self._relogio = relogio
        self._ultimo = {}
        self._trava = threading.Lock()
        self.total_requisicoes = 0

    def _aguardar_vez(self, host):
        with self._trava:
            espera = self._ultimo.get(host, -1e9) + self.intervalo - self._relogio()
            if espera > 0:
                self._dormir(espera)
            self._ultimo[host] = self._relogio()

    def get(self, url, params=None, headers=None, aceitar=(200,), redirecionar=True):
        host = urlsplit(url).netloc
        ultimo_erro = None
        for tentativa in range(1, self.tentativas + 1):
            self._aguardar_vez(host)
            self.total_requisicoes += 1
            try:
                resposta = self.sessao.get(url, params=params, headers=headers,
                                           timeout=self.timeout, stream=True, allow_redirects=redirecionar)
                conteudo = resposta.raw.read(TAMANHO_MAXIMO + 1, decode_content=True)
                if len(conteudo) > TAMANHO_MAXIMO:
                    raise ErroFonte(f"{host}: resposta acima do limite de tamanho")
                resposta._content = conteudo
                resposta._content_consumed = True
            except requests.RequestException as exc:
                ultimo_erro = f"{type(exc).__name__}"
                LOG.warning("%s: falha de rede (%s), tentativa %d/%d", host, ultimo_erro, tentativa, self.tentativas)
            else:
                if resposta.status_code in aceitar:
                    return resposta
                ultimo_erro = f"HTTP {resposta.status_code}"
                if resposta.status_code not in STATUS_TEMPORARIOS:
                    break
                LOG.warning("%s: %s, tentativa %d/%d", host, ultimo_erro, tentativa, self.tentativas)
            if tentativa < self.tentativas:
                self._dormir(self.backoff ** tentativa)
        # O caminho é registrado sem a query string, que pode conter chaves de perfil.
        raise ErroFonte(f"{host}{urlsplit(url).path}: {ultimo_erro}")

    def get_json(self, url, params=None, headers=None):
        resposta = self.get(url, params=params, headers=headers)
        try:
            return resposta.json()
        except ValueError as exc:
            raise ErroFonte(f"{urlsplit(url).netloc}: resposta não é JSON válido") from exc
