# Integração Tecfil — investigação

Investigado em 06/12/2026 com o Reverse API Engineer 0.17.0 (execução `4edd3f64cbab`, modelo claude-sonnet-5-5, custo US$ 0,44), rodando isolado em sandbox `bwrap`, e validado com requisições reais.

## Resumo

| Item | Situação |
|---|---|
| Catálogo oficial | https://catalogo.tecfil.com.br/ (aplicação Next.js da Ideia2001) |
| Interface | `GET https://catalogoexpresso.com.br/ideia2001/api/v2/consulta` |
| API oficial documentada | Não encontrada |
| Exportação estruturada | Não encontrada |
| Autenticação | Nenhuma. Usa a chave pública de perfil do catálogo (`chavePerfil`), embutida no HTML do site; não é segredo. Sem cookie ou login |
| reCAPTCHA | Invisível (v2), usado **somente na busca por placa**. Essa busca não será utilizada; as consultas de catálogo não exigem token |
| Formato | Respostas ofuscadas (base64 + rotação), que o próprio JavaScript do site decodifica a cada consulta |
| Paginação | `limit` / `offset`, com `totalResultado` |
| `robots.txt` | `Disallow: /render/` (em `catalogo.tecfil.com.br` e `catalogoexpresso.com.br`); esse caminho nunca é requisitado |
| Termos de uso | Não localizados no catálogo |
| Estabilidade estimada | Média-baixa: API interna de terceiro (Ideia2001) com ofuscação, que pode mudar sem aviso |

## Endpoints observados (todos em `/consulta`)

Parâmetros comuns: `chavePerfil`, `idm=pt`, `tabAtiva=0`, `idConsulta`, `filtros`, `tipoRetorno`, `limit`, `offset`, `ordenacao`. Formato de `filtros`: `Chave<!2!>Descrição<!1!>codChave<!2!>Código`.

| Uso | `idConsulta` e parâmetros |
|---|---|
| Montadoras (199) | `DescricaoFabricanteAplic` |
| Modelos | `DescricaoAplicacao` + filtro de montadora |
| Anos, motores e versões | `AplicacaoAnoDeAte`, `ComplementoAplicacao3_2`, `ComplementoAplicacao3_51` |
| Aplicações com códigos | `PESQUISA&tipoRetorno=APLICACAO` + filtros, paginado |
| Código Tecfil → id interno | `PESQUISA` + `NumeroProduto=<código>` (PSL55 → `CodigoProduto` 82) |
| Detalhe do produto | `PESQUISA_DETALHES` + `CodigoProduto`: campos `CpoAuxProd*`, fotos, `ReferenciasCruzada` (OEM e concorrentes, incluindo WEGA), `FabricantesAplicacao` |
| Concorrente/OEM → Tecfil | `PESQUISA&tipoRetorno=REFERENCIA` + `NumeroProdutoReferencia=<código>` (aceita `WO120`, `WO-120`, `wo 120`) |

## Validação de conteúdo

- **Equivalência confirmada nos dois sentidos**: `WO-120` → PSL55 (`DescricaoFabricanteReferencia: WEGA`); o detalhe do PSL55 lista WEGA `WO120`, `JFO0197`, `JFO0198`, `JFO0315`, `JFO0410`. O catálogo Wega também lista Tecfil PSL55 para WO-120.
- PSL55: EAN 7891342005296, rosca M20 x 1,5, aplicações em Fiat, Honda, JAC, Mazda, Mitsubishi, Nissan e Peugeot.
- VW Gol: 52 aplicações (ex.: 1.0 16v 76cv 1999–2006: ACP305, ARL6095, PSL560, GI08/1).
- Chevrolet Onix (listado como `GENERAL MOTORS`): 8 aplicações, nenhuma com filtros de revisão.

## Pendências antes de usar no sistema

- **Rótulos dos campos `CpoAuxProd*` e das colunas `ComplementoAplicacao3_*`**: foram deduzidos pelo modelo a partir dos valores e **não estão confirmados**. Por exemplo, o PSL55 traz 83 e 67, enquanto a Wega WO120 informa altura 86 e diâmetro 67. Os rótulos oficiais devem vir do endpoint de traduções/termos do próprio catálogo antes de qualquer dimensão ser exibida.
- Colunas `3_40`, `3_41` e `3_49` (`TPBL`/`TPT`) foram supostas como filtros de câmbio sem confirmação.
- Montadoras com nomes diferentes da Wega (`GENERAL MOTORS` × `Chevrolet`) exigem uma tabela de equivalência revisada.
- A captura não gravou HAR (o navegador falhou por um diretório somente leitura no sandbox, já corrigido).

## Implementação (06/12/2026)

- A chave pública do catálogo é lida da página a cada execução (não fica gravada no código).
- Para cada código Wega da base, consulta `PESQUISA&tipoRetorno=REFERENCIA` e grava somente linhas com `DescricaoFabricanteReferencia = WEGA` e o mesmo código pesquisado. Códigos consultados sem retorno ficam registrados, e a interface mostra “Tecfil: sem equivalência confirmada”.
- Câmbio: o catálogo Tecfil também declara equivalências de transmissão (WFC-538 → FCA1555, WOEC-007 → ECA1531, categoria “Caixa de Câmbio”).
- Os rótulos dos campos técnicos `CpoAuxProd*` continuam sem confirmação; por isso as dimensões Tecfil não são exibidas.
