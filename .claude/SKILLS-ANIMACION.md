# Skills de animación (/roblox, /minecraft, /ps2)

Copiadas tal cual de https://github.com/artemnovitckii/claude-animation-skills
(commit e225238a715e5533c0c8f1579eb159a2b849760a, 14 dic 2026), © 2026 Artem Novitckii,
licencia MIT (ver `LICENSE-animation-skills`). Las fuentes de `kit/fonts/` son OFL (cada una trae su `OFL-*.txt`).

Qué hay aquí:
- `skills/roblox`, `skills/minecraft`, `skills/ps2`: cada una con `SKILL.md`, `build.py` y `template.html`.
  Claude Code las carga solo al abrir este repo y se usan como `/roblox`, `/minecraft`, `/ps2`.
- `kit/`: `anim.py` (arma y renderiza; solo biblioteca estándar de Python), las fuentes, `package.json`
  y `setup.sh`. De `kit/` original no se copiaron `words.py` ni `setup.ps1` (voz y Windows; estas 3 skills no los usan).

Antes del primer render hay que correr una vez `bash .claude/kit/setup.sh`. Descarga:
- de npm: three 0.169.0, playwright 1.49.1 y @fontsource/montserrat 5.1.0 (versiones fijas en `package-lock.json`);
- el Chromium de Playwright (de los servidores de Playwright);
- GSAP 3.12.5 de cdnjs.cloudflare.com;
- HyperFrames 0.8.34 de npm (lo corre con `npx` para renderizar).
Necesita ffmpeg, Node 18+ y Python 3.9+. Nada de esto toca el pipeline de `src/` ni los workflows.

Salen MP4 de 1080x1920, sin audio, de unos 4 s.
