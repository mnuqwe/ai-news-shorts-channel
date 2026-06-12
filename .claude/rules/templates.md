When creating a new template in `renderer/templates/<name>/`, always update `renderer/templates/TEMPLATES.md` with the new template's documentation. This documentation MUST include:

1. **Name + one-line description** of the template's look/purpose.
2. **Inputs table** (image/video, music, TTS, auto-draft — required or not).
3. **Output spec** (dimensions, format, duration, audio).
4. **Visual description** of the layout zones / motion.
5. **A complete, copy-pasteable example YAML config block** showing every field the template accepts, with inline comments. This is mandatory — never document a template without its YAML example. Match the exact config schema of whichever orchestrator drives it (`make_video.py`, `make_simple_video.py`, or `make_carousel.py`).
6. **The exact CLI command** to render it.

Also add any new config fields to the "Config field reference" table in TEMPLATES.md.
