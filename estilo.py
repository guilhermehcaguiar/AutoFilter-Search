"""Identidade visual Atend-Car, a mesma do site da oficina e do sistema de contas a pagar.

Grafite #0E121A com grade técnica, superfícies #1A1D27, um acento só (verde #2ECC71), logotipo em
Sonic Extra Bold (em SVG, assets/atend-car-wordmark.svg), Archivo nos títulos e Geist nos textos.
As peças aparecem em cartões escuros da superfície da marca, com o verde marcando rótulos e a Tecfil.
"""

from functools import lru_cache
from pathlib import Path

import streamlit as st

PASTA = Path(__file__).parent
GLIFO_A = ("M41 0L34.60 14.50L55.80 14.50C57.50 14.50 58.50 15.40 58.50 16.70C58.50 17.20 58.40 17.50 "
           "58.30 17.90L47.80 51.50L33.60 51.50L54.10 24.50L34.40 24.50L0 66L63 66L79.40 9.70C79.70 8.70 "
           "79.80 7.70 79.80 6.70C79.80 2.60 77 0 72.40 0Z")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@100..125,500..800&family=Geist:wght@400..700&display=swap');
#MainMenu, header, footer { visibility: hidden; }

:root {
  --canvas: #0e121a; --surface: #1a1d27; --border: #262b38; --border-2: #343a4a; --border-hover: #4a5164;
  --ink: #f1f5f9; --ink-2: #c3ccd9; --ink-soft: #aab6c9; --muted: #8b96a8;
  --green: #2ecc71; --green-ink: #102218; --amber: #f5c375;
  --r: 10px; --r-lg: 14px; --ease: cubic-bezier(.2, .8, .2, 1);
  --display: 'Archivo', 'Arial Narrow', system-ui, sans-serif; --texto: 'Geist', 'Segoe UI', system-ui, sans-serif;
  /* nomes usados pelos módulos de tela */
  --bg: var(--canvas); --paper: var(--surface); --line: var(--border); --line-strong: var(--border-2);
  --bg-card: var(--surface); --text-title: var(--ink); --text-sub: var(--ink-soft); --text-amber: var(--amber);
  --text-brand: var(--green); --border-line: var(--border); --sombra: none; --fonte: var(--texto);
}

html, body, .stApp, .stApp button, .stApp input { font-family: var(--texto); }
.stApp { color: var(--ink);
  background:
    radial-gradient(ellipse 45% 55% at 92% 8%, #15392b 0%, transparent 70%),
    radial-gradient(ellipse 40% 45% at 0% 0%, #172a3c 0%, transparent 70%),
    var(--canvas);
  background-attachment: fixed; }
.block-container { padding-top: 1.4rem; max-width: 1240px; }
.filter-code, .pal-cod, 
/* Rótulo da marca: maiúsculas espaçadas com o traço verde */
.kicker { display: inline-flex; align-items: center; gap: 10px; font: 700 .72rem/1 var(--display); font-stretch: 112%;
  letter-spacing: .16em; text-transform: uppercase; color: var(--ink-soft); }
.kicker::before { content: ""; width: 18px; height: 2px; background: var(--green); }

/* Barra superior */
.barra { display: flex; align-items: center; gap: 1.4rem; min-height: 64px; padding-bottom: 1rem; margin-bottom: 2.2rem;
  border-bottom: 1px solid var(--border); position: relative; z-index: 1; }
.barra-logo { color: #fff; width: 172px; line-height: 0; }
.barra-logo svg { width: 100%; height: auto; display: block; }
.barra-sep { width: 1px; height: 26px; background: var(--border-2); }

/* Tela inicial */
.inicio-glifo { position: fixed; right: -4vw; top: 50%; height: 118vh; width: auto; transform: translateY(-46%);
  fill: none; stroke: var(--green); stroke-width: .14; stroke-linejoin: round; opacity: .16; pointer-events: none; z-index: 0; }
.inicio-glifo path { stroke-dasharray: 1 1; stroke-dashoffset: 1; animation: desenhar 2.4s .2s var(--ease) forwards; }
@keyframes desenhar { to { stroke-dashoffset: 0; } }
.inicio-titulo { position: relative; z-index: 1; margin: 1rem 0 .8rem; max-width: 15ch; font: 800 clamp(2.3rem, 1.2rem + 3vw, 3.9rem)/1.02 var(--display);
  font-stretch: 108%; letter-spacing: -.03em; color: var(--ink); text-wrap: balance; }
.inicio-titulo em { font-style: normal; color: var(--green); }
.inicio-sub { position: relative; z-index: 1; max-width: 52ch; color: var(--ink-2); font-size: 1.05rem; line-height: 1.55; margin: 0 0 2.2rem; }

/* Índice das consultas: a linha inteira é o botão */
div[class*="st-key-mod_"] { position: relative; z-index: 1; border-top: 1px solid var(--border-2); padding: 1.35rem .2rem 1.35rem 0;
  transition: background-color .2s var(--ease); }
div.st-key-mod_cambio { border-bottom: 1px solid var(--border-2); }
div[class*="st-key-mod_"]:hover { background: linear-gradient(90deg, #2ecc710f, transparent 70%); }
/* O botão cobre a linha inteira: as caixas que o Streamlit põe em volta dele ficam sem posição,
   para que o botão se posicione em relação à linha e não a elas. */
div[class*="st-key-mod_"] [data-testid="stElementContainer"]:has(.stButton),
div[class*="st-key-mod_"] .stButton, div[class*="st-key-mod_"] .stButton > div { position: static !important; margin: 0; }
div[class*="st-key-mod_"] .stButton button { position: absolute; inset: 0; z-index: 2; width: 100%; height: 100%;
  opacity: 0; cursor: pointer; transform: none !important; }
/* O texto da linha não intercepta o clique: título e descrição passam o clique para o botão. */
div[class*="st-key-mod_"] [data-testid="stElementContainer"]:not(:has(.stButton)) { pointer-events: none; }
div[class*="st-key-mod_"] .stButton button:focus-visible { opacity: 1; background: transparent; outline: 2px solid var(--green); outline-offset: -2px; }
div[class*="st-key-mod_"] .stButton button:focus-visible p { visibility: hidden; }
.idx { display: grid; grid-template-columns: 8.5rem minmax(0, 1fr) 2.5rem; align-items: center; gap: 1.4rem; }
.idx-cod { font: 700 .72rem/1 var(--display); font-stretch: 112%; letter-spacing: .16em; text-transform: uppercase; white-space: nowrap; color: var(--green); }
.idx-titulo { font: 800 clamp(1.45rem, 1rem + 1.2vw, 2rem)/1.05 var(--display); font-stretch: 106%; letter-spacing: -.02em; color: var(--ink); }
.idx-desc { margin-top: .35rem; color: var(--ink-soft); font-size: .95rem; }
.idx-seta { font: 500 1.6rem/1 var(--display); color: var(--ink-soft); transition: transform .2s var(--ease), color .2s; }
div[class*="st-key-mod_"]:hover .idx-seta { transform: translateX(6px); color: var(--green); }

/* Botões */
.stButton > button, .stPopover button { font-weight: 600; border-radius: var(--r); min-height: 2.75rem;
  transition: transform .12s var(--ease), background-color .15s, border-color .15s, color .15s; }
.stButton > button:hover, .stPopover button:hover { transform: translateY(-1px); border-color: var(--green); color: var(--green); }
.stButton > button:active, .stPopover button:active { transform: translateY(0) scale(.985); }
.st-key-voltar_cons button { min-height: 2rem; padding: 0; background: transparent; border: none;
  font: 700 .72rem/1 var(--display); font-stretch: 112%; letter-spacing: .16em; text-transform: uppercase; color: var(--ink-soft); }
.st-key-voltar_cons button:hover { color: var(--green); transform: translateX(-3px); }

/* Consulta */
.pg-kicker { margin: .6rem 0 0; }
.pg-titulo { margin: .7rem 0 1.4rem; font: 800 clamp(1.9rem, 1.2rem + 1.8vw, 2.8rem)/1.02 var(--display); font-stretch: 108%;
  letter-spacing: -.03em; color: var(--ink); }
.steps-bar { display: flex; align-items: stretch; margin-bottom: 2rem; border: 1px solid var(--border); border-radius: var(--r);
  background: linear-gradient(#161b27, #11161f); overflow-x: auto; white-space: nowrap; }
.step-item { flex: 1; display: flex; align-items: center; gap: .6rem; padding: .85rem 1rem; }
.step-num { width: 1.5rem; height: 1.5rem; border-radius: 6px; display: grid; place-items: center; flex-shrink: 0;
  font: 700 .75rem/1 var(--display); border: 1px solid var(--border-2); color: var(--muted); }
.step-num.done { background: var(--green); border-color: var(--green); color: var(--green-ink); }
.step-num.active { border-color: var(--green); color: var(--green); }
.step-label { font: 700 .72rem/1 var(--display); font-stretch: 112%; letter-spacing: .14em; text-transform: uppercase; color: var(--muted); }
.step-label.active { color: var(--ink); } .step-label.done { color: var(--ink-soft); }
.step-arrow { width: 1px; background: var(--border); font-size: 0; }
.select-title { display: flex; align-items: center; gap: .6rem; margin-bottom: .4rem;
  font: 700 .75rem/1 var(--display); font-stretch: 112%; letter-spacing: .14em; text-transform: uppercase; color: var(--ink-soft); }
.select-title .n { color: var(--green); }
.orange-divider { height: 1px; background: var(--border); border: none; margin: 1.1rem 0; }

.summary-bar { display: flex; flex-wrap: wrap; align-items: flex-end; gap: .4rem 2.4rem; padding-bottom: 1.1rem; margin-bottom: 1.2rem;
  border-bottom: 1px solid var(--border); }
.summary-item { display: flex; flex-direction: column; gap: .45rem; }
.summary-key { font: 700 .7rem/1 var(--display); font-stretch: 112%; letter-spacing: .16em; text-transform: uppercase; color: var(--ink-soft); }
.summary-val { font: 800 1.6rem/1.05 var(--display); font-stretch: 106%; letter-spacing: -.02em; color: var(--ink); }
.no-result { border: 1px dashed var(--border-2); border-radius: var(--r-lg); padding: 1.6rem 1.4rem; color: var(--ink-soft);
  background: linear-gradient(#161b2799, #11161f99); }
.no-result strong { color: var(--green); font-weight: 600; }

/* Cartão de peça */
.result-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 250px), 1fr)); gap: .8rem; }
.filter-card { position: relative; background: linear-gradient(#1d2230, #161b27); color: var(--ink); border: 1px solid var(--border-2);
  border-radius: var(--r-lg); padding: 1.05rem 1.15rem 1.1rem; transition: transform .2s var(--ease), border-color .2s var(--ease); }
.filter-card:hover { transform: translateY(-2px); border-color: #2ecc7180; }
.filter-card.empty { background: transparent; color: var(--ink-soft); border: 1px dashed var(--border-2); box-shadow: none; }
.filter-type { font: 700 .7rem/1.35 var(--display); font-stretch: 112%; letter-spacing: .16em; text-transform: uppercase;
  color: var(--green); margin-bottom: .6rem; }
.filter-card.empty .filter-type { color: var(--muted); }
.filter-code { font: 800 1.9rem/1.08 var(--display); font-stretch: 104%; letter-spacing: -.01em; color: var(--ink); overflow-wrap: anywhere; }
.filter-code.empty { font: 500 .95rem/1.3 var(--texto) !important; color: var(--ink-soft); }
.filter-tecfil { margin-top: .85rem; padding: .55rem .7rem; border-radius: var(--r); background: #2ecc7114; border: 1px solid #2ecc7140;
  color: var(--green); font-weight: 700; font-size: .9rem; overflow-wrap: anywhere; }
.filter-nota { margin-top: .85rem; font-size: .85rem; color: var(--ink-soft); }
.filter-nota.tecfil-pendente { padding: .55rem .7rem; border-radius: var(--r); background: #f5c37514; border: 1px solid #f5c37540;
  color: var(--amber); font-weight: 600; }
.pal-badge { display: inline-block; margin-bottom: .55rem; padding: .25rem .5rem; border-radius: 6px; background: #2ecc7114;
  color: var(--green); font: 700 .66rem/1 var(--display); font-stretch: 112%; letter-spacing: .16em; }

/* Componentes nativos */
div[data-testid="stExpander"] details { border-color: var(--border); border-radius: var(--r); background: linear-gradient(#161b27, #11161f); }
div[data-testid="stAlert"] { border-radius: var(--r); }
::-webkit-scrollbar { width: 8px; height: 8px; } ::-webkit-scrollbar-track { background: var(--canvas); }
::-webkit-scrollbar-thumb { background: var(--border-2); border-radius: 8px; } ::-webkit-scrollbar-thumb:hover { background: var(--green); }

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
  .inicio-glifo path { stroke-dashoffset: 0; }
}
@media (max-width: 720px) {
  .barra-sep,   .idx { grid-template-columns: minmax(0, 1fr) 2rem; }
  .idx-seta { display: block !important; }
  .idx-cod { display: none; }
  .inicio-glifo { opacity: .12; right: -40vw; }
  .filter-code { font-size: 1.6rem; }
}
</style>
"""


@lru_cache(maxsize=1)
def logotipo():
    """Logotipo Atend-Car (contornos da Sonic Extra Bold), em cor herdada."""
    return (PASTA / "assets" / "atend-car-wordmark.svg").read_text(encoding="utf-8")


def glifo_a():
    return (f'<svg class="inicio-glifo" viewBox="-4 -4 88 74" aria-hidden="true">'
            f'<path pathLength="1" d="{GLIFO_A}"/></svg>')


def aplicar():
    st.markdown(CSS, unsafe_allow_html=True)
