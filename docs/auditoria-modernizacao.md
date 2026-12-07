# Auditoria do sistema — modernização dos catálogos

Data: 06/12/2026. Commit auditado: `9c91257`. Etapa 1 do plano de modernização.

## 1. Stack e execução

| Item | Situação |
|---|---|
| Linguagem | Python (`.venv` local com 3.14.10; README exige 3.11+) |
| Interface | Streamlit 1.56.0, aplicação única (`app.py`, 555 linhas) |
| Dados | pandas 3.0.2 sobre CSVs `;` em `data/` |
| Banco de dados | Nenhum. Os CSVs são a base; não há esquema, chaves nem histórico além do Git |
| Backend / API | Nenhum. Leitura direta dos arquivos a cada interação, com `st.cache_data` chaveado pelo conteúdo |
| Hospedagem | Local, no notebook do balcão (`INICIAR.bat` / `INICIAR.sh`), offline após instalação |
| Área administrativa | Inexistente |
| Testes | `unittest` + `streamlit.testing.AppTest`: 26 testes, todos passando (≈5 s) |
| CI / implantação | Inexistentes |

## 2. Arquitetura e organização

- `catalogos.py`: leitura tolerante de CSV (com ou sem cabeçalho, UTF-8/CP1252), conversão de anos de 2 dígitos, validação de período, filtros por ano e cilindrada, mapa de conversão Wega→Tecfil. Independente da interface — **reaproveitável**.
- `app.py`: CSS, navegação por `session_state`, fluxo encadeado Montadora → Modelo → Ano → (Cilindrada) → Versão → (Transmissão) → resultados em cards HTML. O mesmo bloco atende os três módulos com condicionais por página — **reaproveitável, com refatoração pontual** para receber dados multifonte.
- `scripts/importar_cilindradas.py`: importador offline que lê respostas JSON salvas da busca pública Wega (`admin-ajax.php`, `action=wega_search`) e só associa cilindrada quando a correspondência é inequívoca. É o precedente de integração com o catálogo digital — **padrão a seguir**.
- Saída HTML usa `html.escape` nos valores dos catálogos.

## 3. Modelo de dados atual

Cada linha é uma aplicação desnormalizada (veículo + peças). Não existem entidades separadas para produto, referência OEM, motor, transmissão, fonte ou data de coleta.

| Arquivo | Registros | Montadoras | Modelos | Estrutura |
|---|---:|---:|---:|---|
| `catalogo.csv` (revisão, Wega) | 2.518 | 56 | 750 | sem cabeçalho; 4 colunas de filtro |
| `cilindradas.csv` (complemento Wega online) | 1.774 | — | — | com cabeçalho; cilindrada, motor, URL da fonte, data |
| `cambio.csv` (transmissão, Wega) | 449 | 30 | 262 | sem cabeçalho; cilindrada na coluna extra |
| `palhetas.csv` (Dyna) | 1.035 | 51 | 727 | sem cabeçalho; motorista, passageiro, traseira, encaixe |
| `conversao.csv` (Wega→Tecfil) | 200 | — | — | 1:1 por tipo de filtro |

Rastreabilidade: apenas `cilindradas.csv` guarda fonte e data. Nos demais, a origem só é conhecida pelo README e por `docs/correcoes-dados.md`. Os PDFs Wega (linha leve e câmbio 2023–2024) estão versionados em `docs/catalogos/`; o PDF Dyna não está no repositório. O processo de extração dos PDFs **não está no repositório** — não há script, apenas o resultado.

## 4. Referências cruzadas

`conversao.csv` cobre **194 dos 1.260 códigos Wega** usados na revisão (15 %). Só a revisão exibe Tecfil; o câmbio não consulta conversões. A equivalência não registra origem (catálogo Tecfil? Wega?), data nem tipo de correspondência.

## 5. Inconsistências encontradas nos dados

Nenhuma delas é rejeitada pelo validador atual, porque os valores são sintaticamente válidos.

### Palhetas (`palhetas.csv`) — as mais graves

1. **Modelos atribuídos à montadora errada**: em Renault aparecem `2008`, `3008`, `Partner` (Peugeot), `Cayman` e `Panamera` (Porsche). Indício de erro de extração por página/coluna do PDF.
2. **Códigos e encaixe misturados**: 332 valores de passageiro terminam em ` G` (ex.: `178 G`) e 212 valores de motorista contêm espaço (`053 D1`, `204 7`, `205 1`). Há encaixe `178 G` e `Tl2` na coluna `Tipo_Gancho`.
3. **Colunas deslocadas**: casos com motorista preenchido e passageiro vazio onde o código seguinte aparece na traseira (ex.: Asia Carnival 2022 com traseira `205 1`).
4. **Ano implausível**: Chevrolet Corsa Sedan/Classic com início em **1916**.
5. 80 aplicações sem encaixe.

### Câmbio (`cambio.csv`)

1. **129 anos iniciais com 1 dígito** (`1`, `2`, `3`, `7`…) convertidos como 2001, 2002… — provavelmente truncados na extração; o resultado oferece anos que podem não corresponder à aplicação.
2. **146 inícios em `1990` e 378 fins em `2025`**: aparentam valores de preenchimento, não períodos do catálogo.
3. **56 códigos de transmissão truncados** com `...` (ex.: `W6040 / AF13 / 4L30-E...`).
4. Montadora `Reunault` (7 registros), separada de Renault; `Citröen` e `Mercedes-Benz`/`Mercedes Benz` grafados de forma diferente entre módulos.

### Revisão (`catalogo.csv`)

1. 13 linhas duplicadas exatas.
2. 8 valores soltos na coluna extra (`12`, `6`), já documentados como não sendo cilindrada.
3. 10 registros sem período (já tratados como “Ano não informado”).

## 6. Repositório e segurança

- Nenhum segredo, token ou cookie encontrado nos arquivos versionados.
- `app.py.backup` e `erro_streamlit.log` estão versionados sem utilidade.
- Existem dois ambientes virtuais (`venv/` 447 MB e `.venv/` 458 MB); ambos estão no `.gitignore`.
- `.git` tem 42 MB, quase todo dos PDFs.
- Todas as requisições externas existentes são manuais e offline (importador lê JSON salvo).

## 7. Gargalos

- Cada módulo filtra o DataFrame inteiro a cada interação; com os volumes atuais (< 3 mil linhas) o desempenho é adequado. Um aumento de 10× ainda cabe em memória, mas um formato desnormalizado em CSV fica difícil de atualizar incrementalmente e de rastrear.
- A identidade de uma aplicação é a linha inteira: o complemento de cilindrada depende de **todos** os campos coincidirem, então qualquer correção de dado invalida a associação.

## 8. Reaproveitamento e refatoração

| Componente | Decisão |
|---|---|
| Interface Streamlit, CSS, fluxo de seleção | Preservar; ajustes pontuais nos cards de resultado (Dyna + Bosch, origem/data) |
| `catalogos.py` (anos, filtros, leitura) | Preservar; passa a ler da base local nova além dos CSVs |
| CSVs atuais | Preservar como base inicial, histórico e contingência; nunca sobrescrever |
| `importar_cilindradas.py` | Modelo para os adaptadores (captura offline → validação → arquivo local) |
| Armazenamento | Evoluir: o requisito de rastreabilidade, área temporária, histórico e idempotência pede um banco local. **SQLite** (biblioteca padrão do Python, arquivo único, sem servidor, sem custo) é a opção coerente com a hospedagem local |

## 9. Próximas etapas

2. Instalar e validar o Reverse API Engineer (pendente de decisão — ver relatório da sessão).
3. Investigar os catálogos Wega, Tecfil, Dyna e Bosch.
4. Provas de conceito, antes de qualquer alteração em código ou dados.
