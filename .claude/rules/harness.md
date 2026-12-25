---
paths:
  - "AGENTS.md"
  - "CLAUDE.md"
  - "web/AGENTS.md"
  - "skills-lock.json"
  - ".claude/**"
  - ".agents/**"
  - ".codex/**"
  - ".opencode/**"
---

# Instrucciones, skills y hooks

`make check-agent-docs` valida todo lo de aquí.

## Dónde va cada cosa

- `AGENTS.md` y `CLAUDE.md` se cargan en cada sesión: solo lo que hace falta en
  cualquier tarea y no se deduce del código. Tienen un tope de tamaño
  (`TOPE_SIEMPRE_CARGADO` en `scripts/check_agent_docs.py`); si no cabe, es de un
  área o es un procedimiento.
- Regla de un área → `.claude/rules/<área>.md` con `paths:`. Procedimiento → un
  command, o `docs/AGENT_PLAYBOOK.md`. Regla sin excepciones → un hook o un gate.
- Se escribe la regla y su motivo en presente, sin fechas, números de PR ni el
  incidente que la originó: eso está en `git log`.
- Los § de `AGENTS.md` se citan desde el código, los tests y los docs: no se
  renumeran.

## Skills

- Vienen de terceros y se instalan desde `skills-lock.json` en `.claude/skills/` y
  `.agents/skills/`, que deben tener el mismo contenido. No se editan: el lock
  guarda su hash. No se instalan en global (`-g`) ni sin pasar por el lock.
- `impeccable` es la excepción: su instalador compila una variante por
  herramienta y el lock lo declara con `harnessVariants`, un hash por árbol. Su
  binario no se versiona.
- La visibilidad se decide en `skillOverrides` de `.claude/settings.json`.
  `name-only` deja el nombre en el listado y quita la descripción, que ocupa
  contexto en cada turno; `user-invocable-only` impide que el modelo lo cargue. Un
  skill que exige `CLAUDE.md` nunca va en esa segunda lista: el hook bloquearía
  una edición que nadie podría desbloquear.
- `trust` en el lock lo asigna `scripts/classify_skill_trust.py`. Tras cambiar los
  skills: `make skills-inventory`.

## Commands

`.claude/commands/` es la fuente; `.agents/skills/source-command-*/` lleva el mismo
cuerpo, carácter a carácter, para otras herramientas.

## Hooks

Viven solo en `.claude/hooks/`; `.codex/hooks.json` lanza esos mismos ficheros. Qué
hace cada uno está en su docstring. Uno nuevo se registra con esta forma, que
funciona en Linux, en Git Bash y en Copilot sobre PowerShell:

```
bash -c 'IFS=; h=${CLAUDE_PROJECT_DIR:-.}/.claude/hooks/<hook>.py; if command -v python >/dev/null 2>&1; then python $h; else python3 $h; fi'
```

- **`if command -v`, no `python … || python3 …`**: con `||`, el `exit 2` de bloqueo
  lanza `python3`, que en Windows es el alias de la Microsoft Store, y el bloqueo
  se pierde.
- **Comillas simples por fuera y ninguna doble dentro**: PowerShell no expande el
  script y la versión 5.1 no se come comillas. `IFS=` evita que se parta una ruta
  con espacios.
- **Un hook roto deja pasar**: solo bloquea (exit 2) cuando está seguro.
- En un worktree, Claude Code lanza los hooks desde el checkout principal: un
  cambio no llega a esas sesiones hasta que ese checkout lo trae.

## Otras herramientas

Codex y OpenCode no tienen lista de permisos en este repo: para ellos la única
barrera es AGENTS.md §6. Tampoco cargan `.claude/rules/`.
