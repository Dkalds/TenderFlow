"""Borrado lógico en las tres hijas de la oportunidad (v131).

Se rompe por omisión, no por error: basta con que **una** lectura se olvide del
`deleted_at IS NULL` para que el usuario vea reaparecer lo que borró. Por eso hay
dos capas: la funcional, tabla por tabla, y un barrido **estructural** del SQL de
los tres repositorios, que atrapa la lectura que alguien añada dentro de seis meses.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect_read
from db.repositories.pursuit_attachments import (
    PursuitAttachmentExists,
    PursuitAttachmentsRepository,
)
from db.repositories.pursuit_comments import PursuitCommentRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from services import pursuit_attachments as svc
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.usuarios import crear_usuario_con_organizacion

_REPO_ROOT = Path(__file__).resolve().parents[1]

#: Lecturas que **deben** ver las filas borradas, con su motivo. Igual que las
#: exclusiones de RLS: añadir una entrada aquí es una decisión que hay que poder
#: explicar, no un atajo para callar el test.
_LECTURAS_QUE_VEN_LO_BORRADO: dict[str, str] = {
    "export_for_user": (
        "derecho de acceso RGPD: un comentario borrado lógicamente SIGUE en la "
        "base, así que omitirlo del export sería negar dato que se conserva"
    ),
    "anonymize_author": "desvincular la autoría alcanza también a lo borrado",
    "anonymize_user_references": "igual que anonymize_author, en tareas",
    "keys_de_organizacion": (
        "purga de la organización: los objetos del almacén de un adjunto "
        "borrado siguen existiendo y hay que enumerarlos para borrarlos"
    ),
    "copias_de": (
        "derecho de supresión: retirar la copia de un currículo conserva su "
        "binario, así que al borrar la cuenta hay que encontrarla también"
    ),
    "borrar_del_todo": "borra la fila esté viva o retirada, por lo mismo que copias_de",
    "_ocupacion": (
        "el adjunto borrado sigue ocupando bytes en el bucket hasta que exista "
        "el barrido de huérfanos; contarlo como libre mentiría sobre el coste"
    ),
    "_by_idempotency_key": (
        "idempotencia: reenviar la misma clave tiene que devolver la MISMA "
        "respuesta, aunque el comentario se borrara después. Filtrar aquí haría "
        "que el reintento chocara con el índice único y devolviera un error "
        "donde antes devolvía el original"
    ),
}

#: Las altas no filtran por `deleted_at`: no hay fila todavía. Se detectan por la
#: forma del SQL y no por el nombre del método, que en otro repositorio podría ser otro.
_ES_ALTA = "INSERT INTO"


@pytest.fixture
def oportunidad(tmp_db: object) -> tuple[int, int, int]:
    """``(user_id, organization_id, pursuit_id)``."""
    user_id, org_id = crear_usuario_con_organizacion("borrado@example.test")
    sembrar_licitacion("LIC-BORRADO", "Expediente")
    pursuit_id = insertar(
        "pursuits",
        licitacion_id="LIC-BORRADO",
        organization_id=org_id,
        responsible_user_id=user_id,
        **dict.fromkeys(("identified_at", "created_at", "updated_at"), "2026-09-01T00:00:00+00:00"),
    )
    return user_id, org_id, pursuit_id


def _columnas(consulta: str, id_: object) -> Any:
    with connect_read() as c:
        return c.execute(consulta, (id_,)).fetchone()


def test_el_comentario_borrado_desaparece_del_hilo_pero_no_de_la_base(
    oportunidad: tuple[int, int, int],
) -> None:
    user_id, org_id, pursuit_id = oportunidad
    repo = PursuitCommentRepository()
    alta: Any = {"organization_id": org_id, "pursuit_id": pursuit_id, "author_user_id": user_id}
    comentario, creado = repo.create(**alta, body="Ojo al plazo")
    vivo, _ = repo.create(**alta, body="dos")
    assert creado
    comentario_id = int(comentario["id"])

    assert repo.delete(org_id, pursuit_id, comentario_id) is True
    # Un segundo 204 diría que se borró algo que ya no existía.
    assert repo.delete(org_id, pursuit_id, comentario_id) is False

    items, total = repo.list_for_pursuit(org_id, pursuit_id)
    assert ([i["id"] for i in items], total) == ([vivo["id"]], 1)
    assert repo.get(org_id, pursuit_id, comentario_id) is None
    # La pestaña pinta `comments_count`, una subconsulta de otro repositorio.
    ficha = PursuitRepository().get(org_id, pursuit_id)
    assert ficha is not None and int(ficha["comments_count"]) == 1

    # La fila sigue, y `pursuit_events` no habla de un comentario inexistente.
    fila = _columnas("SELECT body, deleted_at FROM pursuit_comments WHERE id = %s", comentario_id)
    assert fila is not None and fila[0] == "Ojo al plazo" and fila[1] is not None


def test_la_tarea_borrada_sale_de_todas_sus_lecturas_y_editarla_no_la_resucita(
    oportunidad: tuple[int, int, int],
) -> None:
    _, org_id, pursuit_id = oportunidad
    repo = PursuitTasksRepository()
    tarea = repo.create(
        pursuit_id=pursuit_id, organization_id=org_id, titulo="Pedir el aval", vence="2026-10-01"
    )
    assert tarea is not None
    task_id = int(tarea["id"])

    assert repo.delete(org_id, task_id) is True

    assert repo.get(org_id, task_id) is None
    assert repo.list_by_pursuit(org_id, pursuit_id) == []
    assert repo.agenda(org_id) == []
    ficha = PursuitRepository().get(org_id, pursuit_id)
    assert ficha is not None and (ficha["next_action"], ficha["next_action_due"]) == (None, None)
    # Y el despachador no puede avisar de una tarea que ya nadie ve.
    assert list(repo.vencen_en(fecha="2026-10-01")) == []

    assert repo.update(org_id, task_id, titulo="Resucitada") is None
    fila = _columnas("SELECT titulo FROM pursuit_tasks WHERE id = %s", task_id)
    assert fila is not None and fila[0] == "Pedir el aval"


_CLAVE = "org/1/pliego-aaa"


def _adjuntar(oportunidad: tuple[int, int, int]) -> int:
    user_id, org_id, pursuit_id = oportunidad
    fila = PursuitAttachmentsRepository().create(
        pursuit_id=pursuit_id,
        organization_id=org_id,
        blob_key=_CLAVE,
        filename="pliego.pdf",
        content_type="application/pdf",
        size_bytes=1024,
        sha256="a" * 64,
        uploaded_by_user_id=user_id,
    )
    assert fila is not None
    return int(fila["id"])


def test_el_adjunto_borrado_desaparece_y_volver_a_subirlo_lo_resucita(
    oportunidad: tuple[int, int, int],
) -> None:
    """`blob_key` es UNIQUE y lleva la huella del contenido.

    Sin resurrección, ese fichero exacto no se podría volver a subir **nunca** a esa
    oportunidad, con un 409 que el usuario no puede explicarse porque no ve nada.
    """
    _, org_id, pursuit_id = oportunidad
    repo = PursuitAttachmentsRepository()
    adjunto_id = _adjuntar(oportunidad)

    assert repo.delete(adjunto_id, organization_id=org_id) == _CLAVE

    assert repo.get(adjunto_id, organization_id=org_id) is None
    assert repo.list_for_pursuit(pursuit_id, organization_id=org_id) == []
    # La fila sigue, y con ella la clave del objeto que haría falta para limpiarlo.
    assert repo.keys_de_organizacion(org_id) == [_CLAVE]

    assert _adjuntar(oportunidad) == adjunto_id  # la misma fila, viva otra vez
    assert [a["id"] for a in repo.list_for_pursuit(pursuit_id, organization_id=org_id)] == [
        adjunto_id
    ]
    # La resurrección no se traga el conflicto legítimo: vivo, es un 409.
    with pytest.raises(PursuitAttachmentExists):
        _adjuntar(oportunidad)


def test_el_objeto_del_almacen_no_se_borra(oportunidad: tuple[int, int, int]) -> None:
    """Con el binario borrado, restaurar la fila daría una descarga rota."""
    user_id, org_id, _ = oportunidad
    adjunto_id = _adjuntar(oportunidad)

    with patch.object(svc, "get_object_store") as almacen:
        assert svc.borrar(user_id, adjunto_id, organization_id=org_id) is True

    almacen.assert_not_called()


def _consultas(ruta: str, tabla: str) -> list[tuple[str, str]]:
    """`(método, código)` de cada `execute(...)` que toque la tabla.

    Sobre el AST y no con una expresión regular: la mitad de las consultas nombran la
    tabla en una constante de módulo (`_SELECT`) y la otra mitad en el literal del
    `execute`. Mirar la llamada entera es lo único que ve las dos.
    """
    fuente = (_REPO_ROOT / ruta).read_text(encoding="utf-8")
    arbol = ast.parse(fuente, filename=ruta)

    # Lo que delata a la tabla: su nombre y el de las constantes cuyo texto la nombra.
    delatores = [tabla]
    for nodo in arbol.body:
        if isinstance(nodo, ast.Assign) and tabla in (
            ast.get_source_segment(fuente, nodo.value) or ""
        ):
            delatores += [d.id for d in nodo.targets if isinstance(d, ast.Name)]

    llamadas = [
        (metodo.name, ast.get_source_segment(fuente, nodo) or "")
        for metodo in ast.walk(arbol)
        if isinstance(metodo, ast.FunctionDef)
        for nodo in ast.walk(metodo)
        if isinstance(nodo, ast.Call)
        and isinstance(nodo.func, ast.Attribute)
        and nodo.func.attr == "execute"
    ]
    return [(metodo, codigo) for metodo, codigo in llamadas if any(d in codigo for d in delatores)]


@pytest.mark.parametrize("tabla", ["pursuit_comments", "pursuit_tasks", "pursuit_attachments"])
def test_toda_consulta_a_la_tabla_menciona_deleted_at(tabla: str) -> None:
    """No comprueba que el filtro sea *correcto*, sino que la consulta se lo haya planteado."""
    ruta = f"db/repositories/{tabla}.py"
    consultas = _consultas(ruta, tabla)
    culpables = [
        f"{metodo}: {codigo[:110]}"
        for metodo, codigo in consultas
        if "deleted_at" not in codigo
        and _ES_ALTA not in codigo
        and metodo not in _LECTURAS_QUE_VEN_LO_BORRADO
    ]

    assert consultas
    assert not culpables, (
        f"Consulta(s) a `{tabla}` sin `deleted_at` en {ruta}. Desde v131 el "
        "borrado es lógico: una lectura sin el filtro le enseña al usuario lo "
        "que borró. Si esta lectura debe ver lo borrado, declarala en "
        f"_LECTURAS_QUE_VEN_LO_BORRADO con su motivo. Encontradas: {culpables}"
    )
