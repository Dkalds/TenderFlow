"""PostToolUse: el PR que abre una sesión queda con el automerge puesto y sin firma.

Va aquí y no en un workflow porque GitHub fusiona en nombre de quien activa el
automerge: con el `GITHUB_TOKEN` de Actions, el push a `master` no dispararía la CI
ni, detrás de ella, la entrega (ADR-042). Un PR en borrador no se toca: es la forma
de abrir uno que no debe integrarse solo. Tampoco los de bots, los de forks ni los que
van contra otra rama, que no tiene checks obligatorios.
"""

import datetime
import json
import os
import pathlib
import re
import subprocess
import sys

_PULLS = "repos/{owner}/{repo}/pulls"  # `gh` rellena las llaves con el repo del checkout
# Solo un comando de la línea, no una cita: como `_ENTREGA` en pretooluse_bash_revision_visual.py.
_GH = (
    r"(?:^|[;|&(]|\b(?:then|else|do|time)\b)\s*(?:env\b[^\n;|&]*?\s)?"
    r"""(?:\w+=(?:"[^"]*"|'[^']*'|\S+)\s+)*+gh\s+"""
)
_CREA = re.compile(
    _GH
    + r"""(?:pr\s+(?:create|new)\b|api\b(?=.*?(?:\s-[fF]|--(?:raw-)?field|--input|POST)).*?/pulls(?=["'\s]|$))""",
    re.MULTILINE | re.DOTALL,
)
_LISTO = re.compile(
    _GH
    + r"(?:pr\s+ready\b(?:\s+(?:\S*/pull/)?(\d+))?|api\b[^;|&]*/pulls/(\d+)/\S*ready_for_review)",
    re.MULTILINE,
)
_MARCADO = re.compile(r"#(\d+) is marked as")  # lo que escribe `gh pr ready`, por stderr
# `gh pr create` acaba en una línea con la URL, detrás de lo que imprima el resto del comando;
# en el JSON de la API, la suya es la primera.
_NUMERO = (
    r"(?ms).*^https://\S+/pull/(\d+)\s*$",
    r"/pulls?/(\d+)",
    r'"number\\?":\s*(\d+)',
    r"(?m)^\s*(\d+)\s*$",
)
_RECIEN_ABIERTO = datetime.timedelta(minutes=10)
_FIRMA = re.compile(
    r"(?:\s*\n-{3,}\s*)?(?:^|\n)[^a-z\n\[]*generated (?:by|with) \[claude code\]\([^)]*\)[^\n]*"
    r"|(?:^|\n)co-authored-by:[^\n]*(?:claude|anthropic)[^\n]*",
    re.IGNORECASE,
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


def numero_devuelto(respuesta: object) -> int | None:
    """El del PR creado, según la salida del comando o de la herramienta."""
    if isinstance(respuesta, dict) and "stdout" in respuesta:
        texto = str(respuesta["stdout"])
    else:
        texto = json.dumps(respuesta)
    for patron in _NUMERO:
        hallado = re.search(patron, texto)
        if hallado:
            return int(hallado.group(1))
    return None


def activar(raiz: str, numero: int) -> subprocess.CompletedProcess[str]:
    if os.environ.get("CLAUDE_CODE_REMOTE") == "true":
        # `gh pr merge` es GraphQL; el proxy de una sesión remota solo garantiza esta ruta REST.
        ruta = f"{_PULLS}/{numero}/ccr/auto_merge"
        return gh(raiz, "api", "-X", "PUT", ruta, "-f", "merge_method=squash")
    return gh(raiz, "pr", "merge", str(numero), "--auto", "--squash")


def quitar_firma(raiz: str, numero: int, cuerpo: str) -> str:
    limpio = _FIRMA.sub("", cuerpo)
    if limpio == cuerpo:
        return ""
    cambio = json.dumps({"body": limpio.strip()})
    hecho = gh(raiz, "api", "-X", "PATCH", f"{_PULLS}/{numero}", "--input", "-", entrada=cambio)
    return "" if hecho.returncode == 0 else "La descripción sigue firmada por Claude: quitalo. "


def preparar_pr(raiz: str, numero: int, recien_creado: bool) -> str:
    """Quita la firma y activa el automerge. Devuelve lo que hay que decirle al agente."""
    leido = gh(raiz, "api", f"{_PULLS}/{numero}")
    if leido.returncode != 0:
        return f"Automerge: no se pudo leer el PR {numero}; activalo a mano."
    pr = json.loads(leido.stdout)
    base = pr["base"]
    ajeno = (
        pr["user"]["type"] == "Bot" or (pr["head"]["repo"] or {}).get("id") != base["repo"]["id"]
    )
    edad = datetime.datetime.now(datetime.UTC) - datetime.datetime.fromisoformat(pr["created_at"])
    # Un comando que solo lista o cita PR también puede traer el número de uno viejo.
    if pr["state"] != "open" or ajeno or (recien_creado and edad > _RECIEN_ABIERTO):
        return ""
    aviso = quitar_firma(raiz, numero, pr.get("body") or "")
    if base["ref"] != base["repo"]["default_branch"]:
        return f"{aviso}PR {numero} contra `{base['ref']}`: sin automerge, no tiene checks obligatorios."
    if pr["draft"]:
        return f"{aviso}PR {numero} en borrador: sin automerge hasta que se marque como listo."
    if pr["auto_merge"]:
        return aviso
    hecho = activar(raiz, numero)
    if hecho.returncode != 0:
        motivo = (hecho.stderr or hecho.stdout).strip()[:300]
        return f"{aviso}No se pudo activar el automerge del PR {numero}: {motivo}. Decíselo al usuario."
    return (
        f"{aviso}Automerge activado en el PR {numero}: se fusiona (squash) al pasar los checks "
        "obligatorios. Si `master` avanza, GitHub espera a que la rama se ponga al día: eso lo "
        "hace la sesión. Si no debe integrarse solo, pasalo a borrador."
    )


def atender(d: dict[str, object], raiz: str) -> str:
    entrada = d.get("tool_input")
    comando = str(entrada.get("command") or "") if isinstance(entrada, dict) else ""
    listo = _LISTO.search(comando)
    if listo and "--undo" not in comando:
        marcado = _MARCADO.search(json.dumps(d.get("tool_response")))
        numero_listo = listo.group(1) or listo.group(2) or (marcado and marcado.group(1))
        return preparar_pr(raiz, int(numero_listo), recien_creado=False) if numero_listo else ""
    # Fuera de Bash, el matcher de settings.json solo deja pasar `create_pull_request`.
    if d.get("tool_name") == "Bash" and not _CREA.search(comando):
        return ""
    numero = numero_devuelto(d.get("tool_response"))
    if numero is None:
        return (
            "Automerge: el comando no devolvió el número del PR; si abriste uno, activalo a mano."
        )
    return preparar_pr(raiz, numero, recien_creado=True)


def main() -> None:
    try:
        d = json.load(sys.stdin)
        raiz = str(d.get("cwd") or pathlib.Path(__file__).resolve().parents[2])
        aviso = atender(d, raiz)
    except Exception as exc:
        aviso = (
            f"Automerge: el hook falló ({type(exc).__name__}); si abriste un PR, activalo a mano."
        )
    if aviso:
        salida = {"hookEventName": "PostToolUse", "additionalContext": aviso}
        print(json.dumps({"hookSpecificOutput": salida}))


if __name__ == "__main__":
    main()
