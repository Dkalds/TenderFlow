"""Persistencia de las condiciones oficiales de CODICE (v148), contra Postgres.

- **Una corrección del órgano reemplaza lo anterior**, familia a familia.
- **Un anuncio que no trae una familia no la borra**: la fase de adjudicación
  deja de publicar ``cac:TenderingTerms``.
"""

from __future__ import annotations

from typing import Any

import pytest

import services.condiciones_oficiales as servicio
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.upsert import (
    CondicionesCodice,
    CriterioAdjudicacion,
    GarantiaExigida,
    Licitacion,
    Lote,
    RequisitoSolvencia,
    replace_lotes,
    upsert_licitaciones,
    upsert_licitaciones_with_history,
)

_TABLAS = ("licitacion_criterios_adjudicacion", "licitacion_garantias", "licitacion_solvencia")


def _lic(
    condiciones: CondicionesCodice | None, *, id_externo: str = "COND-1", **campos: Any
) -> Licitacion:
    return Licitacion(
        id_externo=id_externo,
        titulo="Soporte SAP S/4HANA",
        organo_contratacion="Consejería de Hacienda",
        importe=640_000.0,
        estado="PUB",
        condiciones=condiciones,
        **campos,
    )


_COMPLETAS = CondicionesCodice(
    criterios=[
        CriterioAdjudicacion(
            orden=1,
            descripcion="Oferta económica",
            peso=60.0,
            peso_pct=60.0,
            es_precio=True,
            tipo_codigo="1",
            nota="Proporcional inversa",
        ),
        CriterioAdjudicacion(orden=2, descripcion="Memoria técnica", peso=40.0, peso_pct=40.0),
        CriterioAdjudicacion(
            orden=1, lote_numero="2", descripcion="Precio", peso=0.7, peso_pct=70.0
        ),
        CriterioAdjudicacion(
            orden=2, lote_numero="2", padre_orden=1, descripcion="Precio hora", peso=100.0
        ),
    ],
    garantias=[
        GarantiaExigida(orden=1, tipo_codigo="2", porcentaje=5.0),
        GarantiaExigida(orden=1, lote_numero="2", importe=4800.0, moneda="EUR"),
    ],
    solvencia=[
        RequisitoSolvencia(
            orden=1,
            clase="economica",
            tipo_codigo="1",
            descripcion="Volumen anual de negocios",
            umbral_importe=480_000.0,
            moneda="EUR",
        ),
        RequisitoSolvencia(orden=2, clase="clasificacion", tipo_codigo="V2"),
    ],
)
_SOLO_PRECIO = CondicionesCodice(
    criterios=[CriterioAdjudicacion(orden=1, descripcion="Precio", peso=100.0, peso_pct=100.0)]
)


def _ingerir(*condiciones: CondicionesCodice | None, source: str = "placsp") -> Any:
    """Por el camino de producción, el que llama ``run_connector``."""
    return upsert_licitaciones_with_history([_lic(c) for c in condiciones], source=source)


def _filas(db: Any, tabla: str, licitacion_id: str = "COND-1") -> list[dict[str, Any]]:
    # `tabla` es siempre uno de los tres nombres literales de este fichero.
    sql = f"SELECT * FROM {tabla} WHERE licitacion_id = %s ORDER BY lote_numero NULLS FIRST, orden"  # noqa: S608
    with db.connect() as c:
        cursor = c.execute(sql, (licitacion_id,))
        nombres = [d[0] for d in cursor.description]
        return [dict(zip(nombres, fila, strict=True)) for fila in cursor.fetchall()]


def _conteos(db: Any) -> list[int]:
    return [len(_filas(db, tabla)) for tabla in _TABLAS]


def test_el_upsert_escribe_las_tres_familias_con_su_ambito(db: Any) -> None:
    _ingerir(_COMPLETAS)

    criterios, garantias, solvencia = (_filas(db, tabla) for tabla in _TABLAS)
    assert [(c["lote_numero"], c["orden"], c["descripcion"]) for c in criterios] == [
        (None, 1, "Oferta económica"),
        (None, 2, "Memoria técnica"),
        ("2", 1, "Precio"),
        ("2", 2, "Precio hora"),
    ]
    precio = criterios[0]
    assert (precio["peso"], precio["peso_pct"], precio["es_precio"]) == (60.0, 60.0, True)
    assert (precio["tipo_codigo"], precio["nota"]) == ("1", "Proporcional inversa")
    assert criterios[3]["padre_orden"] == 1 and criterios[3]["peso_pct"] is None
    assert all(c["fecha_extraccion"] for c in criterios)
    assert [(g["lote_numero"], g["porcentaje"], g["importe"], g["moneda"]) for g in garantias] == [
        (None, 5.0, None, None),
        ("2", None, 4800.0, "EUR"),
    ]
    assert [(s["clase"], s["tipo_codigo"], s["umbral_importe"]) for s in solvencia] == [
        ("economica", "1", 480_000.0),
        ("clasificacion", "V2", None),
    ]


def test_reingerir_no_duplica_ni_borra_lo_que_el_anuncio_ya_no_trae(db: Any) -> None:
    for _ in range(3):
        _ingerir(_COMPLETAS)
    assert _conteos(db) == [4, 2, 2]

    _ingerir(CondicionesCodice())
    _ingerir(None, source="ted")
    assert _conteos(db) == [4, 2, 2]

    # Cada familia se decide por separado.
    _ingerir(_SOLO_PRECIO)
    assert _conteos(db) == [1, 2, 2]


def test_una_correccion_del_organo_reemplaza_lo_anterior(db: Any) -> None:
    _ingerir(_COMPLETAS)
    _ingerir(
        CondicionesCodice(
            criterios=_SOLO_PRECIO.criterios,
            garantias=[GarantiaExigida(orden=1, tipo_codigo="2", porcentaje=4.0)],
            solvencia=[RequisitoSolvencia(orden=1, clase="tecnica", descripcion="Tres servicios")],
        )
    )

    criterios, garantias, solvencia = (_filas(db, tabla) for tabla in _TABLAS)
    assert [c["descripcion"] for c in criterios] == ["Precio"]
    assert [g["porcentaje"] for g in garantias] == [4.0]
    assert [s["clase"] for s in solvencia] == ["tecnica"]


def test_el_upsert_simple_tambien_las_escribe(db: Any) -> None:
    upsert_licitaciones([_lic(_COMPLETAS), _lic(_COMPLETAS, id_externo="COND-2")])
    upsert_licitaciones([_lic(_COMPLETAS)])

    assert _conteos(db) == [4, 2, 2]
    assert len(_filas(db, "licitacion_garantias", "COND-2")) == 2


def test_dos_versiones_en_el_mismo_lote_gana_la_ultima(db: Any) -> None:
    """Como el ``ON CONFLICT`` de la licitación: la última del lote es la que queda."""
    _ingerir(
        CondicionesCodice(garantias=[GarantiaExigida(orden=1, porcentaje=3.0)]),
        CondicionesCodice(garantias=[GarantiaExigida(orden=1, porcentaje=5.0)]),
    )

    assert [g["porcentaje"] for g in _filas(db, "licitacion_garantias")] == [5.0]


@pytest.mark.schema_propio  # tira las tres tablas de condiciones
def test_codigo_desplegado_antes_que_la_migracion(db: Any) -> None:
    """Sin las tablas, la licitación entra igual y se lee sin condiciones."""
    with db.connect() as c:
        for tabla in _TABLAS:
            c.execute(f"DROP TABLE {tabla}")

    assert _ingerir(_COMPLETAS).inserted == ["COND-1"]

    leido = CondicionesOficialesRepository().get("COND-1")
    assert leido["criterios"] == []
    assert leido["existe"] is True


def test_borrar_la_licitacion_arrastra_sus_condiciones(db: Any) -> None:
    _ingerir(_COMPLETAS)

    with db.connect() as c:
        c.execute("DELETE FROM licitaciones WHERE id_externo = 'COND-1'")

    assert _conteos(db) == [0, 0, 0]


def test_el_servicio_calcula_el_plazo_de_recurso_con_lo_guardado(db: Any) -> None:
    upsert_licitaciones(
        [
            _lic(
                _COMPLETAS,
                tipo_contrato="2",
                valor_estimado=640_000.0,
                fecha_publicacion="2026-11-30",
                tipos_anuncio="DOC_CD,DOC_CN",
            )
        ]
    )

    condiciones = servicio.condiciones_oficiales("COND-1")

    assert condiciones is not None and condiciones.plazo_recurso is not None
    assert condiciones.plazo_recurso.vence == "2026-12-22"


def test_el_repositorio_sin_filas_devuelve_listas_vacias(db: Any) -> None:
    assert CondicionesOficialesRepository().get("NO-EXISTE") == {
        "criterios": [],
        "garantias": [],
        "solvencia": [],
        "lotes": {},
        "actualizado": None,
        "aviso_ted": None,
        "existe": False,
        "url": None,
        "valor_estimado": None,
        "tipo_contrato": None,
        "fecha_publicacion": None,
        "nuts_code": None,
        "tipos_anuncio": None,
    }


@pytest.fixture()
def expedientes(db: Any) -> None:
    """COND-1 completo con un lote, COND-2 con solo un criterio y REP-1, sin
    condiciones propias, como republicación confirmada de COND-2."""
    upsert_licitaciones(
        [
            _lic(_COMPLETAS),
            _lic(_SOLO_PRECIO, id_externo="COND-2"),
            _lic(None, id_externo="REP-1"),
        ]
    )
    replace_lotes("COND-1", [Lote(licitacion_id="COND-1", numero="2", titulo="Soporte Oracle")])
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES ('REP-1', 'COND-2', 'expediente', 1.0, 'confirmed')"
        )


def test_el_repositorio_devuelve_las_familias_y_los_titulos_de_lote(expedientes: None) -> None:
    leido = CondicionesOficialesRepository().get("COND-1")

    assert [c["descripcion"] for c in leido["criterios"]] == [
        "Oferta económica",
        "Memoria técnica",
        "Precio",
        "Precio hora",
    ]
    assert [g["lote_numero"] for g in leido["garantias"]] == [None, "2"]
    assert [s["clase"] for s in leido["solvencia"]] == ["economica", "clasificacion"]
    assert leido["lotes"] == {"2": "Soporte Oracle"}
    assert leido["actualizado"] is not None
    assert leido["existe"] is True


def test_por_lote_da_lo_mismo_que_de_uno_en_uno(expedientes: None) -> None:
    ids = ["COND-1", "COND-2", "REP-1", "NO-EXISTE"]

    por_lote = servicio.condiciones_oficiales_de(ids)

    assert por_lote == {i: servicio.condiciones_oficiales(i) for i in ids[:3]}
    assert servicio.condiciones_oficiales("NO-EXISTE") is None
    assert por_lote["REP-1"].licitacion_id == "COND-2"


def test_por_lote_un_expediente_que_no_valida_no_tapa_a_los_demas(
    expedientes: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = servicio.construir_condiciones

    def _falla_con_cond_1(licitacion_id: str, datos: Any) -> Any:
        if licitacion_id == "COND-1":
            raise ValueError("criterio que no valida")
        return original(licitacion_id, datos)

    monkeypatch.setattr(servicio, "construir_condiciones", _falla_con_cond_1)

    assert set(servicio.condiciones_oficiales_de(["COND-1", "COND-2"])) == {"COND-2"}
