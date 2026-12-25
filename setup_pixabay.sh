#!/usr/bin/env bash
set -e

cd "$(dirname "$0")" || exit 1
[ -f .env ] || cp -f .env.example .env 2>/dev/null || touch .env

echo ""
echo "=============================================="
echo "  Setup Free Pixabay Nature Backgrounds"
echo "=============================================="
echo "1. Open https://pixabay.com/api/docs/ on your phone"
echo "2. Log in / Sign up free"
echo "3. Scroll to 'Parameters' -> copy the value next to 'key'"
echo ""
echo ">>> Paste your Pixabay API Key below, then press Enter:"
read -r PIXABAY_KEY
PIXABAY_KEY="$(echo "$PIXABAY_KEY" | tr -d '[:space:]')"
# Mobile browsers sometimes split Pixabay keys across two lines right after '-'
if [[ "$PIXABAY_KEY" == *- ]]; then
  read -r PIXABAY_KEY_PART2
  PIXABAY_KEY_PART2="$(echo "$PIXABAY_KEY_PART2" | tr -d '[:space:]')"
  PIXABAY_KEY="${PIXABAY_KEY}${PIXABAY_KEY_PART2}"
fi

if [ -z "$PIXABAY_KEY" ]; then
  echo "No key entered. Cancelled."
  exit 1
fi

if grep -q "^PIXABAY_API_KEY=" .env 2>/dev/null; then
  sed -i "s|^PIXABAY_API_KEY=.*|PIXABAY_API_KEY=${PIXABAY_KEY}|" .env
else
  printf "\nPIXABAY_API_KEY=%s\n" "$PIXABAY_KEY" >> .env
fi

echo ""
echo "DONE! Pixabay nature videos are now enabled!"
echo "Restart the bot with: bash ~/quran-video-bot/start.sh"
echo ""
