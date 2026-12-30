"""PostToolUse: el PR que abre una sesión queda con el automerge puesto y sin firma.

Va aquí y no en un workflow porque GitHub fusiona en nombre de quien activa el
automerge: con el `GITHUB_TOKEN` de Actions, el push a `master` no dispararía la CI
ni, detrás de ella, la entrega (ADR-042). Un PR en borrador no se toca: es la forma
de abrir uno que no debe integrarse solo.
"""

import json
import os
import pathlib
import re
import subprocess
import sys

_PULLS = "repos/{owner}/{repo}/pulls"  # `gh` rellena las llaves con el repo del checkout
_ABRE_PR = re.compile(r"\bgh\s+pr\s+(?:create|ready)\b|/ready_for_review\b")
_RUTA_PULLS = re.compile(r"""\bgh\s+api\b.*/pulls(?=["'\s]|$)""", re.DOTALL)
_ESCRIBE = re.compile(r"\s(?:-f|-F|--field|--raw-field|--input)[\s=]|\bPOST\b")
_RAMA = re.compile(r"""(?:\bhead=|--head[ =]|\s-H\s+)["']?([\w./:-]+)""")
_FIRMA = re.compile(
    r"(?:\s*\n-{3,})?\s*\n[^a-zA-Z\n\[]*Generated (?:by|with) \[Claude Code\]\([^)]*\)_?\s*$"
)


def gh(raiz: str, *args: str, entrada: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["gh", *args],  # noqa: S607 - gh del PATH, como el resto de hooks
        cwd=raiz,
        input=entrada,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        check=False,
    )


def rama_del_pr(entrada: dict[str, str], raiz: str) -> str:
    """La que nombra la llamada o, si no la nombra, la del checkout."""
    nombrada = _RAMA.search(entrada.get("command") or "")
    rama = entrada.get("head") or (nombrada.group(1) if nombrada else "")
    if not rama:
        rama = subprocess.run(
            ["git", "branch", "--show-current"],  # noqa: S607 - git del PATH, como el resto de hooks
            cwd=raiz,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        ).stdout.strip()
    return rama.rsplit(":", 1)[-1]


def activar(raiz: str, numero: int) -> subprocess.CompletedProcess[str]:
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        # `gh pr merge` es GraphQL, que en una sesión remota no responde.
        ruta = f"{_PULLS}/{numero}/ccr/auto_merge"
        return gh(raiz, "api", "-X", "PUT", ruta, "-f", "merge_method=squash")
    return gh(raiz, "pr", "merge", str(numero), "--auto", "--squash")


def preparar_pr(entrada: dict[str, str], raiz: str) -> str:
    """Quita la firma y activa el automerge. Devuelve lo que hay que decirle al agente."""
    rama = rama_del_pr(entrada, raiz)
    if not rama:
        return ""
    # `{owner}:` deja fuera la rama del mismo nombre de un fork.
    prs = json.loads(gh(raiz, "api", f"{_PULLS}?state=open&head={{owner}}:{rama}").stdout or "[]")
    if not prs:
        return f"Automerge: no se encontró un PR abierto de `{rama}`; activalo a mano."
    pr = prs[0]
    numero = pr["number"]
    cuerpo = pr.get("body") or ""
    limpio = _FIRMA.sub("", cuerpo)
    if limpio != cuerpo:
        cambio = json.dumps({"body": limpio})
        gh(raiz, "api", "-X", "PATCH", f"{_PULLS}/{numero}", "--input", "-", entrada=cambio)
    if pr.get("draft"):
        return f"PR {numero} en borrador: sin automerge hasta que se marque como listo."
    if pr.get("auto_merge"):
        return ""
    hecho = activar(raiz, numero)
    if hecho.returncode != 0:
        motivo = (hecho.stderr or hecho.stdout).strip()[:300]
        return f"No se pudo activar el automerge del PR {numero}: {motivo}. Decíselo al usuario."
    return (
        f"Automerge activado en el PR {numero}: se fusiona (squash) al pasar los checks "
        "obligatorios. Si `master` avanza, GitHub espera a que la rama se ponga al día. Si no "
        "debe integrarse solo, pasalo a borrador."
    )


def abre_pr(herramienta: str, comando: str) -> bool:
    if herramienta != "Bash":
        return True  # el matcher de settings.json solo deja pasar `create_pull_request`
    return bool(
        _ABRE_PR.search(comando) or (_RUTA_PULLS.search(comando) and _ESCRIBE.search(comando))
    )


def main() -> None:
    try:
        d = json.load(sys.stdin)
        entrada = d.get("tool_input") or {}
        if not abre_pr(str(d.get("tool_name") or ""), str(entrada.get("command") or "")):
            return
        raiz = str(d.get("cwd") or pathlib.Path(__file__).resolve().parents[2])
        aviso = preparar_pr(entrada, raiz)
    except Exception as exc:
        aviso = f"Automerge: el hook falló ({type(exc).__name__}); activalo a mano."
    if aviso:
        salida = {"hookEventName": "PostToolUse", "additionalContext": aviso}
        print(json.dumps({"hookSpecificOutput": salida}))


if __name__ == "__main__":
    main()
