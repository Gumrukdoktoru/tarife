#!/usr/bin/env bash
# Günlük çalıştırma: tara -> bülten üret -> depoya kaydet.
set -euo pipefail
cd "$(dirname "$0")"
TARIH="${1:-$(TZ=Europe/Istanbul date +%F)}"

python3 -c "import feedparser, bs4, requests" 2>/dev/null || pip install -q -r requirements.txt

python3 tarife_takip.py --date "$TARIH"
python3 bulten.py "$TARIH"

if git rev-parse --git-dir >/dev/null 2>&1; then
  git add -A data bulten sources.json
  git commit -q -m "Bülten: $TARIH" || echo "Değişiklik yok"
  for i in 1 2 3 4; do git push -q origin HEAD && break || sleep $((2**i)); done
fi
