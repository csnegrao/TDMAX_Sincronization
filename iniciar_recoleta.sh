#!/bin/bash
# Lança a recoleta histórica em background com nohup.
# O processo continua mesmo após fechar o terminal.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG="$SCRIPT_DIR/recoletar_historico.log"
PID_FILE="$SCRIPT_DIR/recoletar_historico.pid"

# Verifica se já está rodando
if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE")
    if kill -0 "$PID" 2>/dev/null; then
        echo "[!] Processo já em execução (PID $PID)."
        echo "    Para acompanhar: tail -f $LOG"
        echo "    Para parar:      kill $PID"
        exit 1
    else
        rm -f "$PID_FILE"
    fi
fi

echo "============================================================"
echo "  TDMax — Iniciando recoleta histórica em background"
echo "  Log: $LOG"
echo "============================================================"

# Apaga log anterior se existir
> "$LOG"

# Lança com nohup e registra o PID
nohup python3 "$SCRIPT_DIR/recoletar_historico.py" "$@" \
    >> "$LOG" 2>&1 &

echo $! > "$PID_FILE"
PID=$(cat "$PID_FILE")

echo ""
echo "[OK] Processo iniciado (PID $PID)"
echo ""
echo "Comandos úteis:"
echo "  Acompanhar log em tempo real:  tail -f $LOG"
echo "  Verificar se ainda está ativo: kill -0 $PID && echo 'rodando' || echo 'parou'"
echo "  Parar a execução:              kill $PID"
echo ""
echo "Você pode fechar este terminal — a coleta continuará rodando."
