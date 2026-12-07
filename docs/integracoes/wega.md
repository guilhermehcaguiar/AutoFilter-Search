# Integração Wega — investigação

Investigado em 06/12/2026 com o Reverse API Engineer 0.17.0 (execução `ddef06568fd4`, modelo claude-sonnet-5-5, custo US$ 0,50) e validado com requisições reais. Nenhum endpoint abaixo foi inferido sem resposta observada.

## Resumo

| Item | Situação |
|---|---|
| Catálogo oficial | https://www.wegamotors.com/ (país `br`) |
| Interface | Plugin WordPress: `GET /wp-admin/admin-ajax.php` (JSON e HTML) e páginas HTML renderizadas no servidor |
| API oficial documentada | Não encontrada |
| Exportação estruturada | Não encontrada; PDFs anuais (linha leve e câmbio 2023–2024) |
| Autenticação | Nenhuma. Sem cookie, nonce ou token |
| Paginação | Nenhuma: cada resposta traz todas as linhas |
| `robots.txt` | `Allow: /`; `Content-Signal: search=yes, ai-train=no, use=reference` |
| Limites publicados | Nenhum. Adotar ≤ 1 requisição/s, sincronização fora do horário comercial |
| Estabilidade estimada | Média: endpoints internos de plugin, sem contrato. O importador de 26/10/2026 continua compatível |

`ai-train=no`: os dados coletados não serão usados para treinar modelos. A sincronização do sistema não envia o conteúdo da Wega a nenhum modelo de IA.

## Endpoints observados

Todos com `countrie=br`. Para `busca_avancada`, `lang=PT` (com `pt` minúsculo a resposta vem vazia).

| Uso | Requisição | Resposta |
|---|---|---|
| Cascata de seleção | `admin-ajax.php?action=busca_avancada&campo=<nível>&valor=<valor>&lang=PT&ZAU_PAISES=br[&ZAR_CATEG&ZAQ_MONTAD&ZAS_MODELO&ZAU_DSCMDL&ZAU_MOTOR]` | JSON `{success, data:[...]}` com as opções do próximo nível: categoria → montadora → modelo → descrição → motor → ano |
| Aplicações por veículo ou categoria | `admin-ajax.php?action=wega_search&search=busca-avancada&countrie=br&lang=PT&categoria&montadora&modelo&descricao_modelo&motor&ano` | JSON com HTML em `data`: linha, categoria, montadora, modelo, descrição, motor, ano e link `busca-veiculo` |
| Peças de um veículo | `GET /busca-veiculo/?CodModelo=<id>&ano&motor&linha&categoria&descmodelo&montadora&nome_modelo&countrie=br` | HTML: blocos `conteudo_veiculo2` com categoria (`FILTRO DO AR`, `FILTRO DO OLEO`…), código Wega e período |
| Aplicações e conversões de um produto | `admin-ajax.php?action=wega_search_produto&search=<código>&countrie=br&lang=PT` | JSON `{aplicacoes:[{Linha, Categoria, Montadora, Modelo, Descrição do Modelo, Motor, Ano, Pos_Montagem}], conversoes:[{Código Wega, Código Concorrente, Marca}]}` |
| Especificações | `GET /produto/?cod=<código>&countrie=br` | HTML `li.tit`/`li.desc`: altura, rosca, diâmetros, anti-retorno, by-pass, descrição técnica |
| Busca por código | `admin-ajax.php?action=wega_search&search=<códigos, até 10, separados por vírgula>` | HTML com códigos Wega correspondentes (aceita códigos concorrentes e OEM) |

Identificador interno do veículo: `CodModelo` (ex.: `A88660`). Dependência: `busca-veiculo` exige os parâmetros devolvidos por `wega_search`.

## Validação de conteúdo

- `wega_search_produto` para WO120: 93 aplicações; conversões de várias marcas, incluindo **Tecfil PSL55**, Bosch `0986B00015` e OEM.
- `/produto/?cod=WO120`: altura 86, rosca M20x1,5-6H, diâmetro externo 67, anti-retorno e by-pass.
- VW Gol 1.6 Total Flex 2016–2022 (`CodModelo=A88660`): FAP-7007, WO-545, FCI-1630, AKX-35163, AKX-35163/C e WKL-305.
- WFC-971 (câmbio): 9 aplicações, com motor e ano `--`. É a mesma lacuna do PDF e confirma que não se deve presumir período.

## Pontos de atenção para o adaptador

- **Códigos com hífen**: o site usa `WO-545` e o CSV histórico usa `WO545`. Preservar o original e criar uma chave normalizada (sem hífen, espaço ou caixa) apenas para busca.
- **Ano**: aparece como `16 -- 22`, `2005 -->` (vigente) e `--` (não informado). Aproveitar `converter_ano` e manter “não informado” separado.
- **Conversões**: a marca `OEM` e as montadoras aparecem como referências originais; `Tecfil` é a referência cruzada desta etapa. Outras marcas (incluindo Bosch filtros) ficam armazenadas, mas não são exibidas, porque o escopo se limita a Wega, Tecfil, Dyna e Bosch palhetas.
- O cliente gerado (`~/.reverse-api/runs/scripts/ddef06568fd4/`) não extraiu a categoria das peças em `busca-veiculo`. O adaptador definitivo precisa ler os blocos `conteudo_veiculo2`.
- A captura rodou sem o navegador (Chrome ausente), então não há HAR. As capturas seguintes rodam isoladas com `bwrap` e o Chromium do Playwright.

## Implementação e cobertura (06/12/2026)

- Listagem: `wega_search` por categoria (Passeio: 4.836 aplicações; SUVs / Pick-Ups / Jipes: 2.014). A categoria **Utilitários / VUCs** retorna erro do servidor (“Erro ao consultar a API de busca avançada”) quando enviada como a cascata a devolve, com acento; a busca só aceita **“Utilitarios / VUCs”**, a grafia que aparece nos resultados (775 veículos: Strada, Saveiro, Fiorino, Doblò, Kombi, vans). O adaptador tenta as duas grafias. Total: 5.762 veículos de Passeio e SUVs / Pick-Ups / Jipes, mais os utilitários.
- Categorias que o site oferece e ficam fora do escopo da oficina: Caminhão, Ônibus, Motocicleta, Linha Marítima, Motoserra Geradores, Máquina agrícola, Máquina de obra e equipamento.
- Peças por veículo em `/busca-veiculo/`. Além dos filtros, a página lista velas de ignição e kits: ficam armazenados como `outro`, sem consulta de produto e sem exibição.
- **Câmbio confirmado no catálogo online**: as páginas de veículo trazem `FILTRO CAMBIO AUTOMATICO` (WFC, WOEC), e `wega_search_produto` traz as conversões (ex.: WFC-538 → Tecfil FCA1555, OEM Volkswagen `01M325429`). O **código da transmissão** (ex.: `01M / AG4`) **não existe online** e continua vindo do PDF Wega de câmbio 2023–2024 (o mais recente publicado na biblioteca de mídia).
- Incremental: lista completa a cada execução, veículos novos sempre coletados, conhecidos revisados em lotes de 800; produtos (especificações e conversões) em lotes de 400, limitados a 150 por execução (`max_produtos_por_execucao`).
- **Desempenho**: `wega_search_produto` leva cerca de 9 s por código no servidor da Wega (06/12/2026), pois devolve todas as aplicações do produto junto com as conversões. Com 1.812 códigos de filtro, coletar tudo de uma vez levaria mais de 4 horas. Por isso o detalhe de produto entra aos poucos; a equivalência Tecfil exibida vem também do adaptador Tecfil.
- **Escopo**: apenas linha leve (`categorias = ["Passeio", "SUVs / Pick-Ups / Jipes", "Utilitários / VUCs"]`). “Utilitários / VUCs” entra porque a base histórica da oficina já atendia Strada, Fiorino e Doblò; para retirá-la, basta editar `categorias`.
