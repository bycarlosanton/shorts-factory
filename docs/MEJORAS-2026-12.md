# Mejoras de diciembre 2026 (rama `mejoras-resultados`)

Basadas en el diagnóstico del 20 dic 2026 y en YouTube Studio (últimos 28 días: 9.0K vistas,
61.9 % desliza al inicio, 92 % llega por el feed de Shorts, mejores videos de Dandy's World y
Murder Mystery 2).

## Qué cambia

| Problema | Antes | Ahora |
|---|---|---|
| GitHub arranca el cron con horas de retraso | 2 corridas al día; si llegaban tarde se saltaba un horario (24 de 41 cubiertos) | Corre cada hora de 12:23 a 23:23 (CDMX). El código solo produce si falta poco para un horario (2.5 h) o si uno pasó hace menos de 4 h sin video. Las demás corridas terminan en ~1 min sin guardar nada |
| "Todas las ideas eran repetidas" | Comparaba contra todo el historial, títulos y temas | Compara títulos contra los últimos 40 videos y temas contra los últimos 2. Si nada pasa, pide una segunda tanda y, como último recurso, usa la idea menos parecida (si no es casi un duplicado) |
| "La opinión no aparece en la narración" | Tiraba la corrida | Si solo quedan detalles menores tras 3 intentos, el guion se repara solo |
| Gemini saturado (falló 17 de 26 veces) | Esperaba 60 s y reintentaba el mismo modelo | Espera 35 s y pasa al siguiente modelo de Gemini. GitHub Models entra como respaldo gratis con el token del workflow |
| Falsa alarma de "privado bloqueado" en el reporte | Siempre aparecía | Solo aparece si algún video de la semana quedó privado de verdad |
| Copias en Releases | Cada video se guardaba también en la bandeja | Solo si la subida falla (`publish.outbox: nunca`) |

## Contenido

- **Juegos que más rinden:** 6 de cada 10 videos se enfocan en Dandy's World o Murder Mystery 2
  (`planner.priority_games`, `planner.priority_share`). Las ideas de esos juegos también tienen
  ventaja al elegir.
- **Gancho en el primer segundo:** la escena 1 tiene máximo 12 palabras y no puede empezar con
  saludos ni "en este video" (`script.max_hook_words`).
- **Series:** los videos de esos juegos llevan "| Parte N" en el título y cierran invitando a la
  siguiente parte, para que la gente vuelva y se suscriba.

Todo se ajusta en `config.yaml` sin tocar código.

## Lo que te toca a ti

1. Revisar la rama y, si te convence, unirla a `main` (Pull request → Merge). El horario nuevo
   solo empieza a correr cuando el cambio está en `main`.
2. Opcional: cargar los secrets `MISTRAL_API_KEY` y `OPENROUTER_API_KEY` (gratis) en
   Settings → Secrets and variables → Actions → New repository secret.
3. Después de unir, una corrida manual con `dry_run` en Actions confirma que todo arranca bien
   sin publicar nada.
