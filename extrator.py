import re
import sqlite3
import pandas as pd
import fitz  # pymupdf
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import seaborn as sns

# ── CONFIGURAÇÃO VISUAL ──────────────────────────────────────────────────────
sns.set_theme(style="whitegrid", palette="tab10")
plt.rcParams["figure.figsize"] = (14, 6)
plt.rcParams["font.size"] = 11

# ── 1. EXTRAIR DADOS DO PDF ──────────────────────────────────────────────────

def limpar_numero(valor: str) -> float:
    valor = valor.strip().replace(".", "").replace(",00", "").replace(",", ".")
    try:
        return float(valor)
    except ValueError:
        return 0.0

def parsear_pdf(caminho_pdf: str) -> pd.DataFrame:
    doc = fitz.open(caminho_pdf)
    registros = []

    categorias = {
        "Comum":      r"Comum\s+([\d\.,\s]+?)(?=Escolar)",
        "Escolar":    r"Escolar\s+([\d\.,\s]+?)(?=Funcion\.)",
        "Funcion.":   r"Funcion\.\s+([\d\.,\s]+?)(?=Gratuitos)",
        "Gratuitos":  r"Gratuitos\s+([\d\.,\s]+?)(?=Integ\.)",
        "Integ.":     r"Integ\.\s+([\d\.,\s]+?)(?=Pag/Cart)",
        "Pag/Cartao": r"Pag/Cart[ãa]o\s+([\d\.,\s]+?)(?=Pagantes)",
        "Pagantes":   r"Pagantes\s+([\d\.,\s]+?)(?=VT)",
        "VT":         r"VT\s+([\d\.,\s]+?)(?=Total)",
        "Total":      r"Total\s+([\d\.,\s]+?)(?=\*)",
    }

    for pagina in doc:
        texto = pagina.get_text()

        # Ignora a última página (totais anuais)
        if "Total\n" in texto and "687.902" in texto:
            continue

        if "Demanda por Dia" not in texto:
            continue

        datas = re.findall(r"\d{2}/\d{2}/\d{4}", texto)
        if not datas:
            continue

        n = len(datas)
        dados_cat = {}

        for col, padrao in categorias.items():
            match = re.search(padrao, texto, re.DOTALL)
            if match:
                numeros = re.findall(r"[\d]+(?:[.,]\d+)*", match.group(1))
                valores = [limpar_numero(x) for x in numeros[:n]]
                # Completa com zeros se necessário
                while len(valores) < n:
                    valores.append(0.0)
                dados_cat[col] = valores
            else:
                dados_cat[col] = [0.0] * n

        for i, data in enumerate(datas):
            registro = {"data": data}
            for col in categorias:
                registro[col] = dados_cat[col][i]
            registros.append(registro)

    doc.close()

    df = pd.DataFrame(registros)
    df["data"] = pd.to_datetime(df["data"], format="%d/%m/%Y")
    df = df.sort_values("data").drop_duplicates(subset="data").reset_index(drop=True)
    df["mes"] = df["data"].dt.month
    df["mes_nome"] = df["data"].dt.strftime("%b")
    df["dia_semana"] = df["data"].dt.day_name()
    return df

# ── 2. SALVAR NO BANCO ───────────────────────────────────────────────────────

def salvar_banco(df: pd.DataFrame, caminho_db: str = "demanda.db"):
    conn = sqlite3.connect(caminho_db)
    df.to_sql("demanda_diaria", conn, if_exists="replace", index=False)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_data ON demanda_diaria(data)")
    conn.commit()
    conn.close()
    print(f"✅ Banco salvo em: {caminho_db} ({len(df)} registros)")

# ── 3. GRÁFICOS ──────────────────────────────────────────────────────────────

def grafico_total_diario(df):
    """Linha: total de passageiros por dia"""
    fig, ax = plt.subplots()
    ax.plot(df["data"], df["Total"], color="#2196F3", linewidth=1.2, alpha=0.85)
    ax.fill_between(df["data"], df["Total"], alpha=0.15, color="#2196F3")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.set_title("Total de Passageiros por Dia — 2025", fontsize=14, fontweight="bold")
    ax.set_xlabel("Mês")
    ax.set_ylabel("Passageiros")
    plt.xticks(rotation=45)
    plt.tight_layout()
    plt.savefig("grafico_total_diario.png", dpi=150)
    plt.show()
    print("✅ grafico_total_diario.png salvo")

def grafico_media_mensal(df):
    """Barras: média diária de passageiros por mês"""
    meses = ["Jan","Fev","Mar","Abr","Mai","Jun","Jul","Ago","Set","Out","Nov","Dez"]
    media = df.groupby("mes")["Total"].mean().reset_index()
    media["mes_nome"] = [meses[m-1] for m in media["mes"]]

    fig, ax = plt.subplots()
    bars = ax.bar(media["mes_nome"], media["Total"],
                  color=sns.color_palette("Blues_d", len(media)))
    ax.bar_label(bars, fmt="%.0f", padding=4, fontsize=9)
    ax.set_title("Média Diária de Passageiros por Mês — 2025", fontsize=14, fontweight="bold")
    ax.set_xlabel("Mês")
    ax.set_ylabel("Média de Passageiros")
    plt.tight_layout()
    plt.savefig("grafico_media_mensal.png", dpi=150)
    plt.show()
    print("✅ grafico_media_mensal.png salvo")

def grafico_categorias_mensais(df):
    """Área empilhada: composição por categoria ao longo dos meses"""
    meses = ["Jan","Fev","Mar","Abr","Mai","Jun","Jul","Ago","Set","Out","Nov","Dez"]
    cats = ["Pagantes", "Gratuitos", "Escolar", "VT", "Comum"]
    cores = ["#4CAF50", "#FF9800", "#2196F3", "#9C27B0", "#F44336"]

    mensal = df.groupby("mes")[cats].sum().reset_index()
    mensal["mes_nome"] = [meses[m-1] for m in mensal["mes"]]

    fig, ax = plt.subplots()
    ax.stackplot(mensal["mes_nome"], [mensal[c] for c in cats],
                 labels=cats, colors=cores, alpha=0.85)
    ax.set_title("Composição de Passageiros por Categoria e Mês — 2025",
                 fontsize=14, fontweight="bold")
    ax.set_xlabel("Mês")
    ax.set_ylabel("Total de Passageiros")
    ax.legend(loc="upper left", fontsize=9)
    plt.tight_layout()
    plt.savefig("grafico_categorias_mensais.png", dpi=150)
    plt.show()
    print("✅ grafico_categorias_mensais.png salvo")

def grafico_por_dia_semana(df):
    """Boxplot: distribuição do total por dia da semana"""
    ordem = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    nomes_pt = ["Segunda","Terça","Quarta","Quinta","Sexta","Sábado","Domingo"]
    mapa = dict(zip(ordem, nomes_pt))
    df["dia_pt"] = df["dia_semana"].map(mapa)

    fig, ax = plt.subplots()
    sns.boxplot(data=df, x="dia_pt", y="Total",
                order=nomes_pt, palette="Set2", ax=ax)
    ax.set_title("Distribuição de Passageiros por Dia da Semana — 2025",
                 fontsize=14, fontweight="bold")
    ax.set_xlabel("Dia da Semana")
    ax.set_ylabel("Total de Passageiros")
    plt.tight_layout()
    plt.savefig("grafico_dia_semana.png", dpi=150)
    plt.show()
    print("✅ grafico_dia_semana.png salvo")

def grafico_pizza_anual(df):
    """Pizza: proporção anual por categoria"""
    cats = ["Pagantes", "Gratuitos", "Escolar", "VT", "Integ.", "Funcion."]
    totais = df[cats].sum()

    fig, ax = plt.subplots(figsize=(8, 8))
    wedges, texts, autotexts = ax.pie(
        totais, labels=cats, autopct="%1.1f%%",
        startangle=140,
        colors=sns.color_palette("tab10", len(cats))
    )
    for at in autotexts:
        at.set_fontsize(10)
    ax.set_title("Proporção Anual por Categoria de Passageiro — 2025",
                 fontsize=14, fontweight="bold")
    plt.tight_layout()
    plt.savefig("grafico_pizza_anual.png", dpi=150)
    plt.show()
    print("✅ grafico_pizza_anual.png salvo")

# ── 4. EXECUTAR TUDO ─────────────────────────────────────────────────────────

if __name__ == "__main__":
    CAMINHO_PDF = "Relatorio_anual.pdf"

    print("📄 Extraindo dados do PDF...")
    df = parsear_pdf(CAMINHO_PDF)
    print(f"   {len(df)} dias extraídos | De {df['data'].min().date()} até {df['data'].max().date()}")

    salvar_banco(df)

    print("\n📊 Gerando gráficos...")
    grafico_total_diario(df)
    grafico_media_mensal(df)
    grafico_categorias_mensais(df)
    grafico_por_dia_semana(df)
    grafico_pizza_anual(df)

    print("\n🎉 Concluído! Todos os gráficos foram salvos na mesma pasta.")