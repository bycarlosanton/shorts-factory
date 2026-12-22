# Shorts Factory

Pipeline **gratuito y automático** que investiga tendencias, planea, escribe, narra, anima,
edita y publica YouTube Shorts en español de México. Corre solo en **GitHub Actions** (repo
público = minutos gratis) y está pensado para "slop" de bloques estilo Roblox, pero todo el nicho
se cambia en `config.yaml`.

```mermaid
flowchart LR
  T[Tendencias<br/>YouTube · Google Trends · Roblox · Steam] --> P[Planeador<br/>bandido por formato + saturación de mercado]
  H[(Historial y<br/>rendimiento)] --> P
  P --> G[Guion JSON<br/>validado y saneado]
  G --> V[Voz<br/>Gemini → Kokoro → Piper]
  G --> I[Visuales por capas<br/>FLUX.2 → Pollinations → FLUX.1 → procedural]
  V --> R[Render<br/>cámara, parallax, subtítulos, música, SFX]
  I --> R
  R --> Q{QA automático}
  Q --> U[YouTube API]
  Q --> B[Bandeja<br/>Releases en borrador]
  U --> A[Analítica semanal] --> H
```

![Hoja de contacto de un render real (formato tier list, arte procedural, voz Kokoro)](docs/muestra_hoja_de_contacto.jpg)

## Lo que tienes que saber antes de encenderlo (en serio)

1. **No hay ingresos garantizados.** YouTube no monetiza contenido *genérico o repetitivo*,
   y en julio de 2026 puso como ejemplos los "slideshows de imágenes" y las "historias de
   plantilla". Un canal 100 % automático es exactamente lo que revisan. Este repo está diseñado
   para alejarse de eso (ver [Diseño contra la plantilla](#diseño-contra-la-plantilla)), pero
   la decisión final la toma YouTube al revisar tu canal.
2. **Hasta que Google audite tu proyecto de API, todo lo que se suba por API queda privado y
   bloqueado.** El pipeline lo sabe: además de intentar subirlo, guarda cada video con su título
   y descripción en la **bandeja** (Releases en borrador del repo) para que lo publiques a mano
   desde el celular. El reporte semanal te lista los pendientes.
3. **Es contenido sintético.** Se marca `containsSyntheticMedia` y la descripción lo dice.
4. **COPPA:** si tu audiencia real son niños, debes marcar `publish.made_for_kids: true`.
   Los guiones están escritos para adolescentes y jóvenes gamers, no para niños.
5. **Propiedad intelectual:** los prompts de imagen eliminan marcas y nombres de juegos; la
   mascota y el arte son originales. Los títulos sí mencionan el juego de forma nominativa.

## Inicio rápido

1. Crea un repo **público** en GitHub y sube este código.
2. En *Settings → Actions → General → Workflow permissions* elige **Read and write**.
3. Agrega los secrets (mínimo: `GEMINI_API_KEY` o `GROQ_API_KEY`, y Cloudflare para imágenes IA).
   Sin YouTube configurado el pipeline igual funciona y deja todo en la bandeja.
4. Corre el workflow **Diagnóstico (primer día)** y luego **Producción de Shorts** con
   *dry_run* activado. Descarga la hoja de contacto del artefacto y revísala.
5. Listo: las corridas programadas producen 2 videos al día.

La guía completa, paso a paso, está en **[docs/CONFIGURACION.md](docs/CONFIGURACION.md)**.

## Interruptores

| Qué | Dónde | Valores |
|---|---|---|
| Apagar todo | `config.yaml → enabled` o variable de repo `FACTORY_DISABLED=1` | `true` / `false` |
| Cómo se publica | `publish.mode` | `auto` (tu elección), `approval`, `private`, `outbox` |
| Privacidad | `publish.privacy` | `public`, `unlisted`, `private` |
| Programar hora | `publish.schedule_publish_at` + `publish_times_local` | `true` / horas locales |
| Videos por día | `publish.max_uploads_per_day` | 2 por defecto |
| Bandeja | `publish.outbox` | `siempre`, `si_no_auditado`, `nunca` |
| Auditoría aprobada | `youtube.audited` | ponlo en `true` cuando Google apruebe |

Modo **approval**: cada video abre un issue "✅ Aprobar: …"; al ponerle la etiqueta `aprobado`
se sube solo. Cerrar el issue lo descarta.

## Cadena de respaldo (todo gratis)

| Etapa | Orden | Notas |
|---|---|---|
| LLM | Gemini → Groq → Mistral → OpenRouter → Cloudflare | GitHub Models se retiró el 30-jul-2026 y ya no se usa (verificado 2026-11-29 en docs.github.com) |
| Imagen | FLUX.2 klein (Cloudflare) → Pollinations → FLUX.1 schnell → procedural | presupuesto diario de neuronas configurable |
| Voz | Gemini TTS → Kokoro (CPU) → Piper (CPU) | la misma voz en todo el video |
| Tendencias | YouTube mostPopular, Google Trends RSS, Roblox explore, Steam | cada fuente falla en silencio |
| Publicación | YouTube API → bandeja (Releases) | nada se pierde |

Cuando un proveedor responde "cupo agotado" se marca agotado hasta su reinicio diario y se
salta. Las cuotas, nombres de modelo y órdenes viven en `config.yaml`.

## Diseño contra la plantilla

- **6 formatos con estructura distinta** (top, historia con giro, mito o verdad, ¿qué harías?,
  tier list, POV), cada uno con overlays propios. Nunca se repite el formato dos veces seguidas.
- **Opinión obligatoria:** el validador rechaza guiones sin una opinión concreta del narrador
  que aparezca en la narración.
- **Anti-repetición:** ideas parecidas a cualquier título o tema anterior se descartan.
- **Movimiento real, no slideshow:** personaje recortado sobre fondo con parallax, entradas
  animadas, rebote por emoción, squash & stretch en palabras clave, zoom de golpe en cada corte,
  sacudidas en el gancho, partículas, sellos y números animados, SFX y barra de progreso.
- **Variación por video:** semilla propia para cámara, colores, música (chiptune procedural
  distinto cada vez), entradas y lado del personaje.
- **Aprendizaje:** la analítica semanal calcula un puntaje (retención, alcance, interacción) por
  video y el planeador favorece los formatos que retienen, sin dejar de explorar.
- **Volumen moderado:** 2 por día por defecto.

## Modo híbrido (OpenArt u otros clips)

Si generas clips en una sesión de Claude con el MCP de OpenArt (p. ej. Vivix W1, 5 s), súbelos a
`assets/clips/`. El siguiente video usa uno como escena gancho y lo marca como usado
(`data/used_clips.json`). Cualquier clip propio vertical u horizontal sirve: se recorta a 9:16.

## Estructura

```
config.yaml                 todo lo configurable
src/factory/
  pipeline.py               orquestación, idempotencia, modos de publicación
  trends.py · market.py     tendencias y saturación de mercado
  planner.py · script.py    ideas (bandido + anti-repetición) y guion validado
  llm.py · providers.py     cadena de LLMs gratis y manejo de cupos/errores
  voice.py                  edge-tts, Kokoro, Piper; tiempos por palabra
  visuals.py · keying.py    imágenes IA por capas y recorte del personaje
  procedural.py             arte de bloques original (respaldo sin red)
  motion.py · render.py     animación por capas y ensamblado con ffmpeg
  captions.py · music.py    subtítulos ASS y música/SFX procedurales
  youtube.py · github.py    subida reanudable, analítica, bandeja, issues
  analytics.py · report.py  métricas, rendimiento por formato y reporte semanal
  doctor.py · alerts.py     diagnóstico del primer día y alertas
.github/workflows/          producción, semanal, aprobación, diagnóstico, pruebas
tools/get_refresh_token.py  OAuth de tu canal (una vez, en tu computadora)
docs/                       configuración, investigación con fuentes, no verificado
data/                       estado (se hace commit en cada corrida)
```

## Desarrollo local

```bash
pip install -r requirements-dev.txt
FACTORY_MOCK=1 PYTHONPATH=src pytest -q                     # 41 pruebas, sin red
FACTORY_MOCK=1 PYTHONPATH=src python -m factory run --dry-run  # video simulado completo
PYTHONPATH=src python -m factory doctor                     # qué funciona con tus claves
```

Con `FACTORY_MOCK=1` no se usa la red: LLM y tendencias simulados, arte procedural y voz de
prueba (o Kokoro real con `FACTORY_SET="voice.allow_real_in_mock=true;voice.providers=[kokoro]"`).

## Qué no pude verificar

Las llamadas reales a los servicios (LLMs, Cloudflare, Pollinations, edge-tts, YouTube,
Trends, Roblox) no se pudieron probar desde el entorno donde se construyó: solo tenía salida a
PyPI y GitHub. Están cubiertas con pruebas de forma de petición/respuesta y con el workflow de
diagnóstico. Lista completa y cómo comprobarlo el primer día:
**[docs/NO_VERIFICADO.md](docs/NO_VERIFICADO.md)**.

## Licencias

Código: MIT. Fuente Lilita One: SIL OFL 1.1 (`assets/fonts/OFL.txt`). Música y arte: generados
por el propio pipeline. Si agregas música a `assets/music/`, usa pistas con licencia que permita
monetizar en YouTube (p. ej. la YouTube Audio Library).
