# Integração Dyna — investigação

Investigado em 06/12/2026 com o Reverse API Engineer 0.17.0 (execução `e96e74b44381`, modelo claude-sonnet-5-5, custo US$ 0,36), em sandbox `bwrap` com Chromium e HAR gravado (`~/.reverse-api/runs/har/e96e74b44381/`, fora do repositório). Validado com requisições reais.

## Resumo

| Item | Situação |
|---|---|
| Catálogo oficial | https://dyna.com.br/ (seletor de veículo na página inicial → `/resultados/`) |
| Outros canais oficiais | App Android/iOS e instalador Windows “Catálogo de Produtos” (Ideia2001), sem API web pública encontrada |
| Interface | API REST pública padrão do WordPress: `GET https://dyna.com.br/wp-json/wp/v2/...` |
| Autenticação | Nenhuma |
| Paginação | Padrão WordPress: `per_page` (máx. 100), `page`, cabeçalhos `X-WP-Total` / `X-WP-TotalPages` |
| `robots.txt` | Bloqueia apenas `/wp-admin/` (exceto `admin-ajax.php`); a API REST não é bloqueada |
| Termos de uso | Não localizados |
| Sincronização incremental | Possível: a API REST do WordPress aceita `modified_after` e ordenação por data de modificação (a confirmar no adaptador) |
| Estabilidade estimada | Alta para o formato (padrão WordPress); as taxonomias são do tema e podem mudar |

## Endpoints observados

| Uso | Requisição |
|---|---|
| Árvore de veículos | `GET /wp-json/wp/v2/filtro-de-pesquisa?parent=<id>&per_page=100` — `parent=0` → tipos (Automóveis 2806, Caminhões 4702, Máquinas 4872, Ônibus 4950) → marca → modelo → faixa de anos |
| Produtos de um veículo | `GET /wp-json/wp/v2/produtos?filtro-de-pesquisa=<id do termo de anos>&per_page=100` |
| Produto por referência | `GET /wp-json/wp/v2/produtos?search=<ref>` (busca só pelo título) |
| Todos os produtos | `GET /wp-json/wp/v2/produtos?per_page=100&page=N` |
| Tabelas de atributos | `GET /wp-json/wp/v2/{motorista-passageiro, modelo-de-palheta, aplicacao, embalagem, tipo-de-engate, engate-avulso, tipo-de-palheta}` |

## Validação de conteúdo

- 2.266 termos na árvore de veículos e 113 produtos (referências) na API.
- Atributos por produto: posição (`Motorista`, `Passageiro`, `Motorista e Passageiro`), aplicação (`Dianteiro`, `Traseiro`), linha (`Slim Blade SD`, `Híbrida`, `D3G`, …), tipo (`Convencional`, `DX`, `Slim Blade`, `Traseira`, …), engate (`G`, `DM2`, `Top-Lock push button 19 mm`, …), adaptador avulso (`TL1`, `TL7`, `SL1`, …) e embalagem (`Par`, `Peça`).
- Exemplo: H628 — Motorista, linha Híbrida, engate DM2.
- **Explicação de anomalias da base histórica**: valores do CSV como `053 D1` e `178 G` combinam referência e engate (a API confirma 053 com engate D1). A correção dessas linhas pode se apoiar nesses dados.

## Limitações

- **Medida (pol./mm), kits, observações e restrições não estão na API** nem nas páginas de produto encontradas. A medida não será deduzida da referência.
- A ligação veículo → produto é por termo. A posição vem do atributo do produto, não de uma linha de aplicação por veículo.
- A busca por código concorrente não retorna resultados (só busca pelo título).
- O seletor da página usa `admin-ajax.php` (`jet_smart_filters_get_hierarchy_level`, `filter_id=44964`); a API REST fornece os mesmos dados de forma estruturada e deve ser preferida.

## Catálogo PDF oficial (adotado em 06/12/2026)

- O catálogo mais recente publicado é **`Copia-de-Dyna-Catalago-2025-v11.pdf` (14/05/2025)**, localizado pela biblioteca de mídia pública (`/wp-json/wp/v2/media?mime_type=application/pdf`). Tem o mesmo conteúdo do `Catalogo-Dyna-2025.pdf` de abril, com numeração de páginas. A data de modificação dos produtos na API REST é a mesma (14/05/2025).
- **O seletor do site está incompleto**: 45 dos 113 produtos não têm nenhum veículo vinculado e só 1.564 dos 2.266 termos estão ligados a produtos. A API gera 794 aplicações de automóveis; o PDF gera 2.634 na linha leve (2.709 com a linha pesada, que fica fora do escopo). Por isso o adaptador `dyna_pdf` é a base das aplicações Dyna, e a API REST complementa com os nomes de linha, engate e adaptador.
- O PDF traz por veículo: sistema de conexão, convencional, DX, Slim (motorista e passageiro / motorista / passageiro), Híbrida (motorista / passageiro), traseira e **engate traseiro**; e, na tabela de produtos, **milímetros, polegadas, aplicação e embalagem** (105 produtos). 2.658 das 2.709 aplicações ficam com medida.
- Anomalias da base histórica explicadas pelo PDF: valores como `053 D1`, `178 G` e `205 1` eram referência + engate (ou traseira + engate traseiro) colados na extração antiga; modelos Porsche e Peugeot sob Renault não existem no PDF.
- O período do Chery Tiggo continua invertido no PDF 2025 (`09 / 06`): a aplicação é mantida como “ano não informado” e registrada como aviso.
- **Paginação instável da taxonomia** (corrigido em 06/12/2026): `filtro-de-pesquisa` vem em ordem diferente a cada requisição (o site ignora `orderby`), e a paginação pulava e repetia termos (as cargas anteriores leram 1.195 e 1.656 dos 2.266). O adaptador agora lê os produtos, pede pelos ids (`include`) os termos citados e seus ancestrais (cerca de 25 requisições) e recusa a importação se algum termo não voltar. Resultado: 794 aplicações de automóveis pela API, antes 326.
- **Escopo de linha leve**: só a linha leve do PDF e a categoria “Automóveis” da API são coletadas (`categorias` em `data/sincronizacao.toml`); linha pesada, máquinas e ônibus ficam fora.
- **Páginas de ônibus ficam fora**: têm duas tabelas lado a lado, que a conversão em texto mistura. Linha leve e caminhões são lidos.
- A leitura depende de `pdftotext` (poppler-utils). O PDF só é reprocessado quando o conteúdo muda (SHA-256).
