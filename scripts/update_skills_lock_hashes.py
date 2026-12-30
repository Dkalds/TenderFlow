"""Recalcula `verifiedHash` en skills-lock.json para cada skill instalado.

Correlo tras instalar, actualizar o quitar deliberadamente un skill de
`.claude/skills/`. `check_agent_docs.py::check_skill_trees` exige que el hash
coincida con el contenido real — si cambiás un SKILL.md vendored y no corrés este script, el checker
falla con "cambió de contenido sin actualizar `verifiedHash`".

No reproduce el `computedHash` que escribe la CLI externa `skills add` (algoritmo
propietario no documentado, no reconstruible localmente); `verifiedHash` es un
campo propio, calculado y verificado enteramente por este repo.

Uso: python scripts/update_skills_lock_hashes.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.check_agent_docs import combined_hash, tree_hashes  # noqa: E402

SKILLS = ROOT / ".claude/skills"
LOCK_PATH = ROOT / "skills-lock.json"


def main() -> int:
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    skills = lock.get("skills", {})
    updated = 0
    for name in sorted(skills):
        skill_dir = SKILLS / name
        if not (skill_dir / "SKILL.md").exists():
            print(f"WARN  {name}: no está instalado en .claude/skills/, se omite")
            continue
        new_hash = combined_hash(tree_hashes(skill_dir))
        if skills[name].get("verifiedHash") != new_hash:
            skills[name]["verifiedHash"] = new_hash
            updated += 1
    LOCK_PATH.write_text(json.dumps(lock, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"verifiedHash actualizado para {updated} skill/s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
