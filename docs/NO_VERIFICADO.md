# Qué no se pudo verificar y cómo comprobarlo el primer día

El entorno donde se construyó solo tenía salida a **PyPI y GitHub**. Todo lo que necesita otra
red está programado según la documentación oficial y probado con respuestas simuladas, pero
**no** se llamó al servicio real.

## Verificado aquí

- Render real 1080×1920, H.264 + AAC, 30 fps, ~33 s, con **voz Kokoro real** (es-419), arte
  procedural, subtítulos con palabra resaltada, overlays animados, música chiptune, SFX y
  loudnorm. Se extrajeron y revisaron fotogramas.
- Pipeline completo en modo simulado: tendencias → plan → guion → voz → visuales → render → QA
  → bandeja local → historial; idempotencia, reintento reutilizando el guion, tope diario,
  modo aprobación, apagado, reporte semanal.
- Clips híbridos (escena gancho a partir de un MP4).
- Recorte del personaje sobre fondo blanco (sin perder blancos internos como los ojos).
- Descarga de los modelos de Kokoro desde GitHub Releases.
- Workflows validados con `actionlint`.
- Pruebas automáticas (`pytest`), incluida la forma de las peticiones a Cloudflare, Gemini,
  Groq, GitHub Models, YouTube (subida reanudable con corte de red), búsqueda de mercado y
  GitHub Releases.

## No verificado (y cómo comprobarlo)

| Pieza | Riesgo | Cómo comprobarlo |
|---|---|---|
| Gemini, Groq, GitHub Models, Mistral, OpenRouter, Cloudflare LLM | nombres de modelo o límites distintos a los documentados | workflow **Diagnóstico**: fila "LLM …" |
| Calidad real de los guiones del LLM | puede necesitar ajustar los prompts | corre *Producción* con *dry_run* y lee `data/runs/<id>/script.json` |
| Cloudflare FLUX.2 klein / FLUX.1 | formato de respuesta multipart, filtro de contenido | **Diagnóstico** con *full* ✔️ |
| Pollinations | el endpoint anónimo puede cambiar o pedir clave | **Diagnóstico** con *full* ✔️ |
| Recorte de personajes **generados por IA** | sombras o fondos no blancos → se cae al personaje procedural (queda aviso en el registro) | revisa la hoja de contacto de la primera corrida |
| edge-tts desde IPs de Actions | 403 frecuente | fila "voz edge"; si falla, Kokoro toma el relevo solo |
| Piper es_MX | descarga desde Hugging Face | fila "voz piper" |
| Sincronía de subtítulos con Kokoro/Piper | se estiman por sílabas (±0.1–0.2 s) | mira el video; para mayor precisión pon `voice.whisper_align: "on"` |
| YouTube OAuth, subida y estado | scopes, consentimiento, bloqueo privado | fila "YouTube OAuth"; primera corrida sin dry_run |
| `containsSyntheticMedia`, `publishAt` | que la API acepte los campos | revisa el video en YouTube Studio |
| YouTube Analytics (retención) | permiso `yt-analytics.readonly` | fila "YouTube Analytics" |
| Cuota real de `videos.insert` | 1 unidad (tabla nueva) vs. 1,600 (traducciones) | Cloud Console → Cuotas tras la primera subida |
| Google Trends RSS, Roblox explore, Steam | bloqueo o cambio de formato | filas "tendencias …" |
| Búsqueda de mercado (search.list) | cupo y orden de resultados | `data/runs/<id>/idea.json` → campo `_market` |
| GitHub Releases (bandeja) e issues | permisos del `GITHUB_TOKEN` | primera corrida: aparece un Release en borrador |
| Commit de estado y concurrencia | conflictos de push | paso "Guardar estado" en verde |
| Rendimiento en el runner | tiempo de render a 1080p | aquí, en 2 CPU: ~50 s de render + ~50 s de voz Kokoro por video de 33 s; los runners públicos tienen 4 vCPU |

## Checklist del primer día

1. [ ] Secrets cargados (docs/CONFIGURACION.md §5).
2. [ ] *Diagnóstico* (con *full*) → todo lo que usarás en ✅.
3. [ ] *Producción* con *dry_run* → hoja de contacto revisada.
4. [ ] *Producción* normal → video en YouTube (privado si no hay auditoría) **y** en la bandeja.
5. [ ] Formulario de auditoría enviado.
6. [ ] A la semana: issue "📊 Reporte semanal" con métricas.
