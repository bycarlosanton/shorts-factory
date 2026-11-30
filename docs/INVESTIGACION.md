# Investigación de alternativas (29-nov-2026)

Criterios: costo cero, calidad, fiabilidad en GitHub Actions sin GPU y respeto a los términos de
servicio. Donde dos fuentes discrepan, se dice. Los límites gratuitos cambian seguido: todo
quedó configurable y el workflow de diagnóstico mide lo que tu cuenta tiene realmente.

## Resumen de decisiones

| Área | Se mantiene | Se reemplaza / agrega | Por qué |
|---|---|---|---|
| Ejecución | GitHub Actions, repo público | commit de estado en cada corrida | runners estándar gratis en repos públicos; los cron se apagan tras 60 días sin actividad |
| LLM | Gemini, Groq, Cloudflare | + Mistral, OpenRouter; − Cerebras, − GitHub Models | Gemini 2.5 se retiró; GitHub Models se retiró el 30-jul-2026 (docs.github.com, 2026-11-29); Cerebras ya no tiene capa gratis sin tarjeta |
| Imagen | Cloudflare FLUX.1 schnell, Pollinations, procedural | + FLUX.2 klein 4B (Cloudflare) con referencias de imagen | 9:16 nativo y consistencia de personaje por referencia, con costo conocido en neuronas |
| Video IA | — | modo híbrido con clips propios (OpenArt en sesión) | no hay vía gratuita fiable por API; ZeroGPU limita a ~3 ejecuciones/día en cuentas free |
| Movimiento | Ken Burns | animación por capas (fondo + personaje recortado) | YouTube cita los "slideshows de imágenes" como contenido genérico |
| Voz | edge-tts | + Kokoro-82M ONNX (CPU) y Piper es_MX | edge-tts da 403 por límite/IP; Kokoro corre en CPU con fonemas es-419 |
| Tendencias | YouTube mostPopular, Google Trends RSS | − Reddit; + Roblox explore, Steam, saturación con search.list | Reddit cerró los .json sin autenticación y bloquea IPs de nube |
| Publicación | YouTube Data API reanudable | + bandeja en Releases, modo aprobación, publishAt | proyectos sin auditoría suben privado bloqueado |
| Música | carpeta assets/music | + chiptune procedural por semilla | sin riesgo de Content ID ni licencias |
| Analítica | Data API (vistas) | + YouTube Analytics (retención, engagedViews) | la retención es la señal que más importa en Shorts |

## Fuentes y hallazgos

### Ejecución
- GitHub: los runners estándar son gratis en repos públicos y siguen así tras los cambios de
  precio de 2026; en repos públicos, los workflows programados se desactivan tras 60 días sin
  actividad. docs.github.com (billing de Actions; usage limits), github.blog changelog 16-dic-2025 y 1-ene-2026.

### LLM
- Gemini: la página de precios de AI Studio (consultada 29-nov-2026) lista con capa gratuita
  `gemini-3.8-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, Gemma 4 y modelos TTS;
  los modelos de imagen **no** tienen capa gratuita. Un blog (neuraplus, oct-2026) dice que los
  modelos 2.5 se apagaron el 16-oct-2026, pero la misma página de precios aún los lista:
  **discrepancia**, por eso se usan los alias `-latest`. Usuarios reportan 20 RPD para 3.8 Flash
  (foro de Google AI). Los límites por proyecto se ven en AI Studio.
- Gemma en la API de Gemini: `gemma-4-31b-it` y `gemma-4-26b-a4b-it` (ai.google.dev/gemma).
- Groq: plan Free por modelo; `openai/gpt-oss-120b` 30 RPM, 1K RPD, 8K TPM, 200K TPD
  (página de límites de Groq leída 14-sep-2026 según benchlm; consola = fuente autoritativa).
- OpenRouter `:free`: 20 RPM y 50 peticiones/día (1,000 tras comprar 10 USD alguna vez);
  router `openrouter/free` (docs de OpenRouter; pinggy.io verificado 27-oct-2026).
- GitHub Models: RETIRADO el 30-jul-2026 (docs.github.com/en/rest/models/inference, consultado 2026-11-29); ya no está en la cadena
  (github.blog; docs.github.com/github-models).
- Mistral: "Free mode" con límites visibles solo en la consola; puede usar datos para entrenar
  (docs/help de Mistral; developersdigest verificado 18-oct-2026).
- Cerebras: **discrepancia**. Varias guías hablan de 1M tokens/día gratis; claudelog indica que
  la capa abierta terminó el 21-jul-2026 y que ahora hay 5 USD de crédito con tarjeta. Se excluyó.

### Imagen
- Cloudflare Workers AI: 10,000 neuronas/día gratis, reinicio 00:00 UTC. FLUX.1 schnell:
  4.80 neuronas por tile 512² + 9.60 por paso. FLUX.2 klein 4B: 26.05 por tile de salida +
  5.37 por tile de entrada (developers.cloudflare.com/workers-ai/platform/pricing, consultado
  29-nov-2026). FLUX.2 klein acepta multipart con `width`/`height` 256–1920 y hasta 4
  `input_image_N` (changelog 15-ene-2026); licencia Apache-2.0.
- Pollinations: API unificada en gen.pollinations.ai con créditos "pollen" y clave; el
  endpoint heredado image.pollinations.ai acepta peticiones anónimas a menor ritmo (~1 cada 15 s)
  y puede poner marca de agua (README de Pollinations, blogs 2026).
- Gemini/Imagen: sin capa gratuita para imagen (página de precios; foro de Google AI).

### Video IA
- Hugging Face ZeroGPU: la documentación dice 2 min/día sin cuenta, 5 min/día con cuenta
  gratuita y 40 con PRO; un empleado de HF confirmó en el foro (abr-2026) un límite adicional de
  **3 ejecuciones por día** para cuentas gratuitas. Otras páginas de la misma doc aún dicen
  3.5 min: **discrepancia**. Conclusión: no sirve como motor diario.
- Kling, Hailuo, etc.: los créditos diarios gratis son de la web; automatizarlos requeriría
  automatización de navegador → violaría sus términos. Descartado.
- OpenArt: el MCP solo funciona dentro de una sesión de Claude; de ahí el modo híbrido.

### Voz
- edge-tts 7.4.1 (PyPI); los 403 por límite/IP son frecuentes desde 2025 (issues del repo,
  pyvideotrans). Da tiempos por palabra con `boundary="WordBoundary"`.
- Kokoro-82M: voces en español `ef_dora`, `em_alex`, `em_santa`; pesos ONNX en los releases de
  GitHub de kokoro-onnx. **Probado aquí:** con `lang="es-419"` produce seseo latinoamericano
  ("corazón" → /koɾaˈson/); ~1.5× tiempo real en 2 CPU con el modelo int8.
- Piper: se mudó a OHF-Voice/piper1-gpl (`pip install piper-tts`, 1.8.0 instalado aquí);
  voces es_MX (`ald`, `claude`) en Hugging Face.
- Gemini TTS: con capa gratuita en la tabla de precios, pero usuarios reportan topes de 10–100
  peticiones/día; con una llamada por escena no alcanza. No se incluyó.

### Tendencias y mercado
- Google Trends RSS: `https://trends.google.com/trending/rss?geo=MX` (enlazado desde la
  página Trending Now). pytrends y los endpoints JSON antiguos dejaron de funcionar.
- Reddit: anunció el cierre de los `.json` sin autenticación (403 desde fines de mayo de 2026)
  y exige aprobación para la API (Responsible Builder Policy); bloquea IPs de nube.
- Roblox: `apis.roblox.com/explore-api/v1/get-sorts` (no documentada; DevForum y BTRoblox).
- YouTube search.list: cupo propio de 100 llamadas/día (tabla de cuotas 12-nov-2026).

### Publicación
- YouTube: proyectos sin auditoría creados tras el 28-jul-2020 → privado bloqueado
  (referencia de videos.insert). Cuotas: tabla en inglés del 12-nov-2026 vs. 1,600 unidades en
  las traducciones: **discrepancia**.
- TikTok Content Posting API: clientes sin auditoría solo publican en privado (`SELF_ONLY`) y
  hasta 5 usuarios en 24 h (developers.tiktok.com, actualizado 4-ago-2026).
- Instagram: requiere cuenta profesional y app de Meta; la doc dice 50 o 100 publicaciones por
  24 h según la sección (**discrepancia**); desde sep-2026 acepta `is_ai_generated`.
  → TikTok e Instagram quedan fuera de esta versión; sería el siguiente paso tras la auditoría.

### Política de YouTube
- Tubefilter (13-jul-2026) y TechCrunch (20-jul-2026): contenido no monetizable en tres
  categorías: genérico/repetitivo (incluye slideshows de imágenes, historias de plantilla y
  personajes "en la misma situación con el mismo desenlace"), insatisfactorio/chocante, y
  personas de IA dando consejos en temas sensibles. "No es una política nueva."

### Repos revisados
- gyoridavid/short-video-maker: MIT, Kokoro-js (solo inglés), Pexels, Remotion; ≥3 GB RAM.
  No sirve para español; se tomó la idea de Kokoro + subtítulos por palabra.
- Los demás repos del brief (reelsdk-mcp, ffmpeg-skill, mcp-video, ai-shorts-generator,
  Autotube, youtube-shorts-pipeline, stickman-video-director) no se adoptaron: este pipeline
  ya cubre sus piezas con dependencias mínimas y sin servicios de pago.
