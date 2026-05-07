# -*- coding: utf-8 -*-
"""
verificar_consistencia.py
Analisa inconsistencias nos dados do banco demanda.db.
"""
import sqlite3
import pandas as pd
from datetime import timedelta

conn = sqlite3.connect("demanda.db")

# ── MDL: blocos de dias consecutivos com total identico ────────────────────
q = "SELECT data, SUM(Total) total FROM movimento_diario_por_linha GROUP BY data ORDER BY data"
df = pd.read_sql_query(q, conn)
df["data"] = pd.to_datetime(df["data"])

df["bloco"] = (df["total"] != df["total"].shift(1)).cumsum()
blocos = df.groupby("bloco").agg(
    data_ini=("data", "min"),
    data_fim=("data", "max"),
    dias=("data", "count"),
    total=("total", "first"),
)
blocos_dup = blocos[blocos["dias"] > 1].copy()

print("=== BLOCOS DE DIAS COM TOTAL IDENTICO (movimento_diario_por_linha) ===")
print(f"Total de blocos com dias repetidos: {len(blocos_dup)}")
print()

cuts = [(2, 2), (3, 4), (5, 9), (10, 999)]
for lo, hi in cuts:
    sub = blocos_dup[(blocos_dup["dias"] >= lo) & (blocos_dup["dias"] <= hi)]
    print(f"  {lo:>3}-{hi if hi < 999 else '+':>3} dias:  {len(sub):>3} blocos  |  {sub['dias'].sum():>5} dias afetados")

print()
print("Blocos grandes (>= 5 dias consecutivos identicos):")
grandes = blocos_dup[blocos_dup["dias"] >= 5].sort_values("dias", ascending=False)
print(grandes[["data_ini", "data_fim", "dias", "total"]].to_string(index=False))

# Datas a deletar do MDL: blocos com >= 3 dias identicos
datas_mdl_ruim = set()
for _, b in blocos_dup[blocos_dup["dias"] >= 3].iterrows():
    d = b["data_ini"]
    while d <= b["data_fim"]:
        datas_mdl_ruim.add(d.strftime("%Y-%m-%d"))
        d += timedelta(days=1)
print(f"\nDatas a remover do MDL (blocos >= 3 dias): {len(datas_mdl_ruim)}")

# ── PL: anomalias ──────────────────────────────────────────────────────────
q2 = "SELECT data, SUM(passageiros) total FROM passageiros_por_linha GROUP BY data ORDER BY data"
df2 = pd.read_sql_query(q2, conn)
df2["data"] = pd.to_datetime(df2["data"])

media_pl = df2["total"].median()
limite_pl = media_pl * 3
anomalos_pl = df2[df2["total"] > limite_pl].copy()
anomalos_pl["ratio"] = (anomalos_pl["total"] / media_pl).round(1)

print(f"\n=== ANOMALIAS passageiros_por_linha ===")
print(f"Mediana diaria: {media_pl:,.0f}  |  Limite (3x): {limite_pl:,.0f}")
print(f"Dias anomalos : {len(anomalos_pl)}")
if len(anomalos_pl):
    print(anomalos_pl.to_string(index=False))

# ── Comparacao cruzada DD x MDL x PL (dias em comum) ─────────────────────
print("\n=== CONSISTENCIA CRUZADA (dias com todas as 3 tabelas) ===")
q3 = """
SELECT
    substr(d.data,1,10) AS data,
    d.Total             AS dd,
    COALESCE(pl.s,0)    AS pl,
    COALESCE(m.s,0)     AS mdl
FROM demanda_diaria d
LEFT JOIN (SELECT data, SUM(passageiros) s FROM passageiros_por_linha GROUP BY 1) pl
    ON substr(d.data,1,10) = pl.data
LEFT JOIN (SELECT data, SUM(Total) s FROM movimento_diario_por_linha GROUP BY 1) m
    ON substr(d.data,1,10) = m.data
WHERE pl.s > 0 AND m.s > 0
ORDER BY d.data DESC
"""
dfc = pd.read_sql_query(q3, conn)
dfc["diff_dd_mdl_pct"] = ((dfc["dd"] - dfc["mdl"]).abs() / dfc["dd"] * 100).round(1)
dfc["diff_dd_pl_pct"]  = ((dfc["dd"] - dfc["pl"]).abs()  / dfc["dd"] * 100).round(1)

print(f"Dias com DD + PL + MDL: {len(dfc)}")
print(f"  DD vs MDL <= 5%%:  {(dfc.diff_dd_mdl_pct <= 5).sum()} dias")
print(f"  DD vs MDL <= 10%%: {(dfc.diff_dd_mdl_pct <= 10).sum()} dias")
print(f"  DD vs MDL >  10%%: {(dfc.diff_dd_mdl_pct > 10).sum()} dias")
print(f"  DD vs PL  <= 5%%:  {(dfc.diff_dd_pl_pct <= 5).sum()} dias")
print(f"  DD vs PL  >  10%%: {(dfc.diff_dd_pl_pct > 10).sum()} dias")

# Excluindo as datas MDL ruins, como fica?
dfc_limpo = dfc[~dfc["data"].isin(datas_mdl_ruim)]
print(f"\nApos remover datas MDL ruins ({len(datas_mdl_ruim)} datas):")
print(f"  Dias restantes: {len(dfc_limpo)}")
if len(dfc_limpo):
    print(f"  DD vs MDL <= 5%%:  {(dfc_limpo.diff_dd_mdl_pct <= 5).sum()} dias ({(dfc_limpo.diff_dd_mdl_pct <= 5).mean()*100:.0f}%%)")
    print(f"  DD vs MDL <= 10%%: {(dfc_limpo.diff_dd_mdl_pct <= 10).sum()} dias ({(dfc_limpo.diff_dd_mdl_pct <= 10).mean()*100:.0f}%%)")

conn.close()
