"""La imagen de la API arranca, y sirve, sin las dependencias del pipeline.

`docker/Dockerfile.api` instala `requirements-api.txt`, que no trae lxml,
scikit-learn, scipy, statsmodels ni networkx. Cada entrypoint se importa en un
proceso aparte que solo ve lo que fija su lockfile: lo más parecido a la imagen
sin construirla, y sin recargar `api.app` dentro de pytest.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml

from services.analytics.forecast import MODELO_LINEAL

ROOT = Path(__file__).resolve().parent.parent

#: Módulos de primer nivel que solo instala ``requirements-pipeline.txt``.
#: ``scipy``, ``joblib`` y ``threadpoolctl`` no se declaran en ningún ``.in``:
#: entran como dependencias de scikit-learn y se van con él.
PAQUETES_DEL_PIPELINE = frozenset(
    {
        "sklearn",
        "scipy",
        "joblib",
        "threadpoolctl",
        "statsmodels",
        "patsy",
        "networkx",
        "lxml",
        "rapidfuzz",
        "sentence_transformers",
        "torch",
    }
)

#: Paquetes de primer nivel del propio repositorio: no vienen de ningún lockfile.
_PRIMERA_PARTE = frozenset(
    {"api", "config", "db", "llm", "observability", "scheduler", "scraper", "services", "shared"}
)

#: Lo que corre el proceso hijo: importa los entrypoints y, si se le pide,
#: ejercita los caminos de request que usaban el pipeline. Lo instalado aquí que
#: no esté en el lockfile se comporta como en la imagen: no existe. Imprime en la
#: última línea un JSON con lo que pasó.
_SONDA = r"""
import importlib, importlib.abc, json, re, sys, traceback
from importlib.metadata import packages_distributions

PERMITIDAS = frozenset(json.loads(sys.argv[1]))
PRIMERA_PARTE = frozenset(json.loads(sys.argv[2]))
ENTRADAS = json.loads(sys.argv[3])
CAMINOS = sys.argv[4] == "1"
DESPUES = json.loads(sys.argv[5])
_POR_MODULO = packages_distributions()
_NORM = re.compile(r"[-_.]+")
vetados = set()

class _SoloElLockfile(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        raiz = name.split(".", 1)[0]
        if raiz in sys.stdlib_module_names or raiz in PRIMERA_PARTE:
            return None
        distribuciones = _POR_MODULO.get(raiz)
        if not distribuciones:
            return None
        if any(_NORM.sub("-", d).lower() in PERMITIDAS for d in distribuciones):
            return None
        vetados.add(raiz)
        raise ModuleNotFoundError(f"No module named {name!r} (fuera del lockfile)", name=name)

sys.meta_path.insert(0, _SoloElLockfile())
previos = {m.split(".", 1)[0] for m in sys.modules}

for entrada in ENTRADAS:
    importlib.import_module(entrada)

# Foto del arranque, antes de ejercitar los caminos de request (que SÍ intentan
# importar el pipeline, y es lo que se quiere comprobar de ellos).
modulos_arranque = sorted({m.split(".", 1)[0] for m in sys.modules} - previos)
vetados_arranque = sorted(vetados)

caminos = {}
if CAMINOS:
    import asyncio
    from starlette.responses import Response

    # /publico/cobertura: sin lxml, el inventario tiene que leerse igual.
    from api.routes.publico import cobertura
    caminos["cobertura_fuentes"] = len(asyncio.run(cobertura(Response())).fuentes)

    # /analytics/forecast: Holt-Winters cae a regresión lineal y lo declara.
    import pandas as pd
    from services.analytics import forecast
    hist = pd.DataFrame({"mes": pd.date_range("2025-01-01", periods=6, freq="MS"),
                         "valor": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]})
    tabla = forecast.forecast_volume_from_monthly(hist, months_ahead=3)
    caminos["forecast"] = sorted(set(tabla["modelo"]))

    # Partners: sin networkx no hay comunidades, pero la respuesta sale.
    from services.partners import _detect_communities
    aristas = [{"source": a, "target": b, "contratos": 1}
               for a, b in (("a", "b"), ("b", "c"), ("c", "d"))]
    caminos["partners_comunidades"] = len(_detect_communities({"a", "b", "c", "d"}, aristas))

# Lo que la imagen importa solo a demanda (la cola, el fetcher): va después de la
# foto y de los caminos para no ensuciarlos, y su fallo se informa en vez de
# abortar el proceso, para que lo vea el test que lo vigila y no todos.
fallo_despues = ""
try:
    for entrada in DESPUES:
        importlib.import_module(entrada)
except Exception:
    fallo_despues = traceback.format_exc()[-4000:]

print(json.dumps({
    "modulos": modulos_arranque,
    "vetados": vetados_arranque,
    "caminos": caminos,
    "fallo_despues": fallo_despues,
}))
"""


def _sonda(
    entradas: list[str],
    *,
    lockfile: Path,
    perfil: str,
    caminos: bool = False,
    despues: Sequence[str] = (),
) -> dict[str, Any]:
    env = {
        **os.environ,
        "ENV": "dev",
        "APP_PROFILE": perfil,
        "PYTHONIOENCODING": "utf-8",
        "DATABASE_URL": "",  # el arranque no la necesita
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            _SONDA,
            json.dumps(sorted(_permitidas(lockfile))),
            json.dumps(sorted(_PRIMERA_PARTE)),
            json.dumps(entradas),
            "1" if caminos else "0",
            json.dumps(list(despues)),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
    )
    assert proc.returncode == 0, (
        f"importar {entradas} solo con lo que instala {lockfile.name} falló — la "
        f"imagen reventaría igual al arrancar:\n{proc.stderr[-4000:]}"
    )
    ultima = [linea for linea in proc.stdout.splitlines() if linea.startswith("{")][-1]
    return json.loads(ultima)


_NORMALIZA = re.compile(r"[-_.]+")

#: Lo que solo hace falta en Windows y el lockfile, compilado para Linux, omite.
_PLATAFORMA = frozenset({"tzdata", "colorama"})


def _pines(lockfile: Path) -> set[str]:
    nombres = set()
    for linea in lockfile.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==", linea)
        if m:
            nombres.add(_NORMALIZA.sub("-", m.group(1)).lower())
    return nombres


def _permitidas(lockfile: Path) -> set[str]:
    """Los pines del lockfile más sus dependencias obligatorias *instaladas aquí*.

    Un entorno con otra versión de un paquete (pandas 2, que exige `pytz`) no debe
    fallar por un motivo que en la imagen no existe. Un import directo del
    repositorio a algo que no está en el lock sigue vetado.
    """
    from importlib.metadata import PackageNotFoundError, requires

    from packaging.requirements import Requirement

    permitidas = _pines(lockfile) | _PLATAFORMA
    pendientes = list(permitidas)
    while pendientes:
        nombre = pendientes.pop()
        try:
            dependencias = requires(nombre) or []
        except PackageNotFoundError:
            continue
        for linea in dependencias:
            req = Requirement(linea)
            if req.marker is not None and not req.marker.evaluate({"extra": ""}):
                continue
            dep = _NORMALIZA.sub("-", req.name).lower()
            if dep not in permitidas:
                permitidas.add(dep)
                pendientes.append(dep)
    return permitidas


#: Lo que la API importa a demanda y no al arrancar: la cola, el servicio de la
#: ficha y el fetcher.
_CADENA_DE_LA_FICHA = ["scheduler.worker", "services.rag.fact_sheet", "scraper.document_fetcher"]


@pytest.fixture(scope="module")
def sonda_api() -> dict[str, Any]:
    return _sonda(
        ["api.app"],
        lockfile=ROOT / "requirements-api.txt",
        perfil="api",
        caminos=True,
        despues=_CADENA_DE_LA_FICHA,
    )


def test_la_api_arranca_solo_con_su_lockfile(sonda_api: dict[str, Any]) -> None:
    """Intentar importar el pipeline ya es un fallo, aunque un `try` lo proteja hoy."""
    intentados = set(sonda_api["vetados"]) & PAQUETES_DEL_PIPELINE
    assert not intentados, f"api.app intentó importar {sorted(intentados)} al arrancar"
    cargados = set(sonda_api["modulos"]) & PAQUETES_DEL_PIPELINE
    assert not cargados, f"api.app cargó {sorted(cargados)} al arrancar"


def test_el_lockfile_de_la_api_no_trae_el_pipeline() -> None:
    fuera = {"scikit-learn", "scipy", "joblib", "statsmodels", "networkx", "lxml", "rapidfuzz"}
    colados = _pines(ROOT / "requirements-api.txt") & fuera
    assert not colados, f"requirements-api.txt vuelve a instalar {sorted(colados)}"


def test_los_caminos_de_request_responden_sin_el_pipeline(sonda_api: dict[str, Any]) -> None:
    caminos = sonda_api["caminos"]
    assert caminos["cobertura_fuentes"] > 0
    # Degradan: el forecast declara que es lineal; los partners, sin comunidades.
    assert caminos["forecast"] == [MODELO_LINEAL]
    assert caminos["partners_comunidades"] == 0


def test_la_api_puede_extraer_la_ficha_con_su_lockfile(sonda_api: dict[str, Any]) -> None:
    """ADR-028 §G: la API consume la cola a demanda y descarga pliegos."""
    assert not sonda_api["fallo_despues"], (
        f"importar {_CADENA_DE_LA_FICHA} solo con lo que instala requirements-api.txt "
        f"falló — la imagen reventaría igual al ejecutar la ficha:\n{sonda_api['fallo_despues']}"
    )


def test_el_worker_arranca_con_el_lockfile_del_pipeline() -> None:
    """La cola y el plano de cron importan solo lo que instala su variante."""
    _sonda(
        ["api.app", "scheduler.worker", "scheduler.cron_plane", "scheduler.jobs"],
        lockfile=ROOT / "requirements-pipeline.txt",
        perfil="worker",
    )


def test_render_construye_la_api_con_la_variante_por_defecto() -> None:
    servicios = {
        s["name"]: s
        for s in yaml.safe_load((ROOT / "render.yaml").read_text(encoding="utf-8"))["services"]
    }
    assert "tenderflow-worker" not in servicios
    api = {v["key"] for v in servicios["tenderflow-api"].get("envVars", [])}
    assert "REQUIREMENTS_FILE" not in api, "la API usa el valor por defecto del Dockerfile"
