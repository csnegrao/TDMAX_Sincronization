"""
Análise Estatística — Demanda de Passageiros (TDMax / Caraguatatuba)
Gera estatísticas descritivas e gráficos a partir do banco demanda.db
"""

import sys
import io
import sqlite3
import warnings
import numpy as np

# força UTF-8 no stdout (Windows cp1252 -> quebra acentos)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from scipy import stats
from pathlib import Path

warnings.filterwarnings("ignore")
matplotlib.rcParams["figure.dpi"] = 130
matplotlib.rcParams["font.family"] = "DejaVu Sans"

DB_PATH = Path(__file__).parent / "demanda.db"
OUT_DIR = Path(__file__).parent / "analise_graficos"
OUT_DIR.mkdir(exist_ok=True)

CATEGORIAS = ["Comum", "Escolar", "Funcion.", "Gratuitos", "Integ.",
              "Pag/Cartao", "Pagantes", "VT", "Total"]

DIAS_PT = {
    "Monday": "Segunda", "Tuesday": "Terça", "Wednesday": "Quarta",
    "Thursday": "Quinta", "Friday": "Sexta", "Saturday": "Sábado",
    "Sunday": "Domingo",
}

MESES_PT = {
    1: "Jan", 2: "Fev", 3: "Mar", 4: "Abr", 5: "Mai", 6: "Jun",
    7: "Jul", 8: "Ago", 9: "Set", 10: "Out", 11: "Nov", 12: "Dez",
}

# ── paleta ──────────────────────────────────────────────────────────────────
PALETTE = plt.cm.tab10.colors


def br(n: float) -> str:
    """Formata número com separadores brasileiros."""
    if pd.isna(n):
        return "—"
    return f"{n:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ─────────────────────────────────────────────────────────────────────────────
# 1. CARREGA DADOS
# ─────────────────────────────────────────────────────────────────────────────
def carregar_dados():
    conn = sqlite3.connect(DB_PATH)

    dd = pd.read_sql_query("SELECT * FROM demanda_diaria ORDER BY data", conn)
    dd["data"] = pd.to_datetime(dd["data"])
    dd["ano"] = dd["data"].dt.year
    dd["mes_num"] = dd["data"].dt.month
    dd["mes_nome"] = dd["mes_num"].map(MESES_PT)
    dd["dia_semana_pt"] = dd["dia_semana"].map(DIAS_PT)
    dd["ano_mes"] = dd["data"].dt.to_period("M")
    dd = dd[dd["Total"] > 0].copy()

    try:
        vl = pd.read_sql_query("SELECT * FROM viagens_por_linha", conn)
        vl["data"] = pd.to_datetime(vl["data"])
        vl["viagens"] = pd.to_numeric(vl["viagens"], errors="coerce").fillna(0)
        vl["dia_semana_pt"] = vl["data"].dt.day_name().map(DIAS_PT)
    except Exception:
        vl = None

    try:
        pl = pd.read_sql_query("SELECT * FROM passageiros_por_linha", conn)
        pl["data"] = pd.to_datetime(pl["data"])
        pl["passageiros"] = pd.to_numeric(pl["passageiros"], errors="coerce").fillna(0)
        pl["dia_semana_pt"] = pl["data"].dt.day_name().map(DIAS_PT)
        pl["ano_mes"] = pl["data"].dt.to_period("M")
    except Exception:
        pl = None

    try:
        mv = pd.read_sql_query("SELECT * FROM movimentacao_viagem", conn)
        mv["data"] = pd.to_datetime(mv["data"])
        mv["passageiros"] = pd.to_numeric(mv["passageiros"], errors="coerce").fillna(0)
        mv["hora_int"] = pd.to_numeric(mv["hora"].str[:2], errors="coerce")
    except Exception:
        mv = None

    conn.close()
    return dd, vl, pl, mv


# ─────────────────────────────────────────────────────────────────────────────
# 2. ESTATÍSTICAS DESCRITIVAS
# ─────────────────────────────────────────────────────────────────────────────
def estatisticas_descritivas(dd: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for col in CATEGORIAS:
        serie = dd[col].dropna()
        mode_result = stats.mode(serie, keepdims=True)
        rows.append({
            "Categoria": col,
            "N": len(serie),
            "Média": serie.mean(),
            "Mediana": serie.median(),
            "Moda": mode_result.mode[0],
            "Desvio Padrão": serie.std(),
            "Mínimo": serie.min(),
            "Máximo": serie.max(),
            "P25": serie.quantile(0.25),
            "P75": serie.quantile(0.75),
            "Coef.Variação %": (serie.std() / serie.mean() * 100) if serie.mean() else 0,
        })
    return pd.DataFrame(rows).set_index("Categoria")


def estatisticas_por_dia_semana(dd: pd.DataFrame) -> pd.DataFrame:
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    grp = dd.groupby("dia_semana_pt")["Total"]
    tab = grp.agg(
        Media="mean",
        Mediana="median",
        DesvPad="std",
        Minimo="min",
        Maximo="max",
        N="count",
    ).reindex([d for d in ordem if d in grp.groups])
    return tab


def estatisticas_por_mes(dd: pd.DataFrame) -> pd.DataFrame:
    grp = dd.groupby(["ano", "mes_num", "mes_nome"])["Total"]
    tab = grp.agg(
        Media="mean",
        Mediana="median",
        DesvPad="std",
        Minimo="min",
        Maximo="max",
        Total_Mes="sum",
        N="count",
    ).reset_index().sort_values(["ano", "mes_num"])
    return tab


def estatisticas_por_linha(vl: pd.DataFrame) -> pd.DataFrame:
    grp = vl.groupby(["linha_cod", "linha_nome"])["viagens"]
    tab = grp.agg(
        Media="mean",
        Mediana="median",
        DesvPad="std",
        Minimo="min",
        Maximo="max",
        Total="sum",
        N_dias="count",
    ).reset_index().sort_values("Total", ascending=False)
    return tab


def estatisticas_passageiros_por_linha(pl: pd.DataFrame) -> pd.DataFrame:
    grp = pl.groupby("linha_cod")["passageiros"]
    tab = grp.agg(
        Media="mean",
        Mediana="median",
        DesvPad="std",
        Minimo="min",
        Maximo="max",
        Total="sum",
        N_dias="count",
    ).reset_index().sort_values("Total", ascending=False)
    return tab


def estatisticas_por_hora(mv: pd.DataFrame) -> pd.DataFrame:
    grp = mv.groupby("hora_int")["passageiros"]
    tab = grp.agg(
        Total="sum",
        Media="mean",
        Mediana="median",
        DesvPad="std",
        N_viagens="count",
    ).reset_index().sort_values("hora_int")
    total_geral = tab["Total"].sum()
    tab["Pct"] = tab["Total"] / total_geral * 100 if total_geral > 0 else 0
    return tab


# ─────────────────────────────────────────────────────────────────────────────
# 3. IMPRESSÃO DE RESULTADOS
# ─────────────────────────────────────────────────────────────────────────────
def imprimir_estatisticas(dd, vl, pl, mv):
    sep = "=" * 72

    print(f"\n{sep}")
    print("  ANÁLISE ESTATÍSTICA — DEMANDA DE PASSAGEIROS (TDMax Caraguatatuba)")
    print(f"  Periodo: {dd['data'].min().date()} ate {dd['data'].max().date()}")
    print(f"  Registros válidos: {len(dd):,}  |  Banco: {DB_PATH.name}")
    print(sep)

    # ── Descritivas gerais ──────────────────────────────────────────────────
    ed = estatisticas_descritivas(dd)
    print("\n── ESTATÍSTICAS DESCRITIVAS POR CATEGORIA ──")
    print(f"{'Categoria':<14} {'N':>5} {'Média':>10} {'Mediana':>10} "
          f"{'Moda':>10} {'Desv.Pad':>10} {'Mín':>10} {'Máx':>10} {'CV%':>7}")
    print("-" * 90)
    for cat, row in ed.iterrows():
        print(f"{cat:<14} {int(row['N']):>5} {br(row['Média']):>10} "
              f"{br(row['Mediana']):>10} {br(row['Moda']):>10} "
              f"{br(row['Desvio Padrão']):>10} {br(row['Mínimo']):>10} "
              f"{br(row['Máximo']):>10} {row['Coef.Variação %']:>6.1f}%")

    # ── Por dia da semana ───────────────────────────────────────────────────
    eds = estatisticas_por_dia_semana(dd)
    print("\n── TOTAL DE PASSAGEIROS POR DIA DA SEMANA ──")
    print(f"{'Dia':<12} {'N':>5} {'Média':>10} {'Mediana':>10} "
          f"{'Desv.Pad':>10} {'Mín':>10} {'Máx':>10}")
    print("-" * 72)
    for dia, row in eds.iterrows():
        print(f"{dia:<12} {int(row['N']):>5} {br(row['Media']):>10} "
              f"{br(row['Mediana']):>10} {br(row['DesvPad']):>10} "
              f"{br(row['Minimo']):>10} {br(row['Maximo']):>10}")

    # ── Por mês ─────────────────────────────────────────────────────────────
    edm = estatisticas_por_mes(dd)
    print("\n── TOTAL DE PASSAGEIROS POR MÊS ──")
    print(f"{'Ano-Mês':<12} {'N':>5} {'Média/dia':>11} {'Mediana':>10} "
          f"{'Desv.Pad':>10} {'Mín':>10} {'Máx':>10} {'Total Mês':>12}")
    print("-" * 84)
    for _, row in edm.iterrows():
        label = f"{int(row['ano'])}-{row['mes_nome']}"
        print(f"{label:<12} {int(row['N']):>5} {br(row['Media']):>11} "
              f"{br(row['Mediana']):>10} {br(row['DesvPad']):>10} "
              f"{br(row['Minimo']):>10} {br(row['Maximo']):>10} "
              f"{br(row['Total_Mes']):>12}")

    # ── Viagens por linha ───────────────────────────────────────────────────
    if vl is not None:
        epl = estatisticas_por_linha(vl)
        print("\n── VIAGENS POR LINHA (top 20 por total) ──")
        print(f"{'Cod':<6} {'Nome':<40} {'N':>5} {'Média':>8} {'Mediana':>8} "
              f"{'Desv.Pad':>9} {'Mín':>6} {'Máx':>6} {'Total':>10}")
        print("-" * 110)
        for _, row in epl.head(20).iterrows():
            nome = str(row["linha_nome"])[:38]
            print(f"{row['linha_cod']:<6} {nome:<40} {int(row['N_dias']):>5} "
                  f"{br(row['Media']):>8} {br(row['Mediana']):>8} "
                  f"{br(row['DesvPad']):>9} {int(row['Minimo']):>6} "
                  f"{int(row['Maximo']):>6} {int(row['Total']):>10}")

    # ── Passageiros por linha ───────────────────────────────────────────────
    if pl is not None:
        eppl = estatisticas_passageiros_por_linha(pl)
        print("\n── PASSAGEIROS POR LINHA (top 20 por total) ──")
        print(f"{'Cod':<8} {'N dias':>7} {'Média/dia':>11} {'Mediana':>10} "
              f"{'Desv.Pad':>10} {'Mín':>8} {'Máx':>8} {'Total':>12}")
        print("-" * 82)
        for _, row in eppl.head(20).iterrows():
            print(f"{row['linha_cod']:<8} {int(row['N_dias']):>7} "
                  f"{br(row['Media']):>11} {br(row['Mediana']):>10} "
                  f"{br(row['DesvPad']):>10} {int(row['Minimo']):>8} "
                  f"{int(row['Maximo']):>8} {int(row['Total']):>12}")

    # ── Passageiros por hora ────────────────────────────────────────────────
    if mv is not None:
        eph = estatisticas_por_hora(mv)
        print("\n── PASSAGEIROS POR HORA DO DIA ──")
        print(f"{'Hora':>6} {'N viagens':>10} {'Total':>10} {'%':>7} "
              f"{'Média/viag':>12} {'Mediana':>10}")
        print("-" * 60)
        for _, row in eph.iterrows():
            print(f"{int(row['hora_int']):02d}:00 {int(row['N_viagens']):>10} "
                  f"{int(row['Total']):>10} {row['Pct']:>6.1f}% "
                  f"{br(row['Media']):>12} {br(row['Mediana']):>10}")

    print(f"\n{sep}")
    print("  Gráficos salvos em:", OUT_DIR)
    print(sep)


# ─────────────────────────────────────────────────────────────────────────────
# 4. GRÁFICOS
# ─────────────────────────────────────────────────────────────────────────────
def salvar(fig, nome):
    path = OUT_DIR / nome
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    print(f"  ✓ {path.name}")


def g1_serie_temporal(dd):
    """Série temporal diária do total de passageiros."""
    fig, ax = plt.subplots(figsize=(14, 5))
    ax.plot(dd["data"], dd["Total"], lw=0.8, color="#1f77b4", alpha=0.7)
    # média móvel 30 dias
    ma30 = dd["Total"].rolling(30, center=True).mean()
    ax.plot(dd["data"], ma30, lw=2, color="#d62728", label="Média móvel 30 dias")
    ax.set_title("Total de Passageiros por Dia", fontsize=14, fontweight="bold")
    ax.set_ylabel("Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "01_serie_temporal.png")


def g2_boxplot_dia_semana(dd):
    """Boxplot por dia da semana."""
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    dados = [dd.loc[dd["dia_semana_pt"] == d, "Total"].values for d in ordem
             if d in dd["dia_semana_pt"].values]
    labels = [d for d in ordem if d in dd["dia_semana_pt"].values]

    fig, ax = plt.subplots(figsize=(10, 5))
    bp = ax.boxplot(dados, labels=labels, patch_artist=True, medianprops={"color": "black", "lw": 2})
    for patch, c in zip(bp["boxes"], PALETTE):
        patch.set_facecolor(c)
        patch.set_alpha(0.7)
    ax.set_title("Distribuição de Passageiros por Dia da Semana", fontsize=13, fontweight="bold")
    ax.set_ylabel("Total de Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "02_boxplot_dia_semana.png")


def g3_media_por_dia_semana(dd):
    """Barras: média + desvio padrão por dia da semana."""
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    grp = dd.groupby("dia_semana_pt")["Total"].agg(["mean", "std"]).reindex(
        [d for d in ordem if d in dd["dia_semana_pt"].unique()])

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar(grp.index, grp["mean"], yerr=grp["std"], capsize=5,
                  color=PALETTE[:len(grp)], alpha=0.8, edgecolor="white")
    for bar, v in zip(bars, grp["mean"]):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 50,
                f"{v:,.0f}", ha="center", va="bottom", fontsize=9)
    ax.set_title("Média de Passageiros por Dia da Semana\n(barras de erro = desvio padrão)",
                 fontsize=13, fontweight="bold")
    ax.set_ylabel("Média de Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "03_media_dia_semana.png")


def g4_media_mensal(dd):
    """Média mensal de passageiros por ano."""
    anos = sorted(dd["ano"].unique())
    fig, ax = plt.subplots(figsize=(13, 5))
    for i, ano in enumerate(anos):
        sub = dd[dd["ano"] == ano].groupby("mes_num")["Total"].mean()
        ax.plot(sub.index, sub.values, marker="o", lw=2, label=str(ano),
                color=PALETTE[i % len(PALETTE)])
    ax.set_title("Média Diária de Passageiros por Mês e Ano", fontsize=13, fontweight="bold")
    ax.set_ylabel("Média de Passageiros/dia")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.set_xticks(range(1, 13))
    ax.set_xticklabels(list(MESES_PT.values()))
    ax.legend(title="Ano")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    salvar(fig, "04_media_mensal_por_ano.png")


def g5_total_mensal(dd):
    """Total mensal de passageiros empilhado por categoria (sem Total)."""
    cats = [c for c in CATEGORIAS if c != "Total"]
    edm = dd.groupby("ano_mes")[cats].sum().reset_index()
    edm["ano_mes_str"] = edm["ano_mes"].astype(str)

    fig, ax = plt.subplots(figsize=(14, 6))
    bottom = np.zeros(len(edm))
    for i, cat in enumerate(cats):
        vals = edm[cat].values
        bars = ax.bar(edm["ano_mes_str"], vals, bottom=bottom,
                      label=cat, color=PALETTE[i % len(PALETTE)], alpha=0.85)
        bottom += vals
    ax.set_title("Total Mensal de Passageiros por Categoria", fontsize=13, fontweight="bold")
    ax.set_ylabel("Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.set_xticklabels(edm["ano_mes_str"], rotation=45, ha="right", fontsize=8)
    ax.legend(loc="upper left", fontsize=8, ncol=2)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "05_total_mensal_categorias.png")


def g6_histograma_total(dd):
    """Histograma + curva KDE do total diário."""
    serie = dd["Total"].dropna()
    fig, ax = plt.subplots(figsize=(9, 5))
    n, bins, patches = ax.hist(serie, bins=40, color="#1f77b4", alpha=0.7, edgecolor="white")
    # linhas de referência
    for val, label, cor in [
        (serie.mean(), f"Média {br(serie.mean())}", "#d62728"),
        (serie.median(), f"Mediana {br(serie.median())}", "#2ca02c"),
        (stats.mode(serie, keepdims=True).mode[0], f"Moda {br(stats.mode(serie, keepdims=True).mode[0])}", "#ff7f0e"),
    ]:
        ax.axvline(val, color=cor, lw=2, linestyle="--", label=label)
    ax.set_title("Distribuição do Total Diário de Passageiros", fontsize=13, fontweight="bold")
    ax.set_xlabel("Total de Passageiros")
    ax.set_ylabel("Frequência (dias)")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    salvar(fig, "06_histograma_total.png")


def g7_heatmap_dia_mes(dd):
    """Heatmap: dia da semana × mês (média de passageiros)."""
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    pivot = dd.pivot_table(values="Total", index="dia_semana_pt", columns="mes_nome",
                           aggfunc="mean")
    # reordena linhas e colunas
    pivot = pivot.reindex([d for d in ordem if d in pivot.index])
    meses_presentes = [m for m in MESES_PT.values() if m in pivot.columns]
    pivot = pivot[meses_presentes]

    fig, ax = plt.subplots(figsize=(14, 5))
    im = ax.imshow(pivot.values, aspect="auto", cmap="YlOrRd")
    ax.set_xticks(range(len(pivot.columns)))
    ax.set_xticklabels(pivot.columns, rotation=45, ha="right")
    ax.set_yticks(range(len(pivot.index)))
    ax.set_yticklabels(pivot.index)
    for i in range(pivot.shape[0]):
        for j in range(pivot.shape[1]):
            val = pivot.values[i, j]
            if not np.isnan(val):
                ax.text(j, i, f"{val:,.0f}", ha="center", va="center",
                        fontsize=7, color="black" if val < pivot.values.max() * 0.7 else "white")
    plt.colorbar(im, ax=ax, label="Média de Passageiros")
    ax.set_title("Heatmap: Média de Passageiros por Dia da Semana × Mês", fontsize=13, fontweight="bold")
    fig.tight_layout()
    salvar(fig, "07_heatmap_dia_mes.png")


def g8_top_linhas_viagens(vl):
    """Barras horizontais: top 15 linhas por total de viagens."""
    epl = estatisticas_por_linha(vl).head(15)
    fig, ax = plt.subplots(figsize=(10, 7))
    bars = ax.barh(epl["linha_nome"].str[:35] + " (" + epl["linha_cod"] + ")",
                   epl["Total"], color=PALETTE[0], alpha=0.8)
    for bar, v in zip(bars, epl["Total"]):
        ax.text(bar.get_width() + 50, bar.get_y() + bar.get_height() / 2,
                f"{v:,.0f}", va="center", fontsize=8)
    ax.set_title("Top 15 Linhas por Total de Viagens", fontsize=13, fontweight="bold")
    ax.set_xlabel("Total de Viagens")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "08_top_linhas_viagens.png")


def g9_boxplot_linhas(vl):
    """Boxplot das 10 linhas com mais registros."""
    top10 = (vl.groupby("linha_cod")["viagens"].count()
             .sort_values(ascending=False).head(10).index.tolist())
    sub = vl[vl["linha_cod"].isin(top10)]
    nomes = sub.groupby("linha_cod")["linha_nome"].first()
    dados = [sub.loc[sub["linha_cod"] == c, "viagens"].values for c in top10]
    labels = [f"{c}\n{nomes[c][:18]}" for c in top10]

    fig, ax = plt.subplots(figsize=(13, 6))
    bp = ax.boxplot(dados, labels=labels, patch_artist=True,
                    medianprops={"color": "black", "lw": 2})
    for patch, c in zip(bp["boxes"], PALETTE):
        patch.set_facecolor(c)
        patch.set_alpha(0.7)
    ax.set_title("Distribuição de Viagens por Dia — Top 10 Linhas", fontsize=13, fontweight="bold")
    ax.set_ylabel("Viagens por dia")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "09_boxplot_linhas.png")


def g10_minmax_mensal(dd):
    """Linha com mínimo, médio e máximo mensal."""
    edm = dd.groupby("ano_mes")["Total"].agg(["min", "mean", "max"]).reset_index()
    edm["label"] = edm["ano_mes"].astype(str)

    fig, ax = plt.subplots(figsize=(14, 5))
    ax.fill_between(edm["label"], edm["min"], edm["max"], alpha=0.2, color="#1f77b4", label="Intervalo min-máx")
    ax.plot(edm["label"], edm["mean"], lw=2, color="#1f77b4", marker="o", ms=4, label="Média mensal")
    ax.plot(edm["label"], edm["min"], lw=1, color="#d62728", linestyle="--", label="Mínimo")
    ax.plot(edm["label"], edm["max"], lw=1, color="#2ca02c", linestyle="--", label="Máximo")
    ax.set_title("Mínimo, Média e Máximo Diário por Mês", fontsize=13, fontweight="bold")
    ax.set_ylabel("Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.set_xticklabels(edm["label"], rotation=45, ha="right", fontsize=8)
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    salvar(fig, "10_minmax_mensal.png")


def g11_desvio_padrao_categorias(dd):
    """Barras: desvio padrão por categoria."""
    ed = estatisticas_descritivas(dd)
    fig, ax = plt.subplots(figsize=(10, 5))
    cats = ed.index.tolist()
    desvios = ed["Desvio Padrão"].values
    bars = ax.bar(cats, desvios, color=PALETTE[:len(cats)], alpha=0.8, edgecolor="white")
    for bar, v in zip(bars, desvios):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 10,
                f"{v:,.0f}", ha="center", va="bottom", fontsize=9)
    ax.set_title("Desvio Padrão por Categoria de Passageiros", fontsize=13, fontweight="bold")
    ax.set_ylabel("Desvio Padrão")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "11_desvio_padrao_categorias.png")


def g12_media_viagens_linha_dia(vl):
    """Média de viagens por dia da semana para as 5 maiores linhas."""
    top5 = (vl.groupby("linha_cod")["viagens"].sum()
            .sort_values(ascending=False).head(5).index.tolist())
    sub = vl[vl["linha_cod"].isin(top5)].copy()
    sub["dia_semana"] = sub["data"].dt.day_name().map(DIAS_PT)
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]
    nomes = sub.groupby("linha_cod")["linha_nome"].first()

    fig, ax = plt.subplots(figsize=(12, 5))
    x = np.arange(len(ordem))
    width = 0.15
    for i, cod in enumerate(top5):
        grp = sub[sub["linha_cod"] == cod].groupby("dia_semana")["viagens"].mean()
        vals = [grp.get(d, 0) for d in ordem]
        ax.bar(x + i * width, vals, width, label=f"{cod} — {nomes[cod][:20]}",
               color=PALETTE[i], alpha=0.8)
    ax.set_xticks(x + width * 2)
    ax.set_xticklabels(ordem)
    ax.set_title("Média de Viagens por Dia da Semana — Top 5 Linhas", fontsize=13, fontweight="bold")
    ax.set_ylabel("Média de Viagens")
    ax.legend(fontsize=8)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "12_viagens_linha_dia_semana.png")


def g13_top_passageiros_linha(pl):
    """Barras horizontais: top 15 linhas por total de passageiros."""
    eppl = estatisticas_passageiros_por_linha(pl).head(15)
    fig, ax = plt.subplots(figsize=(10, 7))
    bars = ax.barh(eppl["linha_cod"], eppl["Total"],
                   color=PALETTE[1], alpha=0.82, edgecolor="white")
    for bar, v in zip(bars, eppl["Total"]):
        ax.text(bar.get_width() + 50, bar.get_y() + bar.get_height() / 2,
                f"{v:,.0f}", va="center", fontsize=8)
    ax.set_title("Top 15 Linhas por Total de Passageiros", fontsize=13, fontweight="bold")
    ax.set_xlabel("Total de Passageiros")
    ax.xaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.invert_yaxis()
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "13_top_passageiros_linha.png")


def g14_passageiros_por_hora(mv):
    """Barras: total de passageiros por hora do dia."""
    eph = estatisticas_por_hora(mv)
    fig, ax = plt.subplots(figsize=(13, 5))
    bars = ax.bar(eph["hora_int"], eph["Total"],
                  color=PALETTE[0], alpha=0.82, edgecolor="white", width=0.7)
    for bar, v in zip(bars, eph["Total"]):
        if v > eph["Total"].max() * 0.05:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 20,
                    f"{v:,.0f}", ha="center", va="bottom", fontsize=7)
    ax.set_title("Passageiros por Hora do Dia", fontsize=13, fontweight="bold")
    ax.set_xlabel("Hora")
    ax.set_ylabel("Total de Passageiros")
    ax.set_xticks(range(0, 24))
    ax.set_xticklabels([f"{h:02d}h" for h in range(24)], rotation=45, fontsize=8)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "14_passageiros_por_hora.png")


def g15_heatmap_hora_linha(mv):
    """Heatmap: hora × top 10 linhas por passageiros."""
    top10 = (mv.groupby("linha_cod")["passageiros"].sum()
             .sort_values(ascending=False).head(10).index.tolist())
    sub = mv[mv["linha_cod"].isin(top10)]
    pivot = sub.pivot_table(values="passageiros", index="hora_int",
                            columns="linha_cod", aggfunc="sum", fill_value=0)
    pivot = pivot.reindex(sorted(pivot.index))

    vmax = pivot.values.max() if pivot.values.max() > 0 else 1
    fig, ax = plt.subplots(figsize=(13, 6))
    im = ax.imshow(pivot.values, aspect="auto", cmap="YlOrRd",
                   vmin=0, vmax=vmax)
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
    plt.colorbar(im, ax=ax, label="Passageiros", shrink=0.85)
    ax.set_title("Heatmap: Passageiros por Hora × Linha (Top 10)", fontsize=13, fontweight="bold")
    fig.tight_layout()
    salvar(fig, "15_heatmap_hora_linha.png")


def g16_passageiros_dia_semana_linha(pl):
    """Barras agrupadas: média de passageiros por dia da semana — top 5 linhas."""
    top5 = (pl.groupby("linha_cod")["passageiros"].sum()
            .sort_values(ascending=False).head(5).index.tolist())
    sub = pl[pl["linha_cod"].isin(top5)].copy()
    ordem = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

    fig, ax = plt.subplots(figsize=(12, 5))
    x = np.arange(len(ordem))
    width = 0.15
    for i, cod in enumerate(top5):
        grp = sub[sub["linha_cod"] == cod].groupby("dia_semana_pt")["passageiros"].mean()
        vals = [grp.get(d, 0) for d in ordem]
        ax.bar(x + i * width, vals, width, label=f"Linha {cod}",
               color=PALETTE[i % len(PALETTE)], alpha=0.82)
    ax.set_xticks(x + width * 2)
    ax.set_xticklabels(ordem)
    ax.set_title("Média de Passageiros por Dia da Semana — Top 5 Linhas",
                 fontsize=13, fontweight="bold")
    ax.set_ylabel("Média de Passageiros")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{x:,.0f}"))
    ax.legend(fontsize=8)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    salvar(fig, "16_passageiros_dia_semana_linha.png")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("\nCarregando dados do banco...")
    dd, vl, pl, mv = carregar_dados()

    resumo = [f"demanda_diaria: {len(dd)}"]
    if vl is not None: resumo.append(f"viagens_por_linha: {len(vl)}")
    if pl is not None: resumo.append(f"passageiros_por_linha: {len(pl)}")
    if mv is not None: resumo.append(f"movimentacao_viagem: {len(mv)}")
    print("  " + "  |  ".join(resumo))

    imprimir_estatisticas(dd, vl, pl, mv)

    print("\nGerando gráficos...")
    g1_serie_temporal(dd)
    g2_boxplot_dia_semana(dd)
    g3_media_por_dia_semana(dd)
    g4_media_mensal(dd)
    g5_total_mensal(dd)
    g6_histograma_total(dd)
    g7_heatmap_dia_mes(dd)
    if vl is not None:
        g8_top_linhas_viagens(vl)
        g9_boxplot_linhas(vl)
        g12_media_viagens_linha_dia(vl)
    g10_minmax_mensal(dd)
    g11_desvio_padrao_categorias(dd)
    if pl is not None:
        g13_top_passageiros_linha(pl)
        g16_passageiros_dia_semana_linha(pl)
    if mv is not None:
        g14_passageiros_por_hora(mv)
        g15_heatmap_hora_linha(mv)

    print(f"\nConcluído! {len(list(OUT_DIR.glob('*.png')))} gráficos salvos em: {OUT_DIR}")
