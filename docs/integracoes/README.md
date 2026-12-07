# Integrações com catálogos digitais

Investigação, provas de conceito e implementação das integrações, em 06/12/2026. Detalhes por fonte: [Wega](wega.md), [Tecfil](tecfil.md), [Dyna](dyna.md), [Bosch](bosch.md).

## Comparativo

| Fonte | Papel | Interface | Autenticação | Dados validados | Lacunas | Estabilidade |
|---|---|---|---|---|---|---|
| Wega | Principal — filtros e câmbio | WordPress `admin-ajax.php` + HTML | Nenhuma | Aplicações por veículo e por produto, conversões (Tecfil, OEM), especificações | Câmbio sem ano/motor em parte das aplicações; dimensões parciais | Média |
| Tecfil | Complementar — referências cruzadas | API Ideia2001 (`/consulta`), respostas ofuscadas | Chave pública do site | Equivalência Wega↔Tecfil confirmada nos dois sentidos, aplicações, EAN | Rótulos dos campos técnicos não confirmados | Média-baixa |
| Dyna | Principal — palhetas | API REST pública do WordPress | Nenhuma | 2.266 termos de veículo, 113 referências, posição, linha, engate, adaptador | Sem medidas, kits e observações | Alta |
| Bosch | Complementar — palhetas | API JSON do site (`app.boschwiperblades.com`) | Nenhuma (cabeçalho `Origin`) | 57 montadoras, períodos por mês/ano, posição, comprimento em mm, linhas, kits | Encaixe e restrições como códigos sem tradução | Média |

Nenhuma fonte oferece API oficial documentada ou exportação estruturada. Todas as integrações são viáveis sem login, sem CAPTCHA e sem contornar controles de acesso.

## Como as investigações foram feitas

- Reverse API Engineer 0.17.0 instalado com `uv tool` (fora do projeto) e skill copiada de um commit revisado (`5868cae`) para `~/.claude/skills/`.
- Modo `auto` (Chromium do Playwright, sem os cookies do usuário) e modelo Claude via sessão do Claude Code.
- A ferramenta executa o agente interno com permissões irrestritas (`bypassPermissions`). Por isso, Tecfil, Dyna e Bosch rodaram em sandbox `bwrap`: sistema somente leitura, home oculta, sem variáveis de ambiente herdadas, apenas o diretório da captura gravável.
- Os comandos de cada execução foram auditados: apenas os domínios dos fabricantes e da Ideia2001 foram acessados.
- O código gerado foi lido antes de ser executado. Os clientes gerados ficam em `~/.reverse-api/runs/scripts/`, e as capturas (HAR) em `~/.reverse-api/runs/har/`, fora do repositório.
- Custo total das quatro execuções: US$ 1,58.

## Regras para os adaptadores

- Sincronização offline e agendada; nenhuma consulta externa durante o uso do sistema.
- No máximo 1 requisição por segundo por fonte, com retentativa e backoff.
- Wega: `ai-train=no` no `robots.txt`. Os dados não alimentam modelos de IA.
- Tecfil: nunca usar a busca por placa (protegida por reCAPTCHA) nem caminhos `/render/`.
- Equivalência só quando declarada pela fonte; nunca por medida ou número de código parecido.

## Arquitetura implementada

```
catálogos digitais → adaptador (integracoes/<fonte>.py) → staging → validação → promoção (backup + transação) → SQLite → consulta.py → interface
```

- Um adaptador por fonte, com o mesmo contrato (`coletar(coleta, modo)`), e um único cliente HTTP (`integracoes/http.py`) com limite por site, timeout, retentativas com backoff, limite de tamanho e logs sem parâmetros de consulta.
- O sincronizador se identifica honestamente (`AutoFilter-Search-sync/1.0`, sem dados pessoais) e nunca imita navegador. Em 06/12/2026 as cinco interfaces responderam normalmente a essa identificação.
- Cada registro guarda fonte, identificador original, URL de origem, datas de primeira coleta, última atualização, última validação e ausência.
- Decisão sobre uso dos dados: sistema interno, sem venda nem disponibilização a terceiros (ver aviso legal da Bosch em [bosch.md](bosch.md)).

## Revisão de 07/12/2026 e pendências conhecidas

Depois das revisões de arquitetura e interface, o código ganhou módulos com uma responsabilidade cada:
- `integracoes/precedencia.py`: qual fonte vale quando duas cobrem o mesmo veículo;
- `integracoes/execucao.py` e `integracoes/renovacao.py`: ciclo de cada execução, com dono, cancelamento e retomada, e a renovação rotativa;
- `base_local.py`, `catalogo_consulta.py` e `tela_palhetas.py`: acesso à base, origem dos dados para a interface e cartões de palhetas.

A revisão independente do resultado deixou estes pontos para depois, por serem raros ou sem caso real na base atual:
- Peças com períodos diferentes no mesmo veículo da Wega aparecem juntas no período inteiro do veículo; hoje nenhum dos 4.505 veículos tem esse caso.
- Uma coleta interrompida no meio de um item pode deixar no staging registros que a fonte deixou de enviar.
- Equivalências Tecfil retiradas do catálogo continuam ativas até uma reconciliação por código consultado.
- Duas publicações simultâneas podem ficar fora do backup uma da outra.
- Se a Dyna voltar a publicar uma edição antiga do PDF, ela é tratada como "sem alterações".
- Modelos compostos no PDF da Dyna (ex.: `Galaxie/Landau/LTD`) cobrem só o primeiro nome no filtro do site.
- Duas combinações históricas da mesma linha de palhetas (ex.: Hyundai i30/CW com encaixes G e TL1) podem aparecer juntas.
- Aplicações históricas vigentes (`2023–`) ficam com o fim no ano da migração.
- Sem base local, a atualização automática não começa sozinha: importe a base ou use "Atualizar todas".
