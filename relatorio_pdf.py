"""
Relatório PDF — Demanda de Passageiros (TDMax / Caraguatatuba)
Gera relatório completo em PDF usando matplotlib.PdfPages.

Uso:
    python relatorio_pdf.py
    python relatorio_pdf.py --saida relatorio_2025.pdf
    python relatorio_pdf.py --anos 2025 2026
    python relatorio_pdf.py --anos 2025 2026 --saida relatorio_2025_2026.pdf
"""

import sys
import io
import sqlite3
import warnings
import argparse
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import matplotlib.patches as mpatches
from matplotlib.backends.backend_pdf import PdfPages
from scipy import stats

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
warnings.filterwarnings("ignore")
matplotlib.rcParams["font.family"] = "DejaVu Sans"
matplotlib.rcParams["font.size"] = 9

DB_PATH = Path(__file__).parent / "demanda.db"

CATEGORIAS = ["Comum", "Escolar", "Funcion.", "Gratuitos", "Integ.",
              "Pag/Cartao", "Pagantes", "VT", "Total"]

DIAS_PT = {
    "Monday": "Segunda", "Tuesday": "Terça", "Wednesday": "Quarta",
    "Thursday": "Quinta", "Friday": "Sexta", "Saturday": "Sábado",
    "Sunday": "Domingo",
}
ORDEM_DIAS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

MESES_PT = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr", 5: "Mai", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}

PALETTE = list(plt.cm.tab10.colors)
AZUL_ESC = "#1a3a5c"
AZUL_MED = "#2e6da4"
CINZA_CLR = "#f0f4fa"

A4L = (11.69, 8.27)  # A4 landscape em polegadas


# ─── formatação ───────────────────────────────────────────────────────────────

def br(n, dec=1):
    """Número com separadores brasileiros."""
    if pd.isna(n):
        return "—"
    s = f"{n:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def pct(n):
    if pd.isna(n):
        return "—"
    return f"{n:.1f}%"


# ─── carrega dados ────────────────────────────────────────────────────────────

def carregar_dados(anos_filtro=None):
    conn = sqlite3.connect(DB_PATH)

    dd = pd.read_sql_query("SELECT * FROM demanda_diaria ORDER BY data", conn)
    dd["data"] = pd.to_datetime(dd["data"])
    dd["ano"] = dd["data"].dt.year
    dd["mes_num"] = dd["data"].dt.month
    dd["mes_abr"] = dd["mes_num"].map(MESES_PT)
    dd["dia_semana_pt"] = dd["dia_semana"].map(DIAS_PT)
    dd["ano_mes"] = dd["data"].dt.to_period("M")
    dd = dd[dd["Total"] > 0].copy()
    if anos_filtro:
        dd = dd[dd["ano"].isin(anos_filtro)].copy()

    try:
        vl = pd.read_sql_query("SELECT * FROM viagens_por_linha", conn)
        vl["data"] = pd.to_datetime(vl["data"])
        vl["viagens"] = pd.to_numeric(vl["viagens"], errors="coerce").fillna(0)
        vl["dia_semana_pt"] = vl["data"].dt.day_name().map(DIAS_PT)
        if anos_filtro:
            vl = vl[vl["data"].dt.year.isin(anos_filtro)].copy()
    except Exception:
        vl = None

    try:
        pl = pd.read_sql_query("SELECT * FROM passageiros_por_linha", conn)
        pl["data"] = pd.to_datetime(pl["data"])
        pl["passageiros"] = pd.to_numeric(pl["passageiros"], errors="coerce").fillna(0)
        pl["dia_semana_pt"] = pl["data"].dt.day_name().map(DIAS_PT)
        pl["ano"] = pl["data"].dt.year
        if anos_filtro:
            pl = pl[pl["ano"].isin(anos_filtro)].copy()
    except Exception:
        pl = None

    try:
        mv = pd.read_sql_query("SELECT * FROM movimentacao_viagem", conn)
        mv["data"] = pd.to_datetime(mv["data"])
        mv["passageiros"] = pd.to_numeric(mv["passageiros"], errors="coerce").fillna(0)
        mv["hora_int"] = mv["hora"].str[:2].astype(int, errors="ignore")
        mv["hora_int"] = pd.to_numeric(mv["hora_int"], errors="coerce")
        if anos_filtro:
            mv = mv[mv["data"].dt.year.isin(anos_filtro)].copy()
    except Exception:
        mv = None

    conn.close()
    return dd, vl, pl, mv


# ─── helpers de layout ────────────────────────────────────────────────────────

def _rodape(fig, pagina_info=""):
    gerado = datetime.now().strftime("%d/%m/%Y %H:%M")
    fig.text(0.01, 0.01, f"TDMax Reports — Caraguatatuba/SP  |  Gerado em {gerado}",
             fontsize=7, color="#888888", va="bottom")
    if pagina_info:
        fig.text(0.99, 0.01, pagina_info, fontsize=7, color="#888888",
                 va="bottom", ha="right")


def _titulo_pagina(fig, titulo, subtitulo=""):
    fig.text(0.5, 0.97, titulo, ha="center", va="top",
             fontsize=14, fontweight="bold", color=AZUL_ESC)
    if subtitulo:
        fig.text(0.5, 0.93, subtitulo, ha="center", va="top",
                 fontsize=9, color="#555555")


def _tabela(fig, headers, rows, col_widths, top=0.90, bottom=0.06,
            left=0.03, right=0.97):
    """Desenha uma tabela estilizada dentro de uma figura."""
    ax = fig.add_axes([left, bottom, right - left, top - bottom])
    ax.axis("off")

    n_cols = len(headers)
    if col_widths is None:
        col_widths = [1 / n_cols] * n_cols

    table = ax.table(
        cellText=rows,
        colLabels=headers,
        colWidths=col_widths,
        loc="upper center",
        cellLoc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.45)

    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor("#d0d8e8")
        if row == 0:
            cell.set_facecolor(AZUL_MED)
            cell.set_text_props(color="white", fontweight="bold", fontsize=8.5)
        elif row % 2 == 0:
            cell.set_facecolor(CINZA_CLR)
        else:
            cell.set_facecolor("white")
        # alinha primeira coluna à esquerda
        if col == 0 and row > 0:
            cell.set_text_props(ha="left")
            cell._loc = "left"


# ─── capa ─────────────────────────────────────────────────────────────────────

def fig_capa(dd, vl, pl=None, mv=None, anos_filtro=None):
    fig = plt.figure(figsize=A4L)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    # barra superior azul
    ax.add_patch(mpatches.FancyBboxPatch((0, 0.80), 1, 0.20,
                 boxstyle="square,pad=0", color=AZUL_ESC))
    # barra inferior
    ax.add_patch(mpatches.FancyBboxPatch((0, 0), 1, 0.07,
                 boxstyle="square,pad=0", color=AZUL_MED))
    # linha decorativa
    ax.add_patch(mpatches.FancyBboxPatch((0, 0.79), 1, 0.015,
                 boxstyle="square,pad=0", color=AZUL_MED))

    ax.text(0.5, 0.915, "Relatório de Demanda de Passageiros",
            ha="center", va="center", fontsize=26, fontweight="bold",
            color="white")

    subtitulo = "Sistema TDMax Reports  ·  SOU Transportes  ·  Caraguatatuba / SP"
    if anos_filtro:
        subtitulo += f"  ·  Anos: {', '.join(str(a) for a in sorted(anos_filtro))}"
    ax.text(0.5, 0.845, subtitulo,
            ha="center", va="center", fontsize=13, color="#c8d8f0")

    periodo = (f"{dd['data'].min().strftime('%d/%m/%Y')}  a  "
               f"{dd['data'].max().strftime('%d/%m/%Y')}")
    anos = sorted(dd["ano"].unique())
    total_pass = dd["Total"].sum()
    media_dia = dd["Total"].mean()

    linhas_info = [
        ("Período de dados", periodo),
        ("Anos no relatório", ", ".join(str(a) for a in anos)),
        ("Dias válidos", f"{len(dd):,}".replace(",", ".")),
        ("Total de passageiros", br(total_pass, 0)),
        ("Média diária geral", br(media_dia)),
    ]
    if pl is not None:
        linhas_info.append(("Linhas (passageiros)", str(pl["linha_cod"].nunique())))
    elif vl is not None:
        linhas_info.append(("Linhas (viagens)", str(vl["linha_cod"].nunique())))

    linhas_info.append(("Gerado em", datetime.now().strftime("%d/%m/%Y  %H:%M")))

    y = 0.72
    for label, valor in linhas_info:
        ax.text(0.33, y, label + ":", ha="right", va="center",
                fontsize=11.5, fontweight="bold", color=AZUL_ESC)
        ax.text(0.35, y, valor, ha="left", va="center",
                fontsize=11.5, color="#222222")
        y -= 0.07

    ax.text(0.5, 0.035, "Dados de bilhetagem eletrônica  ·  Prefeitura de Caraguatatuba",
            ha="center", va="center", fontsize=9, color="white")

    return fig


# ─── tabelas estatísticas ─────────────────────────────────────────────────────

def pag_descritivas(dd):
    headers = ["Categoria", "N", "Média", "Mediana", "Moda",
               "Desv. Padrão", "Mínimo", "Máximo", "P25", "P75", "CV%"]
    rows = []
    for col in CATEGORIAS:
        s = dd[col].dropna()
        mode_val = stats.mode(s, keepdims=True).mode[0]
        rows.append([
            col, str(len(s)),
            br(s.mean()), br(s.median()), br(mode_val),
            br(s.std()), br(s.min(), 0), br(s.max(), 0),
            br(s.quantile(0.25)), br(s.quantile(0.75)),
            pct(s.std() / s.mean() * 100 if s.mean() else 0),
        ])
    col_w = [0.11, 0.05, 0.09, 0.09, 0.09, 0.10, 0.08, 0.08, 0.08, 0.08, 0.07]

    fig = plt.figure(figsize=A4L)
    _titulo_pagina(fig, "Estatísticas Descritivas por Categoria de Passageiros",
                   "Valores diários — todas as categorias de bilhetes")
    _tabela(fig, headers, rows, col_w, top=0.90)
    _rodape(fig)
    return [fig]


def pag_dia_semana(dd):
    """Tabela geral + tabela por ano/dia."""
    figs = []

    # — página 1: geral —
    headers = ["Dia da Semana", "N (dias)", "Média", "Mediana",
               "Desv. Padrão", "Mínimo", "Máximo"]
    rows = []
    for dia in ORDEM_DIAS:
        s = dd.loc[dd["dia_semana_pt"] == dia, "Total"]
        if len(s) == 0:
            continue
        rows.append([dia, str(len(s)),
                     br(s.mean()), br(s.median()), br(s.std()),
                     br(s.min(), 0), br(s.max(), 0)])

    fig = plt.figure(figsize=A4L)
    _titulo_pagina(fig, "Passageiros por Dia da Semana — Geral",
                   "Estatísticas do total diário agregado por dia da semana")
    _tabela(fig, headers, rows, None, top=0.90)
    _rodape(fig)
    figs.append(fig)

    # — página 2: por ano —
    headers2 = ["Ano", "Dia da Semana", "N", "Média", "Mediana",
                "Desv. Padrão", "Mínimo", "Máximo"]
    col_w2 = [0.07, 0.16, 0.06, 0.12, 0.12, 0.14, 0.12, 0.12]
    rows2 = []
    for ano in sorted(dd["ano"].unique()):
        sub = dd[dd["ano"] == ano]
        for dia in ORDEM_DIAS:
            s = sub.loc[sub["dia_semana_pt"] == dia, "Total"]
            if len(s) == 0:
                continue
            rows2.append([str(ano), dia, str(len(s)),
                          br(s.mean()), br(s.median()), br(s.std()),
                          br(s.min(), 0), br(s.max(), 0)])

    # paginação: 28 linhas por página
    PAGE = 28
    for i in range(0, len(rows2), PAGE):
        chunk = rows2[i: i + PAGE]
        npag = i // PAGE + 1
        sufx = f"(pág. {npag})" if len(rows2) > PAGE else ""
        fig2 = plt.figure(figsize=A4L)
        _titulo_pagina(fig2, f"Médias por Dia da Semana e Ano  {sufx}",
                       "Estatísticas separadas por ano calendário")
        _tabela(fig2, headers2, chunk, col_w2, top=0.90)
        _rodape(fig2, sufx)
        figs.append(fig2)

    return figs


def pag_mensal(dd):
    headers = ["Ano-Mês", "N", "Média/dia", "Mediana", "Desv. Pad.",
               "Mínimo", "Máximo", "Total Mês"]
    col_w = [0.10, 0.05, 0.12, 0.12, 0.11, 0.10, 0.10, 0.14]

    grp = (dd.groupby(["ano", "mes_num", "mes_abr"])["Total"]
           .agg(Media="mean", Mediana="median", DesvPad="std",
                Minimo="min", Maximo="max", Total_Mes="sum", N="count")
           .reset_index()
           .sort_values(["ano", "mes_num"]))

    rows = []
    for _, r in grp.iterrows():
        rows.append([
            f"{int(r['ano'])}-{r['mes_abr']}", str(int(r["N"])),
            br(r["Media"]), br(r["Mediana"]), br(r["DesvPad"]),
            br(r["Minimo"], 0), br(r["Maximo"], 0), br(r["Total_Mes"], 0),
        ])

    PAGE = 22
    figs = []
    for i in range(0, len(rows), PAGE):
        chunk = rows[i: i + PAGE]
        npag = i // PAGE + 1
        total_pag = (len(rows) - 1) // PAGE + 1
        sufx = f"pág. {npag}/{total_pag}" if total_pag > 1 else ""
        fig = plt.figure(figsize=A4L)
        _titulo_pagina(fig, f"Estatísticas Mensais de Passageiros",
                       f"Mín, Média, Máx e Total por mês  {sufx}")
        _tabela(fig, headers, chunk, col_w, top=0.90)
        _rodape(fig, sufx)
        figs.append(fig)
    return figs


def pag_anual(dd):
    headers = ["Ano", "Dias Válidos", "Total Passageiros",
               "Média Diária", "Mediana Diária", "Mínimo Dia", "Máximo Dia"]
    rows = []
    for ano in sorted(dd["ano"].unique()):
        s = dd.loc[dd["ano"] == ano, "Total"]
        rows.append([str(ano), str(len(s)),
                     br(s.sum(), 0), br(s.mean()), br(s.median()),
                     br(s.min(), 0), br(s.max(), 0)])

    fig = plt.figure(figsize=A4L)
    _titulo_pagina(fig, "Totais e Estatísticas por Ano")
    _tabela(fig, headers, rows, None, top=0.90)
    _rodape(fig)
    return [fig]


def pag_linhas(vl):
    if vl is None:
        return []

    grp = (vl.groupby(["linha_cod", "linha_nome"])["viagens"]
           .agg(Media="mean", Mediana="median", DesvPad="std",
                Minimo="min", Maximo="max", Total="sum", N="count")
           .reset_index()
           .sort_values("Total", ascending=False))

    headers = ["Cód.", "Linha", "N dias", "Média/dia",
               "Mediana", "Desv. Pad.", "Mínimo", "Máximo", "Total Viagens"]
    col_w = [0.06, 0.30, 0.07, 0.09, 0.09, 0.10, 0.07, 0.07, 0.11]

    rows = []
    for _, r in grp.iterrows():
        nome = str(r["linha_nome"])
        if len(nome) > 38:
            nome = nome[:36] + "…"
        rows.append([r["linha_cod"], nome, str(int(r["N"])),
                     br(r["Media"]), br(r["Mediana"]), br(r["DesvPad"]),
                     br(r["Minimo"], 0), br(r["Maximo"], 0),
                     br(r["Total"], 0)])

    PAGE = 22
    figs = []
    for i in range(0, len(rows), PAGE):
        chunk = rows[i: i + PAGE]
        npag = i // PAGE + 1
        total_pag = (len(rows) - 1) // PAGE + 1
        sufx = f"pág. {npag}/{total_pag}" if total_pag > 1 else ""
        fig = plt.figure(figsize=A4L)
        _titulo_pagina(fig, "Viagens por Linha", f"Todas as linhas ordenadas por total  {sufx}")
        _tabela(fig, headers, chunk, col_w, top=0.90)
        _rodape(fig, sufx)
        figs.append(fig)
    return figs


# ─── gráficos ─────────────────────────────────────────────────────────────────

def _fmt_y(ax):
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))


def g_serie_temporal(dd):
    fig, ax = plt.subplots(figsize=A4L)
    ax.plot(dd["data"], dd["Total"], lw=0.7, color="#4a90d9", alpha=0.55, label="Diário")
    ma30 = dd["Total"].rolling(30, center=True).mean()
    ax.plot(dd["data"], ma30, lw=2, color="#d62728", label="Média móvel 30 dias")
    ax.set_title("Série Temporal — Total Diário de Passageiros",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Passageiros")
    _fmt_y(ax)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_total_anual(dd):
    anos = sorted(dd["ano"].unique())
    totais = [dd.loc[dd["ano"] == a, "Total"].sum() for a in anos]
    medias = [dd.loc[dd["ano"] == a, "Total"].mean() for a in anos]

    fig, axes = plt.subplots(1, 2, figsize=A4L)

    # barras totais
    bars = axes[0].bar([str(a) for a in anos], totais,
                       color=PALETTE[:len(anos)], alpha=0.85, edgecolor="white", width=0.5)
    for bar, v in zip(bars, totais):
        axes[0].text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.01,
                     br(v, 0), ha="center", va="bottom", fontsize=9, fontweight="bold")
    axes[0].set_title("Total Anual de Passageiros", fontweight="bold", color=AZUL_ESC)
    axes[0].set_ylabel("Passageiros")
    _fmt_y(axes[0])
    axes[0].grid(axis="y", alpha=0.3)

    # média diária por ano
    bars2 = axes[1].bar([str(a) for a in anos], medias,
                        color=PALETTE[:len(anos)], alpha=0.85, edgecolor="white", width=0.5)
    for bar, v in zip(bars2, medias):
        axes[1].text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.01,
                     br(v), ha="center", va="bottom", fontsize=9, fontweight="bold")
    axes[1].set_title("Média Diária de Passageiros por Ano", fontweight="bold", color=AZUL_ESC)
    axes[1].set_ylabel("Média Passageiros/dia")
    _fmt_y(axes[1])
    axes[1].grid(axis="y", alpha=0.3)

    fig.suptitle("Visão Anual", fontsize=14, fontweight="bold", color=AZUL_ESC)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 0.95])
    return fig


def g_boxplot_dia_semana(dd):
    dados = [dd.loc[dd["dia_semana_pt"] == d, "Total"].values
             for d in ORDEM_DIAS if d in dd["dia_semana_pt"].values]
    labels = [d for d in ORDEM_DIAS if d in dd["dia_semana_pt"].values]

    fig, ax = plt.subplots(figsize=A4L)
    bp = ax.boxplot(dados, labels=labels, patch_artist=True,
                    medianprops={"color": "black", "lw": 2},
                    flierprops={"marker": "o", "markersize": 3, "alpha": 0.5})
    for patch, c in zip(bp["boxes"], PALETTE):
        patch.set_facecolor(c)
        patch.set_alpha(0.7)
    ax.set_title("Distribuição de Passageiros por Dia da Semana",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Total de Passageiros")
    _fmt_y(ax)
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_media_dia_semana(dd):
    """Barras de média com erro por dia da semana, um painel por ano + geral."""
    anos = sorted(dd["ano"].unique())
    ncols = len(anos) + 1
    fig, axes = plt.subplots(1, ncols, figsize=A4L, sharey=True)

    # geral
    grp_g = (dd.groupby("dia_semana_pt")["Total"]
             .agg(["mean", "std"])
             .reindex([d for d in ORDEM_DIAS if d in dd["dia_semana_pt"].unique()]))
    x = range(len(grp_g))
    bars = axes[0].bar(x, grp_g["mean"], yerr=grp_g["std"], capsize=4,
                       color=PALETTE[:len(grp_g)], alpha=0.85, edgecolor="white")
    for bar, v in zip(bars, grp_g["mean"]):
        axes[0].text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.01,
                     f"{v:,.0f}", ha="center", va="bottom", fontsize=7)
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(grp_g.index, rotation=45, ha="right", fontsize=7.5)
    axes[0].set_title("Geral", fontsize=10, fontweight="bold")
    axes[0].set_ylabel("Média de Passageiros")
    _fmt_y(axes[0])
    axes[0].grid(axis="y", alpha=0.3)

    # por ano
    for ax, ano in zip(axes[1:], anos):
        sub = dd[dd["ano"] == ano]
        grp = (sub.groupby("dia_semana_pt")["Total"]
               .agg(["mean", "std"])
               .reindex([d for d in ORDEM_DIAS if d in sub["dia_semana_pt"].unique()]))
        x2 = range(len(grp))
        bars2 = ax.bar(x2, grp["mean"], yerr=grp["std"], capsize=4,
                       color=PALETTE[:len(grp)], alpha=0.85, edgecolor="white")
        for bar, v in zip(bars2, grp["mean"]):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.01,
                    f"{v:,.0f}", ha="center", va="bottom", fontsize=7)
        ax.set_xticks(x2)
        ax.set_xticklabels(grp.index, rotation=45, ha="right", fontsize=7.5)
        ax.set_title(str(ano), fontsize=10, fontweight="bold")
        ax.grid(axis="y", alpha=0.3)

    fig.suptitle("Média de Passageiros por Dia da Semana (± desvio padrão)",
                 fontsize=13, fontweight="bold", color=AZUL_ESC)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 0.93])
    return fig


def g_media_mensal(dd):
    anos = sorted(dd["ano"].unique())
    fig, ax = plt.subplots(figsize=A4L)
    for i, ano in enumerate(anos):
        sub = dd[dd["ano"] == ano].groupby("mes_num")["Total"].mean()
        ax.plot(sub.index, sub.values, marker="o", lw=2,
                label=str(ano), color=PALETTE[i % len(PALETTE)])
        for mx, my in sub.items():
            ax.annotate(f"{my:,.0f}", (mx, my),
                        textcoords="offset points", xytext=(0, 6),
                        ha="center", fontsize=6.5, color=PALETTE[i % len(PALETTE)])
    ax.set_title("Média Diária de Passageiros por Mês e Ano",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Média de Passageiros/dia")
    _fmt_y(ax)
    ax.set_xticks(range(1, 13))
    ax.set_xticklabels(list(MESES_PT.values()))
    ax.legend(title="Ano", loc="lower right")
    ax.grid(alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_total_mensal(dd):
    cats = [c for c in CATEGORIAS if c != "Total"]
    edm = dd.groupby("ano_mes")[cats].sum().reset_index()
    edm["label"] = edm["ano_mes"].astype(str)

    fig, ax = plt.subplots(figsize=A4L)
    bottom = np.zeros(len(edm))
    for i, cat in enumerate(cats):
        vals = edm[cat].values
        ax.bar(edm["label"], vals, bottom=bottom,
               label=cat, color=PALETTE[i % len(PALETTE)], alpha=0.87)
        bottom += vals
    ax.set_title("Total Mensal de Passageiros por Categoria",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Passageiros")
    _fmt_y(ax)
    ax.set_xticks(range(len(edm)))
    ax.set_xticklabels(edm["label"], rotation=55, ha="right", fontsize=7)
    ax.legend(loc="upper left", fontsize=7.5, ncol=2)
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_minmax_mensal(dd):
    edm = (dd.groupby("ano_mes")["Total"]
           .agg(minimo="min", media="mean", maximo="max")
           .reset_index())
    edm["label"] = edm["ano_mes"].astype(str)
    xs = range(len(edm))

    fig, ax = plt.subplots(figsize=A4L)
    ax.fill_between(xs, edm["minimo"], edm["maximo"],
                    alpha=0.18, color=AZUL_MED, label="Intervalo min–máx")
    ax.plot(xs, edm["media"], lw=2, color=AZUL_MED, marker="o", ms=4, label="Média mensal")
    ax.plot(xs, edm["minimo"], lw=1.2, color="#d62728", linestyle="--", label="Mínimo")
    ax.plot(xs, edm["maximo"], lw=1.2, color="#2ca02c", linestyle="--", label="Máximo")
    ax.set_xticks(xs)
    ax.set_xticklabels(edm["label"], rotation=55, ha="right", fontsize=7)
    ax.set_title("Mínimo, Média e Máximo Diário por Mês",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Passageiros")
    _fmt_y(ax)
    ax.legend()
    ax.grid(alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_histograma(dd):
    serie = dd["Total"].dropna()
    fig, ax = plt.subplots(figsize=A4L)
    ax.hist(serie, bins=45, color=AZUL_MED, alpha=0.75, edgecolor="white")
    for val, label, cor in [
        (serie.mean(),   f"Média: {br(serie.mean())}",   "#d62728"),
        (serie.median(), f"Mediana: {br(serie.median())}", "#2ca02c"),
        (serie.quantile(0.25), f"P25: {br(serie.quantile(0.25))}", "#ff7f0e"),
        (serie.quantile(0.75), f"P75: {br(serie.quantile(0.75))}", "#9467bd"),
    ]:
        ax.axvline(val, color=cor, lw=2, linestyle="--", label=label)
    ax.set_title("Distribuição do Total Diário de Passageiros",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_xlabel("Total de Passageiros")
    ax.set_ylabel("Frequência (dias)")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.legend()
    ax.grid(alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_heatmap(dd):
    pivot = dd.pivot_table(values="Total", index="dia_semana_pt",
                           columns="mes_abr", aggfunc="mean")
    pivot = pivot.reindex([d for d in ORDEM_DIAS if d in pivot.index])
    meses_ok = [m for m in MESES_PT.values() if m in pivot.columns]
    pivot = pivot[meses_ok]

    vmax = np.nanmax(pivot.values)
    fig, ax = plt.subplots(figsize=A4L)
    im = ax.imshow(pivot.values, aspect="auto", cmap="YlOrRd", vmin=0, vmax=vmax)
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns, rotation=0, fontsize=9)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index, fontsize=9)
    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if not np.isnan(val):
                cor = "white" if val > vmax * 0.68 else "black"
                ax.text(j, i, f"{val:,.0f}", ha="center", va="center",
                        fontsize=7.5, color=cor)
    plt.colorbar(im, ax=ax, label="Média de Passageiros/dia", shrink=0.85)
    ax.set_title("Heatmap — Média de Passageiros por Dia da Semana × Mês",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_top_linhas(vl):
    if vl is None:
        return None
    top = (vl.groupby(["linha_cod", "linha_nome"])["viagens"]
           .sum().reset_index()
           .sort_values("viagens", ascending=False)
           .head(15))

    labels = (top["linha_nome"].str[:32] + " (" + top["linha_cod"] + ")").tolist()
    fig, ax = plt.subplots(figsize=A4L)
    bars = ax.barh(labels, top["viagens"].values,
                   color=PALETTE[0], alpha=0.82, edgecolor="white")
    for bar, v in zip(bars, top["viagens"].values):
        ax.text(bar.get_width() * 1.005, bar.get_y() + bar.get_height() / 2,
                f"{v:,.0f}", va="center", fontsize=8)
    ax.set_title("Top 15 Linhas por Total de Viagens",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_xlabel("Total de Viagens")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_viagens_linha_dia(vl):
    if vl is None:
        return None
    top5_cod = (vl.groupby("linha_cod")["viagens"].sum()
                .sort_values(ascending=False).head(5).index.tolist())
    sub = vl[vl["linha_cod"].isin(top5_cod)].copy()
    nomes = sub.groupby("linha_cod")["linha_nome"].first()

    fig, ax = plt.subplots(figsize=A4L)
    x = np.arange(len(ORDEM_DIAS))
    width = 0.14
    for i, cod in enumerate(top5_cod):
        grp = sub[sub["linha_cod"] == cod].groupby("dia_semana_pt")["viagens"].mean()
        vals = [grp.get(d, 0) for d in ORDEM_DIAS]
        nome_label = str(nomes.get(cod, cod))
        if len(nome_label) > 22:
            nome_label = nome_label[:20] + "…"
        ax.bar(x + i * width, vals, width,
               label=f"{cod} — {nome_label}",
               color=PALETTE[i], alpha=0.85)
    ax.set_xticks(x + width * 2)
    ax.set_xticklabels(ORDEM_DIAS, fontsize=9)
    ax.set_title("Média de Viagens por Dia da Semana — Top 5 Linhas",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Média de Viagens/dia")
    ax.legend(fontsize=7.5, loc="upper right")
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


# ─── passageiros por linha ────────────────────────────────────────────────────

def pag_passageiros_por_linha(pl):
    """Tabela estatística de passageiros por linha."""
    if pl is None or pl.empty:
        return []

    grp = (pl.groupby(["linha_cod", "linha_nome"])["passageiros"]
           .agg(N="count", Media="mean", Mediana="median", DesvPad="std",
                Minimo="min", Maximo="max", Total="sum")
           .reset_index()
           .sort_values("Total", ascending=False))

    headers = ["Cód.", "Linha", "N dias", "Média/dia",
               "Mediana", "Desv. Pad.", "Mínimo", "Máximo", "Total"]
    col_w = [0.06, 0.30, 0.07, 0.10, 0.10, 0.10, 0.08, 0.08, 0.11]
    rows = []
    for _, r in grp.iterrows():
        nome = str(r["linha_nome"])
        if len(nome) > 38:
            nome = nome[:36] + "…"
        rows.append([r["linha_cod"], nome, str(int(r["N"])),
                     br(r["Media"]), br(r["Mediana"]), br(r["DesvPad"]),
                     br(r["Minimo"], 0), br(r["Maximo"], 0), br(r["Total"], 0)])

    PAGE = 22
    figs = []
    for i in range(0, len(rows), PAGE):
        chunk = rows[i: i + PAGE]
        npag  = i // PAGE + 1
        total_pag = (len(rows) - 1) // PAGE + 1
        sufx  = f"pág. {npag}/{total_pag}" if total_pag > 1 else ""
        fig = plt.figure(figsize=A4L)
        _titulo_pagina(fig, "Passageiros por Linha",
                       f"Ordenado por total de passageiros no período  {sufx}")
        _tabela(fig, headers, chunk, col_w, top=0.90)
        _rodape(fig, sufx)
        figs.append(fig)
    return figs


def pag_passageiros_dia_linha(pl):
    """Tabela de total diário de passageiros por linha (top 20 linhas)."""
    if pl is None or pl.empty:
        return []

    top_linhas = (pl.groupby("linha_cod")["passageiros"].sum()
                  .sort_values(ascending=False).head(20).index.tolist())
    sub = pl[pl["linha_cod"].isin(top_linhas)].copy()

    pivot = (sub.groupby(["data", "linha_cod"])["passageiros"].sum()
             .reset_index()
             .sort_values("data"))

    headers = ["Data"] + top_linhas
    col_w   = [0.10] + [round(0.90 / len(top_linhas), 3)] * len(top_linhas)

    rows = []
    for dt, grp in pivot.groupby("data"):
        mapa = dict(zip(grp["linha_cod"], grp["passageiros"]))
        row  = [dt.strftime("%d/%m/%Y")]
        row += [br(mapa.get(cod, 0), 0) for cod in top_linhas]
        rows.append(row)

    PAGE = 20
    figs = []
    for i in range(0, len(rows), PAGE):
        chunk = rows[i: i + PAGE]
        npag  = i // PAGE + 1
        total_pag = (len(rows) - 1) // PAGE + 1
        sufx  = f"pág. {npag}/{total_pag}" if total_pag > 1 else ""
        fig = plt.figure(figsize=A4L)
        _titulo_pagina(fig, "Passageiros por Linha — Resumo Diário (Top 20)",
                       f"Total de passageiros por linha por dia  {sufx}")
        _tabela(fig, headers, chunk, col_w, top=0.90)
        _rodape(fig, sufx)
        figs.append(fig)
    return figs


def g_top_passageiros_linha(pl):
    """Gráfico horizontal: top 15 linhas por total de passageiros."""
    if pl is None or pl.empty:
        return None

    top = (pl.groupby(["linha_cod", "linha_nome"])["passageiros"]
           .sum().reset_index()
           .sort_values("passageiros", ascending=False).head(15))
    labels = (top["linha_nome"].str[:30] + " (" + top["linha_cod"] + ")").tolist()

    fig, ax = plt.subplots(figsize=A4L)
    bars = ax.barh(labels, top["passageiros"].values,
                   color=PALETTE[0], alpha=0.82, edgecolor="white")
    for bar, v in zip(bars, top["passageiros"].values):
        ax.text(bar.get_width() * 1.005, bar.get_y() + bar.get_height() / 2,
                f"{v:,.0f}", va="center", fontsize=8)
    ax.set_title("Top 15 Linhas por Total de Passageiros",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_xlabel("Total de Passageiros")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_passageiros_linha_evolucao(pl):
    """Série temporal mensal para as top 5 linhas por passageiros."""
    if pl is None or pl.empty:
        return None

    top5 = (pl.groupby("linha_cod")["passageiros"].sum()
            .sort_values(ascending=False).head(5).index.tolist())
    sub   = pl[pl["linha_cod"].isin(top5)].copy()
    sub["ano_mes"] = sub["data"].dt.to_period("M")
    nomes = sub.groupby("linha_cod")["linha_nome"].first()

    fig, ax = plt.subplots(figsize=A4L)
    for i, cod in enumerate(top5):
        g = sub[sub["linha_cod"] == cod].groupby("ano_mes")["passageiros"].sum()
        xs = [str(p) for p in g.index]
        nome_label = str(nomes.get(cod, cod))
        if len(nome_label) > 24:
            nome_label = nome_label[:22] + "…"
        ax.plot(range(len(xs)), g.values, marker="o", lw=1.8,
                label=f"{cod} — {nome_label}", color=PALETTE[i % len(PALETTE)])

    if sub["ano_mes"].nunique() > 0:
        meses = sorted(sub["ano_mes"].unique())
        ax.set_xticks(range(len(meses)))
        ax.set_xticklabels([str(m) for m in meses], rotation=50, ha="right", fontsize=7)

    ax.set_title("Evolução Mensal de Passageiros — Top 5 Linhas",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Passageiros / mês")
    _fmt_y(ax)
    ax.legend(fontsize=7.5)
    ax.grid(alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_passageiros_dia_semana_linha(pl):
    """Barras agrupadas: média por dia da semana para as top 5 linhas."""
    if pl is None or pl.empty:
        return None

    top5 = (pl.groupby("linha_cod")["passageiros"].sum()
            .sort_values(ascending=False).head(5).index.tolist())
    sub   = pl[pl["linha_cod"].isin(top5)].copy()
    nomes = sub.groupby("linha_cod")["linha_nome"].first()

    x     = np.arange(len(ORDEM_DIAS))
    width = 0.15
    fig, ax = plt.subplots(figsize=A4L)
    for i, cod in enumerate(top5):
        grp = sub[sub["linha_cod"] == cod].groupby("dia_semana_pt")["passageiros"].mean()
        vals = [grp.get(d, 0) for d in ORDEM_DIAS]
        nome_label = str(nomes.get(cod, cod))
        if len(nome_label) > 22:
            nome_label = nome_label[:20] + "…"
        ax.bar(x + i * width, vals, width,
               label=f"{cod} — {nome_label}",
               color=PALETTE[i % len(PALETTE)], alpha=0.85)

    ax.set_xticks(x + width * 2)
    ax.set_xticklabels(ORDEM_DIAS, fontsize=9)
    ax.set_title("Média de Passageiros por Dia da Semana — Top 5 Linhas",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_ylabel("Média de Passageiros/dia")
    _fmt_y(ax)
    ax.legend(fontsize=7.5, loc="upper right")
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


# ─── movimentação por horário ─────────────────────────────────────────────────

def g_passageiros_por_hora(mv):
    """Distribuição de passageiros por hora do dia (todas as linhas)."""
    if mv is None or mv.empty:
        return None

    grp = mv.groupby("hora_int")["passageiros"].sum().reset_index()
    grp = grp.sort_values("hora_int")

    fig, ax = plt.subplots(figsize=A4L)
    bars = ax.bar(grp["hora_int"], grp["passageiros"],
                  color=AZUL_MED, alpha=0.82, edgecolor="white", width=0.7)
    for bar, v in zip(bars, grp["passageiros"]):
        if v > grp["passageiros"].max() * 0.05:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.01,
                    f"{v:,.0f}", ha="center", va="bottom", fontsize=7)
    ax.set_title("Total de Passageiros por Hora do Dia",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    ax.set_xlabel("Hora")
    ax.set_ylabel("Passageiros")
    ax.set_xticks(range(0, 24))
    _fmt_y(ax)
    ax.grid(axis="y", alpha=0.3)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def g_heatmap_hora_linha(mv):
    """Heatmap: hora × linha (top 10 linhas) com total de passageiros."""
    if mv is None or mv.empty:
        return None

    top10 = (mv.groupby("linha_cod")["passageiros"].sum()
             .sort_values(ascending=False).head(10).index.tolist())
    sub = mv[mv["linha_cod"].isin(top10)].copy()

    pivot = sub.pivot_table(values="passageiros", index="hora_int",
                            columns="linha_cod", aggfunc="sum", fill_value=0)
    pivot = pivot.reindex(sorted(pivot.index))

    vmax = pivot.values.max()
    fig, ax = plt.subplots(figsize=A4L)
    im = ax.imshow(pivot.values, aspect="auto", cmap="YlOrRd",
                   vmin=0, vmax=vmax if vmax else 1)
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels([f"{h:02d}h" for h in pivot.index], fontsize=8)
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns, rotation=45, ha="right", fontsize=8)
    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if val > 0:
                cor = "white" if val > vmax * 0.65 else "black"
                ax.text(j, i, f"{val:,.0f}", ha="center", va="center",
                        fontsize=6.5, color=cor)
    plt.colorbar(im, ax=ax, label="Total de Passageiros", shrink=0.85)
    ax.set_title("Passageiros por Hora × Linha (Top 10)",
                 fontsize=13, fontweight="bold", color=AZUL_ESC, pad=12)
    _rodape(fig)
    fig.tight_layout(rect=[0, 0.04, 1, 1])
    return fig


def pag_movimentacao_hora(mv):
    """Tabela: hora | total passageiros | % do dia | linhas distintas."""
    if mv is None or mv.empty:
        return []

    grp = mv.groupby("hora_int").agg(
        passageiros=("passageiros", "sum"),
        linhas=("linha_cod", "nunique"),
        viagens=("id" if "id" in mv.columns else "hora", "count"),
    ).reset_index().sort_values("hora_int")
    total_geral = grp["passageiros"].sum()
    grp["pct"] = grp["passageiros"] / total_geral * 100 if total_geral > 0 else 0

    headers = ["Hora", "Total Passageiros", "% do dia", "Linhas", "Viagens"]
    rows = []
    for _, r in grp.iterrows():
        rows.append([f"{int(r['hora_int']):02d}:00",
                     br(r["passageiros"], 0), pct(r["pct"]),
                     str(int(r["linhas"])), str(int(r["viagens"]))])

    fig = plt.figure(figsize=A4L)
    _titulo_pagina(fig, "Movimentação por Hora do Dia",
                   "Total de passageiros, participação e viagens por faixa horária")
    _tabela(fig, headers, rows, [0.10, 0.20, 0.13, 0.12, 0.12], top=0.90)
    _rodape(fig)
    return [fig]


# ─── montagem do PDF ──────────────────────────────────────────────────────────

def gerar_relatorio(saida: Path, anos_filtro=None):
    print("Carregando dados do banco...")
    dd, vl, pl, mv = carregar_dados(anos_filtro)
    print(f"  demanda_diaria : {len(dd)} registros válidos "
          f"({dd['data'].min().date()} → {dd['data'].max().date()})")
    if vl is not None:
        print(f"  viagens_por_linha: {len(vl)} registros, "
              f"{vl['linha_cod'].nunique()} linhas")
    if pl is not None:
        print(f"  passageiros_por_linha: {len(pl)} registros, "
              f"{pl['linha_cod'].nunique()} linhas, "
              f"{pl['data'].nunique()} dias")
    if mv is not None:
        print(f"  movimentacao_viagem: {len(mv)} viagens, "
              f"{mv['hora_int'].nunique()} faixas horárias")

    print(f"\nGerando PDF: {saida}")

    with PdfPages(saida) as pdf:

        def salvar(fig_or_list):
            if fig_or_list is None:
                return
            figs = fig_or_list if isinstance(fig_or_list, list) else [fig_or_list]
            for f in figs:
                pdf.savefig(f, bbox_inches="tight")
                plt.close(f)

        # ── capa ──
        print("  → Capa")
        salvar(fig_capa(dd, vl, pl, mv, anos_filtro))

        # ── tabelas estatísticas ──
        print("  → Tabela: estatísticas descritivas por categoria")
        salvar(pag_descritivas(dd))

        print("  → Tabela: por dia da semana (geral + por ano)")
        salvar(pag_dia_semana(dd))

        print("  → Tabela: estatísticas mensais")
        salvar(pag_mensal(dd))

        print("  → Tabela: totais anuais")
        salvar(pag_anual(dd))

        if vl is not None:
            print("  → Tabela: viagens por linha")
            salvar(pag_linhas(vl))

        if pl is not None:
            print("  → Tabela: passageiros por linha (estatísticas)")
            salvar(pag_passageiros_por_linha(pl))
            print("  → Tabela: passageiros por linha por dia")
            salvar(pag_passageiros_dia_linha(pl))

        if mv is not None:
            print("  → Tabela: movimentação por hora")
            salvar(pag_movimentacao_hora(mv))

        # ── gráficos ──
        print("  → Gráfico: série temporal diária")
        salvar(g_serie_temporal(dd))

        print("  → Gráfico: totais anuais")
        salvar(g_total_anual(dd))

        print("  → Gráfico: média mensal por ano")
        salvar(g_media_mensal(dd))

        print("  → Gráfico: total mensal por categoria")
        salvar(g_total_mensal(dd))

        print("  → Gráfico: mínimo/média/máximo mensal")
        salvar(g_minmax_mensal(dd))

        print("  → Gráfico: média por dia da semana (geral + por ano)")
        salvar(g_media_dia_semana(dd))

        print("  → Gráfico: boxplot por dia da semana")
        salvar(g_boxplot_dia_semana(dd))

        print("  → Gráfico: heatmap dia × mês")
        salvar(g_heatmap(dd))

        print("  → Gráfico: histograma total diário")
        salvar(g_histograma(dd))

        if vl is not None:
            print("  → Gráfico: top 15 linhas por viagens")
            salvar(g_top_linhas(vl))

            print("  → Gráfico: viagens por dia da semana — top 5 linhas")
            salvar(g_viagens_linha_dia(vl))

        if pl is not None:
            print("  → Gráfico: top 15 linhas por passageiros")
            salvar(g_top_passageiros_linha(pl))

            print("  → Gráfico: evolução mensal de passageiros — top 5 linhas")
            salvar(g_passageiros_linha_evolucao(pl))

            print("  → Gráfico: média por dia da semana — top 5 linhas")
            salvar(g_passageiros_dia_semana_linha(pl))

        if mv is not None:
            print("  → Gráfico: passageiros por hora do dia")
            salvar(g_passageiros_por_hora(mv))

            print("  → Gráfico: heatmap hora × linha")
            salvar(g_heatmap_hora_linha(mv))

        # metadata do PDF
        d = pdf.infodict()
        d["Title"] = "Relatório de Demanda de Passageiros — TDMax Caraguatatuba"
        d["Author"] = "TDMax Downloader — Transdata Smart"
        d["Subject"] = "Análise estatística de bilhetagem eletrônica"
        d["Keywords"] = "TDMax, bilhetagem, passageiros, Caraguatatuba"
        d["CreationDate"] = datetime.now()

    print(f"\nPDF gerado com sucesso: {saida.resolve()}")


# ─── entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Gera relatório PDF de demanda de passageiros (TDMax)")
    parser.add_argument("--saida", default=None,
                        help="Nome do arquivo PDF de saída")
    parser.add_argument("--anos", nargs="+", type=int, metavar="ANO",
                        help="Filtrar por um ou mais anos (ex: --anos 2025 2026)")
    args = parser.parse_args()

    anos_filtro = args.anos if args.anos else None

    if args.saida:
        nome_saida = args.saida
    elif anos_filtro:
        nome_saida = "relatorio_tdmax_" + "_".join(str(a) for a in sorted(anos_filtro)) + ".pdf"
    else:
        nome_saida = "relatorio_tdmax.pdf"

    saida = Path(nome_saida)
    if not saida.is_absolute():
        saida = Path(__file__).parent / saida

    gerar_relatorio(saida, anos_filtro)
