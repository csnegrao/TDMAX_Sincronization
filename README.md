# TDMax — Extrator e Análise de Demanda de Passageiros

Pipeline automatizado para extrair dados do sistema **Transdata Smart (TDMax Reports)** da prefeitura de Caraguatatuba, persistir em banco SQLite local e gerar análises estatísticas e gráficos.

---

## Visão Geral

| Script | Função |
|--------|--------|
| `tdmax_downloader.py` | Login automático via Playwright, extração dos relatórios *Demanda por Dia* e *Viagens por Linha* e persistência em SQLite |
| `analise_estatistica.py` | Estatísticas descritivas e 12 gráficos a partir do banco `demanda.db` |
| `extrator.py` | Parser de PDFs de relatórios anuais exportados manualmente do sistema |

---

## Requisitos

- Python 3.10+
- Chromium (instalado pelo Playwright)

### Instalação das dependências

```bash
pip install playwright beautifulsoup4 pandas matplotlib scipy seaborn pymupdf lxml python-dotenv
playwright install chromium
```

---

## Configuração

Copie o arquivo de exemplo e preencha com as credenciais do sistema:

```bash
cp .env.example .env
```

Edite o `.env`:

```env
TDMAX_BASE_URL=https://SEU_SERVIDOR.itstransdata.com/TDMaxReports
TDMAX_USUARIO=seu_usuario
TDMAX_SENHA=sua_senha
TDMAX_EMPRESA_ID=00000
TDMAX_GRUPO_LINHA=1
```

> **Nunca commite o arquivo `.env`** — ele está listado no `.gitignore`.

---

## Uso — `tdmax_downloader.py`

### Demanda por Dia (Relatório 200)

```bash
# Últimos 7 dias (padrão)
python tdmax_downloader.py

# Intervalo específico
python tdmax_downloader.py --inicio 01/01/2026 --fim 31/03/2026

# Mês inteiro
python tdmax_downloader.py --mes 2026-03

# Ano inteiro (executa mês a mês)
python tdmax_downloader.py --ano 2026

# Exibir o browser durante a execução (útil para depuração)
python tdmax_downloader.py --mes 2026-03 --visivel

# Verificar o estado do banco
python tdmax_downloader.py --status
```

### Viagens por Linha (Relatório 459)

```bash
# Últimos 7 dias
python tdmax_downloader.py --viagens

# Intervalo específico
python tdmax_downloader.py --viagens --inicio 01/04/2026 --fim 13/04/2026

# Mês inteiro
python tdmax_downloader.py --viagens --mes 2026-04
```

### Estrutura do banco (`demanda.db`)

**Tabela `demanda_diaria`**

| Coluna | Tipo | Descrição |
|--------|------|-----------|
| `data` | TEXT (PK) | Data no formato `YYYY-MM-DD HH:MM:SS` |
| `Comum` | REAL | Passageiros comuns |
| `Escolar` | REAL | Passageiros escolares |
| `Funcion.` | REAL | Funcionários |
| `Gratuitos` | REAL | Gratuidades |
| `Integ.` | REAL | Integração |
| `Pag/Cartao` | REAL | Pagantes por cartão |
| `Pagantes` | REAL | Total de pagantes |
| `VT` | REAL | Vale-transporte |
| `Total` | REAL | Total de passageiros |
| `mes` | INTEGER | Número do mês |
| `mes_nome` | TEXT | Abreviação do mês (Jan, Fev…) |
| `dia_semana` | TEXT | Dia da semana em inglês |

**Tabela `viagens_por_linha`**

| Coluna | Tipo | Descrição |
|--------|------|-----------|
| `data` | TEXT | Data no formato `YYYY-MM-DD` |
| `linha_cod` | TEXT | Código da linha |
| `linha_nome` | TEXT | Nome da linha |
| `prefixo` | TEXT | Prefixo do veículo |
| `viagens` | INTEGER | Número de viagens realizadas |

---

## Uso — `analise_estatistica.py`

Gera estatísticas descritivas no terminal e salva 12 gráficos na pasta `analise_graficos/`.

```bash
python analise_estatistica.py
```

### Gráficos gerados

| Arquivo | Descrição |
|---------|-----------|
| `01_serie_temporal.png` | Total diário com média móvel 30 dias |
| `02_boxplot_dia_semana.png` | Distribuição por dia da semana |
| `03_media_dia_semana.png` | Média ± desvio padrão por dia da semana |
| `04_media_mensal_por_ano.png` | Média diária por mês, comparativo entre anos |
| `05_total_mensal_categorias.png` | Total mensal empilhado por categoria |
| `06_histograma_total.png` | Histograma com média, mediana e moda |
| `07_heatmap_dia_mes.png` | Heatmap dia da semana × mês |
| `08_top_linhas_viagens.png` | Top 15 linhas por total de viagens |
| `09_boxplot_linhas.png` | Distribuição de viagens — top 10 linhas |
| `10_minmax_mensal.png` | Mínimo, média e máximo diário por mês |
| `11_desvio_padrao_categorias.png` | Desvio padrão por categoria |
| `12_viagens_linha_dia_semana.png` | Média de viagens por dia — top 5 linhas |

---

## Uso — `extrator.py`

Extrai dados de um PDF de relatório anual exportado manualmente e salva no banco.

```bash
python extrator.py
```

> Por padrão lê o arquivo `Relatorio_anual.pdf` na mesma pasta. Edite a variável `CAMINHO_PDF` no script para apontar para outro arquivo.

---

## Estrutura de Arquivos

```
tdmax/
├── .env                  # Credenciais locais (NÃO versionado)
├── .env.example          # Template de configuração
├── .gitignore
├── README.md
├── tdmax_downloader.py   # Extração automática via Playwright
├── analise_estatistica.py# Análise e gráficos
├── extrator.py           # Parser de PDF
├── demanda.db            # Banco SQLite (NÃO versionado)
├── analise_graficos/     # Gráficos gerados (NÃO versionados)
├── downloads/            # HTMLs de debug do Playwright (NÃO versionado)
└── screenshots/          # Screenshots de debug (NÃO versionado)
```

---

## Fluxo Recomendado

```
1. Configurar .env com credenciais
          ↓
2. Baixar dados históricos
   python tdmax_downloader.py --ano 2025
          ↓
3. Manter atualizado (executar periodicamente)
   python tdmax_downloader.py          # últimos 7 dias
   python tdmax_downloader.py --viagens
          ↓
4. Gerar análises
   python analise_estatistica.py
```
