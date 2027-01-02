"""Mutation testing por muestreo: ¿los tests fallan cuando el código se rompe?

Por qué
-------
El porcentaje de cobertura mide qué líneas se ejecutan, no si alguna aserción
las vigila. Un test que llama a una función y comprueba que "no lanza" cubre
sus líneas y no detecta ninguna regresión. El repo ya tuvo casos documentados
(tres tests tautológicos de ``shared/auth_core.py``, reescritos o borrados el
2026-09-18) y el propio corpus golden del
parser nació de descubrir, mutando el código a mano, que invertir la prioridad
de dos periodos no rompía ningún test.

mutmut altera el código (cambia operadores, constantes, condiciones) y vuelve a
ejecutar los tests. Un mutante **muerto** es un test que hizo su trabajo; un
mutante **superviviente** es código que puede romperse sin que nadie se entere.

Por qué muestreado
------------------
Mutar todo el proyecto con la suite completa es inviable: cada mutante paga el
arranque de Postgres y las migraciones. Este script muta uno o dos módulos por
ejecución y lanza **solo los tests que cubren ese módulo**, que es lo que hace
la señal utilizable en un job semanal.

``setup.cfg`` traía una sección ``[mutmut]`` con ``runner = pytest tests/`` (la
suite entera por mutante) y mutmut no estaba instalado en ningún flujo: la
configuración existía pero nadie la ejecutaba nunca.

Uso::

    python scripts/run_mutation_sample.py --list
    python scripts/run_mutation_sample.py --modules scraper/codice_parser.py
    python scripts/run_mutation_sample.py --week 31      # rotación determinista
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Módulo → tests que de verdad lo ejercitan. Un mapeo explícito y no un
# `pytest tests/` genérico: con los tests dirigidos, un mutante tarda segundos
# en vez de minutos, y un superviviente señala exactamente qué test falta.
OBJETIVOS: dict[str, tuple[str, ...]] = {
    # Con solo los dos primeros, las modificaciones, las condiciones oficiales,
    # el procedimiento y el órgano mutaban sin que corriera el test que los
    # prueba: sobrevivían por no mirarlos, no por falta de test.
    "scraper/codice_parser.py": (
        "tests/test_codice_parser.py",
        "tests/test_codice_parser_golden.py",
        "tests/test_codice_parser_condiciones.py",
        "tests/test_codice_parser_modificaciones.py",
        "tests/test_codice_parser_procedimiento.py",
        "tests/test_codice_parser_sistema_contratacion.py",
        "tests/test_codice_parser_tipos_anuncio.py",
        "tests/test_codice_parser_bordes.py",
        "tests/test_unit_codice_parser_no_informado.py",
        "tests/test_maestro_organos.py",
        "tests/test_semantica_del_importe.py",
        "tests/test_identidad_placsp.py",
    ),
    "scraper/filters.py": ("tests/test_filters.py",),
    "shared/geo.py": ("tests/test_shared_geo.py",),
    "shared/dates.py": (
        "tests/test_dates.py",
        "tests/test_property_dates.py",
        # `es_fecha_plausible` e `instante_utc` se prueban aquí, no en test_dates.
        "tests/test_unit_c2_c4_c6_bordes.py",
        "tests/test_unit_shared_texto_cpv_instante.py",
    ),
    # `test_auth_core.py` prueba `shared/auth_core.py`, otro módulo, y
    # `test_api_keys.py` el repositorio: ninguno pasaba por `_validar_credencial`.
    "api/auth.py": (
        "tests/test_unit_validar_api_key.py",
        "tests/test_unit_get_stored_hash_timing.py",
        "tests/test_auth.py",
    ),
    "api/scopes.py": (
        "tests/test_api_scopes.py",
        # Lo que una clave de organización no abre se prueba aquí, ruta a ruta.
        "tests/test_unit_rutas_clave_de_organizacion.py",
    ),
    # Los rápidos primero: con `-x`, el primero que falla corta la pasada.
    "services/dedupe.py": (
        "tests/test_unit_dedupe_detectores.py",
        "tests/test_dedupe_publico.py",
        "tests/test_republicaciones_regla.py",
        "tests/test_unit_modificaciones_contrato.py",
        "tests/test_reparar_marcas_tras_previo.py",
        "tests/test_dedupe_referencias.py",
        "tests/test_dedupe.py",
        "tests/test_dedupe_euskadi.py",
        "tests/test_dedupe_quality.py",
        "tests/test_placsp_esperadas_por_ted.py",
        "tests/test_documentos_plataforma.py",
        "tests/test_ficha_republicacion.py",
    ),
    # El código, no el reexporte de `services/normalization.py`: mutar las 29
    # líneas de imports no rompía nada que un test pudiera notar.
    "shared/normalization.py": ("tests/test_normalize.py", "tests/test_nif_validacion.py"),
    "shared/numeric.py": ("tests/test_shared_numeric.py",),
    "services/condiciones_oficiales.py": ("tests/test_condiciones_oficiales_servicio.py",),
    # Cuántos puntos da una baja: un número equivocado se convierte en el precio
    # de una oferta.
    "services/simulador_precio.py": ("tests/test_simulador_precio.py",),
    # Si un certificado sigue vigente y cuándo avisar: un «vigente» equivocado
    # lleva a presentarse a una licitación con la documentación caducada.
    "services/documentacion_caducidad.py": (
        "tests/test_documentacion_caducidad.py",
        "tests/test_documentacion_caducidad_avisos.py",
    ),
}

# Por encima de esto, el módulo entra en el backlog: hay demasiado código que
# se puede romper sin que ningún test se entere.
MAX_PCT_SUPERVIVIENTES = 30.0


def _rotacion(semana: int, cuantos: int = 2) -> list[str]:
    """Elige módulos de forma determinista a partir del número de semana."""
    modulos = sorted(OBJETIVOS)
    inicio = (semana * cuantos) % len(modulos)
    seleccion = [modulos[(inicio + i) % len(modulos)] for i in range(cuantos)]
    return seleccion


def _mutmut_bin() -> str:
    """Ruta absoluta del ejecutable (ruff S607 no admite rutas parciales)."""
    ruta = shutil.which("mutmut")
    if ruta is None:
        raise SystemExit("mutmut no está instalado: pip install mutmut")
    return ruta


def _runner(tests: str) -> str:
    """La orden con la que mutmut corre los tests de cada mutante.

    mutmut 2.5.1 solo da por muerto un mutante si el runner sale con 1
    (`returncode != 1` es «los tests pasan»). Un mutante que rompe la
    importación del módulo hace salir a pytest con 2 (error de recogida) o 4
    (al cargar conftest) y contaba como superviviente. `min(..., 1)` deja
    cualquier fallo en 1.
    """
    return (
        "python -c 'import sys, pytest; sys.exit(min(pytest.main(sys.argv[1:]), 1))' "
        f"-x -q --no-cov --no-header -p no:cacheprovider {tests}"
    )


def _ejecutar_mutmut(modulo: str) -> dict[str, int]:
    """Corre mutmut sobre un módulo con sus tests dirigidos."""
    mutmut = _mutmut_bin()
    tests = " ".join(OBJETIVOS[modulo])
    comando = [
        mutmut,
        "run",
        "--paths-to-mutate",
        modulo,
        "--runner",
        _runner(tests),
        "--tests-dir",
        "tests/",
    ]
    print(f"\n── {modulo} ──")
    print(f"   tests: {tests}")
    # La caché acumula los mutantes de todos los módulos ya corridos, y
    # `result-ids` los devuelve todos: sin borrarla, el segundo módulo contaría
    # también los del primero.
    (_ROOT / ".mutmut-cache").unlink(missing_ok=True)
    # La salida de mutmut es una máscara: 2, 4 y 8 dicen que hubo supervivientes,
    # timeouts o sospechosos, que es el informe; el 1 es un error fatal (p. ej.
    # la pasada de referencia falló, sin BD o con un test roto).
    ejecucion = subprocess.run(comando, cwd=_ROOT, check=False)
    # «suspicious» es un mutante que los tests mataron, solo que tardando más de
    # la cuenta; «timeout», uno que los dejó colgados. Los dos se notaron.
    muertos = sum(_contar(mutmut, estado) for estado in ("killed", "timeout", "suspicious"))
    supervivientes = _contar(mutmut, "survived")
    if ejecucion.returncode & 1 or not muertos + supervivientes:
        raise _SinMedida(
            f"{modulo}: mutmut salió con {ejecucion.returncode} "
            f"({muertos} muertos y {supervivientes} supervivientes contados)"
        )
    return {"muertos": muertos, "supervivientes": supervivientes}


class _SinMedida(RuntimeError):
    """mutmut no llegó a medir el módulo: un 0/0 parecería un módulo perfecto."""


def _contar(mutmut: str, estado: str) -> int:
    """Mutantes de la caché en ``estado``.

    `mutmut results` no sirve para contar: lista rangos de ids («2-3, 5-7») bajo
    «Survived 🙁», sin las palabras «survived» ni «killed» en minúscula, así que
    contarlas daba 0 y 0 para cualquier módulo. `result-ids` da un id por mutante.
    """
    resultado = subprocess.run(
        [mutmut, "result-ids", estado], cwd=_ROOT, check=False, capture_output=True, text=True
    )
    return len(resultado.stdout.split())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--modules", nargs="*", choices=sorted(OBJETIVOS), help="Módulos a mutar")
    parser.add_argument(
        "--week",
        type=int,
        help="Número de semana para la rotación determinista (sin --modules)",
    )
    parser.add_argument("--list", action="store_true", help="Lista los módulos configurados")
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Imprime en JSON los módulos que tocan (de --modules o la rotación) y sale",
    )
    parser.add_argument(
        "--report", default="mutation-report.json", help="Fichero de salida del resumen"
    )
    args = parser.parse_args()

    if args.list:
        print("Módulos configurados y sus tests dirigidos:\n")
        for modulo, tests in sorted(OBJETIVOS.items()):
            print(f"  {modulo}")
            for test in tests:
                print(f"      {test}")
        return 0

    modulos = args.modules or _rotacion(args.week if args.week is not None else 0)
    if args.plan:
        # El workflow lo usa para lanzar un job por módulo: uno solo de los
        # grandes (codice_parser, dedupe) ya pasa de una hora.
        print(json.dumps(modulos))
        return 0
    print(f"Mutando: {', '.join(modulos)}")

    resumen: dict[str, dict[str, int]] = {}
    sin_medida: list[str] = []
    for modulo in modulos:
        try:
            resumen[modulo] = _ejecutar_mutmut(modulo)
        except _SinMedida as exc:
            sin_medida.append(str(exc))

    print("\n── Resumen ──")
    problematicos: list[str] = []
    for modulo, datos in resumen.items():
        total = datos["supervivientes"] + datos["muertos"]
        pct = round(100.0 * datos["supervivientes"] / total, 1) if total else 0.0
        print(
            f"  {modulo:<34} muertos={datos['muertos']:>4} "
            f"supervivientes={datos['supervivientes']:>4} ({pct}%)"
        )
        if pct > MAX_PCT_SUPERVIVIENTES:
            problematicos.append(f"{modulo}: {pct}% de mutantes sobreviven")

    Path(args.report).write_text(json.dumps(resumen, indent=2), encoding="utf-8")
    print(f"\nReporte: {args.report}")

    if problematicos:
        print("\nMódulos por encima del umbral (candidatos a ítem de backlog):")
        for linea in problematicos:
            print(f"  {linea}")

    # Los supervivientes no fallan: esto es un informe periódico, no un gate de
    # PR. Un mutante que sobrevive puede significar "falta un test" o "esa
    # mutación es equivalente"; decidirlo requiere criterio humano. Lo que sí
    # falla es no haber medido: el workflow avisa por correo cuando el job falla.
    if sin_medida:
        print("\nMódulos sin medir:")
        for linea in sin_medida:
            print(f"  {linea}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
