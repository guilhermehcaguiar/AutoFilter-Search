# Integração Bosch (palhetas) — investigação

Investigado em 06/12/2026 com o Reverse API Engineer 0.17.0 (execução `dc4fbb0ea12f`, modelo claude-sonnet-5-5, custo US$ 0,29), em sandbox `bwrap` com Chromium e HAR gravado (`~/.reverse-api/runs/har/dc4fbb0ea12f/`, fora do repositório). Validado com requisições reais.

## Resumo

| Item | Situação |
|---|---|
| Catálogo oficial | https://www.boschwiperblades.com/xc/pt-br (mercado Brasil) |
| Interface | `GET https://app.boschwiperblades.com/api/v1/...` (JSON) |
| API oficial documentada | Não encontrada |
| Autenticação | Nenhuma. Requer o cabeçalho `Origin: https://www.boschwiperblades.com` |
| Paginação | Nenhuma: o mercado inteiro vem em uma resposta |
| `robots.txt` | `Allow: /` |
| Termos de uso | Não verificados nesta etapa |
| Sincronização | Completa a cada execução (duas requisições principais); a diferença é calculada localmente |
| Estabilidade estimada | Média: API interna do site, mas com identificadores estáveis e formato estruturado |

## Endpoints observados

| Uso | Requisição |
|---|---|
| Árvore completa do mercado | `GET /markets/73e9f54c76736b35551cb6045d7d2346442fcb1e` → `vehicles.{cars,trucks}.makers[].models[].periods[].partNumbers[]` e `productLines` |
| Catálogo de peças (2.815) | `GET /parts` → `{partNumber: {details:{lengths, packaging}, productLine, shortCode}}` |
| Linhas e adaptadores | `GET /pim/X22_cls_wiperwebsite_publ_type_8256823/categories?language=pt-br&country=BR` |

Identificadores: montadora `make_160` (VW) → modelo `model_5032` (Gol) → período `period_<vehicleId>_<modelo>_<MM>_<AAAA>_<MM>_<AAAA|9999>`. Em cada peça: posição `mp` (`driverside`, `passengerside`, `rear`, `set`), `partNumber`, `specificArmName` (tipo de braço), `msc`/`ssc` (códigos de aplicação/restrição) e `landingPageUrl` (vídeo de instalação).

## Validação de conteúdo

- 57 montadoras em carros.
- VW Gol 2008–2012: passageiro S 16 (400 mm), motorista S 22 (550 mm), traseira 10 E (270 mm), kit B 314 (550 + 400), e as linhas Aerofit Multiclip, Aerofit Single e Aerofit Set.
- Comprimentos em mm vêm do catálogo; polegadas são calculadas (mm ÷ 25,4) e devem ser exibidas como conversão.

## Pontos de atenção

- **Equivalência com Dyna não é confirmada pela fonte.** Códigos comerciais como `B 178`, `B 314` e `B 340` coincidem numericamente com referências Dyna, mas a Bosch não declara equivalência. O sistema exibirá as duas opções lado a lado, sem ligação entre elas.
- `specificArmName` vem como nome (`Hook`, `RBTL21`) ou número (`1`, `3`). Não há tabela oficial dos números; eles são exibidos como “Braço tipo N (Bosch)”.
- `msc`/`ssc`: **resolvido** — traduzidos pelos textos oficiais `sc.*` de `/regions/i18n/pt-br`.
- Períodos sobrepostos no mesmo modelo (Gol 1999–2006 e 2005–2008) representam variantes; usar `modelType` e o período completo (mês/ano) para não misturar aplicações.
- Montadoras: **resolvido** com `data/aliases_montadoras.csv`. Modelos: agrupados pelo modelo base (`integracoes/normalizacao.py: modelo_base`), exibindo o nome de cada fonte.

## Implementação (06/12/2026)

- Três requisições por sincronização: mercado Brasil, catálogo de peças e textos em português (`/regions/i18n/pt-br`). Resultado: **6.458 aplicações** (posição × peça) e 202 peças usadas no mercado brasileiro.
- Os códigos de aplicação (`msc`/`ssc`) são exibidos com o **texto oficial** da Bosch (`sc.AP4` = “Utilizar adaptador 4”, `sc.KUR` = “Escova do limpa para-brisas levemente mais curta que a peça original”). Encaixes nomeados (`Hook` → Gancho) são exibidos; braços identificados só por número aparecem como “Braço tipo N (Bosch)”.
- Escopo de linha leve: só `cars` (Automóveis) é coletado; `trucks` fica fora (`categorias` em `data/sincronizacao.toml`).
- A API repete a mesma peça várias vezes no período; o adaptador deduplica por posição e código.
- A API recusa o identificador padrão `python-requests` (HTTP 403) e aceita o identificador próprio do sincronizador (`AutoFilter-Search-sync/1.0`). O sincronizador não imita navegadores.
- **Aviso legal da Bosch** (`/xc/pt-br/legal-notice.html`): o conteúdo “não pode ser copiado, disseminado, alterado ou disponibilizado para terceiros para propósitos comerciais” e o site não concede licença. Em 06/12/2026 o responsável pelo sistema decidiu manter a integração por se tratar de **sistema interno da oficina, sem venda nem disponibilização a terceiros**. Se o sistema passar a ser público (por exemplo, como sistema web aberto), essa decisão precisa ser revista.
