#!/usr/bin/env bash
set -e

echo ""
echo "=============================================="
echo "  تجهيز بوت فيديوهات القرآن الكريم (Termux)"
echo "=============================================="
echo ""

echo "[1/3] تثبيت البرامج الأساسية (قد يأخذ 1-3 دقائق أول مرة)..."
pkg update -y
pkg install -y python ffmpeg git libjpeg-turbo zlib freetype harfbuzz fribidi libraqm
pkg install -y python-pillow 2>/dev/null || true

echo ""
echo "[2/3] تثبيت مكتبات بايثون..."
pip install --upgrade pip
pip install requests python-dotenv python-telegram-bot
python3 -c "import PIL" 2>/dev/null || pip install Pillow

echo ""
echo "[3/3] إعداد توكن بوت تيليجرام..."
if [ ! -f .env ] || ! grep -q "^TELEGRAM_BOT_TOKEN=.\+" .env; then
  cp -f .env.example .env 2>/dev/null || true
  echo ""
  echo "الصق توكن البوت اللي خدته من @BotFather هنا ثم اضغط Enter:"
  read -r BOT_TOKEN
  BOT_TOKEN="$(echo "$BOT_TOKEN" | tr -d '[:space:]')"
  if [ -z "$BOT_TOKEN" ]; then
    echo "لم يتم إدخال توكن. أعد تشغيل: bash setup_termux.sh"
    exit 1
  fi
  if grep -q "^TELEGRAM_BOT_TOKEN=" .env 2>/dev/null; then
    sed -i "s|^TELEGRAM_BOT_TOKEN=.*|TELEGRAM_BOT_TOKEN=${BOT_TOKEN}|" .env
  else
    printf "\nTELEGRAM_BOT_TOKEN=%s\n" "$BOT_TOKEN" >> .env
  fi
  echo "تم حفظ التوكن بنجاح!"
else
  echo "التوكن محفوظ بالفعل في .env"
fi

echo ""
echo "=============================================="
echo "  تم! البوت شغال الآن — افتح تيليجرام وجرّبه"
echo "  (لإيقافه اضغط Ctrl+C)"
echo "=============================================="
echo ""
exec python3 telegram_bot.py
