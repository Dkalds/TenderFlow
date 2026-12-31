"""La cola de empresas dudosas se vacía sola, y lo que decide se puede deshacer.

Contra Postgres: al entrar, en el paso del cierre, al deshacer y al separar las
fichas que mezclaron empresas. Todos los nombres y NIF son inventados.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect, set_cursor
from db.diario_reparaciones import activar, cambios
from db.empresas import (
    add_alias,
    apply_review,
    contar_reviews,
    create_empresa,
    enqueue_review,
    list_reviews,
)
from db.repositories.competencia_esperada import adjudicaciones_propias_desde
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.puntuaciones_acta import PuntuacionesActaRepository
from scheduler import reparacion_protegida
from scheduler.reprocesos import REPROCESOS, correr, main, terminado
from services.empresas_dudosas import resolver_cola
from services.empresas_mezcladas import comprobar_lote, pendientes, separar_lote
from services.entity_resolution import resolve_unlinked_adjudicaciones
from services.pursuit_awards import identidad_fiscal
from tests.dedupe_comun import marcar
from tests.empresas_comun import OTRA_SL, SL, adjudicar, filas
from tests.usuarios import crear_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")

DNI = "12345678Z"
LUCIA = "Lucía Ejemplo Prueba"
MARCOS = "Marcos Muestra García"


def empresa_de(lic: str) -> int | None:
    [(empresa_id,)] = filas("SELECT empresa_id FROM adjudicaciones WHERE licitacion_id = %s", lic)
    return empresa_id


def decisiones() -> list[tuple[str, str]]:
    return filas("SELECT status, resolved_by FROM empresa_review_queue ORDER BY id")


def nif_canonico(empresa_id: int | None) -> str | None:
    return filas("SELECT nif_canonico FROM empresas WHERE empresa_id = %s", empresa_id)[0][0]


def test_al_entrar_dos_nif_validos_y_distintos_se_separan_sin_encolar() -> None:
    adjudicar("L1", ("Acme S.L.", SL))
    adjudicar("L2", ("ACME, SL", OTRA_SL))
    stats = resolve_unlinked_adjudicaciones()

    assert (stats.created, stats.queued_review, stats.decididas) == (2, 0, 1)
    assert empresa_de("L1") != empresa_de("L2")
    assert decisiones() == [("rejected", "auto:nif_distinto")]


def test_al_entrar_la_mascara_que_casa_se_une_y_la_que_no_se_separa() -> None:
    adjudicar("L1", (LUCIA, DNI))
    resolve_unlinked_adjudicaciones()
    adjudicar("L2", (LUCIA, "***4567**"))
    adjudicar("L3", (LUCIA, "***9999**"))
    # El mismo que L3: ya tiene ficha, no se decide dos veces.
    adjudicar("L4", (LUCIA, "***9999**"))
    resolve_unlinked_adjudicaciones()

    assert empresa_de("L2") == empresa_de("L1")
    assert empresa_de("L3") == empresa_de("L4") != empresa_de("L1")
    assert decisiones() == [
        ("accepted", "auto:nif_compatible"),
        ("rejected", "auto:nif_incompatible"),
    ]
    # La máscara no es el NIF de nadie: ni canónico ni clave para otro nombre.
    assert nif_canonico(empresa_de("L1")) == DNI
    assert nif_canonico(empresa_de("L3")) is None
    adjudicar("L5", (MARCOS, "***9999**"))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L5") not in {empresa_de("L1"), empresa_de("L3")}


def test_un_nombre_solo_parecido_se_separa_y_queda_anotado() -> None:
    adjudicar("L1", ("Suministros Informaticos del Norte SL", None))
    adjudicar("L2", ("Suministros Informatico del Norte SL", None))
    resolve_unlinked_adjudicaciones()

    assert empresa_de("L1") != empresa_de("L2")
    assert decisiones() == [("rejected", "auto:nombre_distinto")]


def test_una_mascara_ya_guardada_como_canonico_no_es_clave() -> None:
    """Las fichas de antes del 2026-12-24, hasta que se separen."""
    with connect() as c:
        c.execute(
            "INSERT INTO empresas (nombre_canonico, nif_canonico, created_at, updated_at) "
            "VALUES (%s, '***4567**', now(), now())",
            (LUCIA,),
        )
        # Y por el camino normal ya no se puede crear una así.
        assert nif_creado(c, "0") is None
        assert nif_creado(c, "***4567**") is None
    adjudicar("L1", (MARCOS, "***4567**"))
    resolve_unlinked_adjudicaciones()
    [(nombre,)] = filas(
        "SELECT nombre_canonico FROM empresas WHERE empresa_id = %s", empresa_de("L1")
    )
    assert nombre == MARCOS


def nif_creado(c: Any, nif: str) -> str | None:
    empresa_id = create_empresa(c, nombre_canonico="Relleno", nif_canonico=nif)
    return c.execute(
        "SELECT nif_canonico FROM empresas WHERE empresa_id = %s", (empresa_id,)
    ).fetchone()[0]


def encolar(nombre: str, alias: str, nif: str | None, candidata: int) -> int:
    with connect() as c:
        enqueue_review(
            c,
            nombre_original=nombre,
            alias_normalizado=alias,
            nif=nif,
            candidato_empresa_id=candidata,
            score=1.0,
        )
        return int(c.execute("SELECT max(id) FROM empresa_review_queue").fetchone()[0])


def ficha(nombre: str, alias: str, nif: str | None) -> int:
    """Una ficha tal cual, también con el NIF falso que hoy ya no se guarda."""
    with connect() as c:
        empresa_id = create_empresa(c, nombre_canonico=nombre)
        c.execute("UPDATE empresas SET nif_canonico = %s WHERE empresa_id = %s", (nif, empresa_id))
        add_alias(c, empresa_id, alias, nif_variante=nif, fuente="test")
        return empresa_id


def test_el_cierre_vacia_la_cola_y_enlaza_lo_que_esperaba() -> None:
    from scheduler.pipeline_pasos_impl import _run_empresas_dudosas_resolve

    acme = ficha("Acme SL", "ACME", SL)
    lucia = ficha(LUCIA, "LUCIA EJEMPLO PRUEBA", DNI)
    # Así quedaron en producción: la máscara se perdió al encolar.
    adjudicar("L1", (LUCIA, "***4567**"))
    adjudicar("L2", ("Lucía  Ejemplo  Prueba", None))
    adjudicar("L3", ("Acme SL", OTRA_SL))
    encolar(LUCIA, "LUCIA EJEMPLO PRUEBA", None, lucia)
    encolar("Acme SL", "ACME", OTRA_SL, acme)

    assert _run_empresas_dudosas_resolve() == "ok"
    assert list_reviews() == []
    assert empresa_de("L1") == empresa_de("L2") == lucia
    assert empresa_de("L3") not in {None, acme}
    assert nif_canonico(empresa_de("L3")) == OTRA_SL
    assert decisiones() == [("accepted", "auto:sin_nif"), ("rejected", "auto:nif_distinto")]
    assert _run_empresas_dudosas_resolve() == "skipped"


def test_apagado_la_cola_espera(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import settings
    from scheduler.pipeline_pasos_impl import _run_empresas_dudosas_resolve

    monkeypatch.setattr(settings, "EMPRESAS_DUDOSAS_AUTO", False)
    encolar("Acme SL", "ACME", OTRA_SL, ficha("Acme SL", "ACME", SL))
    assert _run_empresas_dudosas_resolve() == "skipped"
    assert len(list_reviews()) == 1


def test_sin_tiempo_no_decide_nada() -> None:
    encolar("Acme SL", "ACME", OTRA_SL, ficha("Acme SL", "ACME", SL))
    resumen = resolver_cola(presupuesto_s=0)
    assert (resumen.pendientes, resumen.separadas) == (1, 0)
    assert resumen.agotado_por_tiempo


def test_una_persona_deshace_lo_que_separo_la_regla() -> None:
    adjudicar("L1", ("Acme S.L.", SL))
    adjudicar("L2", ("ACME SL", OTRA_SL))
    resolve_unlinked_adjudicaciones()
    acme, separada = empresa_de("L1"), empresa_de("L2")
    [revision] = list_reviews(estado="automaticas")
    assert (revision["regla"], revision["status"]) == ("nif_distinto", "rejected")

    assert apply_review(revision["id"], accept=True, resolved_by="alguien") == acme
    assert empresa_de("L2") == acme
    assert nif_canonico(separada) is None
    # Decidido por una persona: ni la regla ni otra persona lo reabren.
    assert list_reviews(estado="automaticas") == []
    for quien in ("auto:nif_distinto", "otra"):
        assert apply_review(revision["id"], accept=False, resolved_by=quien) is None
    # Y la decisión vale para lo que llegue después con ese NIF.
    adjudicar("L3", ("ACME SL", OTRA_SL))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L3") == acme


def test_una_persona_deshace_lo_que_unio_la_regla() -> None:
    adjudicar("L1", (LUCIA, DNI))
    resolve_unlinked_adjudicaciones()
    adjudicar("L2", (LUCIA, "***4567**"))
    resolve_unlinked_adjudicaciones()
    lucia = empresa_de("L1")
    assert empresa_de("L2") == lucia
    [revision] = list_reviews(estado="automaticas")

    nueva = apply_review(revision["id"], accept=False, resolved_by="alguien")
    assert nueva not in {None, lucia}
    # Solo se va lo que trajo esa máscara; el contrato con el DNI se queda.
    assert (empresa_de("L1"), empresa_de("L2")) == (lucia, nueva)
    assert nif_canonico(lucia) == DNI
    # Lo siguiente con esa máscara va con la ficha separada.
    adjudicar("L3", (LUCIA, "***4567**"))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L3") == nueva


def test_confirmar_lo_que_hizo_la_regla_no_mueve_nada() -> None:
    adjudicar("L1", ("Acme S.L.", SL))
    adjudicar("L2", ("ACME SL", OTRA_SL))
    resolve_unlinked_adjudicaciones()
    antes = (empresa_de("L1"), empresa_de("L2"))
    [revision] = list_reviews(estado="automaticas")

    assert apply_review(revision["id"], accept=False, resolved_by="alguien") == antes[1]
    assert (empresa_de("L1"), empresa_de("L2")) == antes
    assert decisiones() == [("rejected", "alguien")]


def separar() -> dict[str, int]:
    """Separa todas las pendientes, comprobando el lote como hace la reparación."""
    ids = pendientes()
    with connect() as c:
        activar(c, "separar-empresas:prueba")
        resumen = separar_lote(c, ids)
        assert comprobar_lote(c, ids, cambios(c)) == []
    return resumen


def mezcla() -> int:
    """Una ficha como las de producción: tres empresas bajo la misma máscara."""
    adjudicar("L1", (LUCIA, "***4567**"))
    adjudicar("L2", ("Prueba Ejemplo Lucía", "***4567**"))
    adjudicar("L3", (MARCOS, "***4567**"))
    adjudicar("L4", ("Acme SL", None))
    empresa_id = ficha(LUCIA, "LUCIA EJEMPLO PRUEBA", "***4567**")
    with connect() as c:
        for alias in ("PRUEBA EJEMPLO LUCIA", "MARCOS MUESTRA GARCIA", "ACME", "SIN CONTRATOS YA"):
            add_alias(c, empresa_id, alias, nif_variante="***4567**", fuente="test")
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (empresa_id,))
        # Una fila por contrato en las predicciones, como las deja el scoring.
        for lic in ("L1", "L3"):
            c.execute(
                "INSERT INTO predicciones_retencion_historico "
                "(licitacion_id, empresa_id, model_version, prob_retencion, computed_at) "
                "VALUES (%s, %s, 1, 0.5, '2026-01-01')",
                (lic, empresa_id),
            )
            c.execute(
                "INSERT INTO predicciones_retencion "
                "(licitacion_id, empresa_id, prob_retencion, riesgo_cambio, computed_at) "
                "VALUES (%s, %s, 0.5, 0.5, '2026-01-01')",
                (lic, empresa_id),
            )
    return empresa_id


def test_la_cola_espera_a_que_se_separe_su_candidata() -> None:
    mezclada = mezcla()
    encolar(MARCOS, "MARCOS MUESTRA GARCIA", DNI, mezclada)

    assert resolver_cola().en_espera == 1
    assert len(list_reviews()) == 1

    separar()
    resumen = resolver_cola()
    assert (resumen.en_espera, resumen.unidas) == (0, 1)
    # Se unió a la ficha separada de Marcos, no a la que lo mezclaba.
    assert nif_canonico(empresa_de("L3")) == DNI
    assert empresa_de("L3") != mezclada
    assert list_reviews() == []


def noches_de_reprocesos(n: int, **kw: Any) -> None:
    """Las pasadas nocturnas de los dos reprocesos que reparan empresas."""
    registro = tuple(r for r in REPROCESOS if r.nombre in ("separar-empresas", "empresas"))
    for i in range(n):
        with patch.object(reparacion_protegida, "_hoy", lambda i=i: f"2027-01-{i + 1:02d}"):
            assert correr(presupuesto_s=60, ceder=lambda: False, registro=registro, **kw)


def test_de_punta_a_punta_la_mezcla_acaba_separada_y_la_cola_vacia() -> None:
    from scheduler.pipeline_pasos_impl import _run_empresas_dudosas_resolve

    mezclada = mezcla()
    encolar(MARCOS, "MARCOS MUESTRA GARCIA", DNI, mezclada)
    adjudicar("L5", (LUCIA, "***4567**"))
    # Producción: la versión 2 consta como hecha, sin haber corrido tras separar.
    set_cursor("reproceso_empresas", last_modified="2")

    noches_de_reprocesos(1)
    assert not terminado("separar-empresas")
    assert empresa_de("L5") is None  # espera a la separación
    noches_de_reprocesos(3)
    assert terminado("separar-empresas") and terminado("empresas")
    assert _run_empresas_dudosas_resolve() == "ok"

    assert pendientes() == [] and list_reviews() == []
    assert empresa_de("L5") == empresa_de("L1") == mezclada
    assert empresa_de("L3") != mezclada
    assert nif_canonico(empresa_de("L3")) == DNI


def test_deshacer_la_separacion_devuelve_las_fichas_y_no_se_repite() -> None:
    mezclada = mezcla()
    noches_de_reprocesos(3)
    assert empresa_de("L3") != mezclada

    assert main(["--deshacer", "separar-empresas"]) == 0
    assert empresa_de("L3") == mezclada
    assert pendientes() == [mezclada]
    noches_de_reprocesos(3)
    assert pendientes() == [mezclada]


def otra_mezcla() -> int:
    """Otra ficha mezclada, sin nada en común con la primera."""
    adjudicar("M1", ("Nora Modelo Ensayo", "***9999**"))
    adjudicar("M2", ("Bruno Patrón Muestra", "***9999**"))
    otra = ficha("Nora Modelo Ensayo", "NORA MODELO ENSAYO", "***9999**")
    with connect() as c:
        add_alias(c, otra, "BRUNO PATRON MUESTRA", nif_variante="***9999**", fuente="test")
        c.execute(
            "UPDATE adjudicaciones SET empresa_id = %s WHERE licitacion_id IN ('M1', 'M2')", (otra,)
        )
    return otra


@pytest.mark.parametrize("quien", ["ingesta", "persona"])
def test_deshacer_no_vuelve_a_mezclar_una_ficha_que_ya_tiene_su_nif(quien: str) -> None:
    """Con un NIF de verdad, la mezcla ya no la encontraría ninguna pasada."""
    mezclada, otra = mezcla(), otra_mezcla()
    noches_de_reprocesos(3)
    if quien == "ingesta":
        adjudicar("L9", (LUCIA, DNI))
        resolve_unlinked_adjudicaciones()
        assert empresa_de("L9") == mezclada
    else:
        with connect() as c:
            c.execute(
                "UPDATE empresas SET nif_canonico = %s WHERE empresa_id = %s", (DNI, mezclada)
            )
    suyo = (
        "SELECT a.licitacion_id, e.* FROM adjudicaciones a JOIN empresas e USING (empresa_id) "
        "WHERE a.licitacion_id LIKE 'L%%' ORDER BY 1",
        "SELECT * FROM empresa_aliases WHERE empresa_id IN (SELECT empresa_id FROM adjudicaciones "
        "WHERE licitacion_id LIKE 'L%%') ORDER BY id",
    )
    antes = [filas(sql) for sql in suyo]

    assert main(["--deshacer", "separar-empresas"]) == 0

    assert [filas(sql) for sql in suyo] == antes
    assert nif_canonico(mezclada) == DNI
    # Lo que nadie tocó sí vuelve atrás.
    assert empresa_de("M1") == empresa_de("M2") == otra
    assert pendientes() == [otra]


def test_deshacer_alcanza_lo_que_hizo_una_version_anterior() -> None:
    mezclada = mezcla()
    noches_de_reprocesos(3)
    subida = tuple(
        replace(r, version=r.version + 1) if r.nombre == "separar-empresas" else r
        for r in REPROCESOS
    )
    with patch("scheduler.reprocesos.REPROCESOS", subida):
        assert main(["--deshacer", "separar-empresas"]) == 0
        assert empresa_de("L3") == mezclada
        # Sin nada que deshacer no puede acabar en verde: parecería que lo hizo.
        assert main(["--deshacer", "separar-empresas"]) == 1


def envejecer_la_cola(dias: int) -> None:
    with connect() as c:
        c.execute(
            "UPDATE empresa_review_queue SET created_at = %s",
            ((datetime.now(UTC) - timedelta(days=dias)).isoformat(),),
        )


def test_la_cola_no_caduca_antes_de_terminar_la_separacion() -> None:
    from scheduler.pipeline_pasos_impl import _run_empresas_dudosas_resolve

    encolar(MARCOS, "MARCOS MUESTRA GARCIA", DNI, mezcla())
    envejecer_la_cola(60)
    assert _run_empresas_dudosas_resolve() == "skipped"
    assert len(list_reviews()) == 1


@pytest.mark.parametrize(("dias", "separadas"), [(29, 0), (31, 1)])
def test_a_los_30_dias_sin_decidir_se_separa(dias: int, separadas: int) -> None:
    from scheduler.pipeline_pasos_impl import _run_empresas_dudosas_resolve

    # La ficha que no se pudo separar: se apartó tras dos intentos.
    mezclada = mezcla()
    encolar(MARCOS, "MARCOS MUESTRA GARCIA", DNI, mezclada)
    set_cursor("reproceso_separar-empresas", last_modified="1")
    envejecer_la_cola(dias)

    assert _run_empresas_dudosas_resolve() == ("ok" if separadas else "skipped")
    assert len(list_reviews()) == 1 - separadas
    if separadas:
        assert decisiones() == [("rejected", "auto:mezcla_sin_separar")]
        # Con ficha propia aunque la mezclada siga ahí.
        assert mezclada not in {
            e for (e,) in filas("SELECT empresa_id FROM empresas WHERE nif_canonico = %s", DNI)
        }


def test_el_recuento_no_escribe() -> None:
    mezclada = mezcla()
    antes = filas("SELECT id, empresa_id FROM adjudicaciones ORDER BY id")
    assert pendientes() == [mezclada]
    assert filas("SELECT id, empresa_id FROM adjudicaciones ORDER BY id") == antes
    assert nif_canonico(mezclada) == "***4567**"


@pytest.mark.parametrize(
    ("estropicio", "motivo"),
    [
        ("UPDATE adjudicaciones SET importe_adjudicado = 1", "adjudicaciones"),
        ("UPDATE adjudicaciones SET empresa_id = NULL", "adjudicaciones"),
        ("DELETE FROM adjudicaciones WHERE licitacion_id = 'L4'", "adjudicaciones"),
        ("DELETE FROM empresas WHERE nombre_canonico = 'Ajena'", "empresas"),
        ("UPDATE empresas SET nombre_canonico = 'Otro'", "empresas"),
        ("UPDATE empresas SET nif_canonico = '0' WHERE nombre_canonico LIKE 'Luc%%'", "relleno"),
        (
            "UPDATE adjudicaciones SET empresa_id = (SELECT empresa_id FROM adjudicaciones "
            "WHERE licitacion_id = 'L1') WHERE licitacion_id = 'L3'",
            "mezclada",
        ),
        (
            "INSERT INTO empresas (nombre_canonico, es_ute, created_at, updated_at) "
            "VALUES ('Nadie', 0, '2026-01-01', '2026-01-01')",
            "vacía",
        ),
    ],
)
def test_la_comprobacion_ve_cada_estropicio(estropicio: str, motivo: str) -> None:
    mezcla()
    ficha("Ajena", "AJENA", None)
    ids = pendientes()
    with connect() as c:
        activar(c, "separar-empresas:prueba")
        separar_lote(c, ids)
        assert comprobar_lote(c, ids, cambios(c)) == []
        c.execute(estropicio)
        motivos = comprobar_lote(c, ids, cambios(c))
    assert any(motivo in m for m in motivos), motivos


def test_separa_por_nombre_y_no_deja_nada_apuntando_a_la_ficha_equivocada() -> None:
    mezclada = mezcla()
    acme = ficha("Acme SL", "ACME", SL)
    vistas = filas("SELECT id, primera_extraccion FROM adjudicaciones ORDER BY id")

    assert separar() == {
        "fichas": 1,
        "mezcladas": 1,
        "empresas_separadas": 2,
        "adjudicaciones_movidas": 2,
        "nombres_retirados": 1,
    }

    # El nombre canónico y sus variantes se quedan la ficha.
    assert empresa_de("L1") == empresa_de("L2") == mezclada
    marcos = empresa_de("L3")
    assert marcos not in {None, mezclada, acme}
    # Quien ya tenía ficha propia va a ella.
    assert empresa_de("L4") == acme
    # El NIF falso ya no es de nadie; la máscara sigue junto a su nombre.
    assert filas("SELECT count(*) FROM empresas WHERE nif_canonico LIKE '%%*%%'") == [(0,)]
    assert set(filas("SELECT empresa_id, alias_normalizado FROM empresa_aliases")) == {
        (mezclada, "LUCIA EJEMPLO PRUEBA"),
        (mezclada, "PRUEBA EJEMPLO LUCIA"),
        (marcos, "MARCOS MUESTRA GARCIA"),
        (acme, "ACME"),
    }
    assert filas(
        "SELECT DISTINCT nif_variante FROM empresa_aliases WHERE empresa_id = %s", marcos
    ) == [("***4567**",)]
    # Las predicciones siguen a su contrato, y para quien siga a Marcos no es nuevo.
    assert filas(
        "SELECT licitacion_id, empresa_id FROM predicciones_retencion_historico "
        "ORDER BY licitacion_id"
    ) == [("L1", mezclada), ("L3", marcos)]
    assert filas("SELECT licitacion_id, empresa_id FROM predicciones_retencion") == [
        ("L1", mezclada)
    ]
    assert filas("SELECT id, primera_extraccion FROM adjudicaciones ORDER BY id") == vistas

    assert pendientes() == []
    # Lo siguiente que llegue cae en la ficha de su nombre.
    adjudicar("L5", (MARCOS, "***4567**"))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L5") == marcos


def test_una_ute_separada_conserva_a_sus_miembros() -> None:
    adjudicar("L1", (LUCIA, "0"))
    adjudicar("L2", ("UTE Acme - Marcos Muestra", "0"))
    mezclada = ficha(LUCIA, "LUCIA EJEMPLO PRUEBA", "0")
    acme = ficha("Acme SL", "ACME", SL)
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
    separar()

    ute = empresa_de("L2")
    assert ute != mezclada
    miembros = filas("SELECT miembro_empresa_id FROM ute_miembros WHERE ute_empresa_id = %s", ute)
    assert (acme,) in miembros
    assert len(miembros) == 2
    assert filas("SELECT es_ute FROM empresas WHERE empresa_id = %s", ute) == [(1,)]


def miembros_de(ute: int | None) -> set[str]:
    return {
        nombre
        for (nombre,) in filas(
            "SELECT m.nombre_canonico FROM ute_miembros u "
            "JOIN empresas m ON m.empresa_id = u.miembro_empresa_id WHERE u.ute_empresa_id = %s",
            ute,
        )
    }


def test_al_separar_una_ute_la_ficha_de_origen_pierde_a_los_socios_ajenos() -> None:
    adjudicar("L1", ("UTE Acme - Beta", "0"))
    adjudicar("L2", ("UTE Gamma - Delta", "0"))
    resolve_unlinked_adjudicaciones()
    mezclada, otra = empresa_de("L1"), empresa_de("L2")
    with connect() as c:
        # Como quedaron en producción: las dos UTE, y sus socios, en la misma ficha.
        c.execute("UPDATE empresas SET nif_canonico = '0' WHERE empresa_id = %s", (mezclada,))
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
        c.execute(
            "UPDATE empresa_aliases SET empresa_id = %s WHERE empresa_id = %s", (mezclada, otra)
        )
        c.execute(
            "UPDATE ute_miembros SET ute_empresa_id = %s WHERE ute_empresa_id = %s",
            (mezclada, otra),
        )
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (otra,))
    assert miembros_de(mezclada) == {"ACME", "BETA", "GAMMA", "DELTA"}

    separar()
    assert miembros_de(mezclada) == {"ACME", "BETA"}
    assert miembros_de(empresa_de("L2")) == {"GAMMA", "DELTA"}
    # Los socios son los que ya había, no fichas nuevas con su nombre.
    assert filas("SELECT count(*) FROM empresas") == [(6,)]


def test_una_persona_mezclada_con_una_ute_deja_de_figurar_como_ute() -> None:
    adjudicar("L1", (LUCIA, "0"))
    adjudicar("L2", ("UTE Acme - Beta", "0"))
    mezclada = ficha(LUCIA, "LUCIA EJEMPLO PRUEBA", "0")
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
        c.execute("UPDATE empresas SET es_ute = 1 WHERE empresa_id = %s", (mezclada,))
        for socio in ("ACME", "BETA"):
            socio_id = create_empresa(c, nombre_canonico=socio)
            add_alias(c, socio_id, socio, fuente="test:ute_member")
            c.execute("INSERT INTO ute_miembros VALUES (%s, %s)", (mezclada, socio_id))
    separar()

    assert miembros_de(mezclada) == set()
    assert filas("SELECT es_ute FROM empresas WHERE empresa_id = %s", mezclada) == [(0,)]
    assert miembros_de(empresa_de("L2")) == {"ACME", "BETA"}


def test_una_ute_ajena_sigue_a_su_socio_cuando_sale_de_la_ficha_mezclada() -> None:
    adjudicar("L1", ("UTE Marcos Muestra García - Beta", None))
    resolve_unlinked_adjudicaciones()
    ute = empresa_de("L1")
    adjudicar("L2", (LUCIA, "***4567**"))
    adjudicar("L3", (MARCOS, "***4567**"))
    mezclada = ficha(LUCIA, "LUCIA EJEMPLO PRUEBA", "***4567**")
    with connect() as c:
        # El socio es la ficha que además reúne a otra persona.
        c.execute(
            "UPDATE ute_miembros SET miembro_empresa_id = %s WHERE miembro_empresa_id = "
            "(SELECT empresa_id FROM empresa_aliases WHERE alias_normalizado = %s)",
            (mezclada, "MARCOS MUESTRA GARCIA"),
        )
        c.execute(
            "UPDATE empresa_aliases SET empresa_id = %s WHERE alias_normalizado = %s",
            (mezclada, "MARCOS MUESTRA GARCIA"),
        )
        c.execute(
            "UPDATE adjudicaciones SET empresa_id = %s WHERE licitacion_id IN ('L2', 'L3')",
            (mezclada,),
        )
    separar()

    assert empresa_de("L3") != mezclada
    assert miembros_de(ute) == {MARCOS, "BETA"}


def test_un_codigo_que_no_es_un_nif_no_junta_a_dos_empresas() -> None:
    """TED numera a los licitadores: ``ORG0002`` llega con cualquiera."""
    acme = ficha("Acme Soluciones SL", "ACME SOLUCIONES", SL)
    adjudicar("L1", ("Acme Soluciones, S.L.", "ORG0002"))
    # Una espera en la cola, como las que hay en producción; otra llega después.
    encolar("Acme Soluciones, S.L.", "ACME SOLUCIONES", "ORG0002", acme)
    assert resolver_cola().unidas == 1
    assert empresa_de("L1") == acme

    adjudicar("L2", ("Fontanería Inventada S.L.", "ORG0002"))
    adjudicar("L3", ("Acme Soluciones, S.L.", "ORG0002"))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L2") not in {None, acme}
    assert empresa_de("L3") == acme
    assert nif_canonico(empresa_de("L2")) is None
    assert filas("SELECT count(*) FROM empresa_aliases WHERE nif_variante = 'ORG0002'") == [(0,)]


def test_deshacer_lo_que_unio_un_codigo_que_no_es_un_nif() -> None:
    acme = ficha("Acme Soluciones SL", "ACME SOLUCIONES", SL)
    adjudicar("L1", ("Acme Soluciones, S.L.", "ORG0002"))
    revision = encolar("Acme Soluciones, S.L.", "ACME SOLUCIONES", "ORG0002", acme)
    resolver_cola()
    otra = apply_review(revision, accept=False, resolved_by="alguien")
    assert otra not in {None, acme}
    assert empresa_de("L1") == otra
    assert nif_canonico(acme) == SL


def test_las_fichas_juntadas_por_un_codigo_se_separan() -> None:
    adjudicar("L1", ("Acme SL", "US"))
    adjudicar("L2", ("Fontanería Inventada S.L.", "US"))
    mezclada = ficha("Acme SL", "ACME", "US")
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET empresa_id = %s", (mezclada,))
    assert separar()["empresas_separadas"] == 1
    assert empresa_de("L1") == mezclada != empresa_de("L2")
    assert nif_canonico(mezclada) is None


def test_un_nif_que_alguien_unio_a_una_ficha_no_se_le_quita() -> None:
    """Es una variante de Beta: la regla no da de alta otra ficha con él."""
    beta = ficha("Beta SL", "BETA", SL)
    gamma = ficha("Gamma SL", "GAMMA", "B22222228")
    adjudicar("L1", ("Beta Unos SL", OTRA_SL))
    revision = encolar("Beta Unos SL", "BETA UNOS", OTRA_SL, beta)
    apply_review(revision, accept=True, resolved_by="alguien")
    adjudicar("L2", ("Gamma SL", OTRA_SL))
    encolar("Gamma SL", "GAMMA", OTRA_SL, gamma)
    # Y uno cuya candidata es la propia ficha que ya tiene el NIF con otro nombre.
    adjudicar("L3", ("Beta SL", OTRA_SL))
    encolar("Beta SL", "BETA", OTRA_SL, beta)
    resolver_cola()

    assert empresa_de("L1") == empresa_de("L2") == empresa_de("L3") == beta
    adjudicar("L4", ("Beta Unos SL", OTRA_SL))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L4") == beta


def test_una_persona_con_nif_no_hereda_la_ficha_sin_nif_de_su_homonima() -> None:
    adjudicar("L1", (LUCIA, None))
    resolve_unlinked_adjudicaciones()
    adjudicar("L2", (LUCIA, DNI))
    adjudicar("L3", (LUCIA, DNI))
    resolve_unlinked_adjudicaciones()
    assert empresa_de("L2") == empresa_de("L3") != empresa_de("L1")
    assert nif_canonico(empresa_de("L1")) is None
    assert decisiones() == [("rejected", "auto:sin_nif")]


def _organizacion_con_nif(razon_social: str | None, nombre: str = "Equipo de ofertas") -> int:
    org = crear_organizacion(nombre)
    OrganizationNifRepository().replace_all(
        org, nifs=[{"nif": SL, "razon_social": razon_social, "principal": True}]
    )
    return org


@pytest.mark.parametrize("razon_social", ["Alfa Sistemas SL", None])
def test_un_solo_aviso_con_su_nif_no_da_a_la_organizacion_la_ficha_de_otra(
    razon_social: str | None,
) -> None:
    adjudicar("B0", ("Beta Consultores SL", None))
    resolve_unlinked_adjudicaciones()
    org = _organizacion_con_nif(razon_social)
    # Un aviso cuyo nombre y NIF no se corresponden, y otro bueno del dueño del NIF.
    adjudicar("X", ("Beta Consultores SL", SL))
    adjudicar("A1", ("Alfa Sistemas SL", SL))
    resolve_unlinked_adjudicaciones()

    beta = empresa_de("B0")
    assert nif_canonico(beta) == SL
    identidad = identidad_fiscal(org)
    assert not identidad.reconoce(empresa_ids=[beta])
    # Por su NIF se la sigue reconociendo.
    assert identidad.reconoce(nifs=[SL])
    assert [f["empresa_id"] for f in OrganizationNifRepository().list_for_organization(org)] == [
        None
    ]
    # Sin fecha ni órgano, el historial no enseña ningún contrato.
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET fecha_adjudicacion = '2026-06-01'")
        c.execute("UPDATE licitaciones SET organo_contratacion = 'Ayuntamiento de Pruebas'")
    propias = adjudicaciones_propias_desde(
        empresa_ids=sorted(identidad.empresa_ids), nifs=[SL], desde="2000-01-01"
    )
    assert {fila["licitacion_id"] for fila in propias} == {"A1", "X"}
    assert "Beta Consultores SL" not in PuntuacionesActaRepository().nombres_de_organizacion(org)


@pytest.mark.parametrize(
    ("razon_social", "organizacion"),
    [("ALFA SISTEMAS, S.L.", "Equipo de ofertas"), (None, "Alfa Sistemas")],
    ids=["razon-social", "nombre-de-la-organizacion"],
)
def test_la_organizacion_reconoce_su_ficha_por_el_nombre_que_declara(
    razon_social: str | None, organizacion: str
) -> None:
    org = _organizacion_con_nif(razon_social, organizacion)
    adjudicar("A0", ("Alfa Sistemas SL", None))
    adjudicar("A1", ("Alfa Sistemas SL", SL))
    resolve_unlinked_adjudicaciones()

    assert identidad_fiscal(org).reconoce(empresa_ids=[empresa_de("A0")])
    (fila,) = OrganizationNifRepository().list_for_organization(org)
    assert fila["empresa_id"] == empresa_de("A0")


def test_con_otro_nombre_hacen_falta_dos_contratos_con_el_nif() -> None:
    """Una marca comercial o un cambio de denominación: el nombre no se parece."""
    org = _organizacion_con_nif("Grupo Gamma Integral SL")
    adjudicar("A0", ("Alfa Sistemas SL", None))
    adjudicar("A1", ("Alfa Sistemas SL", SL))
    # El mismo contrato en otra fuente no es una segunda prueba.
    adjudicar("pscp:A1", ("Alfa Sistemas SL", SL), fuente="pscp")
    marcar("pscp:A1", "A1")
    resolve_unlinked_adjudicaciones()
    alfa = empresa_de("A1")
    assert not identidad_fiscal(org).reconoce(empresa_ids=[alfa])

    adjudicar("A2", ("ALFA SISTEMAS S.L.", SL))
    resolve_unlinked_adjudicaciones()

    assert identidad_fiscal(org).reconoce(empresa_ids=[alfa])
    assert "Alfa Sistemas SL" in PuntuacionesActaRepository().nombres_de_organizacion(org)


def test_con_otro_nombre_basta_un_contrato_si_todos_traen_el_nif() -> None:
    org = _organizacion_con_nif(None)
    adjudicar("A1", ("Alfa Sistemas SL", SL))
    resolve_unlinked_adjudicaciones()
    assert identidad_fiscal(org).reconoce(empresa_ids=[empresa_de("A1")])


@pytest.mark.parametrize(
    ("otro", "razon_social", "es_suya"),
    [
        # El IVA intracomunitario es el mismo NIF, diga lo que diga la razón social.
        (f"ES{SL}", None, True),
        (f"ES{SL}", "Grupo Gamma Integral SL", True),
        (None, None, True),
        ("0", None, True),
        ("***3456**", None, True),
        # Unas cifras que no son las suyas, o una razón social que no es la de la ficha.
        ("***9999**", None, False),
        (None, "Grupo Gamma Integral SL", False),
    ],
)
def test_un_contrato_sin_el_nif_completo_no_le_quita_su_ficha(
    otro: str | None, razon_social: str | None, es_suya: bool
) -> None:
    org = _organizacion_con_nif(razon_social)
    adjudicar("A1", ("Alfa Sistemas SL", SL))
    adjudicar("A2", ("Alfa Sistemas SL", otro))
    resolve_unlinked_adjudicaciones()
    alfa = empresa_de("A1")
    assert empresa_de("A2") == alfa

    assert identidad_fiscal(org).reconoce(empresa_ids=[alfa]) is es_suya
    (fila,) = OrganizationNifRepository().list_for_organization(org)
    assert fila["empresa_id"] == (alfa if es_suya else None)


@pytest.mark.parametrize("sin_nif", [None, "***3456**"])
def test_sin_razon_social_un_contrato_no_da_la_ficha_si_callan_mas(sin_nif: str | None) -> None:
    org = _organizacion_con_nif(None)
    for lic in ("B0", "B1"):
        adjudicar(lic, ("Beta Consultores SL", sin_nif))
    adjudicar("X1", ("Beta Consultores SL", SL))
    resolve_unlinked_adjudicaciones()
    beta = empresa_de("B0")
    assert empresa_de("X1") == beta
    assert not identidad_fiscal(org).reconoce(empresa_ids=[beta])

    # Un segundo contrato con su NIF ya la confirma.
    adjudicar("X2", ("Beta Consultores SL", SL))
    resolve_unlinked_adjudicaciones()
    assert identidad_fiscal(org).reconoce(empresa_ids=[beta])


def test_la_cola_se_recorre_por_paginas_y_por_lo_que_se_hizo() -> None:
    acme = ficha("Acme SL", "ACME", SL)
    for n in range(3):
        encolar(f"Acme {n} SL", f"ACME {n}", None, acme)
    encolar("Acme SL", "ACME", None, acme)
    resolver_cola()

    assert contar_reviews() == 0
    assert (contar_reviews("automaticas"), contar_reviews("unidas")) == (4, 1)
    assert contar_reviews("separadas") == 3
    vistas = [
        r["id"] for salto in (0, 2) for r in list_reviews(2, estado="automaticas", offset=salto)
    ]
    assert len(set(vistas)) == 4
    assert [r["regla"] for r in list_reviews(estado="unidas")] == ["sin_nif"]
