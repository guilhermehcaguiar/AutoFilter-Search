# 🔧 Sistema de Filtros Automotivos

Sistema de consulta de filtros e palhetas automotivas para uso interno em oficina mecânica e loja de autopeças. Desenvolvido com Python e Streamlit, roda localmente no notebook do balcão. As consultas funcionam **sem internet**: os catálogos digitais dos fabricantes são sincronizados periodicamente para uma base local.

---

## 📋 Funcionalidades

- **Menu Multi-Módulos**: Navegação centralizada entre diferentes catálogos de peças.
- **Módulo Revisão Básica**: Filtros de **Ar, Óleo, Combustível e Cabine** — Wega como fonte principal, com a referência cruzada Tecfil.
- **Módulo Câmbio**: Filtros de transmissão automática Wega, código da transmissão e referência Tecfil quando confirmada.
- **Módulo Palhetas**: Opções **Dyna** (fonte principal) e **Bosch** (complementar) lado a lado, por posição (motorista, passageiro, traseira, kits), com medida, linha, encaixe, adaptador e observações.
- **Busca Encadeada**: **Montadora → Modelo → Ano → (Cilindrada) → Versão/Geração**.
- **Origem dos dados**: cada resultado informa a fonte e a data da última verificação.
- **Atualização dos catálogos**: sincronização automática conforme o intervalo configurado, ou manual pela tela inicial.
- **Tratamento de Dados**:
  - Converte anos de 2 dígitos automaticamente (ex: `95` → `1995`); anos truncados ou invertidos não são presumidos.
  - Identifica aplicações sem "ano de fim" como vigentes até o ano atual.
  - Oculta o menu padrão do Streamlit para manter o visual limpo.

---

## 🌐 Fontes de dados

| Categoria | Fonte principal | Fonte complementar |
|---|---|---|
| Filtros de revisão | Wega (catálogo online) | Tecfil (catálogo online) |
| Filtros de câmbio | Wega (catálogo online) | Tecfil (catálogo online) |
| Palhetas | Dyna (catálogo PDF oficial 2025 + site) | Bosch (localizador oficial, mercado Brasil) |

Fluxo: **catálogos digitais → adaptadores → área temporária → validação → base local (SQLite) → consulta**. A interface nunca consulta os sites dos fabricantes; se a base local não existir, usa os CSVs extraídos dos PDFs (`data/*.csv`), que continuam preservados como base histórica e contingência.

Regras de qualidade:

- Uma equivalência Wega × Tecfil só aparece quando declarada pelo catálogo Wega ou pelo catálogo Tecfil. A interface diferencia **equivalência confirmada**, **sem equivalência confirmada** e **ainda não verificada**.
- Dyna e Bosch são exibidas lado a lado e nunca tratadas como equivalentes, mesmo com medidas iguais.
- Registros que deixam de aparecer numa fonte não são apagados: recebem a data de ausência e continuam consultáveis.
- Aplicações antigas sem correspondência nos catálogos atuais continuam disponíveis, marcadas como “base histórica”. Linhas com erro comprovado de extração (por exemplo, modelos Porsche listados sob Renault) ficam preservadas na base, mas ocultas na consulta e registradas como divergência.
- O código da transmissão (ex.: `01M / AG4`) não existe no catálogo online da Wega; vem do PDF Wega de câmbio 2023–2024 quando o filtro e o modelo coincidem, e a origem é indicada.

Detalhes técnicos de cada integração: [docs/integracoes](docs/integracoes/README.md). Comparação entre a base antiga e a nova: [docs/relatorio-migracao.md](docs/relatorio-migracao.md).

---

## 📁 Estrutura do Projeto

```
AutoFilter-Search/
├── app.py                  # Interface Streamlit
├── estilo.py               # Sistema visual: paleta, tipografia e componentes (claro e escuro)
├── painel.py               # Painel de atualização dos catálogos
├── tela_palhetas.py        # Cartões de palhetas Dyna/Bosch, Tecfil e linha de fonte
├── base_local.py           # Acesso somente leitura à base local, com cache
├── catalogo_consulta.py    # Origem dos dados para a interface (base local ou CSV)
├── .streamlit/config.toml  # Tema claro/escuro e fonte Hanken Grotesk
├── catalogos.py            # Leitura e normalização dos CSVs (base histórica)
├── integracoes/
│   ├── http.py             # Cliente HTTP único: limite por site, timeout, retentativas, backoff
│   ├── banco.py            # SQLite: staging, promoção atômica, backups, histórico
│   ├── sincronizacao.py    # Motor: execução por fonte, checkpoint e retomada
│   ├── sincronizar.py      # Linha de comando
│   ├── wega.py / tecfil.py / dyna.py / dyna_pdf.py / bosch.py   # Adaptadores
│   ├── historico.py        # Migração dos CSVs e detecção de divergências
│   ├── consulta.py         # Monta os dados da interface a partir da base local
│   ├── normalizacao.py     # Códigos, períodos, montadoras e modelos
│   └── relatorio.py        # Relatório de comparação base antiga × nova
├── data/
│   ├── catalogo.csv, cambio.csv, palhetas.csv, conversao.csv, cilindradas.csv   # Base histórica
│   ├── aliases_montadoras.csv   # Nomes equivalentes de montadoras entre fontes (revisável)
│   ├── aliases_modelos.csv      # Grafias erradas de modelos entre catálogos de palhetas (revisável)
│   ├── sincronizacao.toml       # Frequência e limites por fonte
│   ├── catalogo.sqlite          # Base local sincronizada (gerada; fora do Git)
│   ├── backups/                 # Backups automáticos antes de cada atualização (gerados)
│   └── logs/                    # Logs das sincronizações (gerados)
├── docs/                   # Auditoria, integrações, relatório de migração e correções
├── tests/                  # Testes automatizados (fixtures com trechos reais dos catálogos)
├── requirements.txt
├── INICIAR.bat / INICIAR.sh
└── README.md
```

---

## ⚙️ Instalação

**1. Clone o repositório**
```bash
git clone https://github.com/guilhermehcaguiar/AutoFilter-Search
cd AutoFilter-Search
```

Requer Python **3.11 ou superior**. No Linux, use `./INICIAR.sh`; no Windows, abra `INICIAR.bat`. Os atalhos criam ou reparam o ambiente `.venv` quando necessário. A instalação das dependências precisa de internet; as consultas funcionam offline.

**2. Instale as dependências manualmente (opcional)**
```bash
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows:
# .venv\Scripts\activate
python -m pip install -r requirements.txt
```

**3. Rode o sistema**
```bash
python -m streamlit run app.py
```

O sistema abrirá automaticamente no navegador em `http://localhost:8501`.

---

## 🗂️ Formato do CSV

Os arquivos dentro da pasta `data/` (ou na raiz) devem usar `;` como separador. São aceitos UTF-8 (com ou sem BOM) e Windows-1252. Com cabeçalhos, as colunas podem estar em qualquer ordem. Exportações sem cabeçalhos usam a ordem das tabelas abaixo; colunas extras ao final são preservadas. No câmbio, a versão vem depois dos anos.

Anos podem ter dois ou quatro dígitos, inclusive datas como `12/06`. Um intervalo como `14 – 16` na coluna inicial é interpretado como 2014–2016 quando o fim estiver vazio. Com início informado, fim vazio significa o ano atual. Registros sem início confirmado aparecem na opção **Ano não informado**, sem presumir 1990 nem misturar a aplicação com anos conhecidos. Registros com períodos inválidos são ignorados na consulta e identificados nos avisos do módulo. Erros de estrutura do CSV são apresentados na interface. As correções dos dados e suas fontes estão em [Correções dos catálogos](docs/correcoes-dados.md).

Alterações nos CSVs são lidas na próxima interação com a aplicação. Quando uma seleção corresponde a várias aplicações de peças, todas são exibidas separadamente como “Aplicação possível”, mantendo a associação entre os códigos e os encaixes. Essas opções não confirmam configurações distintas do veículo: a interface orienta conferir o código do motor, o chassi ou a referência da peça instalada antes de escolher. Versões vazias aparecem como “Versão Única / Padrão”.

Após selecionar montadora, modelo e ano, o campo **Cilindrada do motor** aparece diretamente nos módulos Revisão ou Câmbio e filtra as versões e os resultados por valores como 1.6 ou 2.0 L. “Todas as cilindradas” mantém a consulta completa; “Não informada” consulta os registros sem esse dado. Trocar a cilindrada limpa a versão e a transmissão anteriores. Por exemplo: **Revisão → Audi → A3 → 2010 → 2.0 L**; **Revisão → Chevrolet/GM → Corsa → 2010** permite escolher entre 1.4 L e 1.6 L.

Em CSVs com cabeçalhos, a coluna opcional `Litragem_Motor` pode informar a cilindrada (`1.6`, `1,6`, `2.0` ou `1.6 / 1.8`). Sem essa coluna, são aproveitados valores explícitos na versão; na exportação sem cabeçalhos de câmbio, também é lida a primeira coluna extra. Valores como XJ 6/8/12, V6 ou 16V não são tratados como cilindrada.

Na revisão, `data/cilindradas.csv` complementa 1.776 registros com cilindradas obtidas do catálogo online oficial da Wega. A associação exige montadora, modelo, versão e período correspondentes, combustível compatível e uma única cilindrada encontrada. Casos ambíguos ficam sem atribuição automática. O complemento mantém o motor original, a URL da fonte e a data da consulta, e funciona offline. A aplicação só utiliza a associação se todos os campos originais da linha, incluindo os códigos das peças, continuarem iguais.

### 1. Revisão (catalogo.csv)
| Coluna | Descrição |
|---|---|
| `Nome_Montadora` | Fabricante (ex: Ford, Volkswagen) |
| `Nome_Modelo` | Modelo do veículo (ex: Gol, Fiesta) |
| `Classificacao_Modelo` | Versão/motor específico |
| `Ano_Inicio` | Ano inicial de vigência (2 ou 4 dígitos) |
| `Ano_Fim` | Ano final (vazio = vigente até hoje) |
| `Filtro_Ar` | Código do filtro de ar |
| `Filtro_Oleo` | Código do filtro de óleo |
| `Filtro_Combustivel` | Código do filtro de combustível |
| `Filtro_Cabine` | Código do filtro de cabine |

### 2. Palhetas (palhetas.csv)
| Coluna | Descrição |
|---|---|
| `Nome_Montadora` | Fabricante (ex: Ford, Volkswagen) |
| `Nome_Modelo` | Modelo do veículo (ex: Gol, Fiesta) |
| `Classificacao_Modelo` | Geração ou Carroçaria |
| `Ano_Inicio` | Ano inicial de vigência (2 ou 4 dígitos) |
| `Ano_Fim` | Ano final (vazio = vigente até hoje) |
| `Palheta_Motorista` | Código(s) lado do condutor |
| `Palheta_Passageiro` | Código(s) lado do passageiro |
| `Palheta_Traseira` | Código(s) vidro traseiro |
| `Tipo_Gancho` | Padrão do encaixe (ex: G, TL1, SL1) |

### 3. Câmbio (cambio.csv)
| Coluna | Descrição |
|---|---|
| `Nome_Montadora` | Fabricante | `Audi`, `BMW`, `Toyota` |
| `Nome_Modelo` | Modelo do veículo (ex: A3, Corolla, Golf) |
| `Ano_Inicio` | Ano inicial de vigência (2 ou 4 dígitos) |
| `Ano_Fim` | Ano final (vazio = vigente até hoje) |
| `Classificacao_Modelo` | Versão/motor específico |
| `Filtro_Cambio` | Códigos de referência técnica do filtro (ex: WOEC-003, WOEC-005) |
| `Codigo_Cambio` | Código oficial ou família da transmissão (ex: DSG, ZF 8HP)

### 4. Conversão (conversao.csv)
| Coluna | Descrição |
|---|---|
| `Tipo_Filtro` | Tipo de filtro (ex: Óleo, Combustível) |
| `Codigo_Wega` | Referência pela Wega (ex: WO120, FAP3286) |
| `Codigo_Tecfil` | Referência pela Tecfil (ex: PSL55, ARL8830) |



---

## 🔄 Sincronização dos catálogos

Com o ambiente ativado e internet disponível:

```bash
python -m integracoes.sincronizar --migrar-historico   # uma vez: importa os CSVs para a base local
python -m integracoes.sincronizar --todas              # atualização incremental de todas as fontes
python -m integracoes.sincronizar --fonte bosch        # uma fonte
python -m integracoes.sincronizar --todas --modo completa
python -m integracoes.sincronizar --vencidas           # só as fontes com intervalo vencido
python -m integracoes.sincronizar --status
python -m integracoes.sincronizar --cancelar wega          # cancela a execução em andamento ou pendente (não é retomada)
python -m integracoes.relatorio                        # atualiza docs/relatorio-migracao.md
```

Pela interface: tela inicial → **⚙️ Atualização dos catálogos** mostra cada fonte, a última atualização e a situação, e permite atualizar uma fonte ou todas em segundo plano. Com `automatica = true` em `data/sincronizacao.toml`, as fontes com intervalo vencido são atualizadas ao abrir o sistema.

Como funciona:

- **Incremental**: a lista de veículos é comparada a cada execução; veículos novos são sempre coletados e os já conhecidos são revisados em lotes rotativos (`lote_renovacao`), de modo que a base inteira é revista ao longo de algumas semanas. A primeira sincronização da Wega leva cerca de 2 horas (uma página por veículo, a 1 requisição por segundo). O detalhe de produto da Wega (especificações e códigos OEM) demora cerca de 9 s por código no servidor, por isso é coletado em lotes de `max_produtos_por_execucao` a cada atualização; a equivalência Tecfil exibida não depende dele, pois vem também da própria Tecfil.
- **Escopo de linha leve**: `categorias` em cada fonte limita a coleta aos veículos atendidos (Wega: Passeio, SUVs / Pick-Ups / Jipes e Utilitários / VUCs; Dyna e Bosch: automóveis). Caminhões, ônibus, máquinas e motos ficam fora; registros já importados dessas categorias são marcados como ausentes, nunca apagados.
- **Retomada**: uma sincronização interrompida continua do último ponto salvo na próxima execução.
- **Validação**: os dados ficam numa área temporária e só são publicados se passarem nas validações. Uma queda brusca de volume (abaixo de `minimo_relativo`) rejeita a importação e mantém os dados anteriores.
- **Isolamento**: a falha de uma fonte não afeta as demais nem os dados já publicados.
- **Backup e reversão**: antes de cada publicação é feito um backup em `data/backups/` (os 10 mais recentes). Para reverter: `python -m integracoes.sincronizar --restaurar data/backups/<arquivo>.sqlite`.
- **Histórico**: cada execução fica registrada (tabela `execucoes`), com contagens de novos, alterados, inalterados e ausentes, avisos e erros; os logs ficam em `data/logs/`.
- O catálogo PDF da Dyna é lido com `pdftotext` (pacote **poppler-utils**; no Windows, instale o Poppler e coloque `pdftotext` no PATH). Sem ele, a atualização automática pula essa fonte e mantém as palhetas Dyna da base atual; as demais fontes continuam sendo atualizadas.
- **Referências, sem medidas de filtro**: a oficina usa só as referências, então as medidas dos filtros (altura, rosca) não são coletadas (`especificacoes = false`). As medidas das palhetas (mm/pol.) continuam.
- **Palhetas Dyna**: o catálogo PDF 2025 é a referência. Para modelos que ele cobre, o site da Dyna só complementa com códigos que o PDF também indica.

### Levar a base para outra máquina (ex.: notebook Windows da oficina)

A base `data/catalogo.sqlite` não vai para o Git. Na máquina que sincroniza:

```bash
python -m integracoes.sincronizar --exportar catalogo-para-notebook.sqlite
```

Copie o arquivo para a pasta do sistema no notebook e, com o sistema fechado, rode no Prompt de Comando, dentro da pasta:

```bat
.venv\Scripts\python.exe -m integracoes.sincronizar --restaurar catalogo-para-notebook.sqlite
```

A importação confere se o arquivo é uma base do catálogo íntegra antes de substituir a atual (que vira um backup em `data/backups/`). Depois disso, o notebook pode continuar se atualizando sozinho pela internet (Wega, Tecfil, Dyna site e Bosch); o PDF da Dyna só é relido onde houver `pdftotext`.

O sincronizador se identifica como `AutoFilter-Search-sync/1.0` e respeita um limite de requisições por site. Não usa login, não contorna CAPTCHA nem bloqueios e não usa a busca por placa da Tecfil.

---

## 🛠️ Tecnologias

- [Python 3](https://www.python.org/)
- [Streamlit](https://streamlit.io/)
- [Pandas](https://pandas.pydata.org/)
- [Requests](https://requests.readthedocs.io/) (sincronização) e SQLite (biblioteca padrão do Python)

## Verificação

Com o ambiente virtual ativado:

```bash
python -m unittest discover -s tests -v
python -m pip check
```

Os testes cobrem leitura dos catálogos, datas, conversões e os fluxos de consulta, troca de seleção, limpeza e resultados alternativos dos módulos Streamlit, além da camada de integração: interpretação de respostas reais de cada fabricante (`tests/fixtures`), retentativas e limite de requisições, promoção idempotente, rejeição de importações suspeitas, marcação de ausências sem exclusão, retomada após falha, migração da base histórica e a exibição de palhetas Dyna e Bosch para o mesmo veículo. Nenhum teste acessa a internet.

---

## 🚀 Atalho para a Oficina (Windows)

Para facilitar o uso no dia a dia, o projeto inclui um arquivo `.bat` que permite criar o ambiente, instalar as bibliotecas e abrir o sistema com apenas dois cliques, sem precisar abrir o terminal manualmente.

1. Localize o arquivo `INICIAR.bat` na pasta raiz.
2. (Opcional) Clique com o botão direito e selecione **Enviar para > Área de trabalho (criar atalho)**.
3. Basta clicar no ícone para o sistema ativar o ambiente virtual e abrir o navegador automaticamente.

---

## 👨‍💻 Autor

Desenvolvido por Guilherme Aguiar
