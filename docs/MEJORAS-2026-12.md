# Mejoras de diciembre 2026 (rama `mejoras-resultados`)

Basadas en el diagnóstico del 20 dic 2026 y en YouTube Studio (últimos 28 días: 9.0K vistas,
61.9 % desliza al inicio, 92 % llega por el feed de Shorts, mejores videos de Dandy's World y
Murder Mystery 2).

## Qué cambia

| Problema | Antes | Ahora |
|---|---|---|
| GitHub arranca el cron con horas de retraso | 2 corridas al día; si llegaban tarde se saltaba un horario (24 de 41 cubiertos) | Corre cada hora de 10:23 a 00:23 (CDMX). El código solo produce si falta poco para un horario (2.5 h) o si uno pasó hace menos de 4 h sin video. Las demás corridas terminan en ~1 min sin guardar nada |
| "Todas las ideas eran repetidas" | Comparaba contra todo el historial, títulos y temas | Compara títulos contra los últimos 40 videos y temas contra los últimos 2. Si nada pasa, pide una segunda tanda y, como último recurso, usa la idea menos parecida (si no es casi un duplicado) |
| "La opinión no aparece en la narración" | Tiraba la corrida | Si solo quedan detalles menores tras 3 intentos, el guion se repara solo |
| Gemini saturado (falló 17 de 26 veces) | Esperaba 60 s y reintentaba el mismo modelo | Espera 35 s y pasa al siguiente modelo de Gemini. GitHub Models entra como respaldo gratis con el token del workflow |
| Falsa alarma de "privado bloqueado" en el reporte | Siempre aparecía | Solo aparece si algún video de la semana quedó privado de verdad |
| Copias en Releases | Cada video se guardaba también en la bandeja | Solo si la subida falla (`publish.outbox: nunca`) |

## El canal aprende de sus resultados (learn.py)

Cada video guarda qué se decidió para él: **juego, formato, estilo de gancho, primer cuadro y
horario**. Cuando llegan sus métricas, cada decisión recibe el puntaje del video:

| Parte del puntaje | Peso | De dónde sale |
|---|---|---|
| Se quedó a ver | 35 % | vistas comprometidas / vistas (el "Stayed to watch" de Studio) |
| Retención | 20 % | % promedio visto |
| Alcance | 25 % | vistas (escala logarítmica) |
| Suscriptores | 15 % | suscriptores ganados por cada 1,000 vistas |
| Interacción | 5 % | likes, compartidos y comentarios |

Para el siguiente video, cada dimensión se elige con un bandido (muestreo de Thompson): lo que
mejor ha funcionado sale más seguido, lo poco probado sigue apareciendo y 1 de cada 10
decisiones prueba a propósito lo menos usado. Lo reciente pesa más (vida media de 21 días) y
con pocos videos la media se acerca a un punto de partida, para que un solo video con suerte no
decida todo. También existe la opción "juego libre", que deja elegir según las tendencias del día.

- **Juegos:** Dandy's World y Murder Mystery 2 arrancan con ventaja (`learning.priority_prior`)
  pero compiten con los demás según sus resultados.
- **Ganchos:** pregunta, giro, reto, peligro o secreto. La escena 1 tiene máximo 12 palabras y
  no puede empezar con saludos.
- **Primer cuadro:** Bloky en acción dentro de la escena, Bloky en primer plano reaccionando, o
  la escena sola. Se mide cuál hace que menos gente deslice. YouTube no deja poner miniatura
  propia a los Shorts subidos por API, así que el primer cuadro hace ese papel.
- **Series:** los videos de un juego elegido llevan "| Parte N" en el título y cierran invitando
  a la siguiente parte.
- **Horarios:** 13:00 y 21:00 (8 horas entre videos). El reporte semanal muestra cuál rinde más.
- **Métricas a diario:** la producción actualiza las métricas una vez al día antes de decidir.
  El permiso de YouTube Analytics ya está en tu token: no hace falta uno nuevo.
- **Reporte semanal:** nueva sección "Qué está aprendiendo el canal" con lo mejor de cada dimensión.

Todo se ajusta en `config.yaml` (secciones `learning`, `planner` y `publish`) sin tocar código.
Con `learning.enabled: false` vuelve al reparto fijo.

## Lo que te toca a ti

1. Revisar la rama y, si te convence, unirla a `main` (Pull request → Merge). El horario nuevo
   solo empieza a correr cuando el cambio está en `main`.
2. Opcional: cargar los secrets `MISTRAL_API_KEY` y `OPENROUTER_API_KEY` (gratis) en
   Settings → Secrets and variables → Actions → New repository secret.
3. Después de unir, una corrida manual con `dry_run` en Actions confirma que todo arranca bien
   sin publicar nada.

## Horario robusto (rama `horario-robusto`, 20 dic 2026)

El 20 dic, después del merge, no arrancó ninguna corrida programada en horas. No es un error
del archivo: GitHub arranca los cron de este repo con mucho retraso (mediana de ~8 h en las 39
corridas programadas de diciembre, hasta 17 h).

- **El cron corre cada hora, todo el día.** Las corridas sin nada que hacer terminan en ~1 minuto.
- **Publicación programada (`publish.schedule_publish_at: true`):** el video se produce hasta
  10 h antes (`publish.lead_hours`) y se sube privado con la hora del horario; YouTube lo hace
  público justo a las 13:00 o 21:00, llegue cuando llegue la corrida.
- **Respaldo automático:** si un video programado sigue privado 30 min después de su hora,
  el pipeline lo marca (`programado_bloqueado`), deja de programar y vuelve a publicar al subir.
  Ese video se publica a mano en YouTube Studio.
- **Run workflow a mano:** si no hay horario en la ventana, hace el siguiente en vez de no hacer nada.

### Horarios por día de la semana

Hora de CDMX (Colombia +1 h, Argentina +3 h). Valores iniciales en `publish.slots_by_weekday`:

| Día | Mediodía | Tarde |
|---|---|---|
| Lunes a jueves | 12:00 | 18:00 |
| Viernes | 13:00 | 19:00 |
| Sábado y domingo | 11:00 | 17:00 |

`schedule.py` elige cada día la hora de cada turno entre `publish.slot_options`
(mediodía 11:00 a 14:00, tarde 17:00 a 20:00) según el puntaje de los videos publicados ese día
de la semana a esa hora, con 15 % de exploración y al menos 4 h entre los dos videos. Mientras un
día no tenga videos medidos, usa la hora inicial. El plan de cada fecha se guarda en
`data/schedule_plan.json` y el reporte semanal muestra las mejores horas por día.
YouTube Analytics no da vistas por hora, así que la gráfica de Studio "Cuándo están tus
espectadores en YouTube" (pestaña Audiencia) es la mejor guía para cambiar la tabla inicial.
