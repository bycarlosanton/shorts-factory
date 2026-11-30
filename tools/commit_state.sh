#!/usr/bin/env bash
# Guarda el estado (data/, reports/, assets/generated/) en el repo con reintentos.
# Cada commit cuenta como actividad: evita que GitHub apague los cron tras 60 días.
set -uo pipefail
msg="${1:-estado}"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add data reports assets/generated 2>/dev/null || true
if git diff --cached --quiet; then echo "sin cambios de estado"; exit 0; fi
git commit -q -m "$msg [skip ci]"
for i in 1 2 3 4 5; do
  if git push -q; then echo "estado guardado"; exit 0; fi
  echo "push rechazado; reintento $i"
  sleep $((i * 4))
  git pull -q --rebase || { git rebase --abort; git pull -q --no-rebase -X ours; }
done
echo "no se pudo guardar el estado" >&2
exit 1
