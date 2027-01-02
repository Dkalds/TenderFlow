"""Examen del Investigador: ¿entiende las preguntas y trae lo que debe?

Hace las 38 preguntas de ``tests/eval/fixtures/eval_investigador_preguntas.json`` con el
modelo real y compara con su referencia, que se calcula en el mismo momento sobre la misma
base. Cuesta llamadas al modelo y necesita los datos de producción, así que se lanza a
mano. Solo lee.

Si una pregunta falla se arregla la descripción de un campo de la ficha o una regla de
``services/investigador/preguntas.py``, nunca la referencia, y se repiten las tres pasadas.

Uso: desde GitHub, ``operaciones-datos.yml`` con ``operacion: examen-investigador``. En local::

    export DATABASE_URL=...  NVIDIA_API_KEY=...
    make eval-investigador ARGS="--pasadas 3"

Sale con 1 si no llega al listón: en cada pasada, 32 aciertos, lo que no se publica
contestado con «no se publica» y 8 s de mediana.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import psycopg

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from config.settings import settings  # noqa: E402
from observability.logging import configure_logging  # noqa: E402
from services.investigador import preguntas as servicio  # noqa: E402
from shared.dates import hoy_peninsular  # noqa: E402
from shared.dto import Ficha, PreguntaIn, RespuestaInvestigador  # noqa: E402

EXAMEN = _REPO_ROOT / "tests" / "eval" / "fixtures" / "eval_investigador_preguntas.json"
#: La proporción del primer examen, 26 de 31, redondeada hacia arriba.
MIN_ACIERTOS = 32
MAX_MEDIANA_S = 8.0

#: Entrada del examen, de JSON: ``n``, ``pregunta``, ``anteriores``, ``tipo`` y sus condiciones.
type Entrada = dict[str, Any]
type Cifras = dict[int | None, float]

#: Los listados del producto esconden también los repetidos por revisar (ADR-026 §D23).
_LISTADO = (
    "SELECT l.id_externo, ({debe}) IS TRUE, ({admisible}) IS TRUE FROM licitaciones l "
    "WHERE (({debe}) OR ({admisible})) AND l.id_externo NOT IN (SELECT licitacion_id "
    "FROM licitaciones_duplicados WHERE status IN ('confirmed', 'pending'))"
)


@dataclass
class Referencia:
    debe: set[str] = field(default_factory=set)
    admisible: set[str] = field(default_factory=set)
    ranking: list[str] = field(default_factory=list)
    cifras: Cifras = field(default_factory=dict)


@dataclass
class Pasada:
    aciertos: int = 0
    sin_dato_fallados: int = 0
    segundos: list[float] = field(default_factory=list)


def puntuar_listado(obtenidos: set[str], debe: set[str], admisible: set[str]) -> bool:
    """El 90 % de lo que debe salir, y el 90 % de lo que sale, admisible. Si no debe salir
    nada, ni uno inadmisible."""
    if not debe:
        return obtenidos <= admisible
    return 10 * len(obtenidos & debe) >= 9 * len(debe) and 10 * len(
        obtenidos & admisible
    ) >= 9 * len(obtenidos)


def puntuar_cifra(obtenida: float, referencia: float) -> bool:
    return abs(obtenida - referencia) <= abs(referencia) / 100


def puntuar_ranking(obtenido: Sequence[str], referencia: Sequence[str]) -> bool:
    return bool(referencia) and list(obtenido[:5]) == list(referencia[:5])


def cargar() -> tuple[list[Entrada], dict[str, str]]:
    datos = json.loads(EXAMEN.read_text("utf-8"))
    return datos["preguntas"], datos["fragmentos"]


def expandir(sql: str, fragmentos: Mapping[str, str], hoy: date) -> str:
    """Pone los ``{fragmento}``, que pueden llevar otros, y los días ``{hoy+n}``."""
    while (puesto := re.sub(r"\{(\w+)\}", lambda m: fragmentos.get(m[1], m[0]), sql)) != sql:
        sql = puesto
    return re.sub(
        r"\{hoy([+-]\d+)?\}", lambda m: (hoy + timedelta(days=int(m[1] or 0))).isoformat(), sql
    )


def referencia(
    c: psycopg.Connection[tuple[Any, ...]],
    entrada: Entrada,
    fragmentos: Mapping[str, str],
    hoy: date,
) -> Referencia:
    if entrada["tipo"] == "sin_dato":
        return Referencia()
    plantilla = entrada.get("referencia") or _LISTADO.replace("{debe}", entrada["debe"]).replace(
        "{admisible}", entrada["admisible"]
    )
    # Una transacción de solo lectura por consulta: el pooler de Supabase no guarda la
    # sesión entre transacciones, y una abierta mientras contesta la IA estorba.
    c.read_only = True
    with c.transaction():
        filas = c.execute(expandir(plantilla, fragmentos, hoy).encode()).fetchall()
    if entrada["tipo"] == "listado":
        return Referencia(
            debe={f[0] for f in filas if f[1]}, admisible={f[0] for f in filas if f[2]}
        )
    if entrada["tipo"] == "ranking":
        return Referencia(ranking=[f[0] for f in filas])
    return Referencia(cifras={f[0]: float(f[1] or 0) for f in filas})


def corregir(
    entrada: Entrada,
    respuesta: RespuestaInvestigador,
    obtenidos: set[str],
    esperado: Referencia,
) -> str | None:
    """Por qué falla, o ``None`` si acierta."""
    tipo = entrada["tipo"]
    if tipo == "sin_dato":
        return None if respuesta.salida == "sin_datos" else f"contestó con {respuesta.salida}"
    if respuesta.salida != "resultado" or respuesta.ficha is None:
        return f"{respuesta.salida}: {respuesta.motivo or respuesta.asunto}"
    if tipo == "listado":
        if respuesta.ficha.salida != "listado":
            return f"contestó con {respuesta.ficha.salida}"
        if puntuar_listado(obtenidos, esperado.debe, esperado.admisible):
            return None
        faltan = sorted(esperado.debe - obtenidos)
        sobran = sorted(obtenidos - esperado.admisible)
        return (
            f"{len(obtenidos)} contratos; faltan {len(faltan)} de {len(esperado.debe)} "
            f"{faltan[:5]}; sobran {len(sobran)} {sobran[:5]}"
        )
    if tipo == "ranking":
        nombres = [f.nombre for f in respuesta.ranking[:5]]
        if puntuar_ranking(nombres, esperado.ranking):
            return None
        return f"dijo {nombres}, era {esperado.ranking}"
    dichas = {x.anio: x.valor or 0.0 for x in respuesta.cifras}
    if dichas.keys() == esperado.cifras.keys() and all(
        puntuar_cifra(dichas[anio], valor) for anio, valor in esperado.cifras.items()
    ):
        return None
    return f"dijo {dichas}, era {esperado.cifras}"


def _preguntar(
    frase: str, anteriores: list[str], ficha: Ficha | None, hoy: date
) -> tuple[RespuestaInvestigador, set[str], float]:
    """La respuesta, los contratos comprobados de todas sus páginas y lo que tardó la primera."""
    servicio._fichas.clear()
    pregunta = PreguntaIn(frase=frase, anteriores=anteriores, ficha=ficha, limite=100)
    inicio = time.monotonic()
    respuesta = servicio.responder(pregunta, servicio.traducir(pregunta, hoy=hoy), hoy=hoy)
    segundos = time.monotonic() - inicio
    ids = {x.id_externo for x in respuesta.contratos}
    for desde in range(100, min(respuesta.total or 0, 10_000), 100):
        mas = PreguntaIn(ficha=respuesta.ficha, desde=desde, limite=100)
        pagina = servicio.responder(mas, servicio.traducir(mas, hoy=hoy), hoy=hoy)
        ids |= {x.id_externo for x in pagina.contratos}
    return respuesta, ids, segundos


def pasar(
    c: psycopg.Connection[tuple[Any, ...]],
    preguntas: Sequence[Entrada],
    fragmentos: Mapping[str, str],
    hoy: date,
) -> Pasada:
    pasada = Pasada()
    for entrada in preguntas:
        # En pantalla, quien sigue preguntando tiene delante la ficha de lo anterior.
        ficha = None
        for anterior in entrada["anteriores"]:
            ficha = _preguntar(anterior, [], ficha, hoy)[0].ficha
        respuesta, ids, segundos = _preguntar(
            entrada["pregunta"], entrada["anteriores"], ficha, hoy
        )
        pasada.segundos.append(segundos)
        fallo = corregir(entrada, respuesta, ids, referencia(c, entrada, fragmentos, hoy))
        pasada.aciertos += fallo is None
        pasada.sin_dato_fallados += fallo is not None and entrada["tipo"] == "sin_dato"
        print(f"[{entrada['n']}] {segundos:.1f} s {fallo or 'ok'} — {entrada['pregunta']}")
        if fallo and respuesta.ficha:
            print(f"     {respuesta.ficha.model_dump(mode='json', exclude_defaults=True)}")
        sys.stdout.flush()
    return pasada


def aprueba(pasadas: Sequence[Pasada]) -> bool:
    return bool(pasadas) and all(
        p.aciertos >= MIN_ACIERTOS
        and not p.sin_dato_fallados
        and statistics.median(p.segundos) <= MAX_MEDIANA_S
        for p in pasadas
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pasa el examen del Investigador.")
    parser.add_argument("--pasadas", type=int, default=3)
    parser.add_argument("--solo", type=int, nargs="*", help="Números de pregunta, para depurar")
    parser.add_argument(
        "--referencias", action="store_true", help="Solo calcula las referencias, sin IA"
    )
    args = parser.parse_args(argv)
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        print("Falta DATABASE_URL.")
        return 2
    preguntas, fragmentos = cargar()
    if args.solo:
        preguntas = [p for p in preguntas if p["n"] in args.solo]
    hoy = hoy_peninsular()
    pasadas: list[Pasada] = []
    ca = settings.DATABASE_SSL_ROOT_CERT.strip() or None
    with psycopg.connect(url, autocommit=True, sslrootcert=ca) as c:
        if args.referencias:
            for p in preguntas:
                r = referencia(c, p, fragmentos, hoy)
                resumen = r.ranking or r.cifras or (len(r.debe), len(r.admisible))
                print(f"[{p['n']}] {resumen} — {p['pregunta']}", flush=True)
            return 0
        for i in range(1, args.pasadas + 1):
            pasadas.append(pasar(c, preguntas, fragmentos, hoy))
            mediana = statistics.median(pasadas[-1].segundos)
            print(
                f"\nPasada {i}: {pasadas[-1].aciertos}/{len(preguntas)}, mediana {mediana:.1f} s\n"
            )
    return 0 if aprueba(pasadas) else 1


if __name__ == "__main__":
    configure_logging()
    raise SystemExit(main())
