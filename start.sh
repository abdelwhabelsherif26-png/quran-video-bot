#!/usr/bin/env bash
cd "$(dirname "$0")" || exit 1

# Keep Android CPU awake while the bot runs in the background (if on Termux)
if command -v termux-wake-lock >/dev/null 2>&1; then
  termux-wake-lock 2>/dev/null || true
fi

trap 'if command -v termux-wake-unlock >/dev/null 2>&1; then termux-wake-unlock 2>/dev/null || true; fi; echo ""; echo "Bot stopped."; exit 0' INT TERM

echo "=============================================="
echo "  Quran Video Bot (Auto-Restart Enabled)"
echo "  Press Ctrl+C to stop"
echo "=============================================="

while true; do
  python3 telegram_bot.py
  echo "Bot disconnected. Restarting in 5 seconds..."
  sleep 5
done
