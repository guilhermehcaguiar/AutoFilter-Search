# Relatório de migração e comparação

Gerado em 07/12/2026 08:44 a partir da base local. As contagens comparam registros normalizados (montadora e modelo sem acentos/caixa; códigos sem hífens e espaços).

| Fonte | Última sincronização concluída |
|---|---|
| bosch | 2026-12-06T21:16:55 |
| dyna | 2026-12-06T21:20:27 |
| dyna_pdf | 2026-12-06T21:16:58 |
| historico | 2026-12-06T17:07:14 |
| tecfil | 2026-12-06T22:26:53 |
| wega | 2026-12-06T22:23:16 |

### Filtros de revisão

| Indicador | Base histórica | Catálogo online Wega |
|---|---:|---:|
| Modelos (montadora + modelo) | 750 | 1124 |
| Códigos de produto distintos | 1293 | 1847 |
| Pares modelo × código | 4388 | 7483 |

- Modelos em ambas: **606**; só no catálogo online (novos): **518**; só na base histórica: **144** (continuam consultáveis, marcados como base histórica).
- Códigos só na base histórica: **11**; códigos novos no catálogo online: **565**.
- Pares modelo × código confirmados pelas duas fontes: **3618**; divergentes ou ausentes online: **770**.

Amostra de modelos só na base histórica (nomes normalizados): audi rs q3, bmw 330e m, bmw serie 1, bmw x6 35i, chevrolet gm a 10, chevrolet gm a 20, chevrolet gm gmc 3 500, chrysler 300 c, chrysler le baron, fiat mobi, honda crv, honda hrv, honda wrv, hyundai excell, infiniti fx 35, infiniti fx 45, infiniti fx 50, infiniti g 35, infiniti g 37, jaguar epace, jaguar fpace, jaguar xfrs, jaguar xtype, lexus es 300, lexus es 330.

### Filtros de câmbio automático

| Indicador | Base histórica | Catálogo online Wega |
|---|---:|---:|
| Modelos (montadora + modelo) | 260 | 318 |
| Códigos de produto distintos | 132 | 148 |
| Pares modelo × código | 717 | 641 |

- Modelos em ambas: **199**; só no catálogo online (novos): **119**; só na base histórica: **61** (continuam consultáveis, marcados como base histórica).
- Códigos só na base histórica: **7**; códigos novos no catálogo online: **23**.
- Pares modelo × código confirmados pelas duas fontes: **349**; divergentes ou ausentes online: **368**.

Amostra de modelos só na base histórica (nomes normalizados): audi r8 spyder, audi rs3, audi rs6, audi s6, bmw 323i 325i 328i 525i 528i, bmw e31 on, bmw serie7, bmw series 3 e 5 x3 x5, bmw x1 xdrive, bmw x5 3 0 todos, bmw x6 xdrive, chevrolet gm corsa classic, chevrolet gm omega australiano, citroen c3 picasso, citroen c4 picasso, citroen c6, dodge dakota pick up, dodge ram 1500, dodge ram 1500 e 2500 e 3500, dodge ram 2500, honda crv, kia mohave td, mercedes benz a190, mercedes benz a200, mercedes benz a250.

### Palhetas

| Fonte | Aplicações (posição × código) | Modelos base |
|---|---:|---:|
| Base histórica (PDF Dyna antigo) | 1882 | 670 |
| Dyna — catálogo PDF 2025 v11 | 2634 | — |
| Dyna — site (API REST) | 794 | — |
| Dyna (PDF + site) | 3428 | 683 |
| Bosch — catálogo online | 5858 | 981 |

- Modelos base da base histórica cobertos pela Dyna atual: **620** de 670; sem cobertura atual (mantidos como histórico): **50**.
- Modelos base novos na Dyna atual: **63**.
- Modelos base com opções Dyna **e** Bosch: **380**; só Bosch: **601**; só Dyna: **303**.
- Aplicações Dyna do PDF com medida (mm/pol.): **2591** de 2634.

### Referências cruzadas Wega × Tecfil

- Códigos Wega (filtros) na base: **2013**; consultados no catálogo Tecfil: **2013**; com equivalência Tecfil confirmada: **1100** (antes: 194 pela tabela manual).
- Pares confirmados pelas duas fontes oficiais (catálogo Tecfil e catálogo Wega): **300**.
- Pares da tabela manual antiga que nenhuma fonte oficial confirmou com o mesmo código: **151** (ex.: AKX1100, AKX1111, AKX1113, AKX1129F, AKX1372, AKX1397, AKX1399, AKX1446, AKX1456, AKX1500).

### Duplicidades e divergências

- Linhas idênticas da base histórica (13 duplicatas exatas no catálogo de revisão) são consolidadas em um único registro pela chave da aplicação; duplicatas restantes por chave: 0.
- Divergências abertas do tipo `dado_truncado`: **104** (ver tabela `divergencias`).
- Divergências abertas do tipo `montadora_divergente`: **43** (ver tabela `divergencias`).
- Aplicações de `bosch` que deixaram de aparecer na fonte (mantidas, marcadas): **600**.
- Aplicações de `dyna` que deixaram de aparecer na fonte (mantidas, marcadas): **241**.
- Aplicações de `dyna_pdf` que deixaram de aparecer na fonte (mantidas, marcadas): **75**.
