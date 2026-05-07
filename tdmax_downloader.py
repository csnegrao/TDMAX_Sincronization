# -*- coding: utf-8 -*-
"""
tdmax_downloader.py
===================
Extrator automatizado para o sistema TDMax Reports (Transdata Smart).

Estrategia:
  - Playwright abre o browser (headless), faz login e navega diretamente
    ao relatorio (/Report/200 ou /Report/459)
  - Preenche datas via JavaScript, clica Visualizar, descarta o modal LGPD
  - Aguarda o AJAX do ReportViewer renderizar a tabela de dados
  - Parseia o HTML renderizado e salva no banco SQLite local

Campos do banco (demanda_diaria):
  data, Comum, Escolar, Funcion., Gratuitos, Integ., Pag/Cartao,
  Pagantes, VT, Total, mes, mes_nome, dia_semana

Campos do banco (viagens_por_linha):
  data, linha_cod, linha_nome, prefixo, viagens

Uso:
  python tdmax_downloader.py                        # ultimos 7 dias (Demanda por Dia)
  python tdmax_downloader.py --inicio 01/01/2026 --fim 31/03/2026
  python tdmax_downloader.py --mes 2026-03          # mes inteiro
  python tdmax_downloader.py --ano 2026             # ano inteiro (12x mensais)
  python tdmax_downloader.py --status               # info do banco
  python tdmax_downloader.py --visivel              # mostra o browser

  python tdmax_downloader.py --viagens              # Viagens por Linha, ultimos 7 dias
  python tdmax_downloader.py --viagens --inicio 01/04/2026 --fim 13/04/2026
  python tdmax_downloader.py --viagens --mes 2026-04

  python tdmax_downloader.py --passageiros-linha              # Passageiros por Linha
  python tdmax_downloader.py --passageiros-linha --mes 2026-04
  python tdmax_downloader.py --movimentacao                   # Horarios por viagem
  python tdmax_downloader.py --movimentacao --mes 2026-04
  python tdmax_downloader.py --movimentacao --ano 2025
  python tdmax_downloader.py --mov-diario-linha --ano 2025
  python tdmax_downloader.py --mov-diario-linha --mes 2025-01
"""

import argparse
import calendar
import os
import re
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

# ── CONFIGURACAO ─────────────────────────────────────────────────────────────

load_dotenv(Path(__file__).parent / ".env")

BASE_URL  = os.environ["TDMAX_BASE_URL"]
LOGIN_URL = f"{BASE_URL}/UserSecurity/Login"
USUARIO   = os.environ["TDMAX_USUARIO"]
SENHA     = os.environ["TDMAX_SENHA"]
DB_PATH   = Path(__file__).parent / "demanda.db"
DL_DIR    = Path(__file__).parent / "downloads"
SS_DIR    = Path(__file__).parent / "screenshots"

DL_DIR.mkdir(exist_ok=True)
SS_DIR.mkdir(exist_ok=True)

RELATORIOS = {
    "Demanda por Dia":                  200,
    "Demanda por Carro":                225,
    "Demanda por Linha":                226,
    "Passageiros Transportados":        614,
    "Gratuito com Acompanhante":        277,
    "Acessos de Gratuitos":             426,
    "Acessos por Meia Viagem":          418,
    "Estatistica por Linha":            109,
    "Movimento Diario por Linha":       331,
    "Movimentacao por Linha":           17,
    "Movimentacao por Viagem":          285,
    "Ocupacao por Carro":               496,
    "Passageiros por Veiculo e Linha":  402,
    "Turnos por Operador":              381,
    "Turnos Fechados por Outro Operador": 281,
    "Viagens por Linha":                459,
    "Extrato de Conta Corrente":        100,
    "Quantidade de Cartoes por Tipo":   273,
    "Demonstrativo de Vendas por Carro": 448,
    "Cadastros em Operacao":            323,
    "Registros Duplicados":             262,
    "Listagem de Catraca por Prefixo":  455,
}


# ── LOGIN ─────────────────────────────────────────────────────────────────────

def _goto_com_retry(page, url: str, wait_selector: str | None = None,
                    timeout: int = 45_000, tentativas: int = 3):
    """Abre uma pagina do TDMax com retry, evitando falhas por lentidao momentanea."""
    ultimo_erro = None
    for tentativa in range(1, tentativas + 1):
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            if wait_selector:
                page.wait_for_selector(wait_selector, state="visible", timeout=timeout)
            else:
                page.wait_for_load_state("domcontentloaded", timeout=timeout)
            return
        except PWTimeout as exc:
            ultimo_erro = exc
            print(f"[!] Timeout abrindo {url} (tentativa {tentativa}/{tentativas})")

    raise ultimo_erro

def login(page):
    """Login no sistema TDMax. Campos: login + senha."""
    abriu_login = False
    for url in (LOGIN_URL, BASE_URL):
        try:
            _goto_com_retry(page, url)
            page.wait_for_function(
                "() => !!document.querySelector(\"input[name='login']\") "
                "|| window.location.pathname.toLowerCase().includes('/home/index')",
                timeout=20_000,
            )
            abriu_login = True
            break
        except PWTimeout:
            print(f"[!] Falha ao abrir {url}. Tentando rota alternativa...")

    if not abriu_login:
        raise PWTimeout("Nao foi possivel carregar a tela de login do TDMax.")

    # Se a sessao ja estiver autenticada, evita novo submit.
    if "/Home/Index" in page.url:
        print(f"[OK] Sessao ativa -- {page.url}")
        return

    # Campos corretos: name='login' e name='senha'
    page.wait_for_selector("input[name='login']", state="visible", timeout=20_000)
    page.fill("input[name='login']",  USUARIO)
    page.fill("input[name='senha']",  SENHA)
    page.click("button[type='submit']")
    page.wait_for_function(
        "() => window.location.pathname.toLowerCase().includes('/home/index') "
        "|| !document.querySelector(\"input[name='login']\")",
        timeout=30_000,
    )
    page.wait_for_load_state("domcontentloaded", timeout=20_000)
    print(f"[OK] Login -- {page.url}")


# ── BUSCAR E RENDERIZAR RELATORIO ─────────────────────────────────────────────

def obter_html_relatorio(context, report_id: int,
                          data_ini: str, data_fim: str) -> str:
    """
    Abre /Report/<id> em nova aba, preenche datas, submete,
    aceita modal LGPD, aguarda renderizacao e retorna o HTML completo.
    data_ini / data_fim: formato DD/MM/AAAA
    """
    # Converte datas para o formato do URL
    d_ini = datetime.strptime(data_ini, "%d/%m/%Y").strftime("%Y-%m-%d")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y").strftime("%Y-%m-%d")

    rp = context.new_page()
    url = f"{BASE_URL}/Report/{report_id}"
    _goto_com_retry(rp, url, "#DataIni")
    print(f"[OK] /Report/{report_id} carregado")

    # Preenche datas via JavaScript (bypassa jQuery datepicker)
    rp.evaluate(f"document.getElementById('DataIni').value = '{data_ini}'")
    rp.evaluate(f"document.getElementById('Hora_DataIni').value = '00:00'")
    rp.evaluate(f"document.getElementById('DataFim').value = '{data_fim}'")
    rp.evaluate(f"document.getElementById('Hora_DataFim').value = '23:59'")
    print(f"[OK] Datas: {data_ini} a {data_fim}")

    # Clica Visualizar
    rp.click("button[type='submit']")
    rp.wait_for_load_state("domcontentloaded", timeout=10_000)
    time.sleep(2)

    # Aceita modal LGPD "Dados Pessoais" se aparecer
    try:
        rp.locator("a:has-text('SIM')").first.click(timeout=6_000)
        print("[OK] Modal LGPD aceito")
        rp.wait_for_load_state("domcontentloaded", timeout=10_000)
        time.sleep(2)
    except PWTimeout:
        pass  # Modal nao apareceu, continua

    # Aguarda o ReportViewer AJAX renderizar o conteudo
    # Sinal: tabela com "Total" E "Comum" ou "Pagantes" visivel
    try:
        rp.wait_for_selector(
            "td:has-text('Total')", timeout=20_000
        )
        time.sleep(1)  # Pequena pausa extra
    except PWTimeout:
        print("[!] Timeout aguardando tabela. Capturando HTML disponivel.")

    html = rp.content()
    rp.close()
    return html


# ── PARSEAR HTML -> DATAFRAME ─────────────────────────────────────────────────

def parsear_demanda_por_dia(html: str, data_ini: str, data_fim: str) -> "pd.DataFrame | None":
    """
    Parseia o HTML renderizado do relatorio 'Demanda por Dia'.

    Estrutura da tabela interna do ReportViewer:
      Linha 0-1: vazias (header com datas nao capturado separado)
      Linha 2+: [vazio, categoria, dia1, dia2, ..., diaN, total]

    Estrategia: localiza TD exato com 'Comum', usa tabela pai, gera
    datas a partir do intervalo solicitado.
    """
    soup = BeautifulSoup(html, "lxml")

    # Gera lista de datas do periodo
    d_ini = datetime.strptime(data_ini, "%d/%m/%Y")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y")
    datas = []
    d = d_ini
    while d <= d_fim:
        datas.append(d)
        d += timedelta(days=1)

    if not datas:
        print("[!] Intervalo de datas invalido.")
        return None

    # Busca a celula TD com texto exato 'Comum'
    td_comum = None
    for td in soup.find_all(["td", "th"]):
        if td.get_text(strip=True) == "Comum":
            td_comum = td
            break

    if td_comum is None:
        print("[!] Celula 'Comum' nao encontrada. Relatorio pode nao ter carregado.")
        debug = DL_DIR / "debug_ultimo.html"
        debug.write_text(html, encoding="utf-8")
        print(f"    HTML salvo: {debug}")
        return None

    tabela_alvo = td_comum.find_parent("table")
    linhas      = tabela_alvo.find_all("tr")
    print(f"[i] Tabela interna: {len(linhas)} linhas x {len(datas)} dias")

    MAPA_CAT = {
        "Funcion.":"Funcion.", "Funcionario":"Funcion.",
        "Gratuitos":"Gratuitos", "Gratuito":"Gratuitos",
        "Integ.":"Integ.", "Integracao":"Integ.",
        "Pag/Cartao":"Pag/Cartao","Pag/Cart\u00e3o":"Pag/Cartao",
        "Comum":"Comum","Escolar":"Escolar",
        "Pagantes":"Pagantes","VT":"VT",
        "Vale Transporte":"VT","Total":"Total",
    }
    COLS_ALVO = ["Comum","Escolar","Funcion.","Gratuitos","Integ.",
                 "Pag/Cartao","Pagantes","VT","Total"]

    valores = {}
    for linha in linhas:
        cells = [c.get_text(strip=True) for c in linha.find_all(["td","th"], recursive=False)]
        if len(cells) < 3:
            continue
        # Categoria esta na posicao 1 (posicao 0 e vazia)
        cat_raw = cells[1].strip()
        cat = MAPA_CAT.get(cat_raw)
        if not cat:
            continue

        # Valores: cells[2 .. 2+n_dias-1], ultimo = total
        n_dias = len(datas)
        col_inicio = 2
        col_fim    = col_inicio + n_dias  # exclusivo

        vals_dia = []
        for c in cells[col_inicio:col_fim]:
            try:
                v = float(c.replace("\xa0","").replace(" ","")
                           .replace(".","").replace(",","."))
            except (ValueError, AttributeError):
                v = 0.0
            vals_dia.append(v)

        while len(vals_dia) < n_dias:
            vals_dia.append(0.0)
        valores[cat] = vals_dia

    if not valores:
        print("[!] Nenhum valor extraido das linhas da tabela.")
        return None

    # Monta DataFrame (uma linha por dia)
    registros = []
    for i, dt in enumerate(datas):
        reg = {"data": dt}
        for col in COLS_ALVO:
            vl = valores.get(col, [])
            reg[col] = vl[i] if i < len(vl) else 0.0
        registros.append(reg)

    df = pd.DataFrame(registros)

    # Fallback: se Total veio zerado mas os demais campos têm dados, recalcula
    COLS_SOMA = ["Comum", "Escolar", "Funcion.", "Gratuitos", "Integ.",
                 "Pag/Cartao", "Pagantes", "VT"]
    mask = (df["Total"] == 0) & (df[COLS_SOMA].sum(axis=1) > 0)
    if mask.any():
        df.loc[mask, "Total"] = df.loc[mask, COLS_SOMA].sum(axis=1)
        print(f"[!] Total recalculado por soma em {mask.sum()} dia(s) (campo nao veio do relatorio)")

    df["mes"]        = df["data"].dt.month
    df["mes_nome"]   = df["data"].dt.strftime("%b")
    df["dia_semana"] = df["data"].dt.day_name()
    return df.sort_values("data").drop_duplicates("data").reset_index(drop=True)


# ── SALVAR BANCO ──────────────────────────────────────────────────────────────

def salvar_banco(df: pd.DataFrame, db_path: Path = DB_PATH):
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS demanda_diaria (
            data TEXT PRIMARY KEY,
            Comum REAL DEFAULT 0, Escolar REAL DEFAULT 0,
            "Funcion." REAL DEFAULT 0, Gratuitos REAL DEFAULT 0,
            "Integ." REAL DEFAULT 0, "Pag/Cartao" REAL DEFAULT 0,
            Pagantes REAL DEFAULT 0, VT REAL DEFAULT 0, Total REAL DEFAULT 0,
            mes INTEGER, mes_nome TEXT, dia_semana TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_data ON demanda_diaria(data)")
    novos = atualizados = 0
    for _, row in df.iterrows():
        ds = row["data"].strftime("%Y-%m-%d %H:%M:%S")
        existe = conn.execute("SELECT 1 FROM demanda_diaria WHERE data=?",(ds,)).fetchone()
        vals = tuple(float(row.get(c,0) or 0) for c in
                     ["Comum","Escolar","Funcion.","Gratuitos","Integ.",
                      "Pag/Cartao","Pagantes","VT","Total"])
        meta = (int(row.get("mes",0) or 0),
                str(row.get("mes_nome","") or ""),
                str(row.get("dia_semana","") or ""))
        if existe:
            conn.execute("""UPDATE demanda_diaria SET Comum=?,Escolar=?,"Funcion."=?,
                Gratuitos=?,"Integ."=?,"Pag/Cartao"=?,Pagantes=?,VT=?,Total=?,
                mes=?,mes_nome=?,dia_semana=? WHERE data=?""",(*vals,*meta,ds))
            atualizados += 1
        else:
            conn.execute("""INSERT INTO demanda_diaria
                (data,Comum,Escolar,"Funcion.",Gratuitos,"Integ.","Pag/Cartao",
                 Pagantes,VT,Total,mes,mes_nome,dia_semana) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ds,*vals,*meta))
            novos += 1
    conn.commit(); conn.close()
    print(f"[OK] Banco: {novos} novos + {atualizados} atualizados -> {db_path.name}")
    return novos, atualizados


# ── PIPELINE PRINCIPAL ────────────────────────────────────────────────────────

def pipeline(data_ini: str, data_fim: str, headless: bool = True):
    """
    Fluxo completo para Demanda por Dia:
    Playwright login -> abre relatorio -> parseia -> salva banco.
    """
    print(f"\n{'='*60}")
    print(f"  TDMax: Demanda por Dia  |  {data_ini} a {data_fim}")
    print(f"{'='*60}\n")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=headless,
            downloads_path=str(DL_DIR),
        )
        context = browser.new_context(accept_downloads=True)
        page    = context.new_page()

        try:
            login(page)
            html = obter_html_relatorio(context, 200, data_ini, data_fim)

            df = parsear_demanda_por_dia(html, data_ini, data_fim)
            if df is None or df.empty:
                print("[!] Nenhum dado extraido.")
                return 0, 0

            print(f"\n[i] {len(df)} registros extraidos:")
            print(df[["data","Comum","Pagantes","Gratuitos","Total"]].to_string(index=False))

            return salvar_banco(df)

        except PWTimeout as e:
            print(f"[X] Timeout: {e}")
        except Exception as e:
            print(f"[X] Erro: {e}")
            import traceback; traceback.print_exc()
        finally:
            context.close()
            browser.close()

    return 0, 0


def pipeline_mensal(ano_mes: str, headless: bool = True):
    """Baixa um mes inteiro. Formato: AAAA-MM"""
    ano, mes = map(int, ano_mes.split("-"))
    ultimo = calendar.monthrange(ano, mes)[1]
    ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
    fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
    return pipeline(ini, fim, headless=headless)


def pipeline_anual(ano: int, headless: bool = True):
    """Baixa o ano inteiro mes a mes."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Demanda por Dia -- Ano {ano}")
    print(f"{'='*60}")
    total_novos = total_atualiz = 0
    for mes in range(1, 13):
        ultimo = calendar.monthrange(ano, mes)[1]
        ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
        fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
        print(f"\n--- Mes {mes:02d}/{ano}: {ini} a {fim} ---")
        try:
            n, a = pipeline(ini, fim, headless=headless)
            total_novos    += n
            total_atualiz  += a
        except Exception as e:
            print(f"[X] Erro: {e}")
        time.sleep(2)
    print(f"\n[OK] Ano {ano} concluido: {total_novos} novos + {total_atualiz} atualizados")


# ── VIAGENS POR LINHA: NAVEGACAO ─────────────────────────────────────────────

EMPRESA_ID   = os.environ["TDMAX_EMPRESA_ID"]
GRUPO_LINHA  = os.environ.get("TDMAX_GRUPO_LINHA", "1")


def obter_htmls_viagens(context, data_ini: str, data_fim: str) -> list:
    """
    Abre /Report/459 (Viagens por Linha), preenche form, navega todas as
    paginas do ReportViewer e retorna lista de HTML strings (uma por pagina).

    data_ini / data_fim: formato DD/MM/AAAA
    """
    rp = context.new_page()
    _goto_com_retry(rp, f"{BASE_URL}/Report/459", "#DataIni")
    print("[OK] /Report/459 (Viagens por Linha) carregado")

    # Datas via JS (sem campos Hora neste relatorio)
    rp.evaluate(f"document.getElementById('DataIni').value = '{data_ini}'")
    rp.evaluate(f"document.getElementById('DataFim').value  = '{data_fim}'")

    # Dropdowns obrigatorios
    rp.select_option("#GrupoLinhaID", value=GRUPO_LINHA)
    rp.select_option("#EmpresaID",    value=EMPRESA_ID)
    print(f"[OK] Datas: {data_ini} a {data_fim}  |  Empresa={EMPRESA_ID}  Grupo={GRUPO_LINHA}")

    rp.click("button[type='submit']")
    rp.wait_for_load_state("domcontentloaded", timeout=10_000)
    time.sleep(2)

    # Modal LGPD
    try:
        rp.locator("a:has-text('SIM')").first.click(timeout=6_000)
        print("[OK] Modal LGPD aceito")
        rp.wait_for_load_state("domcontentloaded", timeout=10_000)
        time.sleep(2)
    except PWTimeout:
        pass

    # Aguarda tabela renderizar
    try:
        rp.wait_for_selector("td:has-text('Total Geral')", timeout=25_000)
        time.sleep(1)
    except PWTimeout:
        print("[!] Timeout aguardando tabela Viagens por Linha.")
        html = rp.content()
        (DL_DIR / "debug_viagens_timeout.html").write_text(html, encoding="utf-8")
        rp.close()
        return []

    paginas = []
    pagina_atual = 0

    while True:
        pagina_atual += 1
        paginas.append(rp.content())
        print(f"[i] Pagina {pagina_atual} capturada")

        # Tenta ir para proxima pagina via botao "Pagina siguiente"
        try:
            next_btn = rp.locator("input[title='Pagina siguiente']").first
            # Se o botao estiver desabilitado, chegamos ao fim
            if next_btn.get_attribute("disabled") is not None:
                break
            next_btn.click(timeout=5_000)
            rp.wait_for_load_state("domcontentloaded", timeout=10_000)
            time.sleep(1)
            # Verifica se pagina realmente mudou
            try:
                rp.wait_for_selector("td:has-text('Total Geral')", timeout=10_000)
            except PWTimeout:
                break
        except PWTimeout:
            break
        except Exception:
            break

    rp.close()
    print(f"[OK] {len(paginas)} pagina(s) coletadas")
    return paginas


# ── VIAGENS POR LINHA: PARSER ─────────────────────────────────────────────────

def parsear_html_viagens(htmls: list, data: str) -> "pd.DataFrame | None":
    """
    Parseia lista de HTMLs do relatorio Viagens por Linha.

    Estrutura das linhas relevantes na tabela:
      ['','','Linha:','100       -TINGA X OLARIA','','']   -> cabecalho de linha
      ['','','','','Prefixo','','Viagens']                  -> header (ignorar)
      ['','','','','25447','','17']                         -> prefixo, viagens
      ['','','','','','Total Geral','42']                   -> total da linha

    Retorna DataFrame com: data, linha_cod, linha_nome, prefixo, viagens
    """
    registros = []
    linhas_vistas = set()  # evita duplicatas entre paginas

    for html in htmls:
        soup = BeautifulSoup(html, "lxml")

        # Procura a tabela com padrao 'Linha:' nas celulas
        tabela_alvo = None
        for t in soup.find_all("table"):
            rows = t.find_all("tr")
            for row in rows:
                cells = [td.get_text(strip=True) for td in row.find_all(["td","th"])]
                if len(cells) >= 4 and cells[2] == "Linha:":
                    tabela_alvo = t
                    break
            if tabela_alvo:
                break

        if not tabela_alvo:
            continue

        linha_cod  = None
        linha_nome = None

        for row in tabela_alvo.find_all("tr"):
            cells = [td.get_text(strip=True) for td in row.find_all(["td","th"])]

            # Cabecalho de linha: cells[2]='Linha:' e cells[3]='100 -TINGA X OLARIA'
            if len(cells) >= 4 and cells[2] == "Linha:":
                raw = cells[3]
                if "-" in raw:
                    partes = raw.split("-", 1)
                    linha_cod  = partes[0].strip()
                    linha_nome = partes[1].strip()
                else:
                    linha_cod  = raw.strip()
                    linha_nome = ""
                continue

            # Linha de dados: cells[4]=prefixo (numero), cells[6]=viagens
            if linha_cod and len(cells) >= 7:
                prefixo_raw = cells[4].strip()
                viagens_raw = cells[6].strip()
                if (prefixo_raw.isdigit() and viagens_raw.isdigit()
                        and cells[5] == ""):
                    chave = (data, linha_cod, prefixo_raw)
                    if chave not in linhas_vistas:
                        linhas_vistas.add(chave)
                        registros.append({
                            "data":       data,
                            "linha_cod":  linha_cod,
                            "linha_nome": linha_nome,
                            "prefixo":    prefixo_raw,
                            "viagens":    int(viagens_raw),
                        })

    if not registros:
        print("[!] Nenhum registro de viagens extraido.")
        return None

    df = pd.DataFrame(registros)
    df = df.sort_values(["linha_cod", "prefixo"]).reset_index(drop=True)
    return df


# ── VIAGENS POR LINHA: BANCO ──────────────────────────────────────────────────

def salvar_viagens(df: pd.DataFrame, db_path: Path = DB_PATH):
    """UPSERT na tabela viagens_por_linha."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS viagens_por_linha (
            data       TEXT NOT NULL,
            linha_cod  TEXT NOT NULL,
            linha_nome TEXT,
            prefixo    TEXT NOT NULL,
            viagens    INTEGER DEFAULT 0,
            PRIMARY KEY (data, linha_cod, prefixo)
        )
    """)
    novos = atualizados = 0
    for _, row in df.iterrows():
        existe = conn.execute(
            "SELECT 1 FROM viagens_por_linha WHERE data=? AND linha_cod=? AND prefixo=?",
            (row["data"], row["linha_cod"], row["prefixo"])
        ).fetchone()
        if existe:
            conn.execute(
                "UPDATE viagens_por_linha SET linha_nome=?, viagens=? "
                "WHERE data=? AND linha_cod=? AND prefixo=?",
                (row["linha_nome"], row["viagens"],
                 row["data"], row["linha_cod"], row["prefixo"])
            )
            atualizados += 1
        else:
            conn.execute(
                "INSERT INTO viagens_por_linha (data, linha_cod, linha_nome, prefixo, viagens) "
                "VALUES (?,?,?,?,?)",
                (row["data"], row["linha_cod"], row["linha_nome"],
                 row["prefixo"], row["viagens"])
            )
            novos += 1
    conn.commit()
    conn.close()
    print(f"[OK] viagens_por_linha: {novos} novos + {atualizados} atualizados")
    return novos, atualizados


# ── PIPELINE VIAGENS POR LINHA ────────────────────────────────────────────────

def pipeline_viagens(data_ini: str, data_fim: str, headless: bool = True):
    """
    Fluxo completo para Viagens por Linha, dia a dia.
    Itera cada dia do intervalo, baixa e salva no banco.
    """
    print(f"\n{'='*60}")
    print(f"  TDMax: Viagens por Linha  |  {data_ini} a {data_fim}")
    print(f"{'='*60}\n")

    d_ini = datetime.strptime(data_ini, "%d/%m/%Y")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y")
    dias  = []
    d = d_ini
    while d <= d_fim:
        dias.append(d)
        d += timedelta(days=1)

    total_novos = total_atualiz = 0

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context()
        page    = context.new_page()

        try:
            login(page)

            for dia in dias:
                data_str = dia.strftime("%d/%m/%Y")
                data_db  = dia.strftime("%Y-%m-%d")
                print(f"\n--- {data_str} ---")

                htmls = obter_htmls_viagens(context, data_str, data_str)
                if not htmls:
                    print(f"[!] Sem dados para {data_str}")
                    continue

                df = parsear_html_viagens(htmls, data_db)
                if df is None or df.empty:
                    print(f"[!] Nenhum registro para {data_str}")
                    continue

                total_linhas  = df["linha_cod"].nunique()
                total_viagens = df["viagens"].sum()
                print(f"[i] {len(df)} prefixos | {total_linhas} linhas | {total_viagens} viagens")

                n, a = salvar_viagens(df)
                total_novos   += n
                total_atualiz += a
                time.sleep(1)

        except PWTimeout as e:
            print(f"[X] Timeout: {e}")
        except Exception as e:
            print(f"[X] Erro: {e}")
            import traceback; traceback.print_exc()
        finally:
            context.close()
            browser.close()

    print(f"\n[OK] Concluido: {total_novos} novos + {total_atualiz} atualizados")
    return total_novos, total_atualiz


def pipeline_viagens_mensal(ano_mes: str, headless: bool = True):
    """Viagens por Linha para um mes inteiro. Formato: AAAA-MM"""
    ano, mes = map(int, ano_mes.split("-"))
    ultimo = calendar.monthrange(ano, mes)[1]
    ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
    fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
    return pipeline_viagens(ini, fim, headless=headless)


# ── PASSAGEIROS POR LINHA: Report 226 ────────────────────────────────────────

def _obter_htmls_paginado(context, report_id: int, data_ini: str, data_fim: str,
                          sinal: str = "Total", debug_prefix: str = "debug") -> list:
    """
    Abre /Report/<id>, preenche form (datas + dropdowns opcionais),
    navega todas as paginas do ReportViewer e retorna lista de HTMLs.
    """
    rp = context.new_page()
    _goto_com_retry(rp, f"{BASE_URL}/Report/{report_id}", "#DataIni")
    print(f"[OK] /Report/{report_id} carregado")

    rp.evaluate(f"document.getElementById('DataIni').value = '{data_ini}'")
    rp.evaluate(f"document.getElementById('DataFim').value  = '{data_fim}'")
    for fld, val in [("Hora_DataIni", "00:00"), ("Hora_DataFim", "23:59")]:
        try:
            rp.evaluate(f"document.getElementById('{fld}').value = '{val}'")
        except Exception:
            pass
    for sel, val in [("#GrupoLinhaID", GRUPO_LINHA), ("#EmpresaID", EMPRESA_ID)]:
        try:
            rp.select_option(sel, value=val)
        except Exception:
            pass
    print(f"[OK] Datas: {data_ini} a {data_fim}")

    rp.click("button[type='submit']")
    rp.wait_for_load_state("domcontentloaded", timeout=10_000)
    time.sleep(2)

    try:
        rp.locator("a:has-text('SIM')").first.click(timeout=6_000)
        print("[OK] Modal LGPD aceito")
        rp.wait_for_load_state("domcontentloaded", timeout=10_000)
        time.sleep(2)
    except PWTimeout:
        pass

    try:
        rp.wait_for_selector(f"td:has-text('{sinal}')", timeout=30_000)
        time.sleep(1)
    except PWTimeout:
        print(f"[!] Timeout aguardando /Report/{report_id}.")
        html = rp.content()
        (DL_DIR / f"{debug_prefix}_timeout.html").write_text(html, encoding="utf-8")
        rp.close()
        return []

    paginas = []
    while True:
        paginas.append(rp.content())
        print(f"[i] Pagina {len(paginas)} capturada")
        try:
            btn = rp.locator("input[title='Pagina siguiente']").first
            if btn.get_attribute("disabled") is not None:
                break

            # Lê o número da página atual ANTES de clicar para poder
            # detectar a troca real de conteúdo (evita capturar a mesma
            # página duas vezes quando o wait_for_selector dispara no
            # conteúdo antigo ainda presente no DOM)
            try:
                pagina_atual = int(
                    rp.locator("input[size='3']").first.input_value(timeout=2_000)
                )
            except Exception:
                pagina_atual = len(paginas)

            btn.click(timeout=5_000)
            rp.wait_for_load_state("domcontentloaded", timeout=10_000)

            # Aguarda até o indicador de página mudar (nova página carregada)
            try:
                rp.wait_for_function(
                    f"() => {{ "
                    f"  var inp = document.querySelector(\"input[size='3']\"); "
                    f"  return inp && parseInt(inp.value) > {pagina_atual}; "
                    f"}}",
                    timeout=10_000,
                )
            except PWTimeout:
                # Fallback: se não encontrar o indicador, usa sleep + sinal
                time.sleep(2)
                rp.wait_for_selector(f"td:has-text('{sinal}')", timeout=8_000)

        except Exception:
            break

    rp.close()
    print(f"[OK] {len(paginas)} pagina(s) coletadas")
    return paginas


def _num(s: str) -> float:
    """Converte string numerica brasileira (ponto=milhar, virgula=decimal) para float."""
    try:
        return float(s.strip().replace(".", "").replace(",", "."))
    except (ValueError, AttributeError):
        return 0.0


def parsear_pass_linha(htmls: list, data: str) -> "pd.DataFrame | None":
    """
    Parse do relatorio Demanda por Linha (226).

    Estrutura real: matriz pivotada onde as LINHAS sao as colunas.
      Header:  ['', 'Linhas', '100', '101', ..., 'Total']
      Dados:   ['', 'Comum',  '11',  '10',  ..., '683' ]
      Total:   ['', 'Total',  '138', '89',  ..., '5099']

    Estrategia: itera todos os <tr> (inclusive aninhados), localiza o
    header row (cells[1]=='Linhas'), depois o total row (cells[1]=='Total')
    e emparelha os codigos com os valores. Deduplica pelo primeiro par
    valido encontrado.
    """
    linha_codigos: "list | None" = None
    passageiros: "dict" = {}

    for html in htmls:
        soup = BeautifulSoup(html, "lxml")

        for row in soup.find_all("tr"):
            cells = [td.get_text(strip=True)
                     for td in row.find_all(["td", "th"], recursive=False)]

            # Header row com codigos das linhas nas colunas
            if len(cells) >= 3 and cells[1] == "Linhas":
                # cells[2:-1] = codigos, cells[-1] = 'Total' (excluir)
                if linha_codigos is None:
                    linha_codigos = [c.strip() for c in cells[2:-1] if c.strip()]
                continue

            # Linha de total por linha (passageiros totais)
            if linha_codigos and len(cells) >= 3 and cells[1] == "Total":
                valores = cells[2:-1]  # exclui o total geral (ultima coluna)
                for cod, vs in zip(linha_codigos, valores):
                    if cod not in passageiros:
                        passageiros[cod] = int(_num(vs))
                # Para de processar apos o primeiro par header+total valido
                # (a mesma tabela aparece duplicada no HTML)
                break

        if passageiros:
            break  # encontrou em uma das paginas, para

    if not passageiros:
        if htmls:
            arq = DL_DIR / f"debug_pass_linha_{data}.html"
            arq.write_text(htmls[0], encoding="utf-8")
            print(f"[!] Nenhum registro. HTML salvo: {arq.name}")
        return None

    registros = [
        {"data": data, "linha_cod": cod, "linha_nome": cod, "passageiros": p}
        for cod, p in passageiros.items() if p > 0
    ]
    if not registros:
        return None

    df = pd.DataFrame(registros).sort_values("linha_cod").reset_index(drop=True)
    return df


def salvar_pass_linha(df: pd.DataFrame, db_path: Path = DB_PATH):
    """Grava passageiros_por_linha com replace por data (delete + insert)."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS passageiros_por_linha (
            data        TEXT NOT NULL,
            linha_cod   TEXT NOT NULL,
            linha_nome  TEXT,
            passageiros INTEGER DEFAULT 0,
            PRIMARY KEY (data, linha_cod)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pl_data ON passageiros_por_linha(data)"
    )
    # Evita sobras de linhas antigas quando o relatorio retorna menos linhas no dia.
    for dt in df["data"].unique():
        conn.execute("DELETE FROM passageiros_por_linha WHERE data=?", (dt,))

    n = 0
    for _, row in df.iterrows():
        conn.execute(
            "INSERT INTO passageiros_por_linha (data, linha_cod, linha_nome, passageiros) "
            "VALUES (?,?,?,?)",
            (row["data"], row["linha_cod"], row["linha_nome"], row["passageiros"])
        )
        n += 1
    conn.commit()
    conn.close()
    print(f"[OK] passageiros_por_linha: {n} registros")
    return n, 0


def pipeline_pass_linha(data_ini: str, data_fim: str, headless: bool = True):
    """Demanda por Linha (226) — dia a dia."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Passageiros por Linha  |  {data_ini} a {data_fim}")
    print(f"{'='*60}\n")

    d_ini = datetime.strptime(data_ini, "%d/%m/%Y")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y")
    dias: list = []
    d = d_ini
    while d <= d_fim:
        dias.append(d)
        d += timedelta(days=1)

    total_novos = total_atualiz = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context()
        page    = context.new_page()
        try:
            login(page)
            for dia in dias:
                data_str = dia.strftime("%d/%m/%Y")
                data_db  = dia.strftime("%Y-%m-%d")
                print(f"\n--- {data_str} ---")
                htmls = _obter_htmls_paginado(context, 226, data_str, data_str,
                                              sinal="Total", debug_prefix="debug_pl")
                if not htmls:
                    continue
                df = parsear_pass_linha(htmls, data_db)
                if df is None or df.empty:
                    print(f"[!] Nenhum registro para {data_str}")
                    continue
                print(f"[i] {len(df)} linhas | {df['passageiros'].sum():,} passageiros")
                n, a = salvar_pass_linha(df)
                total_novos   += n
                total_atualiz += a
                time.sleep(1)
        except PWTimeout as e:
            print(f"[X] Timeout: {e}")
        except Exception as e:
            print(f"[X] Erro: {e}")
            import traceback; traceback.print_exc()
        finally:
            context.close()
            browser.close()

    print(f"\n[OK] Concluido: {total_novos} novos + {total_atualiz} atualizados")
    return total_novos, total_atualiz


def pipeline_pass_linha_mensal(ano_mes: str, headless: bool = True):
    ano, mes = map(int, ano_mes.split("-"))
    ultimo = calendar.monthrange(ano, mes)[1]
    ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
    fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
    return pipeline_pass_linha(ini, fim, headless=headless)


def pipeline_pass_linha_anual(ano: int, headless: bool = True):
    """Passageiros por Linha para o ano inteiro, mes a mes."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Passageiros por Linha -- Ano {ano}")
    print(f"{'='*60}")

    total_novos = total_atualiz = 0
    for mes in range(1, 13):
        ano_mes = f"{ano}-{mes:02d}"
        print(f"\n--- Mes {mes:02d}/{ano} ---")
        try:
            n, a = pipeline_pass_linha_mensal(ano_mes, headless=headless)
            total_novos += n
            total_atualiz += a
        except Exception as e:
            print(f"[X] Erro: {e}")
        time.sleep(2)

    print(f"\n[OK] Ano {ano} concluido: {total_novos} novos + {total_atualiz} atualizados")
    return total_novos, total_atualiz


# ── MOVIMENTACAO POR VIAGEM: Report 285 ──────────────────────────────────────

def parsear_movimentacao(htmls: list, data: str) -> "pd.DataFrame | None":
    """
    Parse do relatorio Movimentacao por Viagem (285).
    Extrai: data, linha_cod, linha_nome, hora (HH:MM), passageiros por viagem.

    Estrutura real:
      - Header de linha: celula unica com texto 'Linha: COD - NOME' (< 80 chars)
      - Linha de viagem: 22 celulas onde cells[5] = 'DD/MM/YYYY HH:MM:SS' (Inicio)
        e cells[-1] = total de passageiros na viagem

    Estrategia: itera TODOS os <tr> (inclusive aninhados) em ordem de documento.
    Atualiza contexto de linha ao encontrar header limpo; coleta viagens ao
    encontrar linhas com datetime em cells[5].
    """
    RE_LINHA    = re.compile(r"Linha:\s*([0-9A-Za-z]+)\s*-\s*(.+)$")
    RE_DATETIME = re.compile(r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2}$")

    registros  = []
    vistas: set = set()   # deduplicação: (linha, inicio_exato, prefixo)
    linha_cod  = None
    linha_nome = None

    for html in htmls:
        soup = BeautifulSoup(html, "lxml")

        for row in soup.find_all("tr"):
            cells = [td.get_text(strip=True)
                     for td in row.find_all(["td", "th"], recursive=False)]

            # Atualiza contexto de linha ao encontrar header limpo
            for c in cells:
                m = RE_LINHA.search(c)
                if m:
                    linha_cod  = m.group(1).strip()
                    linha_nome = m.group(2).strip()
                    break

            # Linha de dados de viagem: 22+ celulas, cells[5] = datetime Inicio
            if (linha_cod
                    and len(cells) >= 22
                    and RE_DATETIME.match(cells[5])):
                inicio = cells[5]        # 'DD/MM/YYYY HH:MM:SS'
                prefixo = cells[1]       # número do veículo
                chave = (linha_cod, inicio, prefixo)
                if chave in vistas:
                    continue
                vistas.add(chave)

                hora = inicio[11:16]     # 'HH:MM'
                try:
                    total = int(_num(cells[-1]))
                    registros.append({
                        "data":        data,
                        "linha_cod":   linha_cod,
                        "linha_nome":  linha_nome,
                        "hora":        hora,
                        "passageiros": total,
                    })
                except (ValueError, AttributeError):
                    pass

    if not registros:
        if htmls:
            arq = DL_DIR / f"debug_movimentacao_{data}.html"
            arq.write_text(htmls[0], encoding="utf-8")
            print(f"[!] Nenhum registro. HTML salvo: {arq.name}")
        return None

    df = pd.DataFrame(registros).sort_values(["linha_cod", "hora"]).reset_index(drop=True)
    return df


def salvar_movimentacao(df: pd.DataFrame, db_path: Path = DB_PATH):
    """Grava na tabela movimentacao_viagem (delete+insert por data)."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movimentacao_viagem (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            data        TEXT NOT NULL,
            linha_cod   TEXT NOT NULL,
            linha_nome  TEXT,
            hora        TEXT NOT NULL,
            passageiros INTEGER DEFAULT 0
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mv_data_linha "
        "ON movimentacao_viagem(data, linha_cod)"
    )
    for dt in df["data"].unique():
        conn.execute("DELETE FROM movimentacao_viagem WHERE data=?", (dt,))
    n = 0
    for _, row in df.iterrows():
        conn.execute(
            "INSERT INTO movimentacao_viagem (data, linha_cod, linha_nome, hora, passageiros) "
            "VALUES (?,?,?,?,?)",
            (row["data"], row["linha_cod"], row["linha_nome"], row["hora"], row["passageiros"])
        )
        n += 1
    conn.commit()
    conn.close()
    print(f"[OK] movimentacao_viagem: {n} registros")
    return n


def pipeline_movimentacao(data_ini: str, data_fim: str, headless: bool = True):
    """Movimentacao por Viagem (285) — dia a dia."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Movimentacao por Viagem  |  {data_ini} a {data_fim}")
    print(f"{'='*60}\n")

    d_ini = datetime.strptime(data_ini, "%d/%m/%Y")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y")
    dias: list = []
    d = d_ini
    while d <= d_fim:
        dias.append(d)
        d += timedelta(days=1)

    total = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context()
        page    = context.new_page()
        try:
            login(page)
            for dia in dias:
                data_str = dia.strftime("%d/%m/%Y")
                data_db  = dia.strftime("%Y-%m-%d")
                print(f"\n--- {data_str} ---")
                htmls = _obter_htmls_paginado(context, 285, data_str, data_str,
                                              sinal="Total", debug_prefix="debug_mv")
                if not htmls:
                    continue
                df = parsear_movimentacao(htmls, data_db)
                if df is None or df.empty:
                    print(f"[!] Nenhum registro para {data_str}")
                    continue
                print(f"[i] {df['linha_cod'].nunique()} linhas | {len(df)} viagens")
                total += salvar_movimentacao(df)
                time.sleep(1)
        except PWTimeout as e:
            print(f"[X] Timeout: {e}")
        except Exception as e:
            print(f"[X] Erro: {e}")
            import traceback; traceback.print_exc()
        finally:
            context.close()
            browser.close()

    print(f"\n[OK] Concluido: {total} registros totais")
    return total


def pipeline_movimentacao_mensal(ano_mes: str, headless: bool = True):
    ano, mes = map(int, ano_mes.split("-"))
    ultimo = calendar.monthrange(ano, mes)[1]
    ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
    fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
    return pipeline_movimentacao(ini, fim, headless=headless)


# ── MOVIMENTO DIARIO POR LINHA: Report 331 ────────────────────────────────────

COLS_MOV_DIARIO = ["Comum", "Escolar", "Funcion.", "Gratuitos", "Integ.",
                   "Pag/Cartao", "Pagantes", "VT", "Total"]

_MAPA_MOV = {
    "Funcion.": "Funcion.", "Funcionario": "Funcion.", "Funcionário": "Funcion.",
    "Gratuitos": "Gratuitos", "Gratuito": "Gratuitos",
    "Integ.": "Integ.", "Integracao": "Integ.", "Integração": "Integ.",
    "Pag/Cartao": "Pag/Cartao", "Pag/Cartão": "Pag/Cartao",
    "Comum": "Comum", "Escolar": "Escolar",
    "Pagantes": "Pagantes", "VT": "VT", "Vale Transporte": "VT",
    "Total": "Total",
}
_RE_DATA = re.compile(r"^\d{2}/\d{2}/\d{4}$")
_RE_LINHA_HDR = re.compile(r"Linha:\s*([0-9A-Za-z]+)\s*-\s*(.+)$")


def parsear_mov_diario_linha(htmls: list, data_ref: str) -> "pd.DataFrame | None":
    """
    Parse do relatorio Movimento Diario por Linha (331).

    Estrutura real — tabela plana, uma linha por codigo de linha:
      cells[0]  = vazio
      cells[1]  = linha_cod (ex: '010', '100') | 'Linha' (header) | 'Total'
      cells[2]  = Comum
      cells[3]  = Escolar
      cells[4]  = VT
      cells[5]  = Gratuitos
      cells[6]  = Funcionarios -> Funcion.
      cells[7]  = Integracao -> Integ.
      cells[8]  = Pag/Cartao
      cells[9]  = Soma (campo calculado — ignorado)
      cells[10] = Pagante -> Pagantes
      cells[11] = Poupa Fila (ignorado)
      cells[12] = Total
      cells[13] = Pagante R$ (ignorado)

    A data e fornecida externamente (data_ref = dia consultado).
    """
    registros: list = []
    vistas: set = set()   # deduplicacao entre paginas

    for html in htmls:
        soup = BeautifulSoup(html, "lxml")

        for row in soup.find_all("tr"):
            cells = [td.get_text(strip=True)
                     for td in row.find_all(["td", "th"], recursive=False)]

            if len(cells) < 13:
                continue

            cod = cells[1].strip()

            # Ignora header e totais
            if cod in ("", "Linha", "Total"):
                continue

            # Apenas linhas com codigo numerico (podem ter letras: '010', '306')
            if not cod:
                continue

            if cod in vistas:
                continue
            vistas.add(cod)

            registros.append({
                "data":       data_ref,
                "linha_cod":  cod,
                "linha_nome": cod,           # relatorio nao traz nome
                "Comum":      _num(cells[2]),
                "Escolar":    _num(cells[3]),
                "VT":         _num(cells[4]),
                "Gratuitos":  _num(cells[5]),
                "Funcion.":   _num(cells[6]),
                "Integ.":     _num(cells[7]),
                "Pag/Cartao": _num(cells[8]),
                "Pagantes":   _num(cells[10]),
                "Total":      _num(cells[12]) if len(cells) > 12 else 0.0,
            })

    if not registros:
        if htmls:
            arq = DL_DIR / f"debug_mov_diario_{data_ref}.html"
            arq.write_text(htmls[0], encoding="utf-8")
            print(f"[!] Nenhum registro. HTML salvo: {arq.name}")
        return None

    df = pd.DataFrame(registros)
    df = df.sort_values(["data", "linha_cod"]).reset_index(drop=True)
    return df


def salvar_mov_diario_linha(df: pd.DataFrame, db_path: Path = DB_PATH):
    """Grava na tabela movimento_diario_por_linha (delete+insert por data)."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movimento_diario_por_linha (
            data         TEXT NOT NULL,
            linha_cod    TEXT NOT NULL,
            linha_nome   TEXT,
            Comum        REAL DEFAULT 0,
            Escolar      REAL DEFAULT 0,
            "Funcion."   REAL DEFAULT 0,
            Gratuitos    REAL DEFAULT 0,
            "Integ."     REAL DEFAULT 0,
            "Pag/Cartao" REAL DEFAULT 0,
            Pagantes     REAL DEFAULT 0,
            VT           REAL DEFAULT 0,
            Total        REAL DEFAULT 0,
            PRIMARY KEY (data, linha_cod)
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_mdl_data "
        "ON movimento_diario_por_linha(data)"
    )
    for dt in df["data"].unique():
        conn.execute("DELETE FROM movimento_diario_por_linha WHERE data=?", (dt,))
    n = 0
    for _, row in df.iterrows():
        conn.execute(
            "INSERT INTO movimento_diario_por_linha "
            "(data, linha_cod, linha_nome, Comum, Escolar, \"Funcion.\", "
            " Gratuitos, \"Integ.\", \"Pag/Cartao\", Pagantes, VT, Total) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (row["data"], row["linha_cod"], row["linha_nome"],
             float(row.get("Comum", 0) or 0),
             float(row.get("Escolar", 0) or 0),
             float(row.get("Funcion.", 0) or 0),
             float(row.get("Gratuitos", 0) or 0),
             float(row.get("Integ.", 0) or 0),
             float(row.get("Pag/Cartao", 0) or 0),
             float(row.get("Pagantes", 0) or 0),
             float(row.get("VT", 0) or 0),
             float(row.get("Total", 0) or 0))
        )
        n += 1
    conn.commit()
    conn.close()
    print(f"[OK] movimento_diario_por_linha: {n} registros")
    return n, 0


def pipeline_mov_diario_linha(data_ini: str, data_fim: str, headless: bool = True):
    """Movimento Diario por Linha (331) — dia a dia."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Movimento Diario por Linha  |  {data_ini} a {data_fim}")
    print(f"{'='*60}\n")

    d_ini = datetime.strptime(data_ini, "%d/%m/%Y")
    d_fim = datetime.strptime(data_fim, "%d/%m/%Y")
    dias: list = []
    d = d_ini
    while d <= d_fim:
        dias.append(d)
        d += timedelta(days=1)

    total = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context()
        page    = context.new_page()
        try:
            login(page)
            for dia in dias:
                data_str = dia.strftime("%d/%m/%Y")
                data_db  = dia.strftime("%Y-%m-%d")
                print(f"\n--- {data_str} ---")
                htmls = _obter_htmls_paginado(
                    context, 331, data_str, data_str,
                    sinal="Total", debug_prefix="debug_mdl"
                )
                if not htmls:
                    continue
                df = parsear_mov_diario_linha(htmls, data_db)
                if df is None or df.empty:
                    print(f"[!] Nenhum registro para {data_str}")
                    continue
                print(f"[i] {df['linha_cod'].nunique()} linhas | "
                      f"{df['Total'].sum():,.0f} passageiros")
                n, _ = salvar_mov_diario_linha(df)
                total += n
                time.sleep(1)
        except PWTimeout as e:
            print(f"[X] Timeout: {e}")
        except Exception as e:
            print(f"[X] Erro: {e}")
            import traceback; traceback.print_exc()
        finally:
            context.close()
            browser.close()

    print(f"\n[OK] Concluido: {total} registros totais")
    return total


def pipeline_mov_diario_linha_mensal(ano_mes: str, headless: bool = True):
    """Movimento Diario por Linha para um mes inteiro. Formato: AAAA-MM"""
    ano, mes = map(int, ano_mes.split("-"))
    ultimo = calendar.monthrange(ano, mes)[1]
    ini = datetime(ano, mes, 1).strftime("%d/%m/%Y")
    fim = datetime(ano, mes, ultimo).strftime("%d/%m/%Y")
    return pipeline_mov_diario_linha(ini, fim, headless=headless)


def pipeline_mov_diario_linha_anual(ano: int, headless: bool = True):
    """Movimento Diario por Linha para o ano inteiro, mes a mes."""
    print(f"\n{'='*60}")
    print(f"  TDMax: Movimento Diario por Linha -- Ano {ano}")
    print(f"{'='*60}")

    total = 0
    for mes in range(1, 13):
        ano_mes = f"{ano}-{mes:02d}"
        print(f"\n--- Mes {mes:02d}/{ano} ---")
        try:
            n = pipeline_mov_diario_linha_mensal(ano_mes, headless=headless)
            total += n if isinstance(n, int) else 0
        except Exception as e:
            print(f"[X] Erro: {e}")
        time.sleep(2)

    print(f"\n[OK] Ano {ano} concluido: {total} registros totais")
    return total


# ── STATUS DO BANCO ───────────────────────────────────────────────────────────

def status_banco():
    if not DB_PATH.exists():
        print(f"[!] Banco nao encontrado: {DB_PATH}")
        return
    conn = sqlite3.connect(str(DB_PATH))
    cur  = conn.cursor()

    # Demanda diaria
    cur.execute("SELECT COUNT(*), MIN(data), MAX(data), SUM(Total) FROM demanda_diaria")
    cnt, dmin, dmax, total = cur.fetchone()
    print(f"\n=== Banco: {DB_PATH.name} ===")
    print(f"\n[demanda_diaria]")
    print(f"  Registros  : {cnt}")
    print(f"  Periodo    : {dmin} a {dmax}")
    if total:
        print(f"  Total pass : {total:,.0f}")
    cur.execute("SELECT data, Total FROM demanda_diaria ORDER BY data DESC LIMIT 5")
    print("  Ultimos 5 dias:")
    for d, t in cur.fetchall():
        print(f"    {d}  {t:10,.0f}")

    def _info_tabela(nome, col_sum, label_sum):
        cur.execute(
            f"SELECT name FROM sqlite_master WHERE type='table' AND name='{nome}'"
        )
        if not cur.fetchone():
            return
        cur.execute(f"SELECT COUNT(*), MIN(data), MAX(data), SUM({col_sum}) FROM {nome}")
        cnt2, dmin2, dmax2, total2 = cur.fetchone()
        cur.execute(f"SELECT COUNT(DISTINCT data) FROM {nome}")
        dias2 = cur.fetchone()[0]
        print(f"\n[{nome}]")
        print(f"  Registros  : {cnt2}  ({dias2} dias)")
        print(f"  Periodo    : {dmin2} a {dmax2}")
        if total2:
            print(f"  {label_sum:<11}: {total2:,.0f}")
        cur.execute(
            f"SELECT data, SUM({col_sum}) FROM {nome} "
            f"GROUP BY data ORDER BY data DESC LIMIT 5"
        )
        print("  Ultimos 5 dias:")
        for d, t in cur.fetchall():
            print(f"    {d}  {t:10,.0f}")

    _info_tabela("viagens_por_linha",          "viagens",    "Total viag")
    _info_tabela("passageiros_por_linha",      "passageiros","Total pass")
    _info_tabela("movimentacao_viagem",        "passageiros","Total pass")
    _info_tabela("movimento_diario_por_linha", "Total",      "Total pass")

    conn.close()


# ── ENTRY POINT ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TDMax Downloader")
    parser.add_argument("--inicio",   default=None,  help="DD/MM/AAAA")
    parser.add_argument("--fim",      default=None,  help="DD/MM/AAAA")
    parser.add_argument("--mes",      default=None,  help="AAAA-MM")
    parser.add_argument("--ano",      type=int, default=None)
    parser.add_argument("--visivel",  action="store_true")
    parser.add_argument("--status",   action="store_true")
    parser.add_argument("--viagens",           action="store_true",
                        help="Viagens por Linha (Report 459)")
    parser.add_argument("--passageiros-linha", action="store_true",
                        help="Passageiros por Linha por dia (Report 226)")
    parser.add_argument("--movimentacao",      action="store_true",
                        help="Movimentacao por Viagem com horario (Report 285)")
    parser.add_argument("--mov-diario-linha",  action="store_true",
                        help="Movimento Diario por Linha (Report 331)")
    args = parser.parse_args()

    hl = not args.visivel

    hoje  = datetime.today()
    fim_p = args.fim    or (hoje - timedelta(days=1)).strftime("%d/%m/%Y")
    ini_p = args.inicio or (hoje - timedelta(days=7)).strftime("%d/%m/%Y")

    if args.status:
        status_banco()
    elif args.viagens:
        if args.mes:
            pipeline_viagens_mensal(args.mes, headless=hl)
        else:
            pipeline_viagens(data_ini=ini_p, data_fim=fim_p, headless=hl)
    elif args.passageiros_linha:
        if args.ano:
            pipeline_pass_linha_anual(args.ano, headless=hl)
        elif args.mes:
            pipeline_pass_linha_mensal(args.mes, headless=hl)
        else:
            pipeline_pass_linha(data_ini=ini_p, data_fim=fim_p, headless=hl)
    elif args.movimentacao:
        if args.mes:
            pipeline_movimentacao_mensal(args.mes, headless=hl)
        else:
            pipeline_movimentacao(data_ini=ini_p, data_fim=fim_p, headless=hl)
    elif getattr(args, "mov_diario_linha", False):
        if args.ano:
            pipeline_mov_diario_linha_anual(args.ano, headless=hl)
        elif args.mes:
            pipeline_mov_diario_linha_mensal(args.mes, headless=hl)
        else:
            pipeline_mov_diario_linha(data_ini=ini_p, data_fim=fim_p, headless=hl)
    elif args.ano:
        pipeline_anual(args.ano, headless=hl)
    elif args.mes:
        pipeline_mensal(args.mes, headless=hl)
    else:
        pipeline(data_ini=ini_p, data_fim=fim_p, headless=hl)
