# Guía de configuración paso a paso

Tiempo estimado: 45–60 minutos la primera vez. Ninguna clave va en el código ni en el chat:
todas van en **GitHub → tu repo → Settings → Secrets and variables → Actions → New repository secret**.

---

## 1. Repo en GitHub

1. Crea un repo **público** (en repos públicos los runners estándar de Actions son gratis y sin
   límite de minutos; en privados tendrías una cuota mensual).
2. Sube el contenido de esta carpeta (botón *Add file → Upload files*, o `git push`).
3. *Settings → Actions → General*:
   - **Workflow permissions → Read and write permissions** (para guardar estado y crear la bandeja).
   - Marca **Allow GitHub Actions to create and approve pull requests** (no es obligatorio).

**Qué queda público:** el código, `data/` (títulos, ids de video, métricas) y los reportes.
**Qué NO:** los secrets (GitHub los oculta en los logs) y la bandeja (Releases en **borrador**,
solo visibles para quien tiene permiso de escritura).

> Las tareas programadas de un repo público se apagan solas tras 60 días sin actividad. El
> pipeline hace un commit de su estado en cada corrida, así que mientras corra no pasa.

---

## 2. LLM (al menos uno; mejor varios)

| Secret | Dónde se obtiene | Notas |
|---|---|---|
| `GEMINI_API_KEY` | aistudio.google.com → *Get API key* | Sin tarjeta. Usa alias `gemini-flash-latest`, `gemini-flash-lite-latest` y Gemma 4. Revisa tus límites reales en AI Studio → *Rate limits*. |
| `GROQ_API_KEY` | console.groq.com → *API Keys* | Sin tarjeta. `openai/gpt-oss-120b`. |
| *(ninguno)* | GitHub Models | Retirado por GitHub el 30-jul-2026: ya no se usa. Necesitas al menos una clave de LLM (Gemini o Groq). |
| `MISTRAL_API_KEY` | console.mistral.ai → *API keys* | Opcional. El modo gratuito puede usar tus datos para entrenar. |
| `OPENROUTER_API_KEY` | openrouter.ai → *Keys* | Opcional. Modelos `:free`: 50 peticiones/día sin compra previa. |

El pipeline usa ~3–6 llamadas por video, así que con dos proveedores sobra.

---

## 3. Imágenes con IA (Cloudflare Workers AI)

1. Crea una cuenta gratis en dash.cloudflare.com.
2. **Account ID:** en el panel, menú de la cuenta → *Account home* → copia el *Account ID*
   → secret `CLOUDFLARE_ACCOUNT_ID`.
3. **Token:** *My Profile → API Tokens → Create Token* → plantilla **Workers AI** (permisos de
   lectura y edición de Workers AI) → secret `CLOUDFLARE_API_TOKEN`.

El plan gratuito da 10,000 neuronas al día (reinicio 00:00 UTC). Con FLUX.2 klein un video
consume ~1,100 neuronas (5–7 fondos de 768×1344 a 156 c/u; la mascota se genera una sola vez),
así que alcanzan para ~8 videos al día. El tope de seguridad está en `quotas.cloudflare_neurons_per_day`.

**Opcional:** `POLLINATIONS_API_KEY` (enter.pollinations.ai). Sin clave se usa el endpoint
anónimo, más lento (una imagen cada ~15 s) y con posible marca de agua.

Sin ninguna clave de imagen el pipeline usa el arte procedural de bloques.

---

## 4. YouTube

### 4.1 Proyecto de Google Cloud
1. console.cloud.google.com → crea un proyecto (p. ej. `shorts-factory`).
2. *APIs y servicios → Biblioteca*: habilita **YouTube Data API v3** y **YouTube Analytics API**.

### 4.2 Clave de API (lectura pública: tendencias y mercado)
*Credenciales → Crear credenciales → Clave de API* → restríngela a *YouTube Data API v3* →
secret `YOUTUBE_API_KEY`.

### 4.3 Pantalla de consentimiento OAuth
1. *Pantalla de consentimiento de OAuth* → tipo **Externo** → nombre de la app (no uses la
   palabra "YouTube") → tu correo.
2. Agrega tu correo como usuario de prueba.
3. **Publica la app (estado "En producción").** Si la dejas en "Prueba", Google hace que el
   refresh token caduque a los 7 días y el pipeline dejará de poder subir. Al autorizar verás la
   advertencia de "app no verificada": como la app es tuya y solo la usa tu cuenta, continúa.

### 4.4 Cliente OAuth y refresh token
1. *Credenciales → Crear credenciales → ID de cliente de OAuth → App de escritorio*.
2. En tu computadora:
   ```bash
   pip install requests
   python tools/get_refresh_token.py --client-id TU_ID --client-secret TU_SECRETO
   ```
   Se abre el navegador; elige la cuenta **y el canal** donde se publicará.
3. Secrets: `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.

### 4.5 Auditoría (para que los videos puedan ser públicos)
Los proyectos de API sin auditoría creados después del 28-jul-2020 suben todo como **privado
bloqueado** (no se puede hacer público ni apelar; hay que volver a subirlo con un cliente
verificado). Mientras tanto:

- `youtube.audited: false` (por defecto) → cada video también queda en la **bandeja** con su
  título y descripción listos para copiar. Súbelo desde la app de YouTube.
- Si no quieres videos privados duplicados en tu canal, usa `publish.mode: outbox` hasta que
  te aprueben.

Cómo solicitarla: llena el formulario *YouTube API Services – Audit and Quota Extension Form*
(enlazado desde developers.google.com/youtube/v3/guides/quota_and_compliance_audits).
Responde con honestidad: cliente de **uso interno**, un solo canal propio, sube videos generados
por un proceso automatizado con metadatos y marca de contenido sintético, sin acceso de
terceros. No hay plazo publicado; hay reportes de semanas de espera. Cuando te aprueben, cambia
`youtube.audited: true`.

### 4.6 Cuotas
La tabla de cuotas en inglés (actualizada 12-nov-2026) indica que `videos.insert` y
`search.list` tienen cupos propios de 100 llamadas/día a 1 unidad, y 10,000 unidades para lo
demás. Las versiones traducidas aún dicen 1,600 unidades por subida. Revisa tu proyecto en
*APIs y servicios → YouTube Data API v3 → Cuotas* el primer día.

---

## 5. Lista de secrets

| Secret | Obligatorio | Para qué |
|---|---|---|
| `GEMINI_API_KEY` y `GROQ_API_KEY` | al menos una; mejor las dos (Gemini a veces responde 503 por alta demanda) | guion e ideas |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | recomendado | imágenes IA |
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` | para subir y para analítica | publicación |
| `YOUTUBE_API_KEY` | recomendado | tendencias y mercado |
| `MISTRAL_API_KEY`, `OPENROUTER_API_KEY`, `POLLINATIONS_API_KEY` | opcional | respaldo |
| `GITHUB_MODELS_TOKEN` | opcional | PAT con `models:read` si el `GITHUB_TOKEN` no tuviera acceso |

---

## 6. Primer día

1. **Actions → Diagnóstico (primer día) → Run workflow.** Revisa la tabla del resumen: cada
   proveedor con ✅/❌. Marca *full* para probar también la generación de imágenes (~110 neuronas).
2. **Actions → Producción de Shorts → Run workflow** con *dry_run* ✔️. Al terminar, descarga
   el artefacto `corrida-…` y abre `hoja_de_contacto.jpg`.
3. Corre de nuevo **sin** dry_run. Revisa el resumen de la corrida: título, proveedores usados,
   enlace al video y/o a la bandeja (*Releases*).
4. Si algo falla se abre un issue "🚨 …" con el error (te llega notificación de GitHub).

---

## 7. Horarios

`.github/workflows/produccion.yml` corre a las 12:07 y 17:37 (hora de CDMX) y cada corrida
produce el video del **siguiente** horario de `publish.publish_times_local` (14:30 y 19:30).
Para publicar exactamente a esa hora sin depender del retraso de Actions, activa
`publish.schedule_publish_at: true` (sube privado con `publishAt`; requiere proyecto auditado).
Para cambiar las horas edita ambos lugares (los cron están en UTC; CDMX = UTC−6 todo el año).

---

## 7b. Pedir un video de un tema concreto

*Actions → Producción de Shorts → Run workflow* tiene dos campos extra:

- **tema**: escribe lo que quieres, en lenguaje normal (p. ej. «los 3 peores trucos para obbys»).
  Vacío = el pipeline elige solo, como siempre.
- **formato**: `auto` (lo elige el planeador) o uno de `top`, `historia`, `mito`, `que_harias`,
  `tier`, `pov`.

Con un tema, la corrida es independiente de los horarios programados: no consulta tendencias,
no cuenta para el tope diario de subidas y usa tu pedido tal cual. Los temas sensibles (salud,
dinero real, apuestas, política, tragedias, personas reales) se rechazan con un mensaje claro.
El estilo visual sigue siendo el del canal (bloques); para cambiarlo, ver la sección 8.
Marca **dry_run** si primero quieres ver el resultado sin subirlo.

---

## 8. Cambiar de nicho

Edita en `config.yaml`: `niche` (nombre, audiencia, temas semilla, palabras de tendencia),
`channel.persona`, `channel.mascot`, `visual.style`, `visual.banned_prompt_words`,
`formats` (instrucciones por formato) y `trends.sources`. Nada más del código depende de Roblox.

---

## 9. Problemas comunes

| Síntoma | Causa probable | Solución |
|---|---|---|
| `invalid_grant` al subir | refresh token caducó (app en "Prueba") o revocado | publica la app (4.3) y repite 4.4 |
| Videos privados aunque pedí público | proyecto sin auditoría | sección 4.5 |
| `edge-tts 403` | Microsoft limita IPs de nube | se usa Kokoro automáticamente; no hay que hacer nada |
| Imágenes procedurales en vez de IA | sin claves de Cloudflare o neuronas agotadas | revisa el diagnóstico y `data/quota.json` |
| `push rechazado` en "Guardar estado" | otra corrida guardó primero | el script reintenta; si persiste, corre de nuevo |
| No corre a la hora | GitHub retrasa los cron en horas pico | normal; usa `schedule_publish_at` |
