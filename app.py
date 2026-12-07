import streamlit as st
import pandas as pd
from contextlib import nullcontext
from html import escape
from pathlib import Path
from catalogo_consulta import consultar_catalogo, consultar_conversoes_tecfil
from catalogos import (
    filtrar_por_ano, filtrar_por_litragem,
    ANO_NAO_INFORMADO, LITRAGEM_NAO_INFORMADA, TODAS_LITRAGENS,
)
import estilo
import painel
from tela_palhetas import (
    AVISO_OPCOES_PALHETAS, DICA_HISTORICO, ESTILO_PALHETAS, NOTA_PALHETAS,
    aviso_fonte, html_tecfil, mostrar_fonte, mostrar_palhetas, mostrar_titulo_palhetas, texto_md,
)

PASTA_APP = Path(__file__).parent

# ─── CONFIG ───────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Sistema Atend-Car",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ─── ESTILOS ──────────────────────────────────────────────────────────────────
estilo.aplicar()


# ─── FUNÇÕES UTILITÁRIAS ──────────────────────────────────────────────────────
def gerar_anos(row):
    if not row["Periodo_Informado"]:
        return []
    return range(int(row["Ano_Inicio_Int"]), int(row["Ano_Fim_Int"]) + 1)

# ─── NAVEGAÇÃO E ESTADO ────────────────────────────────────────────────────────
if "pagina" not in st.session_state: st.session_state.pagina = "home"
if "step" not in st.session_state: st.session_state.step = 1

CAMPOS = ["montadora", "modelo", "ano", "classificacao", "transmissao"]
WIDGETS = ["sel_montadora", "sel_modelo", "sel_ano", "sel_versao", "sel_transmissao"]
DICA_BUSCA = "Digite para buscar."
DICA_ANO = "“Ano não informado” reúne peças cujo catálogo não indica o ano do veículo."


# Primeira opção de cada caixa. Ao limpar, a caixa recebe esse valor em vez de ter a chave apagada:
# com a chave apagada, o navegador continua exibindo a última escolha quando as opções não mudam.
OPCAO_INICIAL = {"sel_montadora": "— Selecione —", "sel_modelo": "— Selecione —", "sel_ano": "— Selecione —",
                 "sel_versao": "— Selecione —", "sel_transmissao": "— Qual a transmissão do veículo? —"}


def limpar_dependentes(nivel, limpar_litragem=True):
    # Executado como callback, antes da criação dos widgets na próxima renderização.
    for chave in CAMPOS[nivel:] + ["sel_trans_auto"]:
        st.session_state.pop(chave, None)
    for chave in WIDGETS[nivel:]:
        st.session_state[chave] = OPCAO_INICIAL[chave]
    if nivel <= 3 and limpar_litragem:
        st.session_state.pop("sel_litragem", None)
    st.session_state.step = nivel + 1


def reset():
    limpar_dependentes(0)
    st.session_state.pop("mostrar_litragem", None)


def ir_para(pagina):
    reset()
    st.session_state.pagina = pagina

# ─── CABEÇALHO ──────────────────────────────────────────────────────────────
st.markdown(
    f'<div class="barra"><div class="barra-logo" role="img" aria-label="Atend-Car">{estilo.logotipo()}</div>'
    '<span class="barra-sep" aria-hidden="true"></span><span class="kicker">Catálogo do balcão</span>'
    '</div>', unsafe_allow_html=True)


# ==============================================================================
# TELA INICIAL (MENU)
# ==============================================================================
if st.session_state.pagina == "home":
    st.markdown(estilo.glifo_a() + '<span class="kicker">Filtros · Câmbio · Palhetas</span>'
                '<h1 class="inicio-titulo">Qual <em>peça</em> o carro precisa?</h1>'
                '<p class="inicio-sub">Escolha a consulta e informe montadora, modelo, ano e versão.</p>',
                unsafe_allow_html=True)

    modulos = [
        ("mod_filtros", "Filtros", "Filtros de revisão", "Ar, óleo, combustível e cabine, com a equivalência Tecfil.",
         "Consultar filtros", "btn_rev", "filtros"),
        ("mod_palhetas", "Limpador", "Palhetas", "Motorista, passageiro e traseira, com medida e encaixe.",
         "Consultar palhetas", "btn_palh", "palhetas"),
        ("mod_cambio", "Transmissão", "Filtros de câmbio", "Câmbio automático e CVT, com o código da transmissão.",
         "Consultar câmbio", "btn_cam", "cambio"),
    ]
    for chave, codigo, titulo, descricao, botao, chave_botao, pagina in modulos:
        with st.container(key=chave):
            st.markdown(f'<div class="idx"><span class="idx-cod">{codigo}</span>'
                        f'<div><div class="idx-titulo">{titulo}</div><div class="idx-desc">{descricao}</div></div>'
                        '<span class="idx-seta" aria-hidden="true">→</span></div>',
                        unsafe_allow_html=True)
            st.button(botao, width="stretch", key=chave_botao, on_click=ir_para, args=(pagina,))

    st.markdown('<div style="height:1.6rem"></div>', unsafe_allow_html=True)
    painel.sincronizacao_automatica()
    painel.painel_atualizacao()

# ==============================================================================
# TELAS DE CONSULTA
# ==============================================================================
elif st.session_state.pagina in ["filtros", "palhetas", "cambio"]:

    is_cambio = st.session_state.pagina == "cambio"

    if st.session_state.pagina == "filtros":
        modulo = "revisao"
        titulo_pagina = "Filtros de revisão"
        label_resultado = "Peças para este veículo"
        passo_final = 5
    elif st.session_state.pagina == "palhetas":
        modulo = "palhetas"
        titulo_pagina = "Palhetas"
        label_resultado = "Peças para este veículo"
        passo_final = 5
    else:
        modulo = "cambio"
        titulo_pagina = "Filtros de câmbio"
        label_resultado = "Filtros para este câmbio"
        passo_final = 6

    tecfil = consultar_conversoes_tecfil(modulo, PASTA_APP)
    if tecfil.aviso:
        st.warning(f"{texto_md(tecfil.aviso)} Use Atualizar todas no menu inicial.")

    st.button("← Início", key="voltar_cons", on_click=ir_para, args=("home",))
    st.markdown(f'<p class="pg-kicker"><span class="kicker">Consulta</span></p><h2 class="pg-titulo">{titulo_pagina}</h2>',
                unsafe_allow_html=True)
    if modulo == "palhetas":
        st.caption(NOTA_PALHETAS)

    catalogo = consultar_catalogo(modulo, PASTA_APP)
    if catalogo.erro:
        st.error(f"{texto_md(catalogo.erro)} Use Atualizar todas no menu inicial.")
        st.stop()
    df = catalogo.dados
    avisos = catalogo.avisos
    if avisos:
        with st.expander(f"{len(avisos)} avisos sobre os dados do catálogo"):
            for aviso in avisos:
                st.write(texto_md(aviso))

    if is_cambio:
        etapas = ["Montadora", "Modelo", "Ano", "Versão", "Transmissão", label_resultado]
    else:
        etapas = ["Montadora", "Modelo", "Ano", "Versão", label_resultado]

    def step_class(i):
        s = st.session_state.step
        if i + 1 < s:  return "done"
        if i + 1 == s: return "active"
        return "todo"

    barra_etapas = st.empty()

    col_sel, col_res = st.columns([1, 1.4], gap="large")

    with col_sel:
        st.caption("Digite para buscar nos campos abaixo.")
        st.button("Limpar filtros", type="secondary", key="limpar_filtros", on_click=reset)
        st.markdown('<div class="select-title"><span class="n">1</span> Montadora</div>', unsafe_allow_html=True)
        montadoras = sorted(df["Nome_Montadora"].dropna().unique().tolist())
        montadora_sel = st.selectbox("Montadora", ["— Selecione —"] + montadoras, label_visibility="collapsed", help=DICA_BUSCA, key="sel_montadora", on_change=limpar_dependentes, args=(1,))

        if montadora_sel != "— Selecione —":
            st.session_state.montadora = montadora_sel
            if st.session_state.step < 2: st.session_state.step = 2
        else: st.session_state.step = 1

        st.markdown('<hr class="orange-divider">', unsafe_allow_html=True)

        st.markdown('<div class="select-title"><span class="n">2</span> Modelo</div>', unsafe_allow_html=True)
        if st.session_state.step >= 2:
            df_m = df[df["Nome_Montadora"] == st.session_state.montadora]
            modelos = sorted(df_m["Nome_Modelo"].dropna().unique().tolist())
            modelo_sel = st.selectbox("Modelo", ["— Selecione —"] + modelos, label_visibility="collapsed", help=DICA_BUSCA, key="sel_modelo", on_change=limpar_dependentes, args=(2,))
            if modelo_sel != "— Selecione —":
                st.session_state.modelo = modelo_sel
                if st.session_state.step < 3: st.session_state.step = 3
            elif st.session_state.step > 2:
                st.session_state.step = 2
                for k in ["modelo","ano","classificacao", "transmissao"]: st.session_state.pop(k, None)
        else:
            st.selectbox("Modelo", ["— Selecione primeiro a montadora —"], disabled=True, label_visibility="collapsed")

        st.markdown('<hr class="orange-divider">', unsafe_allow_html=True)

        st.markdown('<div class="select-title"><span class="n">3</span> Ano</div>', unsafe_allow_html=True)
        if st.session_state.step >= 3:
            df_mod = df_m[df_m["Nome_Modelo"] == st.session_state.modelo]
            anos_set = set()
            for _, row in df_mod.iterrows(): anos_set.update(gerar_anos(row))
            anos_disp = sorted(anos_set, reverse=True)

            opcoes_anos = [str(a) for a in anos_disp]
            if (~df_mod["Periodo_Informado"]).any():
                opcoes_anos.append(ANO_NAO_INFORMADO)
                st.caption(DICA_ANO)
            ano_sel = st.selectbox("Ano", ["— Selecione —"] + opcoes_anos, label_visibility="collapsed", help=DICA_BUSCA, key="sel_ano", on_change=limpar_dependentes, args=(3,))
            if ano_sel != "— Selecione —":
                st.session_state.ano = ano_sel if ano_sel == ANO_NAO_INFORMADO else int(ano_sel)
                if st.session_state.step < 4: st.session_state.step = 4
            elif st.session_state.step > 3:
                st.session_state.step = 3
                for k in ["ano","classificacao", "transmissao"]: st.session_state.pop(k, None)
        else:
            st.selectbox("Ano", ["— Selecione primeiro o modelo —"], disabled=True, label_visibility="collapsed")

        st.markdown('<hr class="orange-divider">', unsafe_allow_html=True)

        if st.session_state.step >= 4:
            df_ano = filtrar_por_ano(df_mod, st.session_state.ano)

        if st.session_state.pagina != "palhetas":
            if st.session_state.step >= 4:
                litragens = sorted({v for valores in df_ano["Litragens_Motor"] for v in valores}, key=float)
                sem_litragem = df_ano["Litragens_Motor"].apply(lambda valores: not valores).any()
                opcoes = [TODAS_LITRAGENS] + litragens if litragens else []
                if sem_litragem:
                    opcoes.append(LITRAGEM_NAO_INFORMADA)
                litragem = st.selectbox("Cilindrada do motor", opcoes, key="sel_litragem",
                                       help=DICA_BUSCA,
                                       disabled=not litragens,
                                       format_func=lambda valor: f"{valor} L" if valor in litragens else valor,
                                       on_change=limpar_dependentes, args=(3, False))
                if not litragens:
                    st.caption("Cilindrada ainda não cadastrada para esta aplicação.")
                df_ano = filtrar_por_litragem(df_ano, litragem)
            else:
                st.selectbox("Cilindrada do motor", ["Selecione primeiro o ano"],
                             disabled=True, key="sel_litragem")
            st.markdown('<hr class="orange-divider">', unsafe_allow_html=True)

        st.markdown('<div class="select-title"><span class="n">4</span> Versão / Especificação</div>', unsafe_allow_html=True)
        if st.session_state.step >= 4:
            versoes = sorted(df_ano["Classificacao_Modelo"].replace("", "Versão Única / Padrão").unique().tolist())

            if any(v == "Base histórica" or v.endswith(" (base histórica)") for v in versoes):
                st.caption(DICA_HISTORICO)
            versao_sel = st.selectbox("Versão", ["— Selecione —"] + versoes, label_visibility="collapsed", help=DICA_BUSCA, key="sel_versao", on_change=limpar_dependentes, args=(4,))
            if versao_sel != "— Selecione —":
                st.session_state.classificacao = versao_sel if versao_sel != "Versão Única / Padrão" else ""
                st.session_state.step = 5
            elif st.session_state.step > 4:
                st.session_state.step = 4
                for k in ["classificacao", "transmissao"]: st.session_state.pop(k, None)
        else:
            st.selectbox("Versão", ["— Selecione primeiro o ano —"], disabled=True, label_visibility="collapsed")

        # ─── CAMPO EXCLUSIVO DE CÂMBIO ───
        if is_cambio:
            st.markdown('<hr class="orange-divider">', unsafe_allow_html=True)
            st.markdown('<div class="select-title"><span class="n">5</span> Modelo da Transmissão</div>', unsafe_allow_html=True)
            if st.session_state.step >= 5:
                filtro_class = df_ano["Classificacao_Modelo"].replace("nan","").fillna("") == st.session_state.classificacao
                if st.session_state.classificacao == "":
                    filtro_class = df_ano["Classificacao_Modelo"].isna() | (df_ano["Classificacao_Modelo"] == "") | (df_ano["Classificacao_Modelo"] == "nan")

                df_trans = df_ano[filtro_class]
                transmissoes = sorted(df_trans["Codigo_Cambio"].replace("", "Não informado no catálogo").unique().tolist())

                # Se só houver 1 transmissão disponível, seleciona-a automaticamente
                if len(transmissoes) == 1:
                    st.session_state.transmissao = "" if transmissoes[0] == "Não informado no catálogo" else transmissoes[0]
                    st.session_state.step = 6
                    st.selectbox("Transmissão", transmissoes, disabled=True, label_visibility="collapsed", key="sel_trans_auto")
                else:
                    trans_sel = st.selectbox("Transmissão", ["— Qual a transmissão do veículo? —"] + transmissoes, label_visibility="collapsed", help=DICA_BUSCA, key="sel_transmissao")
                    if trans_sel != "— Qual a transmissão do veículo? —":
                        st.session_state.transmissao = "" if trans_sel == "Não informado no catálogo" else trans_sel
                        st.session_state.step = 6
                    elif st.session_state.step > 5:
                        st.session_state.step = 5
                        st.session_state.pop("transmissao", None)
            else:
                st.selectbox("Transmissão", ["— Selecione primeiro a versão —"], disabled=True, label_visibility="collapsed")

    html_steps = '<div class="steps-bar">'
    for i, label in enumerate(etapas):
        cls = step_class(i)
        num_icon = "✓" if cls == "done" or (st.session_state.step == passo_final and i == passo_final - 1) else str(i + 1)
        html_steps += f'<div class="step-item"><div class="step-num {cls}">{num_icon}</div><span class="step-label {cls}">{label}</span></div>'
        if i < len(etapas) - 1:
            html_steps += '<span class="step-arrow">›</span>'
    barra_etapas.markdown(html_steps + "</div>", unsafe_allow_html=True)

    with col_res:
        if is_cambio:
            st.markdown(f'<div class="select-title"><span class="n">6</span> {label_resultado}</div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="select-title"><span class="n">5</span> {label_resultado}</div>', unsafe_allow_html=True)

        if st.session_state.get("ano") == ANO_NAO_INFORMADO:
            st.caption("Resultado sem filtro de ano: confira o ano do veículo")

        if st.session_state.step < passo_final:
            passos_nomes = {1:"a montadora", 2:"o modelo", 3:"o ano", 4:"a versão", 5:"a transmissão"}
            prox = passos_nomes.get(st.session_state.step, "os dados")
            st.markdown(f"""
            <div class="no-result">
                Complete a seleção à esquerda.<br>
                <strong>Próximo passo:</strong> escolha {prox}.
            </div>
            """, unsafe_allow_html=True)
        else:
            filtro_class = df_ano["Classificacao_Modelo"] == st.session_state.classificacao
            df_res = df_ano[filtro_class]
            if is_cambio:
                df_res = df_res[df_res["Codigo_Cambio"] == st.session_state.transmissao]

            st.html(f"""
            <div class="summary-bar">
                <div class="summary-item">
                    <span class="summary-key">Montadora</span>
                    <span class="summary-val">{escape(st.session_state.montadora)}</span>
                </div>
                <div class="summary-item">
                    <span class="summary-key">Veículo</span>
                    <span class="summary-val">{escape(st.session_state.modelo)} · {escape(str(st.session_state.ano))}</span>
                </div>
            </div>
            """)

            if df_res.empty:
                st.info("Nenhuma peça para esta seleção. Confira os dados do veículo ou use Limpar filtros.")
            elif st.session_state.pagina == "palhetas" and mostrar_palhetas(catalogo, df_res):
                pass
            else:
                colunas_pecas = {
                    "filtros": ["Filtro_Ar", "Filtro_Oleo", "Filtro_Combustivel", "Filtro_Cabine"],
                    "palhetas": ["Palheta_Motorista", "Palheta_Passageiro", "Palheta_Traseira", "Tipo_Gancho"],
                    "cambio": ["Filtro_Cambio", "Codigo_Cambio"],
                }[st.session_state.pagina]
                aplicacoes = df_res.drop_duplicates(subset=colunas_pecas + ["Litragens_Motor"])
                fontes = aplicacoes["Fonte"].unique().tolist() if "Fonte" in aplicacoes else []
                if modulo == "revisao" and fontes:
                    fontes.append("tecfil")
                aviso_fonte(catalogo, fontes)
                if modulo == "palhetas":
                    if len(aplicacoes) > 1:
                        st.info(AVISO_OPCOES_PALHETAS)
                    st.info("Catálogo Bosch ainda não sincronizado nesta máquina. Use Atualizar todas no menu inicial.")
                    st.html(ESTILO_PALHETAS)
                    st.html('<h3 class="pal-fabricante">Dyna</h3>')
                elif len(aplicacoes) > 1:
                    st.info(
                        f"{len(aplicacoes)} aplicações possíveis para esta seleção. "
                        "Essas opções não confirmam configurações distintas do veículo. "
                        "Antes de escolher, confira o código do motor, o chassi ou a referência da peça instalada."
                    )

                def card(icone, tipo, codigo, *, mostrar_tecfil=False):
                    codigo_limpo = str(codigo).replace('\xa0', '').strip().upper()
                    selo = '<span class="pal-badge">DYNA</span>' if modulo == "palhetas" else ""
                    if pd.isna(codigo) or codigo_limpo in ["", "NAN", "NONE"]:
                        return f'<div class="filter-card empty">{selo}<div class="filter-type">{tipo}</div><div class="filter-code empty">Não consta no catálogo</div></div>'

                    tamanho = ""
                    if modulo != "revisao":
                        if len(str(codigo)) > 20: fonte = "1.05rem"
                        elif len(str(codigo)) > 12: fonte = "1.3rem"
                        else: fonte = "1.85rem"
                        tamanho = f' style="font-size:{fonte};"'

                    html_tec = html_tecfil(codigo, tecfil) if modulo == "revisao" or mostrar_tecfil else ""
                    return (f'<div class="filter-card">{selo}'
                            f'<div class="filter-type">{tipo}</div>'
                            f'<div class="filter-code"{tamanho}>{escape(str(codigo).strip())}</div>{html_tec}</div>')

                estilo_cards = '<div class="result-grid">'

                area = nullcontext()
                for numero, (_, row) in enumerate(aplicacoes.iterrows(), 1):
                    if modulo == "palhetas" and numero == 4:
                        area = st.expander(f"Mais opções Dyna ({len(aplicacoes) - 3})")
                    with area:
                        if modulo == "palhetas":
                            modelo = " · ".join(v for v in (row["Nome_Modelo"], row["Classificacao_Modelo"]) if v)
                            periodo = "–".join(dict.fromkeys(v for v in (row["Ano_Inicio"], row["Ano_Fim"]) if v))
                            mostrar_titulo_palhetas(modelo, periodo, numero, len(aplicacoes))
                        elif len(aplicacoes) > 1:
                            st.caption(f"Aplicação possível {numero}")
                        if row["Litragens_Motor"]:
                            medidas_motor = [v if v.replace(".", "", 1).isdecimal() else texto_md(v)
                                             for v in row["Litragens_Motor"]]
                            st.caption("Motor: " + " / ".join(medidas_motor) + " L")
                        fonte = catalogo.fonte_aplicacao(row)
                        if fonte:
                            mostrar_fonte(fonte.rotulo, fonte.atualizado_em, fonte.origem_transmissao)
                        else:
                            rotulo = "catálogo antigo Dyna" if modulo == "palhetas" else "catálogo antigo Wega"
                            mostrar_fonte(rotulo)
                        html_cards = estilo_cards
                        if st.session_state.pagina == "filtros":
                            html_cards += card("", "Filtro de ar", row.get("Filtro_Ar"))
                            html_cards += card("", "Filtro de óleo", row.get("Filtro_Oleo"))
                            html_cards += card("", "Filtro de combustível", row.get("Filtro_Combustivel"))
                            html_cards += card("", "Filtro de cabine", row.get("Filtro_Cabine"))
                        elif st.session_state.pagina == "palhetas":
                            html_cards += card("", "Motorista", row.get("Palheta_Motorista"))
                            html_cards += card("", "Passageiro", row.get("Palheta_Passageiro"))
                            html_cards += card("", "Traseira", row.get("Palheta_Traseira"))
                            html_cards += card("", "Tipo de encaixe", row.get("Tipo_Gancho"))
                        else:
                            html_cards += card("", "Filtro do câmbio", row.get("Filtro_Cambio"), mostrar_tecfil=True)
                            html_cards += card("", "Transmissão", row.get("Codigo_Cambio"))
                        st.html(html_cards + "</div>")

                versao_texto = st.session_state.classificacao if st.session_state.classificacao else "Versão padrão"
                if st.session_state.pagina != "palhetas":
                    litragem = st.session_state.get("sel_litragem", TODAS_LITRAGENS)
                    if litragem != TODAS_LITRAGENS:
                        versao_texto += f" | Cilindrada: {litragem}" + (" L" if litragem != LITRAGEM_NAO_INFORMADA else "")
                if is_cambio:
                    versao_texto += f" | Câmbio: {st.session_state.transmissao}"

                st.html(f"""
                <div style="margin-top:.8rem;padding:.9rem 1.1rem;border:1px solid var(--line);border-radius:var(--r-lg);
                            font-size:.9rem;color:var(--muted);">
                    <span style="font-size:.8rem;">Observações / Aplicação:</span><br>
                    <span style="color:var(--ink);font-weight:500;">{escape(versao_texto)}</span>
                </div>
                """)
