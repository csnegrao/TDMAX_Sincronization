"""
atualizar.py
============
Atualiza o banco demanda.db a partir do último dia registrado até ontem,
depois exporta todas as tabelas como arquivos .parquet para a pasta de destino.

Tabelas gerenciadas:
  - demanda_diaria         (Report 200 — total de passageiros por dia)
  - viagens_por_linha      (Report 459 — viagens por veiculo/linha por dia)
  - passageiros_por_linha  (Report 226 — passageiros totais por linha por dia)
  - movimentacao_viagem    (Report 285 — passageiros por viagem com horario)

Uso:
    python atualizar.py                    # atualiza tudo e exporta
    python atualizar.py --so-demanda       # só demanda_diaria
    python atualizar.py --so-viagens       # só viagens_por_linha
    python atualizar.py --so-passageiros   # só passageiros_por_linha
    python atualizar.py --so-movimentacao  # só movimentacao_viagem
    python atualizar.py --so-parquet       # só exporta (sem download)
    python atualizar.py --visivel          # browser visível (debug)
"""

import argparse
import sqlite3
import sys
import io
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

# Força UTF-8 no stdout (Windows)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# Importa funções do downloader existente
from tdmax_downloader import (
    pipeline,
    pipeline_viagens,
    pipeline_pass_linha,
    pipeline_movimentacao,
    pipeline_mov_diario_linha,
    DB_PATH,
)

# ── configuração ──────────────────────────────────────────────────────────────

PARQUET_DIR = Path(r"G:\PLANEJAMENTO\ESTATÍSTICA E INFORMAÇÃO\TDMAX")
PARQUET_DIR_LOCAL = Path(__file__).parent / "parquet_export"  # fallback local


# ── helpers do banco ──────────────────────────────────────────────────────────

def ultimo_dia(tabela: str, coluna_data: str = "data") -> datetime | None:
    """Retorna o último dia registrado em uma tabela do banco."""
    if not DB_PATH.exists():
        return None
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    try:
        cur.execute(f"SELECT MAX({coluna_data}) FROM {tabela}")
        resultado = cur.fetchone()[0]
    except Exception:
        resultado = None
    finally:
        conn.close()

    if resultado is None:
        return None
    # normaliza: "2026-04-22 00:00:00" ou "2026-04-22"
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(resultado[:10], "%Y-%m-%d")
        except ValueError:
            continue
    return None


def intervalo_pendente(tabela: str) -> tuple[str, str] | None:
    """
    Calcula o intervalo (ini, fim) no formato DD/MM/AAAA.
    ini  = último dia do banco + 1
    fim  = ontem  (dados de hoje geralmente incompletos)
    Retorna None se já estiver atualizado.
    """
    ontem = datetime.today() - timedelta(days=1)
    ultimo = ultimo_dia(tabela)

    if ultimo is None:
        print(f"  [{tabela}] Sem dados no banco — use tdmax_downloader.py --ano para carga inicial.")
        return None

    proximo = ultimo + timedelta(days=1)
    if proximo.date() > ontem.date():
        print(f"  [{tabela}] Já atualizado até {ultimo.date()} (ontem = {ontem.date()}).")
        return None

    ini = proximo.strftime("%d/%m/%Y")
    fim = ontem.strftime("%d/%m/%Y")
    dias_pendentes = (ontem.date() - ultimo.date()).days
    print(f"  [{tabela}] Último: {ultimo.date()}  →  pendentes: {dias_pendentes} dia(s)  [{ini} a {fim}]")
    return ini, fim


# ── exportação parquet ────────────────────────────────────────────────────────

def _carregar_tabelas():
    conn = sqlite3.connect(str(DB_PATH))

    dd = pd.read_sql_query("SELECT * FROM demanda_diaria ORDER BY data", conn)
    dd["data"] = pd.to_datetime(dd["data"])

    try:
        vl = pd.read_sql_query(
            "SELECT * FROM viagens_por_linha ORDER BY data, linha_cod, prefixo", conn)
        vl["data"] = pd.to_datetime(vl["data"])
        vl["viagens"] = pd.to_numeric(vl["viagens"], errors="coerce").fillna(0).astype(int)
    except Exception:
        vl = None

    try:
        pl = pd.read_sql_query(
            "SELECT * FROM passageiros_por_linha ORDER BY data, linha_cod", conn)
        pl["data"] = pd.to_datetime(pl["data"])
        pl["passageiros"] = pd.to_numeric(pl["passageiros"], errors="coerce").fillna(0).astype(int)
    except Exception:
        pl = None

    try:
        mv = pd.read_sql_query(
            "SELECT * FROM movimentacao_viagem ORDER BY data, linha_cod, hora", conn)
        mv["data"] = pd.to_datetime(mv["data"])
        mv["passageiros"] = pd.to_numeric(mv["passageiros"], errors="coerce").fillna(0).astype(int)
    except Exception:
        mv = None

    try:
        mdl = pd.read_sql_query(
            "SELECT * FROM movimento_diario_por_linha ORDER BY data, linha_cod", conn)
        mdl["data"] = pd.to_datetime(mdl["data"])
    except Exception:
        mdl = None

    conn.close()
    return dd, vl, pl, mv, mdl


def exportar_parquet(destino: Path) -> bool:
    """
    Salva todas as tabelas como .parquet (ou .csv se pyarrow indisponível).
    Retorna True em caso de sucesso.
    """
    dd, vl, pl, mv, mdl = _carregar_tabelas()

    try:
        destino.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        print(f"  [!] Não foi possível criar o diretório {destino}: {e}")
        return False

    try:
        pd.DataFrame().to_parquet(destino / ".test", engine="auto")
        (destino / ".test").unlink(missing_ok=True)
        ext = "parquet"
        def salvar(df, path):
            df.to_parquet(path, index=False, engine="auto")
    except ImportError:
        print("  [!] pyarrow/fastparquet não disponível — exportando como CSV.")
        print("      Para instalar: pip install pyarrow")
        ext = "csv"
        def salvar(df, path):
            df.to_csv(path, index=False, encoding="utf-8-sig", sep=";")

    tabelas = [
        ("demanda_diaria",            dd),
        ("viagens_por_linha",         vl),
        ("passageiros_por_linha",     pl),
        ("movimentacao_viagem",       mv),
        ("movimento_diario_por_linha", mdl),
    ]
    try:
        for nome, df in tabelas:
            if df is None:
                continue
            arq = destino / f"{nome}.{ext}"
            salvar(df, arq)
            print(f"  [{ext}] {nome} → {arq}  ({len(df)} linhas)")
        return True
    except Exception as e:
        print(f"  [!] Erro ao salvar em {destino}: {e}")
        return False


def exportar_parquet_com_fallback():
    """Tenta salvar no destino de rede; se falhar, salva localmente."""
    print("\n── Exportando parquet ──────────────────────────────────────────")

    if PARQUET_DIR.drive and not Path(PARQUET_DIR.drive + "\\").exists():
        print(f"  [!] Drive {PARQUET_DIR.drive} não disponível.")
        print(f"      Salvando localmente em: {PARQUET_DIR_LOCAL}")
        exportar_parquet(PARQUET_DIR_LOCAL)
        return

    ok = exportar_parquet(PARQUET_DIR)
    if not ok:
        print(f"      Tentando fallback local: {PARQUET_DIR_LOCAL}")
        exportar_parquet(PARQUET_DIR_LOCAL)


# ── fluxo principal ───────────────────────────────────────────────────────────

def atualizar_demanda(headless: bool):
    print("\n── Demanda Diária ──────────────────────────────────────────────")
    intervalo = intervalo_pendente("demanda_diaria")
    if intervalo is None:
        return
    ini, fim = intervalo
    pipeline(ini, fim, headless=headless)


def atualizar_viagens(headless: bool):
    print("\n── Viagens por Linha ───────────────────────────────────────────")
    intervalo = intervalo_pendente("viagens_por_linha")
    if intervalo is None:
        return
    ini, fim = intervalo
    pipeline_viagens(ini, fim, headless=headless)


def atualizar_passageiros(headless: bool):
    print("\n── Passageiros por Linha ───────────────────────────────────────")
    intervalo = intervalo_pendente("passageiros_por_linha")
    if intervalo is None:
        return
    ini, fim = intervalo
    pipeline_pass_linha(ini, fim, headless=headless)


def atualizar_movimentacao(headless: bool):
    print("\n── Movimentação por Viagem (horários) ──────────────────────────")
    intervalo = intervalo_pendente("movimentacao_viagem")
    if intervalo is None:
        return
    ini, fim = intervalo
    pipeline_movimentacao(ini, fim, headless=headless)


def atualizar_mov_diario_linha(headless: bool):
    print("\n── Movimento Diário por Linha ───────────────────────────────────")
    intervalo = intervalo_pendente("movimento_diario_por_linha")
    if intervalo is None:
        return
    ini, fim = intervalo
    pipeline_mov_diario_linha(ini, fim, headless=headless)


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Atualiza demanda.db e exporta parquet (TDMax)")
    parser.add_argument("--so-demanda",      action="store_true",
                        help="Atualiza apenas demanda_diaria")
    parser.add_argument("--so-viagens",      action="store_true",
                        help="Atualiza apenas viagens_por_linha")
    parser.add_argument("--so-passageiros",  action="store_true",
                        help="Atualiza apenas passageiros_por_linha")
    parser.add_argument("--so-movimentacao", action="store_true",
                        help="Atualiza apenas movimentacao_viagem")
    parser.add_argument("--so-mov-diario",   action="store_true",
                        help="Atualiza apenas movimento_diario_por_linha")
    parser.add_argument("--so-parquet",      action="store_true",
                        help="Exporta parquet sem fazer download")
    parser.add_argument("--visivel",         action="store_true",
                        help="Abre browser visível (debug)")
    args = parser.parse_args()

    headless = not args.visivel

    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  TDMax — Atualização automática")
    print(f"  {datetime.now().strftime('%d/%m/%Y %H:%M')}")
    print(f"  Banco: {DB_PATH}")
    print(sep)

    if args.so_parquet:
        exportar_parquet_com_fallback()
    elif args.so_demanda:
        atualizar_demanda(headless)
        exportar_parquet_com_fallback()
    elif args.so_viagens:
        atualizar_viagens(headless)
        exportar_parquet_com_fallback()
    elif args.so_passageiros:
        atualizar_passageiros(headless)
        exportar_parquet_com_fallback()
    elif args.so_movimentacao:
        atualizar_movimentacao(headless)
        exportar_parquet_com_fallback()
    elif args.so_mov_diario:
        atualizar_mov_diario_linha(headless)
        exportar_parquet_com_fallback()
    else:
        atualizar_demanda(headless)
        atualizar_viagens(headless)
        atualizar_passageiros(headless)
        atualizar_movimentacao(headless)
        atualizar_mov_diario_linha(headless)
        exportar_parquet_com_fallback()

    print(f"\n{sep}")
    print("  Concluído.")
    print(sep)
