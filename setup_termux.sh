#!/usr/bin/env bash
set -e

echo ""
echo "=============================================="
echo "  Quran Video Bot Setup (Termux)"
echo "=============================================="
echo ""

echo "[1/3] Installing system packages..."
pkg update -y
pkg install -y python python-pip ffmpeg git libjpeg-turbo zlib freetype harfbuzz fribidi libraqm
pkg install -y python-pillow 2>/dev/null || true

echo ""
echo "[2/3] Installing Python libraries..."
pip install requests python-dotenv python-telegram-bot yt-dlp
python3 -c "import PIL" 2>/dev/null || pip install Pillow

echo ""
echo "[3/3] Telegram Bot Token..."
if [ ! -f .env ] || ! grep -q "^TELEGRAM_BOT_TOKEN=.\+" .env; then
  cp -f .env.example .env 2>/dev/null || true
  echo ""
  echo ">>> Paste your @BotFather Token below, then press Enter:"
  read -r BOT_TOKEN
  BOT_TOKEN="$(echo "$BOT_TOKEN" | tr -d '[:space:]')"
  if [ -z "$BOT_TOKEN" ]; then
    echo "No token entered. Run again: bash setup_termux.sh"
    exit 1
  fi
  if grep -q "^TELEGRAM_BOT_TOKEN=" .env 2>/dev/null; then
    sed -i "s|^TELEGRAM_BOT_TOKEN=.*|TELEGRAM_BOT_TOKEN=${BOT_TOKEN}|" .env
  else
    printf "\nTELEGRAM_BOT_TOKEN=%s\n" "$BOT_TOKEN" >> .env
  fi
  echo "Token saved!"
else
  echo "Token already saved in .env"
fi

echo ""
echo "=============================================="
echo "  DONE! Bot is running now!"
echo "  Open Telegram and message your bot."
echo "  (Press Ctrl+C to stop)"
echo "=============================================="
echo ""
exec python3 telegram_bot.py
