"""Colaboración y captura (C6): las reglas puras y las fronteras de los repositorios.

Lo que hacen los servicios y las rutas se prueba ejecutándolos en
`test_unit_pursuit_tasks_service.py`, `test_unit_go_no_go_puntuacion_service.py`,
`test_c6_mi_baja.py`, `test_c6_adjuntos_servicio.py` y
`test_unit_rutas_adjuntos_contrato.py`.
"""

from __future__ import annotations

import csv
import inspect
import io
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from importlib import import_module
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from psycopg.errors import CheckViolation
from pydantic import ValidationError

from api.routes._pursuits_schemas import PursuitTaskCreate, PursuitTaskPatch
from db.connection import _PgConnAdapter
from db.database import connect
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_attachments import PursuitAttachmentsRepository
from db.repositories.pursuit_comments import PursuitCommentRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.watchlist import WatchlistRepository
from services import pursuit_attachments as adjuntos
from services.pursuit_bajas import agrupar, baja_propia_pct
from services.pursuit_menciones import resolver
from services.pursuit_tasks import create_task, delete_task, update_task
from services.pursuits import PursuitConflictError, update_pursuit
from shared.dto import PursuitUpdate
from shared.go_no_go_template import PESO_DEFECTO, calcular, discrepa, normalizar_pesos
from tests.escenarios import esperar_a, sembrar_licitacion
from tests.usuarios import crear_usuario_con_organizacion


@pytest.mark.parametrize(
    ("puntuaciones", "pesos", "total", "puntuados", "recomendacion"),
    [
        # Contar los ausentes como cero haría que media ficha dijera «no go».
        pytest.param({"encaje": 5, "capacidad": 5}, None, 5.0, 2, "go", id="solo-lo-puntuado"),
        pytest.param({}, None, 0.0, 0, "sin_datos", id="vacia"),
        pytest.param({"encaje": 5, "rentabilidad": 1}, None, 3.0, 2, "go", id="pesos-neutros"),
        pytest.param(
            {"encaje": 5, "rentabilidad": 1},
            {"encaje": 9, "rentabilidad": 1},
            4.6,
            2,
            "go",
            id="pesos-que-mueven",
        ),
        pytest.param({"encaje": 4}, {"encaje": 0, "riesgo": 0}, 4.0, 1, "go", id="pesos-a-cero"),
        pytest.param({"encaje": 9, "capacidad": 3}, None, 3.0, 1, "go", id="fuera-de-rango"),
        pytest.param({"encaje": 1, "capacidad": 1}, None, 1.0, 2, "no_go", id="floja"),
    ],
)
def test_la_ficha_a_medias(
    puntuaciones: dict[str, int],
    pesos: dict[str, float] | None,
    total: float,
    puntuados: int,
    recomendacion: str,
) -> None:
    resultado = calcular(puntuaciones, pesos)
    assert resultado.total == pytest.approx(total)
    assert resultado.criterios_puntuados == puntuados
    assert resultado.recomendacion == recomendacion
    assert resultado.completa is False


def test_un_criterio_sin_peso_usa_el_default_y_no_cero() -> None:
    """«No configurado» y «no cuenta» son cosas distintas."""
    pesos = normalizar_pesos({"encaje": 4})
    assert pesos["encaje"] == 4
    assert pesos["riesgo"] == PESO_DEFECTO


@pytest.mark.parametrize(
    ("decision", "nota", "esperado"), [("go", 1, True), ("no_go", 1, False), (None, 5, False)]
)
def test_la_discrepancia_se_senala(decision: str | None, nota: int, esperado: bool) -> None:
    assert discrepa(decision, calcular({"encaje": nota})) is esperado


@pytest.mark.parametrize(
    ("texto", "user_ids", "ambiguos", "sin_resolver"),
    [
        pytest.param("aviso a @{Marta Sanz}", [2], [], [], id="simple"),
        # Elegir la primera notificaría a la persona equivocada.
        pytest.param("@Ana ¿lo miras?", [], ["Ana"], [], id="ambiguo"),
        pytest.param("Gracias @marta. Mañana lo vemos", [2], [], [], id="punto-final"),
        pytest.param("@{MARTA SÁNZ}", [2], [], [], id="tildes-y-mayusculas"),
        # «AnaRuiz» no es «Ana Ruiz»: resolverlo sería adivinar.
        pytest.param("@AnaRuiz", [], [], ["AnaRuiz"], id="sin-el-espacio"),
        pytest.param("@{Luis Gomez}", [], [], ["Luis Gomez"], id="de-fuera"),
        pytest.param("@{Ana Ruiz} y otra vez @{Ana Ruiz}", [1], [], [], id="repetida"),
    ],
)
def test_resolver_menciones(
    texto: str, user_ids: list[int], ambiguos: list[str], sin_resolver: list[str]
) -> None:
    miembros: list[dict[str, Any]] = [
        {"id": 1, "display_name": "Ana Ruiz"},
        {"id": 2, "display_name": "Marta Sanz"},
        {"id": 3, "display_name": "Ana Prieto"},
    ]
    resultado = resolver(texto, miembros)
    assert resultado.user_ids == user_ids
    assert resultado.ambiguos == ambiguos
    assert resultado.sin_resolver == sin_resolver


def _persona(nombre: str) -> tuple[int, int]:
    """``(user_id, organization_id)`` con su organización personal."""
    return crear_usuario_con_organizacion(f"{nombre}@example.test")


def _oportunidad(user_id: int, organization_id: int, licitacion_id: str, **campos: Any) -> int:
    """Siembra el expediente y abre su oportunidad. ``campos`` son del expediente."""
    sembrar_licitacion(licitacion_id, **{"titulo": f"Servicio {licitacion_id}", **campos})
    fila, _creada = PursuitRepository().create(
        organization_id=organization_id,
        licitacion_id=licitacion_id,
        responsible_user_id=user_id,
        actor_user_id=user_id,
    )
    return int(fila["id"])


def _adjunto(pursuit_id: int, organization_id: int, user_id: int, size_bytes: int = 1024) -> Any:
    return PursuitAttachmentsRepository().create(
        pursuit_id=pursuit_id,
        organization_id=organization_id,
        blob_key=f"org/{organization_id}/{pursuit_id}/a",
        filename="propuesta.pdf",
        content_type="application/pdf",
        size_bytes=size_bytes,
        sha256="a" * 64,
        uploaded_by_user_id=user_id,
    )


def test_un_fallo_de_mencion_no_tumba_el_comentario(tmp_db: object) -> None:
    """La cuenta mencionada ya no existe: se pierde el aviso, no el comentario."""
    user_id, org_id = _persona("menciones")
    pursuit_id = _oportunidad(user_id, org_id, "C6-MENCION")
    repo = PursuitCommentRepository()
    comentario, _ = repo.create(
        organization_id=org_id, pursuit_id=pursuit_id, author_user_id=user_id, body="Ojo"
    )

    assert repo.guardar_menciones(int(comentario["id"]), [user_id + 999]) == 0

    filas, _total = repo.list_for_pursuit(org_id, pursuit_id)
    assert [f["body"] for f in filas] == ["Ojo"]


def test_una_baja_negativa_no_se_esconde() -> None:
    """Ofertar por encima del presupuesto es raro pero real."""
    assert baja_propia_pct(100_000, 110_000) == -10.0


@pytest.mark.parametrize(
    ("referencias", "mercado", "delta"),
    [
        ({("cpv4", "7222"): {"baja_media_pct": 15.0, "contratos": 40}}, 15.0, 5.0),
        # Restar contra un hueco daría un número que parece comparación.
        ({}, None, None),
    ],
    ids=["con-referencia", "sin-referencia"],
)
def test_el_delta_compara_contra_el_mercado(
    referencias: dict[Any, Any], mercado: float | None, delta: float | None
) -> None:
    oferta: Any = {
        "cpv": "72220000",
        "organo_contratacion": "",
        "presupuesto": 100.0,
        "offer_price_eur": 80.0,
    }
    [segmento] = agrupar([oferta], referencias)
    assert segmento.baja_mercado_pct == mercado
    assert segmento.delta_pct == delta


def test_la_oferta_al_expediente_entero_exige_base_sin_iva(tmp_db: object) -> None:
    """Mezclar bases devolvería una baja del 21 % que es el IVA (C1.1).

    La oferta a un lote la fija ``tests/test_baja_por_lote.py``.
    """
    user_id, org_id = _persona("mi-baja")
    for licitacion_id, tipo in (("C6-SIN-IVA", "sin_iva"), ("C6-CON-IVA", "con_iva")):
        _oportunidad(
            user_id,
            org_id,
            licitacion_id,
            importe=121_000.0,
            importe_base_sin_iva=100_000.0,
            importe_tipo=tipo,
        )
    with connect() as conn:
        conn.execute("UPDATE pursuits SET offer_price_eur = 80000")

    ofertas = PursuitRepository().ofertas_presentadas(org_id)
    assert [(o["licitacion_id"], o["presupuesto"]) for o in ofertas] == [("C6-SIN-IVA", 100_000.0)]


def test_la_accion_derivada_no_toca_la_version_ni_el_ledger(tmp_db: object) -> None:
    """Si lo hiciera, cerrar una tarea daría conflicto de concurrencia."""
    user_id, org_id = _persona("derivada")
    pursuit_id = _oportunidad(user_id, org_id, "C6-DERIVADA")

    def leer() -> tuple[Any, ...]:
        with connect() as conn:
            fila = conn.execute(
                "SELECT next_action, next_action_due, version, updated_by_user_id, "
                "(SELECT COUNT(*) FROM pursuit_events e WHERE e.pursuit_id = p.id) "
                "FROM pursuits p WHERE id = %s",
                (pursuit_id,),
            ).fetchone()
        return tuple(fila)

    antes = leer()
    PursuitTasksRepository().create(
        pursuit_id=pursuit_id, organization_id=org_id, titulo="Pedir el aval", vence="2027-01-10"
    )

    assert leer() == ("Pedir el aval", "2027-01-10", *antes[2:])


def _escribir_accion(user_id: int, pursuit_id: int, accion: str, vence: str | None = None) -> None:
    """La próxima acción escrita a mano, como la guarda la consola."""
    cambio = PursuitUpdate.model_validate({"next_action": accion, "next_action_due": vence})
    update_pursuit(user_id, pursuit_id, cambio)


def _con_accion_manual(nombre: str, accion: str, vence: str | None) -> tuple[int, int, int]:
    """``(user_id, organization_id, pursuit_id)`` con la próxima acción escrita a mano."""
    user_id, org_id = _persona(nombre)
    pursuit_id = _oportunidad(user_id, org_id, f"C6-{nombre}")
    _escribir_accion(user_id, pursuit_id, accion, vence)
    return user_id, org_id, pursuit_id


def _proxima(org_id: int, pursuit_id: int) -> tuple[str | None, str | None]:
    fila = PursuitRepository().get(org_id, pursuit_id)
    assert fila is not None
    return fila["next_action"], fila["next_action_due"]


@pytest.mark.parametrize("con_oportunidad", [True, False])
def test_cada_escritura_de_tareas_deja_al_dia_la_proxima_accion(
    tmp_db: object, con_oportunidad: bool
) -> None:
    """Va dentro del repositorio: quien escriba una tarea no puede olvidarse de derivar."""
    user_id, org_id = _persona("al-dia")
    pursuit_id = _oportunidad(user_id, org_id, "C6-AL-DIA")
    repo = PursuitTasksRepository()
    en: Any = {"pursuit_id": pursuit_id} if con_oportunidad else {}

    def crear(titulo: str, vence: str) -> int:
        tarea = repo.create(
            pursuit_id=pursuit_id, organization_id=org_id, titulo=titulo, vence=vence
        )
        assert tarea is not None
        return tarea["id"]

    aval, precio = crear("Pedir el aval", "2027-01-10"), crear("Precio", "2027-02-01")
    assert _proxima(org_id, pursuit_id) == ("Pedir el aval", "2027-01-10")
    repo.update(org_id, aval, vence="2027-03-01", **en)
    assert _proxima(org_id, pursuit_id) == ("Precio", "2027-02-01")
    repo.update(org_id, precio, estado="hecha", **en)
    assert _proxima(org_id, pursuit_id) == ("Pedir el aval", "2027-03-01")
    repo.delete(org_id, aval, **en)
    # Sin tarea abierta se vacía, en vez de quedarse en la última.
    assert _proxima(org_id, pursuit_id) == (None, None)


def test_sin_cambios_en_la_tarea_no_se_borra_la_accion_manual(tmp_db: object) -> None:
    user_id, org_id = _persona("sin-cambios")
    pursuit_id = _oportunidad(user_id, org_id, "C6-SIN-CAMBIOS")
    tarea = create_task(user_id, pursuit_id, titulo="Pedir el aval")
    update_task(user_id, pursuit_id, tarea["id"], estado="hecha")
    _escribir_accion(user_id, pursuit_id, "Llamar al órgano")

    update_task(user_id, pursuit_id, tarea["id"])

    assert _proxima(org_id, pursuit_id) == ("Llamar al órgano", None)


def test_si_no_se_puede_derivar_no_se_guarda_la_tarea(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una tarea guardada con la acción vieja es justo el desfase que se evita."""
    user_id, org_id = _persona("todo-o-nada")
    pursuit_id = _oportunidad(user_id, org_id, "C6-TODO-O-NADA")
    ejecutar = _PgConnAdapter.execute

    def execute(self: _PgConnAdapter, sql: str, params: Any = None) -> _PgConnAdapter:
        if sql.startswith("UPDATE pursuits SET next_action"):
            raise RuntimeError("BD caída")
        return ejecutar(self, sql, params)

    monkeypatch.setattr(_PgConnAdapter, "execute", execute)
    with pytest.raises(RuntimeError, match="BD caída"):
        create_task(user_id, pursuit_id, titulo="Pedir el aval")

    assert _tareas(org_id, pursuit_id) == []


def _a_la_vez(
    monkeypatch: pytest.MonkeyPatch,
    marca: str,
    primera: Callable[[], object],
    segunda: Callable[[], object],
) -> list[Exception]:
    """Para a ``primera`` justo antes del SQL que empieza por ``marca`` y suelta a ``segunda``.

    ``segunda`` acaba o se queda esperando el cerrojo de la otra. Devuelve sus errores.
    """
    fallos: list[Exception] = []

    def suelta() -> None:
        try:
            segunda()
        except Exception as exc:
            fallos.append(exc)

    hilo = threading.Thread(target=suelta, daemon=True)
    ejecutar = _PgConnAdapter.execute

    def execute(self: _PgConnAdapter, sql: str, params: Any = None) -> _PgConnAdapter:
        es_la_primera = threading.current_thread() is threading.main_thread()
        if es_la_primera and hilo.ident is None and sql.startswith(marca):
            hilo.start()
            esperar_a(hilo)
        return ejecutar(self, sql, params)

    monkeypatch.setattr(_PgConnAdapter, "execute", execute)
    primera()
    hilo.join(20)
    assert hilo.ident is not None and not hilo.is_alive()
    return fallos


def test_dos_cierres_a_la_vez_no_dejan_una_tarea_hecha_como_proxima(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La siguiente tarea nueva la habría tomado por escrita a mano y la habría resucitado."""
    user_id, org_id = _persona("dos-cierres")
    pursuit_id = _oportunidad(user_id, org_id, "C6-DOS-CIERRES")
    ids = [create_task(user_id, pursuit_id, titulo=t)["id"] for t in ("Aval", "Precio")]

    fallos = _a_la_vez(
        monkeypatch,
        "UPDATE pursuits SET next_action",
        lambda: update_task(user_id, pursuit_id, ids[0], estado="hecha"),
        lambda: update_task(user_id, pursuit_id, ids[1], estado="hecha"),
    )

    assert fallos == []
    assert _proxima(org_id, pursuit_id) == (None, None)
    create_task(user_id, pursuit_id, titulo="Presentar")
    assert [t[0] for t in _tareas(org_id, pursuit_id) if t[3] == "pendiente"] == ["Presentar"]


def test_la_accion_escrita_mientras_se_crea_la_primera_tarea_no_se_pierde_en_silencio(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin nada escrito aún, la oportunidad se bloquea igual: quien escribe se entera."""
    user_id, org_id = _persona("cruce")
    pursuit_id = _oportunidad(user_id, org_id, "C6-CRUCE")

    fallos = _a_la_vez(
        monkeypatch,
        "INSERT INTO pursuit_tasks",
        lambda: create_task(user_id, pursuit_id, titulo="Pedir el aval"),
        lambda: _escribir_accion(user_id, pursuit_id, "Llamar al órgano"),
    )

    assert [type(f) for f in fallos] == [PursuitConflictError]
    assert _proxima(org_id, pursuit_id) == ("Pedir el aval", None)


def _tareas(org_id: int, pursuit_id: int) -> list[tuple[Any, ...]]:
    return [
        (t["titulo"], t["vence"], t["responsable_user_id"], t["estado"])
        for t in PursuitTasksRepository().list_by_pursuit(org_id, pursuit_id)
    ]


def test_la_accion_escrita_a_mano_pasa_a_tarea_con_la_primera(tmp_db: object) -> None:
    """La derivación la pisaba: el equipo perdía lo que había apuntado, sin aviso."""
    user_id, org_id, pursuit_id = _con_accion_manual("adopta", "Llamar al órgano", "2027-01-10")

    create_task(user_id, pursuit_id, titulo="Pedir el aval", vence="2027-02-01")
    # Con una tarea abierta la acción ya es derivada: la segunda no vuelve a crearla.
    create_task(user_id, pursuit_id, titulo="Precio")

    assert _tareas(org_id, pursuit_id) == [
        ("Llamar al órgano", "2027-01-10", user_id, "pendiente"),
        ("Pedir el aval", "2027-02-01", None, "pendiente"),
        ("Precio", None, None, "pendiente"),
    ]
    fila = PursuitRepository().get(org_id, pursuit_id)
    assert fila is not None
    assert (fila["next_action"], fila["next_action_due"]) == ("Llamar al órgano", "2027-01-10")


@pytest.mark.parametrize(
    ("vence", "esperado"), [(None, "2027-01-10"), ("2027-03-03", "2027-03-03")]
)
def test_la_misma_accion_como_tarea_no_se_duplica(
    tmp_db: object, vence: str | None, esperado: str
) -> None:
    user_id, org_id, pursuit_id = _con_accion_manual("misma", "Llamar al órgano", "2027-01-10")

    create_task(user_id, pursuit_id, titulo=" llamar al órgano ", vence=vence)

    assert [t[1] for t in _tareas(org_id, pursuit_id)] == [esperado]


def test_la_fecha_escrita_sin_texto_la_hereda_la_primera_tarea(tmp_db: object) -> None:
    user_id, org_id, pursuit_id = _con_accion_manual("solo-fecha", "", "2027-01-10")

    create_task(user_id, pursuit_id, titulo="Pedir el aval")

    assert _proxima(org_id, pursuit_id) == ("Pedir el aval", "2027-01-10")


@pytest.mark.parametrize("dto", [PursuitTaskCreate, PursuitTaskPatch])
def test_el_titulo_de_una_tarea_se_guarda_sin_espacios_sobrantes(
    dto: type[PursuitTaskCreate | PursuitTaskPatch],
) -> None:
    """La próxima acción sale de él, y el PATCH de la oportunidad compara sin espacios."""
    assert dto(titulo=" Pedir el aval ").titulo == "Pedir el aval"
    with pytest.raises(ValidationError):
        dto(titulo="   ")


@pytest.mark.parametrize("repetida", [False, True])
def test_una_tarea_cerrada_solo_vuelve_si_alguien_la_escribe_otra_vez(
    tmp_db: object, repetida: bool
) -> None:
    user_id, org_id = _persona("cierre")
    pursuit_id = _oportunidad(user_id, org_id, "C6-CIERRE")
    tarea = create_task(user_id, pursuit_id, titulo="Llamar al órgano")
    update_task(user_id, pursuit_id, tarea["id"], estado="hecha")
    if repetida:
        _escribir_accion(user_id, pursuit_id, "Llamar al órgano")

    create_task(user_id, pursuit_id, titulo="Precio")

    abiertas = {t[0] for t in _tareas(org_id, pursuit_id) if t[3] == "pendiente"}
    assert abiertas == ({"Precio", "Llamar al órgano"} if repetida else {"Precio"})


@pytest.mark.parametrize("cambio", ["reabrir", "borrar"])
def test_tocar_una_tarea_cerrada_conserva_la_accion_manual(tmp_db: object, cambio: str) -> None:
    user_id, org_id = _persona("cerrada")
    pursuit_id = _oportunidad(user_id, org_id, "C6-CERRADA")
    tarea = create_task(user_id, pursuit_id, titulo="Pedir el aval")
    update_task(user_id, pursuit_id, tarea["id"], estado="hecha")
    _escribir_accion(user_id, pursuit_id, "Llamar al órgano")

    if cambio == "reabrir":
        update_task(user_id, pursuit_id, tarea["id"], estado="pendiente")
    else:
        delete_task(user_id, pursuit_id, tarea["id"])

    assert ("Llamar al órgano", None, user_id, "pendiente") in _tareas(org_id, pursuit_id)


def test_la_accion_de_un_responsable_que_se_fue_queda_sin_asignar(tmp_db: object) -> None:
    user_id, org_id, pursuit_id = _con_accion_manual("baja", "Llamar al órgano", None)
    with connect() as conn:
        conn.execute(
            "UPDATE organization_memberships SET status = 'revoked' WHERE user_id = %s", (user_id,)
        )

    PursuitTasksRepository().create(
        pursuit_id=pursuit_id, organization_id=org_id, titulo="Pedir el aval"
    )

    assert _tareas(org_id, pursuit_id)[0] == ("Llamar al órgano", None, None, "pendiente")


def test_la_agenda_ordena_los_sin_fecha_al_final(tmp_db: object) -> None:
    user_id, org_id = _persona("agenda")
    pursuit_id = _oportunidad(user_id, org_id, "C6-AGENDA")
    repo = PursuitTasksRepository()
    for titulo, vence in (("sin", None), ("tarde", "2027-02-01"), ("pronto", "2027-01-01")):
        repo.create(pursuit_id=pursuit_id, organization_id=org_id, titulo=titulo, vence=vence)

    assert [t["titulo"] for t in repo.agenda(org_id)] == ["pronto", "tarde", "sin"]


def test_nada_se_crea_en_la_oportunidad_de_otra_organizacion(tmp_db: object) -> None:
    """La pertenencia va en el INSERT: un SELECT previo dejaría una ventana."""
    ana, org_a = _persona("crear-a")
    bea, org_b = _persona("crear-b")
    pursuit_a = _oportunidad(ana, org_a, "C6-CREAR")
    tareas, ficheros = PursuitTasksRepository(), PursuitAttachmentsRepository()

    assert tareas.create(pursuit_id=pursuit_a, organization_id=org_b, titulo="Intrusa") is None
    assert _adjunto(pursuit_a, org_b, bea) is None
    for org in (org_a, org_b):
        assert tareas.list_by_pursuit(org, pursuit_a) == []
        assert ficheros.list_for_pursuit(pursuit_a, organization_id=org) == []


def test_otra_organizacion_no_lee_ni_cambia_un_adjunto(tmp_db: object) -> None:
    ana, org_a = _persona("adjuntos-a")
    bea, org_b = _persona("adjuntos-b")
    pursuit_a = _oportunidad(ana, org_a, "C6-ADJ-LEER")
    adjunto = _adjunto(pursuit_a, org_a, ana)
    repo = PursuitAttachmentsRepository()

    assert repo.get(adjunto["id"], organization_id=org_b) is None
    assert repo.list_for_pursuit(pursuit_a, organization_id=org_b) == []
    assert repo.set_indexable(adjunto["id"], organization_id=org_b, indexable=True) is None
    assert repo.delete(adjunto["id"], organization_id=org_b, actor_user_id=bea) is None

    assert repo.get(adjunto["id"], organization_id=org_a) == adjunto


def test_borrar_una_cuenta_no_borra_su_tarea(tmp_db: object) -> None:
    """Se suelta el nombre; el trabajo del equipo y el de los demás, no."""
    ana, org_id = _persona("tarea-ana")
    bea, _ = _persona("tarea-bea")
    pursuit_id = _oportunidad(ana, org_id, "C6-BAJA")
    repo = PursuitTasksRepository()
    for titulo, responsable in (("de Ana", ana), ("de Bea", bea)):
        repo.create(
            pursuit_id=pursuit_id,
            organization_id=org_id,
            titulo=titulo,
            responsable_user_id=responsable,
        )

    repo.anonymize_user_references(ana)

    tareas = repo.list_by_pursuit(org_id, pursuit_id)
    assert {t["titulo"]: t["responsable_user_id"] for t in tareas} == {
        "de Ana": None,
        "de Bea": bea,
    }


def test_cada_persona_escribe_solo_su_nota(tmp_db: object) -> None:
    """Dos personas del equipo siguen el mismo expediente, una compartiéndolo."""
    ana, org_id = _persona("nota-ana")
    bea, _ = _persona("nota-bea")
    sin_favorito, _ = _persona("nota-sin")
    sembrar_licitacion("C6-NOTA", "Servicio")
    repo = WatchlistRepository()
    repo.add_item(ana, "C6-NOTA", org_id, "organization")
    repo.add_item(bea, "C6-NOTA", org_id)

    assert repo.set_nota(ana, "C6-NOTA", "de Ana") is True
    assert repo.set_nota(bea, "C6-NOTA", "de Bea") is True
    assert repo.set_nota(sin_favorito, "C6-NOTA", "intrusa") is False

    with connect() as conn:
        filas = conn.execute("SELECT user_id, nota FROM watchlist_items").fetchall()
    assert {int(f[0]): f[1] for f in filas} == {ana: "de Ana", bea: "de Bea"}


def test_la_advertencia_de_borrado_cuenta_lo_que_se_lleva(tmp_db: object) -> None:
    """Un recuento que falla sale como ``-1`` sin lanzar: aquí se vería."""
    user_id, org_id = _persona("advertencia")
    pursuit_id = _oportunidad(user_id, org_id, "C6-ADVERTENCIA")
    PursuitCommentRepository().create(
        organization_id=org_id, pursuit_id=pursuit_id, author_user_id=user_id, body="Ojo"
    )
    _adjunto(pursuit_id, org_id, user_id)

    assert OrganizationRepository().contar_dato_corporativo(org_id) == {
        "oportunidades": 1,
        "comentarios": 1,
        "miembros": 1,
        "adjuntos": 1,
        "documentos": 0,
    }


def test_el_csv_declara_organizacion_y_fecha_y_no_ejecuta_formulas(tmp_db: object) -> None:
    """El origen va en columnas: una línea antes de las cabeceras rompe a pandas y a Excel."""
    from services.exports import render_pursuits_export

    user_id, org_id = _persona("export")
    _oportunidad(user_id, org_id, "C6-EXPORT", titulo="=1+1")

    contenido, _tipo, total = render_pursuits_export(user_id, formato="csv")

    [fila] = csv.DictReader(io.StringIO(contenido.decode("utf-8-sig")), delimiter=";")
    assert total == 1
    assert fila["licitacion_id"] == "C6-EXPORT"
    assert fila["tender_title"] == "'=1+1"
    assert fila["organizacion_id"] == str(org_id)
    exportado = datetime.fromisoformat(fila["exportado_en"])
    assert abs((datetime.now(UTC) - exportado).total_seconds()) < 600


@pytest.mark.parametrize("peligroso", ["=1+1", "+1+1", "-1+1", "@SUM(A1)", "\t=cmd|' /C calc'!A0"])
def test_una_formula_en_el_motivo_de_la_decision_no_se_ejecuta(peligroso: str) -> None:
    from shared.export_safety import sanitize_spreadsheet_record

    limpio = sanitize_spreadsheet_record({"decision_reason": peligroso})
    assert not str(limpio["decision_reason"]).lstrip().startswith(("=", "+", "-", "@"))


@pytest.mark.parametrize("prefijo", ["\uff1d", "\uff0b", "\uff0d", "\uff20"])
def test_un_prefijo_de_formula_de_ancho_completo_tampoco(prefijo: str) -> None:
    """Cuentan igual que ``= + - @``."""
    from shared.export_safety import sanitize_spreadsheet_value

    assert sanitize_spreadsheet_value(f"{prefijo}1+1") == f"'{prefijo}1+1"


@pytest.fixture(scope="module")
def rutas() -> list[str]:
    from api.app import app
    from api.rutas import rutas_planas

    return [r.plantilla for r in rutas_planas(app.routes)]


@pytest.mark.parametrize(
    "estatica",
    [
        "mi-baja",
        "tasks/agenda",
        "adjuntos/{attachment_id}",
        "adjuntos/{attachment_id}/enlace",
        "adjuntos/{attachment_id}/descargar",
        "adjuntos/{attachment_id}/indexable",
        "adjuntos/{attachment_id}/revision",
    ],
)
def test_la_estatica_va_antes_que_la_parametrica(rutas: list[str], estatica: str) -> None:
    """Declarada después, `/pursuits/mi-baja` entraría por el detalle con
    `pursuit_id="mi-baja"` y devolvería un 422 que no dice nada."""
    ruta = f"/api/v1/pursuits/{estatica}"
    assert ruta in rutas
    assert rutas.index(ruta) < rutas.index("/api/v1/pursuits/{pursuit_id}")


def test_la_nota_admite_identificadores_con_barras(rutas: list[str]) -> None:
    assert "/api/v1/watchlist/items/{id_externo:path}/nota" in rutas


class TestAdjuntosPropios:
    @pytest.mark.parametrize(
        ("filename", "content_type"),
        [
            ("a.exe", "application/x-msdownload"),
            ("a.svg", "image/svg+xml"),  # SVG es XML con scripts.
            ("a.html", "text/html"),
            # Confiar solo en el `Content-Type` es confiar en quien sube el fichero.
            ("propuesta.exe", "application/pdf"),
        ],
    )
    def test_rechaza_lo_que_no_esta_en_la_lista_blanca(
        self, filename: str, content_type: str
    ) -> None:
        with pytest.raises(adjuntos.AttachmentTypeRejected):
            adjuntos.validar(filename=filename, content_type=content_type, size_bytes=10)

    @pytest.mark.parametrize(
        ("filename", "content_type", "normalizado"),
        [
            ("propuesta.pdf", "application/pdf", "application/pdf"),
            ("notas.txt", "text/plain; charset=utf-8", "text/plain"),
        ],
    )
    def test_acepta_y_normaliza_el_tipo(
        self, filename: str, content_type: str, normalizado: str
    ) -> None:
        validado = adjuntos.validar(filename=filename, content_type=content_type, size_bytes=10)
        assert validado == (filename, normalizado)

    @pytest.mark.parametrize(
        ("size_bytes", "error"),
        [(adjuntos.MAX_BYTES + 1, adjuntos.AttachmentTooLarge), (0, adjuntos.AttachmentError)],
        ids=["pasa-del-tope", "vacio"],
    )
    def test_el_tamano_tiene_limites(self, size_bytes: int, error: type[Exception]) -> None:
        with pytest.raises(error):
            adjuntos.validar(
                filename="a.pdf", content_type="application/pdf", size_bytes=size_bytes
            )

    def test_el_tope_tambien_vive_en_la_base(self, tmp_db: object) -> None:
        """Una ruta nueva que olvide validar choca contra el CHECK de v127."""
        user_id, org_id = _persona("tope")
        pursuit_id = _oportunidad(user_id, org_id, "C6-TOPE")

        with pytest.raises(CheckViolation):
            _adjunto(pursuit_id, org_id, user_id, adjuntos.MAX_BYTES + 1)
        assert _adjunto(pursuit_id, org_id, user_id, adjuntos.MAX_BYTES) is not None

    @pytest.mark.parametrize(
        ("entrada", "esperado"),
        [
            ("../../etc/passwd", "passwd"),
            ("C:\\Users\\yo\\propuesta.pdf", "propuesta.pdf"),
            ("informe final.pdf", "informe final.pdf"),
            ("licitación (2).pdf", "licitación (2).pdf"),
            ('mal"nombre.pdf', "mal_nombre.pdf"),
            ("", "adjunto"),
        ],
    )
    def test_el_nombre_se_sanea(self, entrada: str, esperado: str) -> None:
        """Viaja en `Content-Disposition`: no puede llevar rutas ni comillas."""
        assert adjuntos.sanear_nombre(entrada) == esperado

    def test_la_clave_lleva_la_organizacion_y_la_huella(self) -> None:
        """El prefijo por organización es lo que permite una supresión sin BD."""
        clave = adjuntos.blob_key(organization_id=7, pursuit_id=42, sha256="a" * 64)
        assert clave.endswith("/7/42/" + "a" * 64)

    def test_los_adjuntos_no_comparten_prefijo_con_los_pliegos(self) -> None:
        """Un pliego lo purga la retención a los 24 meses; una propuesta no."""
        from shared.object_store import blob_prefix

        assert adjuntos.attachments_prefix() != blob_prefix()

    @pytest.mark.parametrize(
        ("adjunto", "ttl", "estirar", "valido"),
        [
            pytest.param(99, 600, 0, True, id="vigente"),
            pytest.param(99, -1, 0, False, id="caducado"),
            # La caducidad va dentro de lo firmado; suelta, se editaría en la URL.
            pytest.param(99, 600, 86400, False, id="caducidad-estirada"),
            pytest.param(100, 600, 0, False, id="de-otro-adjunto"),
        ],
    )
    def test_la_firma_del_enlace(self, adjunto: int, ttl: int, estirar: int, valido: bool) -> None:
        query = parse_qs(urlsplit(adjuntos.firmar_descarga(99, ttl=ttl).path).query)
        exp = int(query["exp"][0]) + estirar
        assert adjuntos.verificar_descarga(adjunto, exp=exp, token=query["t"][0]) is valido

    def test_la_descarga_sigue_exigiendo_sesion(self) -> None:
        """La firma acota qué y hasta cuándo; un enlace reenviado no abre nada solo."""
        from fastapi.testclient import TestClient

        from api.app import app

        assert TestClient(app).get(adjuntos.firmar_descarga(99).path).status_code == 401

    @pytest.mark.parametrize(
        "modulo", ["scheduler.jobs.documentos_embeddings", "services.embeddings"]
    )
    def test_el_corpus_publico_no_mira_la_tabla(self, modulo: str) -> None:
        """Un adjunto se indexa con permiso por fichero y en su almacén (ADR-040)."""
        assert "pursuit_attachments" not in inspect.getsource(import_module(modulo))
