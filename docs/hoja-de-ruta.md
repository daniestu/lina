# Hoja de ruta

| Fase | Contenido |
|---|---|
| 0 | Estructura profesional del repositorio *(hecha; falta el uso real de unos días)* |
| 1 | Configuración, perfiles de autonomía y nombre y voz de Lina (`config.toml`, claves en el llavero) *(hecha: ajustes, `lina config`, perfiles, claves y órdenes de voz)* |
| 2 | Seguridad y privilegios: sudo limitado a instalar paquetes, modelo de amenazas, consentimiento de privacidad *(hecha)* |
| 3 | Portabilidad entre distribuciones (Arch, Debian/Ubuntu, Fedora, openSUSE) *(hecha: capa de paquetes y capacidades en `plataforma.py`, [detalles](portabilidad.md))* |
| 4 | Instalador y primer arranque guiado: `install.sh`, atajo automático, `lina bienvenida`, `lina doctor`, `lina update` *(hecha, falta probarla en instalaciones reales; [detalles](instalacion.md))* |
| 5 | Portabilidad de escritorio (KDE Plasma, GNOME, X11, sway/Hyprland) *(hecha, falta probarla en equipos reales distintos de KDE; [detalles](escritorios.md))* |
| 6 | Calidad e ingeniería: código dividido, CI, tipado, cobertura *(hecha: `herramientas.py` y `asistente.py` divididos, CI en tres versiones de Python y cuatro familias de distribución, cobertura con mínimo del 74 %; mypy comprueba todo el paquete con `check_untyped_defs` y bloquea en la CI desde el 2026-12-08, M5)* |
| 7 | Proveedores de IA intercambiables: Gemini, API compatible con OpenAI, Anthropic, modelos locales y de empresa *(hecha con servidores simulados; falta probarla con claves y servicios reales; [detalles](proveedores-ia.md))* |
| 8 | Internacionalización: idioma configurable, textos y reglas por idioma *(hecha: capa de idioma, voces y Whisper por idioma y primer inglés experimental; el texto de terminal, las reglas y el manos libres ya están en inglés; falta probarlo con voz real y que lo revise alguien nativo; [detalles](idiomas.md))* |
| 9 | Documentación y publicación: README, guía de uso, licencias, paquete AUR, versión `v0.1.0-beta` *(hecha: `v0.1.0-beta` y `v0.2.0-beta` (2026-10-24) publicadas; [pasos](publicacion.md))* |
| 10 | Beta cerrada *(en curso)* |
| 11–15 | Mejoras tras la beta: medir tiempos, camino rápido sin IA, memoria de preferencias, Bluetooth y juegos, GPU *(hechas, [plan](plan-mejoras.md); de la 12b a la 15 falta probarlas en el equipo del mantenedor)* |
| 16 | Encargar trabajos de programación a un agente externo por MCP *(sin empezar; en el plan, apagado de fábrica y con confirmación)* |
| 17 | Revisión de octubre de 2026: seguridad, latencia y voz, autonomía y mantenimiento *(casi toda hecha; quedan abiertos S9d, S9e y S9f (aislamiento), S8b–S8d (firma de releases, antes del servicio de pago), A6 (tareas largas, tras S9f), V5b (según la puerta de V5a) y lo pendiente de «Lina menos pesada»; el estado de cada punto está en el [plan](plan-mejoras.md))* |

En paralelo, el motor de voz será intercambiable: Piper en local por defecto, con Kokoro y otros como opciones.
