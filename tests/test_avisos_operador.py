"""Los avisos de operación en claro y el crecimiento de la base, sin BD.

Lo que se guarda y lo que sirven las rutas, contra Postgres, en ``test_admin_avisos.py``.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from db.registros_mantenimiento import Registro
from db.tamano_base import TamanoTabla
from scheduler import healthcheck
from scheduler.rescate_turnos import TURNOS
from services.avisos_operador import DICCIONARIO, VIEJO_TRAS, agrupar_enviados, traducir
from services.tamano_base import comparar
from services.tareas_automaticas import TAREAS

AHORA = datetime(2026, 12, 31, 12, tzinfo=UTC)

#: Lo que vale cada variable con la que empieza un código compuesto. Una variable nueva
#: que no esté aquí rompe el test: hay que decir qué códigos produce.
_PREFIJOS = {
    "clave": ("auditoria", "auditoria_mcp"),
    "origen": ("client_errors", "errores_api"),
    "resultado": tuple(healthcheck._ACCION_SCHEMA),
}


def _codigos(nodo: ast.expr) -> Iterator[tuple[str, bool]]:
    """``(código, si le sigue una cifra o un nombre)`` de lo que se añade a la lista."""
    if isinstance(nodo, ast.GeneratorExp):
        yield from _codigos(nodo.elt)
        return
    if isinstance(nodo, ast.Constant):
        yield str(nodo.value), False
        return
    assert isinstance(nodo, ast.JoinedStr), f"código que no se puede leer: {ast.unparse(nodo)}"
    codigos = [""]
    for parte in nodo.values:
        if isinstance(parte, ast.Constant):
            codigo, dos_puntos, _ = str(parte.value).partition(":")
            codigos = [c + codigo for c in codigos]
            if dos_puntos:
                break
        else:
            assert isinstance(parte, ast.FormattedValue)
            variable = ast.unparse(parte.value)
            assert variable in _PREFIJOS, f"{variable} no está en _PREFIJOS"
            codigos = [c + valor for c in codigos for valor in _PREFIJOS[variable]]
    yield from ((c, ":" in ast.unparse(nodo)) for c in codigos)


def _emitidos() -> dict[str, bool]:
    arbol = ast.parse(Path(healthcheck.__file__).read_text(encoding="utf-8"))
    return dict(
        codigo
        for llamada in ast.walk(arbol)
        if isinstance(llamada, ast.Call)
        and isinstance(llamada.func, ast.Attribute)
        and llamada.func.attr in ("append", "extend")
        and isinstance(llamada.func.value, ast.Name)
        and llamada.func.value.id in ("warnings", "errors")
        for codigo in _codigos(llamada.args[0])
    )


def test_todo_codigo_del_healthcheck_tiene_su_explicacion():
    emitidos = _emitidos()
    assert len(emitidos) > 40, "el recorrido del código no encuentra los avisos"
    assert sorted(emitidos) == sorted(DICCIONARIO), "falta una explicación, o sobra una"


def test_ningun_texto_pide_una_cifra_que_su_codigo_no_trae():
    sin_nada = [c for c, trae in _emitidos().items() if not trae and "{" in DICCIONARIO[c].titulo]
    assert sin_nada == []


def test_lo_que_se_lanza_desde_la_consola_no_manda_a_github():
    flujos = Path(healthcheck.__file__).parents[1] / ".github" / "workflows"
    en_github = {
        (flujos / tarea.workflow).read_text(encoding="utf-8").splitlines()[0]: tarea.nombre
        for tarea in TAREAS
        if tarea.lanzable
    }
    for linea, nombre in en_github.items():
        # «Scrape PLACSP diario (ATOM live feed + conectores)» se cita sin el paréntesis.
        titulo = linea.removeprefix("name: ").partition(" (")[0]
        citan = [c for c, e in DICCIONARIO.items() if f"«{titulo}»" in e.que_hacer]
        assert titulo == nombre or citan == [], f"{citan}: en la consola es «{nombre}»"


@pytest.mark.parametrize(
    ("clave", "cifra", "titulo", "gravedad"),
    [
        (
            "fuente_atrasada:ted",
            None,
            "Lleva demasiado sin cargarse: TED — Diario Oficial de la Unión Europea",
            "importante",
        ),
        (
            "fuente_atrasada:placsp",
            None,
            "Lleva demasiado sin cargarse: PLACSP — Plataforma de Contratación del Sector Público",
            "critica",
        ),
        (
            "canonicas_stale",
            "12.5h",
            "Las licitaciones que enseña la web llevan 12,5 horas sin actualizarse",
            "importante",
        ),
        (
            "canonicas_encogieron",
            "90000->70000",
            "La web enseña muchas menos licitaciones que antes: de 90.000 a 70.000",
            "importante",
        ),
        (
            "empresa_resolution_below_threshold",
            "30.14%",
            "Solo el 30,14 % de las adjudicaciones tiene su empresa identificada",
            "importante",
        ),
        ("codigo_nuevo:x", "3", "codigo_nuevo:x:3", "importante"),
    ],
)
def test_traduce_el_aviso(clave, cifra, titulo, gravedad):
    aviso = traducir(clave, cifra, AHORA, critico=False)
    assert (aviso.titulo, aviso.gravedad) == (titulo, gravedad)
    assert (aviso.que_hacer is None) is clave.startswith("codigo_nuevo")


def test_un_error_desconocido_es_critico():
    assert traducir("codigo_nuevo", None, AHORA, critico=True).gravedad == "critica"


def test_el_chequeo_no_es_viejo_mientras_el_rescate_aun_puede_relanzarlo():
    turno = next(t for t in TURNOS if t.workflow == "healthcheck.yml")
    assert timedelta(hours=turno.umbral_horas) < VIEJO_TRAS < timedelta(hours=2 * turno.cada_horas)


# ── Lo avisado por correo ───────────────────────────────────────────────────


def _evento(horas: int, titulo: str, resultado: str) -> tuple[str, str]:
    detalle = {"nivel": "warn", "titulo": titulo, "clave": None, "resultado": resultado}
    return (AHORA - timedelta(hours=horas)).isoformat(), json.dumps(detalle)


def test_agrupa_por_titulo_sin_mirar_las_cifras_y_cuenta_el_ultimo_correo():
    grupos = agrupar_enviados(
        [
            _evento(50, "Ingesta: 1 fuente(s) sin datos frescos", "enviada"),
            _evento(40, "Salió a la tercera", "fallida"),
            _evento(30, "Salió a la tercera", "enviada"),
            _evento(20, "Ingesta: 2 fuente(s) sin datos frescos", "fallida"),
            _evento(10, "Ingesta: 2 fuente(s) sin datos frescos", "suprimida_cooldown"),
            _evento(5, "Recordatorio semanal", "suprimida_cooldown"),
        ]
    )
    assert [(g.titulo, g.veces, g.correo) for g in grupos] == [
        ("Recordatorio semanal", 1, "callado"),
        ("Ingesta: 2 fuente(s) sin datos frescos", 3, "fallido"),
        ("Salió a la tercera", 2, "enviado"),
    ]
    assert grupos[1].primera == AHORA - timedelta(hours=50)
    assert grupos[1].ultima == AHORA - timedelta(hours=10)


# ── Crecimiento de la base ──────────────────────────────────────────────────


def _foto(dia: str, total: int, **tablas: int) -> Registro:
    return Registro(dia, AHORA, True, None, {"total": total, "tablas": tablas})


def test_el_crecimiento_sale_de_la_foto_de_ese_dia_o_de_poco_antes():
    fotos = [
        _foto("2026-12-22", 700, licitaciones=300),
        # Justo siete días: más cerca de lo que se pregunta que la de nueve.
        _foto("2026-12-24", 800, licitaciones=400),
        _foto("2026-12-30", 999, licitaciones=499),
    ]
    base = comparar(
        1000,
        [TamanoTabla("licitaciones", 500, 10), TamanoTabla("nueva", 100, None)],
        fotos,
        date(2026, 12, 31),
    )
    assert (base.foto_7d, base.crece_7d) == (date(2026, 12, 24), 200)
    # Sin foto de hace un mes no se sabe, y no es cero.
    assert (base.foto_30d, base.crece_30d) == (None, None)
    assert [(t.nombre, t.crece_7d, t.crece_30d) for t in base.tablas] == [
        ("licitaciones", 100, None),
        ("nueva", None, None),
    ]


def test_una_foto_mucho_mas_vieja_que_el_plazo_no_vale():
    base = comparar(1000, [], [_foto("2026-12-10", 1)], date(2026, 12, 31))
    assert base.crece_7d is None
