# Instala en tu PC (Windows) las herramientas de video para Claude Code.
# Uso, desde la carpeta del repo:  powershell -ExecutionPolicy Bypass -File tools\instalar_skills.ps1
# Ejecutalo en una terminal sin tus claves cargadas y revisa las skills antes de usarlas.
$ErrorActionPreference = "Stop"
winget install --id OpenJS.NodeJS.LTS -e
winget install --id Gyan.FFmpeg -e
$env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
claude plugin marketplace add heygen-com/hyperframes
claude plugin install hyperframes@hyperframes
npx -y skills@latest add remotion-dev/skills -g -y
npx -y skills@latest add greensock/gsap-skills -g -a claude-code -y
npx -y skills@latest add iart-ai/motion-skills -g -a claude-code -y
npx -y skills@latest add pbakaus/impeccable --skill impeccable -g -a claude-code -y
Write-Host "Listo. Reinicia Claude Code."
