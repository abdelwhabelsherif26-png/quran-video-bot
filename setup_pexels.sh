#!/usr/bin/env bash
set -e

cd "$(dirname "$0")" || exit 1
[ -f .env ] || cp -f .env.example .env 2>/dev/null || touch .env

echo ""
echo "=============================================="
echo "  Setup Free Pexels Nature Backgrounds"
echo "=============================================="
echo "1. Open https://www.pexels.com/api/ on your phone"
echo "2. Sign up free -> Copy your API Key"
echo ""
echo ">>> Paste your Pexels API Key below, then press Enter:"
read -r PEXELS_KEY
PEXELS_KEY="$(echo "$PEXELS_KEY" | tr -d '[:space:]')"

if [ -z "$PEXELS_KEY" ]; then
  echo "No key entered. Cancelled."
  exit 1
fi

if grep -q "^PEXELS_API_KEY=" .env 2>/dev/null; then
  sed -i "s|^PEXELS_API_KEY=.*|PEXELS_API_KEY=${PEXELS_KEY}|" .env
else
  printf "\nPEXELS_API_KEY=%s\n" "$PEXELS_KEY" >> .env
fi

echo ""
echo "DONE! Pexels nature videos are now enabled!"
echo "Restart the bot with: bash ~/quran-video-bot/start.sh"
echo ""
