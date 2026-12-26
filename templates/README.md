# Saved Templates

This directory keeps snapshots of previous `README.md` designs so you can restore them anytime.

## `cyber-matrix/` (saved from commit `536c98b`)
- Pixel-art Mario `MasterHead` GIF banner
- Unified cyber-hack SVG banner (`assets/typing-hi-dark.svg` & `assets/typing-hi-light.svg`) with Orbitron + Share Tech Mono embedded fonts, binary `0`/`1` rain, CRT glitch burst, and typing animation for `Hi 👋, I'm Iqbaal` + subtitle
- Live Komarev profile views badge, 5 bullets, retro coding GIF, and `github-snake-dark.svg`

### To restore `cyber-matrix`:
```powershell
Copy-Item "templates\cyber-matrix\README.md" "README.md" -Force
Copy-Item "templates\cyber-matrix\assets\*" "assets\" -Force
git add README.md assets
git commit -m "Restore cyber-matrix profile template"
git push origin main
```
