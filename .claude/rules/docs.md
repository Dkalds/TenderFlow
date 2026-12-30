---
paths:
  - "docs/**"
---

# Documentación

- **Generados, no se editan a mano**: `docs/STATUS.md` (`make status`),
  `docs/skills-inventory.md` (`make skills-inventory`), `docs/adr/README.md`
  (`python scripts/gen_adr_index.py`), la tabla de `docs/casos-de-uso.md`
  (`make casos-uso`) y la de gates del playbook
  (`python scripts/run_gates.py --list`).
- **Links**: markdown relativo en el cuerpo; los wikilinks, solo en el frontmatter
  y entre comillas (GitHub no los renderiza en el cuerpo). Un documento nuevo de primer
  nivel se enlaza en [docs/README.md](../../docs/README.md).
- **Backlog**: cada ítem empieza por su línea **Estado actual (AAAA-MM-DD)** con la
  clase `código`, `propietario`, `medir` o `mixto`. Se reescribe, no se apila. Un
  ítem cerrado se borra: el rastro es el PR, y una decisión o un procedimiento
  duradero van a un ADR, RFC o runbook. No hay carpeta de archivo: un plan o runbook
  ya ejecutado también se borra, y queda en el historial de git.
- **ADR**: contradecir uno vigente pide una revisión nueva, no reescribir el
  antiguo.
