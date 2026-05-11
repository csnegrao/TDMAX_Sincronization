#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
recoletar_historico.py
======================
Apaga demanda.db e refaz toda a coleta desde 01/01/2023 até ontem,
para todos os relatórios. Envia email ao concluir.

Relatórios:
  demanda_diaria          (Report 200)
  viagens_por_linha       (Report 459)
  passageiros_por_linha   (Report 226)
  movimentacao_viagem     (Report 285)
  movimento_diario_por_linha (Report 331)

Uso:
    python3 recoletar_historico.py
    python3 recoletar_historico.py --visivel   # browser visível (debug)
    python3 recoletar_historico.py --so-demanda
"""

import argparse
import calendar
import os
import smtplib
import sys
import time
import traceback
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env")

# ── CONFIG ────────────────────────────────────────────────────────────────────

DATA_INICIO = datetime(2023, 1, 1)
DATA_FIM    = datetime.today() - timedelta(days=1)   # ontem

EMAIL_FROM  = os.getenv("EMAIL_FROM", "contato@sl20.com.br")
EMAIL_TO    = os.getenv("EMAIL_TO",   "eng.csnegrao@gmail.com")
SMTP_HOST   = os.getenv("SMTP_HOST",  "webmail.sl20.com.br")
SMTP_PORT   = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER   = os.getenv("SMTP_USER",  "contato@sl20.com.br")
SMTP_PASS   = os.getenv("SMTP_PASS",  "")

LOG_PATH    = Path(__file__).parent / "recoletar_historico.log"

DB_PATH = Path(__file__).parent / "demanda.db"

# ── IMPORTS DO PROJETO ────────────────────────────────────────────────────────

from tdmax_downloader import (
    pipeline,
    pipeline_viagens,
    pipeline_pass_linha,
    pipeline_movimentacao,
    pipeline_mov_diario_linha,
    pipeline_viagens_mensal,
    pipeline_pass_linha_mensal,
    pipeline_movimentacao_mensal,
    pipeline_mov_diario_linha_mensal,
)
from atualizar import exportar_parquet_com_fallback

# ── LOGGING ───────────────────────────────────────────────────────────────────

class Tee:
    """Escreve no stdout e no arquivo de log simultaneamente."""
    def __init__(self, filepath):
        self._file = open(filepath, "a", encoding="utf-8", buffering=1)
        self._stdout = sys.stdout

    def write(self, text):
        self._stdout.write(text)
        self._file.write(text)

    def flush(self):
        self._stdout.flush()
        self._file.flush()

    def fileno(self):
        return self._stdout.fileno()


# ── EMAIL ─────────────────────────────────────────────────────────────────────

def enviar_email(assunto: str, corpo: str):
    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = assunto
        msg["From"]    = EMAIL_FROM
        msg["To"]      = EMAIL_TO
        msg.attach(MIMEText(corpo, "plain", "utf-8"))
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
            s.ehlo()
            s.starttls()
            s.login(SMTP_USER, SMTP_PASS)
            s.sendmail(EMAIL_FROM, [EMAIL_TO], msg.as_string())
        print(f"\n[EMAIL] Enviado para {EMAIL_TO}: {assunto}")
    except Exception as e:
        print(f"\n[EMAIL] Falha ao enviar: {e}")


# ── GERAÇÃO DO INTERVALO MENSAL ───────────────────────────────────────────────

def meses_no_intervalo(inicio: datetime, fim: datetime):
    """Gera lista de (ano, mes) cobrindo o intervalo inicio→fim."""
    meses = []
    ano, mes = inicio.year, inicio.month
    while (ano, mes) <= (fim.year, fim.month):
        meses.append((ano, mes))
        mes += 1
        if mes > 12:
            mes = 1
            ano += 1
    return meses


def ini_fim_mes(ano: int, mes: int, limite_fim: datetime):
    """Retorna (ini_str, fim_str) em DD/MM/AAAA, respeitando limite_fim."""
    ini = datetime(ano, mes, 1)
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    fim = datetime(ano, mes, ultimo_dia)
    fim = min(fim, limite_fim)
    return ini.strftime("%d/%m/%Y"), fim.strftime("%d/%m/%Y")


# ── COLETA POR RELATÓRIO ──────────────────────────────────────────────────────

def coletar_demanda(headless: bool, inicio: datetime, fim: datetime):
    sep = "=" * 60
    print(f"\n{sep}")
    print("  RELATÓRIO: Demanda por Dia (Report 200)")
    print(f"  Período: {inicio.date()} → {fim.date()}")
    print(sep)

    erros = []
    for ano, mes in meses_no_intervalo(inicio, fim):
        ini_str, fim_str = ini_fim_mes(ano, mes, fim)
        print(f"\n--- {mes:02d}/{ano}: {ini_str} a {fim_str} ---")
        try:
            pipeline(ini_str, fim_str, headless=headless)
        except Exception as e:
            msg = f"demanda_diaria {mes:02d}/{ano}: {e}"
            erros.append(msg)
            print(f"[X] {msg}")
        time.sleep(3)
    return erros


def coletar_viagens(headless: bool, inicio: datetime, fim: datetime):
    sep = "=" * 60
    print(f"\n{sep}")
    print("  RELATÓRIO: Viagens por Linha (Report 459)")
    print(f"  Período: {inicio.date()} → {fim.date()}")
    print(sep)

    erros = []
    for ano, mes in meses_no_intervalo(inicio, fim):
        ini_str, fim_str = ini_fim_mes(ano, mes, fim)
        print(f"\n--- {mes:02d}/{ano}: {ini_str} a {fim_str} ---")
        try:
            pipeline_viagens(ini_str, fim_str, headless=headless)
        except Exception as e:
            msg = f"viagens_por_linha {mes:02d}/{ano}: {e}"
            erros.append(msg)
            print(f"[X] {msg}")
        time.sleep(3)
    return erros


def coletar_passageiros(headless: bool, inicio: datetime, fim: datetime):
    sep = "=" * 60
    print(f"\n{sep}")
    print("  RELATÓRIO: Passageiros por Linha (Report 226)")
    print(f"  Período: {inicio.date()} → {fim.date()}")
    print(sep)

    erros = []
    for ano, mes in meses_no_intervalo(inicio, fim):
        ini_str, fim_str = ini_fim_mes(ano, mes, fim)
        print(f"\n--- {mes:02d}/{ano}: {ini_str} a {fim_str} ---")
        try:
            pipeline_pass_linha(ini_str, fim_str, headless=headless)
        except Exception as e:
            msg = f"passageiros_por_linha {mes:02d}/{ano}: {e}"
            erros.append(msg)
            print(f"[X] {msg}")
        time.sleep(3)
    return erros


def coletar_movimentacao(headless: bool, inicio: datetime, fim: datetime):
    sep = "=" * 60
    print(f"\n{sep}")
    print("  RELATÓRIO: Movimentação por Viagem (Report 285)")
    print(f"  Período: {inicio.date()} → {fim.date()}")
    print(sep)

    erros = []
    for ano, mes in meses_no_intervalo(inicio, fim):
        ini_str, fim_str = ini_fim_mes(ano, mes, fim)
        print(f"\n--- {mes:02d}/{ano}: {ini_str} a {fim_str} ---")
        try:
            pipeline_movimentacao(ini_str, fim_str, headless=headless)
        except Exception as e:
            msg = f"movimentacao_viagem {mes:02d}/{ano}: {e}"
            erros.append(msg)
            print(f"[X] {msg}")
        time.sleep(3)
    return erros


def coletar_mov_diario(headless: bool, inicio: datetime, fim: datetime):
    sep = "=" * 60
    print(f"\n{sep}")
    print("  RELATÓRIO: Movimento Diário por Linha (Report 331)")
    print(f"  Período: {inicio.date()} → {fim.date()}")
    print(sep)

    erros = []
    for ano, mes in meses_no_intervalo(inicio, fim):
        ini_str, fim_str = ini_fim_mes(ano, mes, fim)
        print(f"\n--- {mes:02d}/{ano}: {ini_str} a {fim_str} ---")
        try:
            pipeline_mov_diario_linha(ini_str, fim_str, headless=headless)
        except Exception as e:
            msg = f"movimento_diario_por_linha {mes:02d}/{ano}: {e}"
            erros.append(msg)
            print(f"[X] {msg}")
        time.sleep(3)
    return erros


# ── ENTRY POINT ───────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Recoleta histórico TDMax desde 01/01/2023")
    parser.add_argument("--visivel",         action="store_true")
    parser.add_argument("--so-demanda",      action="store_true")
    parser.add_argument("--so-viagens",      action="store_true")
    parser.add_argument("--so-passageiros",  action="store_true")
    parser.add_argument("--so-movimentacao", action="store_true")
    parser.add_argument("--so-mov-diario",   action="store_true")
    args = parser.parse_args()

    headless = not args.visivel

    # Redireciona stdout para log + terminal
    sys.stdout = Tee(LOG_PATH)

    inicio_exec = datetime.now()
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  TDMax — RECOLETA HISTÓRICA")
    print(f"  Início: {inicio_exec.strftime('%d/%m/%Y %H:%M:%S')}")
    print(f"  Período de dados: {DATA_INICIO.date()} → {DATA_FIM.date()}")
    print(f"  Banco: {DB_PATH}")
    print(sep)

    # Apaga o banco existente
    if DB_PATH.exists():
        DB_PATH.unlink()
        print(f"\n[OK] Banco demanda.db apagado.")
    else:
        print(f"\n[i] Banco não existia, será criado do zero.")

    modo_parcial = any([
        args.so_demanda, args.so_viagens, args.so_passageiros,
        args.so_movimentacao, args.so_mov_diario,
    ])

    todos_erros = []

    try:
        if not modo_parcial or args.so_demanda:
            erros = coletar_demanda(headless, DATA_INICIO, DATA_FIM)
            todos_erros.extend(erros)

        if not modo_parcial or args.so_viagens:
            erros = coletar_viagens(headless, DATA_INICIO, DATA_FIM)
            todos_erros.extend(erros)

        if not modo_parcial or args.so_passageiros:
            erros = coletar_passageiros(headless, DATA_INICIO, DATA_FIM)
            todos_erros.extend(erros)

        if not modo_parcial or args.so_movimentacao:
            erros = coletar_movimentacao(headless, DATA_INICIO, DATA_FIM)
            todos_erros.extend(erros)

        if not modo_parcial or args.so_mov_diario:
            erros = coletar_mov_diario(headless, DATA_INICIO, DATA_FIM)
            todos_erros.extend(erros)

        print(f"\n{sep}")
        print("  Exportando parquet...")
        print(sep)
        exportar_parquet_com_fallback()

    except Exception as e:
        todos_erros.append(f"ERRO CRÍTICO: {e}")
        traceback.print_exc()

    fim_exec = datetime.now()
    duracao = fim_exec - inicio_exec
    horas   = int(duracao.total_seconds() // 3600)
    minutos = int((duracao.total_seconds() % 3600) // 60)

    print(f"\n{sep}")
    print(f"  CONCLUÍDO em {horas}h {minutos}min")
    print(f"  Erros: {len(todos_erros)}")
    if todos_erros:
        for e in todos_erros:
            print(f"    • {e}")
    print(sep)

    # Email de notificação
    if todos_erros:
        status = f"CONCLUÍDO COM {len(todos_erros)} ERRO(S)"
        erros_txt = "\n".join(f"  • {e}" for e in todos_erros)
        corpo = (
            f"Recoleta histórica TDMax concluída com erros.\n\n"
            f"Duração: {horas}h {minutos}min\n"
            f"Período coletado: {DATA_INICIO.date()} → {DATA_FIM.date()}\n\n"
            f"Erros encontrados:\n{erros_txt}\n\n"
            f"Log completo: {LOG_PATH}"
        )
    else:
        status = "CONCLUÍDO COM SUCESSO"
        corpo = (
            f"Recoleta histórica TDMax finalizada com sucesso.\n\n"
            f"Duração: {horas}h {minutos}min\n"
            f"Período coletado: {DATA_INICIO.date()} → {DATA_FIM.date()}\n"
            f"Todos os relatórios coletados sem erros.\n\n"
            f"Log completo: {LOG_PATH}"
        )

    enviar_email(
        assunto=f"[TDMax] Recoleta histórica — {status}",
        corpo=corpo,
    )


if __name__ == "__main__":
    main()
