"""``db/upsert.py``: idempotencia, historial, adjudicaciones, lotes y cursores."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from prometheus_client import REGISTRY

import db.upsert as up
from db.database import connect
from db.fechas_ts import a_timestamptz
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.ml_dataset import guardar_ml_proba
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones,
    replace_adjudicaciones_batch,
    replace_lotes,
    replace_lotes_batch,
    upsert_licitaciones,
    upsert_licitaciones_with_history,
)
from services.tech_signal import _build_merge_result

pytestmark = pytest.mark.usefixtures("tmp_db")

LOS_DOS_CAMINOS = pytest.mark.parametrize("camino", ["simple", "con_historial"])


def make_licitacion(**kwargs: Any) -> Licitacion:
    defaults = {
        "id_externo": "TEST-001",
        "titulo": "Sistema ERP SAP",
        "descripcion": "Implantación SAP S/4HANA",
        "organo_contratacion": "Ministerio de Hacienda",
        "importe": 500000.0,
        "estado": "PUB",
        "fecha_publicacion": "2024-01-15",
        "tecnologia": "SAP",
        "ccaa": "Madrid",
    }
    return Licitacion(**{**defaults, **kwargs})


def _adj(licitacion_id: str = "TEST-001", **kwargs: Any) -> Adjudicacion:
    defaults = {
        "nombre": "EMPRESA UNO SL",
        "nif": "B11111111",
        "importe_adjudicado": 1000.0,
        "fecha_adjudicacion": "2025-01-15",
    }
    return Adjudicacion(licitacion_id=licitacion_id, **{**defaults, **kwargs})


def _ingerir(camino: str, lic: Licitacion) -> None:
    if camino == "simple":
        upsert_licitaciones([lic])
    else:
        upsert_licitaciones_with_history([lic], source="placsp")


def _consulta(sql: str, *params: Any) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, params).fetchall()]


def _leer(columnas: str, id_externo: str = "TEST-001") -> tuple[Any, ...]:
    sql = f"SELECT {columnas} FROM licitaciones WHERE id_externo = %s"  # noqa: S608
    return _consulta(sql, id_externo)[0]


def _contar(tabla: str) -> int:
    return int(_consulta(f"SELECT COUNT(*) FROM {tabla}")[0][0])  # noqa: S608


def _metrica(nombre: str, **etiquetas: str) -> float:
    return float(REGISTRY.get_sample_value(nombre, etiquetas) or 0.0)


def _descartes() -> float:
    return _metrica("upsert_rows_dropped_total", table="adjudicaciones")


class TestUpsertLicitaciones:
    def test_cuenta_nuevas_y_actualizadas_sin_duplicar(self):
        assert upsert_licitaciones([]) == (0, 0)
        assert upsert_licitaciones([make_licitacion()]) == (1, 0)
        assert upsert_licitaciones([make_licitacion()]) == (0, 1)
        assert up.count_licitaciones() == 1

    @LOS_DOS_CAMINOS
    @pytest.mark.parametrize(
        ("campo", "antes", "despues", "queda"),
        [
            ("importe", 100.0, 200.0, 200.0),
            # Una fase posterior trae la fecha de SU anuncio: se conserva la del primero.
            ("fecha_publicacion", "2026-05-01", "2026-07-16", "2026-05-01"),
            ("fecha_publicacion", "2026-07-16", "2026-05-01", "2026-05-01"),
            # ~400 filas PLACSP guardaron el ``<updated>`` entero (antes del 2026-10-25).
            (
                "fecha_publicacion",
                "2026-05-22T10:11:12.155+02:00",
                "2026-06-03",
                "2026-05-22",
            ),
            # El nodo CODICE del plazo puede desaparecer en ADJ/RES: no borra el conocido.
            ("fecha_limite", "2026-08-15T21:59:00+00:00", None, "2026-08-15T21:59:00+00:00"),
            (
                "fecha_limite",
                "2026-08-15T21:59:00+00:00",
                "2026-09-01T21:59:00+00:00",
                "2026-09-01T21:59:00+00:00",
            ),
        ],
        ids=[
            "un_campo_normal_se_pisa",
            "publicacion_no_avanza",
            "publicacion_retrocede",
            "publicacion_con_hora_se_corrige",
            "plazo_ausente_se_conserva",
            "plazo_ampliado_se_pisa",
        ],
    )
    def test_upsert_updates_field(self, camino, campo, antes, despues, queda):
        _ingerir(camino, make_licitacion(**{campo: antes}))
        _ingerir(camino, make_licitacion(**{campo: despues}, estado="ADJ"))

        # El estado se actualiza siempre: conservar es de cada campo, no de la fila.
        assert _leer(f"{campo}, estado") == (queda, "ADJ")

    def test_upsert_sin_historial_cuenta_y_conserva_igual_entre_chunks(self):
        """Cada 500 filas son un chunk. Un id repetido en otro sigue contando como nuevo y no
        retrasa su publicación; y sin historial no se escribe historial."""
        lics = [make_licitacion(id_externo=f"BULK-{i:04d}", titulo=f"Lic {i}") for i in range(600)]
        repetida = make_licitacion(
            id_externo="BULK-0000", titulo="Título corregido", fecha_publicacion="2024-06-01"
        )
        assert upsert_licitaciones([*lics, repetida]) == (601, 0)
        assert upsert_licitaciones([repetida]) == (0, 1)

        assert _leer("titulo, fecha_publicacion", "BULK-0000") == ("Título corregido", "2024-01-15")
        assert _contar("licitaciones_history") == 0


class TestColumnasMl:
    """Un conector nunca las calcula: a ``None`` significan «sin opinión», no «borrar»."""

    COLUMNAS = "ml_proba, ml_tecnologias, ml_proba_max, ml_tech_principal"

    @pytest.fixture(autouse=True)
    def _puntuada(self, tmp_db):
        """Con las cuatro columnas como las dejan los pasos que las poseen."""
        upsert_licitaciones_with_history([make_licitacion()], source="placsp")
        guardar_ml_proba([(0.87, "TEST-001")])
        outcome = TecnologiaPliegoRepository().merge_many_with_lock(
            ["TEST-001"],
            lambda _lic, state: _build_merge_result(
                state, pliego_scores={"META4": 0.8}, threshold_aplicado=0.5
            ),
        )
        assert outcome.errors == {}

    def test_una_reingesta_sin_ellas_las_conserva_y_no_escribe_historial(self):
        result = upsert_licitaciones_with_history([make_licitacion()], source="placsp")
        assert (result.modified, result.unchanged) == ([], ["TEST-001"])
        assert _leer(self.COLUMNAS) == pytest.approx((0.87, "META4", 0.8, "META4"))

        assert upsert_licitaciones([make_licitacion(estado="ADJ")]) == (0, 1)
        assert _leer(f"{self.COLUMNAS}, estado") == pytest.approx(
            (0.87, "META4", 0.8, "META4", "ADJ")
        )

    def test_una_ingesta_con_clasificador_las_pisa(self):
        """``scraper/pipeline.py::_apply_tech_prediction`` las trae con valor."""
        upsert_licitaciones(
            [
                make_licitacion(
                    ml_proba=0.12,
                    ml_tecnologias="SAP,ORACLE",
                    ml_proba_max=0.95,
                    ml_tech_principal="SAP",
                )
            ]
        )
        assert _leer(self.COLUMNAS) == pytest.approx((0.12, "SAP,ORACLE", 0.95, "SAP"))


class TestHistorial:
    def test_clasifica_cada_fila_entre_chunks_sin_duplicar(self):
        lics = [make_licitacion(id_externo=f"CHUNK-{i}", importe=100.0) for i in range(7)]
        ids = [lic.id_externo for lic in lics]

        primera = upsert_licitaciones_with_history(lics, source="a", chunk_size=3)
        assert (primera.inserted, primera.modified, primera.unchanged) == (ids, [], [])
        segunda = upsert_licitaciones_with_history(lics, source="b", chunk_size=3)
        assert (segunda.inserted, segunda.modified, segunda.unchanged) == ([], [], ids)
        assert _contar("licitaciones") == 7
        assert LicitacionRepository().get_history("CHUNK-0") == []

        # Una fila cambiada en el primer chunk y otra en el último.
        lics[0].importe = lics[6].importe = 999.0
        tercera = upsert_licitaciones_with_history(lics, source="c", chunk_size=3)
        assert (tercera.inserted, tercera.modified, tercera.unchanged) == (
            [],
            [ids[0], ids[6]],
            ids[1:6],
        )

    @pytest.mark.parametrize(
        ("campo", "antes", "despues"),
        [
            ("importe", 100.0, 999.0),
            ("fecha_limite", "2026-08-15T21:59:00+00:00", "2026-09-01T21:59:00+00:00"),
        ],
    )
    def test_un_cambio_guarda_la_foto_anterior(self, campo, antes, despues):
        upsert_licitaciones_with_history([make_licitacion(**{campo: antes})], source="pub")
        result = upsert_licitaciones_with_history(
            [make_licitacion(**{campo: despues})], source="atom_live"
        )

        assert result.modified == ["TEST-001"]
        (entrada,) = LicitacionRepository().get_history("TEST-001")
        assert campo in entrada["changed_fields"].split(",")
        assert json.loads(entrada["snapshot_json"])[campo] == pytest.approx(antes)

    @pytest.mark.schema_propio  # cambia el tipo de `importe`
    def test_reingesta_identica_no_genera_historial_con_importe_float4(self):
        """En producción ``importe`` era ``real``: el valor que vuelve del SELECT no coincide
        bit a bit con el ``float`` que se escribió, y el detector de diffs lo leía como un
        cambio en cada pasada (635 filas en un backfill de TED, 2026-08-16). El importe
        necesita más cifras de las que float4 guarda: uno redondo no ejercitaría nada.
        """
        with connect() as c:
            # Las vistas seleccionan `importe` y bloquean el ALTER; aquí no se miran.
            c.execute("DROP MATERIALIZED VIEW IF EXISTS licitaciones_canonicas")
            c.execute("DROP VIEW IF EXISTS licitaciones_unicas")
            c.execute("ALTER TABLE licitaciones ALTER COLUMN importe TYPE real")
        campos: dict[str, Any] = {
            "duracion_valor": 1.5,
            "duracion_unidad": "ANN",
            "fecha_inicio": "2026-01-01",
            "fecha_fin": "2027-06-30",
            "fecha_limite": "2026-08-15T21:59:00+00:00",
        }
        for esperado in ("inserted", "unchanged", "unchanged"):
            result = upsert_licitaciones_with_history(
                [make_licitacion(importe=12_345_678.91, **campos)], source="ted"
            )
            assert getattr(result, esperado) == ["TEST-001"]
        assert _contar("licitaciones_history") == 0

        # La tolerancia no tapa una modificación de verdad.
        result = upsert_licitaciones_with_history(
            [make_licitacion(importe=13_000_000.0, **campos)], source="ted"
        )
        assert result.modified == ["TEST-001"]
        assert _consulta("SELECT changed_fields FROM licitaciones_history") == [("importe",)]


def test_cursor_se_guarda_y_se_actualiza():
    assert up.get_cursor("src") is None

    up.set_cursor("src", last_seen_updated="2024-01-01T00:00:00Z", etag="v1")
    cursor = up.get_cursor("src")
    assert (cursor["source"], cursor["etag"]) == ("src", "v1")
    assert cursor["last_seen_updated"] == "2024-01-01T00:00:00Z"

    up.set_cursor("src", etag="v2")
    assert up.get_cursor("src")["etag"] == "v2"


class TestReplaceAdjudicaciones:
    @pytest.fixture(autouse=True)
    def _licitaciones(self, tmp_db):
        ids = ("TEST-001", "LIC-A", "LIC-B", "LIC-C", "LIC-D")
        upsert_licitaciones([make_licitacion(id_externo=i) for i in ids])

    def test_reemplaza_sin_acumular_y_la_lista_vacia_borra(self):
        a, b = _adj(nif="B1", nombre="Empresa A"), _adj(nif="B2", nombre="Empresa B")
        for items, quedan in (
            ([a], ["Empresa A"]),
            ([a], ["Empresa A"]),
            ([b], ["Empresa B"]),
            ([], []),
        ):
            assert replace_adjudicaciones("TEST-001", items) == (len(items), 0)
            assert [n for (n,) in _consulta("SELECT nombre FROM adjudicaciones")] == quedan

    @pytest.mark.parametrize("camino", ["simple", "batch", "batch_fila_a_fila"])
    def test_replace_adjudicaciones_conserva_primera_extraccion(self, camino):
        """v185: la reingesta re-sella ``fecha_extraccion`` y conserva ``primera_extraccion``.

        La alerta de competidores decide «nueva» por ``primera_extraccion``: si el
        reemplazo la moviera, cada reingesta repetiría el aviso. ``batch_fila_a_fila``
        mete una fila inválida para forzar el camino lento, que deshace el DELETE.
        """
        antes, ahora = "2026-01-01T00:00:00+00:00", "2026-11-16T12:00:00+00:00"

        def reemplazar(items: list[Adjudicacion]) -> None:
            if camino == "simple":
                replace_adjudicaciones("TEST-001", items)
            else:
                replace_adjudicaciones_batch({"TEST-001": items})

        reemplazar([_adj(fecha_extraccion=antes)])
        segunda = [_adj(fecha_extraccion=ahora), _adj(nif="B22222222", fecha_extraccion=ahora)]
        if camino == "batch_fila_a_fila":
            segunda.append(
                _adj(nif="B33333333", fecha_extraccion=ahora, fecha_adjudicacion="01/01/2026")
            )
        reemplazar(segunda)

        assert _consulta(
            "SELECT nif, fecha_extraccion, primera_extraccion FROM adjudicaciones ORDER BY nif"
        ) == [("B11111111", ahora, antes), ("B22222222", ahora, ahora)]

    @pytest.mark.parametrize("nombre", ["EMPRESA DOS SL", "UNIQUE OBRAS SL"])
    def test_replace_adjudicaciones_drops_constraint_violation(self, nombre):
        """Una fecha no ISO viola el CHECK: la fila cuenta como descarte y entra en la DLQ con
        lo necesario para reintentarla; no se pierde en silencio, tampoco si su texto se
        parece al mensaje de un duplicado."""
        antes = _descartes()
        mala = _adj(
            nif="B22222222",
            nombre=nombre,
            importe_adjudicado=2000.0,
            fecha_adjudicacion="15/01/2025",
        )

        assert replace_adjudicaciones(
            "TEST-001", [_adj(), mala], run_id="run-42", fuente="placsp"
        ) == (1, 1)

        assert _descartes() - antes == 1.0
        ((*dlq, tipo, mensaje),) = _consulta(
            "SELECT scope, payload_ref, fuente, run_id, error_type, error_message "
            "FROM failed_extractions"
        )
        assert dlq == ["adjudicacion", "TEST-001:B22222222:2000.0", "placsp", "run-42"]
        assert tipo == "IntegrityError" or tipo.endswith("Violation")
        assert "constraint" in mensaje.lower()

    @pytest.mark.parametrize(
        ("nif", "persisten"), [("B33333333", 1), (None, 2)], ids=["con_nif", "sin_nif"]
    )
    def test_replace_adjudicaciones_unique_dedup_does_not_hit_dlq(self, nif, persisten):
        """Un duplicado intra-XML es dedup benigno, no pérdida. Sin NIF no hay duplicado: la
        dedup en memoria tiene que tratar NULL como SQL, no como ``None == None``."""
        iguales = [_adj(nif=nif, nombre=n) for n in ("Empresa A", "Empresa B")]

        assert replace_adjudicaciones("TEST-001", iguales) == (persisten, 0)
        assert _contar("adjudicaciones") == persisten
        assert _contar("failed_extractions") == 0

    def test_replace_adjudicaciones_batch_violation_does_not_abort(self):
        batch = {
            "LIC-A": [
                _adj("LIC-A", nif="A1"),
                _adj("LIC-A", nif="A2", fecha_adjudicacion="bad"),
            ],
            "LIC-B": [_adj("LIC-B", nif="B1")],
        }

        # (persistidas, descartadas, licitaciones con error inesperado)
        assert replace_adjudicaciones_batch(batch, run_id="r", fuente="placsp") == (2, 1, 0)

    def test_replace_adjudicaciones_batch_dedups_across_licitaciones(self):
        """La dedup es por licitación: el mismo NIF e importe en dos son filas legítimas."""
        batch = {"LIC-A": [_adj("LIC-A"), _adj("LIC-A")], "LIC-B": [_adj("LIC-B")]}

        assert replace_adjudicaciones_batch(batch) == (2, 0, 0)
        assert _contar("adjudicaciones") == 2

    def test_la_misma_empresa_e_importe_en_dos_lotes_persisten_las_dos(self):
        """Antes de v65 la unique sin lote descartaba una en silencio."""
        lotes = replace_lotes(
            "TEST-001", [Lote(licitacion_id="TEST-001", numero=n) for n in ("1", "2")]
        )

        adjudicadas = [_adj(lote_id=lotes[n]) for n in ("1", "2")]
        assert replace_adjudicaciones("TEST-001", adjudicadas) == (2, 0)
        assert _contar("adjudicaciones") == 2

    def test_replace_adjudicaciones_batch_error_inesperado_no_tumba_el_resto(self, monkeypatch):
        """Un error que no es de constraint en el camino lento no envenena la transacción: las
        demás se escriben, los contadores dicen lo que quedó en la BD y la licitación que
        falló conserva sus adjudicaciones anteriores."""
        replace_adjudicaciones("LIC-C", [_adj("LIC-C", nif="VIEJA")])
        real = up._insert_adj_rowwise

        def _rompe_en_c(c, lic_id, rows, failures):
            if lic_id == "LIC-C":
                c.execute("SELECT 1/0")
            return real(c, lic_id, rows, failures)

        monkeypatch.setattr(up, "_insert_adj_rowwise", _rompe_en_c)
        batch = {
            "LIC-A": [_adj("LIC-A", nif="A1")],
            # La violación CHECK manda el lote entero al camino lento.
            "LIC-B": [_adj("LIC-B", nif="B1", fecha_adjudicacion="bad")],
            "LIC-C": [_adj("LIC-C", nif="C1")],
            "LIC-D": [_adj("LIC-D", nif="D1")],
        }

        assert replace_adjudicaciones_batch(batch) == (2, 1, 1)
        assert _consulta(
            "SELECT licitacion_id, nif FROM adjudicaciones ORDER BY licitacion_id"
        ) == [("LIC-A", "A1"), ("LIC-C", "VIEJA"), ("LIC-D", "D1")]

    def test_replace_adjudicaciones_batch_no_cuenta_descartes_de_una_licitacion_deshecha(
        self, monkeypatch
    ):
        """El descarte de una licitación que luego se deshace (``ROLLBACK TO SAVEPOINT``) no
        llegó a la BD: no sube la métrica, igual que no llega a la DLQ."""
        antes = _descartes()
        real = up._insert_adj_rowwise

        def _rompe_tras_descartar_en_c(c, lic_id, rows, failures):
            resultado = real(c, lic_id, rows, failures)
            if lic_id == "LIC-C":
                c.execute("SELECT 1/0")
            return resultado

        monkeypatch.setattr(up, "_insert_adj_rowwise", _rompe_tras_descartar_en_c)
        batch = {
            "LIC-B": [_adj("LIC-B", nif="B1", fecha_adjudicacion="bad")],
            "LIC-C": [
                _adj("LIC-C", nif="C0", fecha_adjudicacion="bad"),
                _adj("LIC-C", nif="C1"),
            ],
        }

        assert replace_adjudicaciones_batch(batch) == (0, 1, 1)
        assert _descartes() - antes == 1.0


def test_ingesta_no_hace_un_round_trip_por_fila(monkeypatch):
    """Cada sentencia es un viaje de red contra una BD remota. Fila a fila, este lote costaba
    más de 300; agrupado, unas pocas decenas. El umbral es holgado a propósito."""
    viajes = 0
    real_connect = up.connect

    class _Proxy:
        def __init__(self, conn):
            self._conn = conn

        def __getattr__(self, nombre):
            nonlocal viajes
            viajes += nombre in ("execute", "executemany")
            return getattr(self._conn, nombre)

    class _Contando:
        def __enter__(self):
            self._cm = real_connect()
            return _Proxy(self._cm.__enter__())

        def __exit__(self, *a):
            return self._cm.__exit__(*a)

    monkeypatch.setattr(up, "connect", _Contando)
    ids = [f"RT-{i}" for i in range(50)]

    upsert_licitaciones_with_history([make_licitacion(id_externo=i) for i in ids], source="test")
    replace_adjudicaciones_batch({i: [_adj(i, nif="B1"), _adj(i, nif="B2")] for i in ids})

    assert 0 < viajes < 150 / 4, f"{viajes} viajes para 150 filas"


class TestReplaceLotes:
    def test_devuelve_los_ids_reemplaza_sin_acumular_y_vacia(self):
        upsert_licitaciones([make_licitacion()])
        lotes = [
            Lote(licitacion_id="TEST-001", numero=n, titulo=f"Lote {n}", importe=1000.0)
            for n in ("1", "2")
        ]

        ids = replace_lotes("TEST-001", lotes)
        assert set(ids) == {"1", "2"}
        assert isinstance(ids["1"], int)
        assert ids["1"] != ids["2"]

        replace_lotes("TEST-001", lotes)
        assert _contar("lotes") == 2
        assert replace_lotes("TEST-001", []) == {}
        assert _contar("lotes") == 0

    def test_replace_lotes_batch_multiple_licitaciones(self):
        numeros = {"LIC-A": ("1",), "LIC-B": ("1", "2")}
        upsert_licitaciones([make_licitacion(id_externo=i) for i in numeros])

        ids = replace_lotes_batch(
            {i: [Lote(licitacion_id=i, numero=n) for n in ns] for i, ns in numeros.items()}
        )

        assert {i: set(por_numero) for i, por_numero in ids.items()} == {
            "LIC-A": {"1"},
            "LIC-B": {"1", "2"},
        }
        # El mismo número en dos licitaciones son ids distintos (PK global).
        assert ids["LIC-A"]["1"] != ids["LIC-B"]["1"]


class TestPrimeraExtraccion:
    """``primera_extraccion`` (v100): el primer avistamiento, que decide «publicación nueva»."""

    COLUMNAS = "primera_extraccion, fecha_extraccion, primera_extraccion_ts"

    @LOS_DOS_CAMINOS
    def test_primera_extraccion_se_escribe_en_el_insert_y_no_se_mueve(self, camino):
        """Es la hora de la escritura, no la del parseo (``fecha_extraccion``): el conector
        parsea un lote entero antes de escribirlo, y una fila que commitea con una hora
        vieja puede caer bajo el cursor del aviso, que ya pasó."""
        antes = datetime.now(UTC)
        _ingerir(camino, make_licitacion(fecha_extraccion="2026-09-01T08:00:00+00:00"))
        despues = datetime.now(UTC)
        primera, _, primera_ts = _leer(self.COLUMNAS)
        assert antes <= datetime.fromisoformat(primera) <= despues
        assert primera_ts == a_timestamptz(primera)

        reingesta = "2026-10-01T08:00:00+00:00"
        _ingerir(camino, make_licitacion(fecha_extraccion=reingesta, estado="ADJ"))

        assert _leer(self.COLUMNAS) == (primera, reingesta, primera_ts)

    def test_primera_extraccion_explicita_se_respeta(self):
        explicita = "2025-01-01T00:00:00+00:00"
        _ingerir("con_historial", make_licitacion(primera_extraccion=explicita))

        assert _leer(self.COLUMNAS)[0] == explicita

    def test_reingesta_no_rellena_una_primera_extraccion_nula(self):
        """Ponerle la fecha de hoy la haría pasar por «publicación nueva»: eso lo cura una
        migración de relleno, no el upsert."""
        _ingerir("con_historial", make_licitacion())
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET primera_extraccion = NULL, primera_extraccion_ts = NULL"
            )
        _ingerir("con_historial", make_licitacion(estado="ADJ"))

        primera, _, primera_ts = _leer(self.COLUMNAS)
        assert (primera, primera_ts) == (None, None)


def test_upsert_con_historial_cuenta_la_colision_de_organo():
    """El detector de colisión PLACSP (fase A del RFC de identidad) corre en el camino real
    de ingesta."""

    def colisiones() -> float:
        return _metrica("placsp_colision_expediente_total", fuente="placsp")

    antes = colisiones()
    for organo, nuevas in (("ORG-1", 0), ("ORG-1", 0), ("ORG-2", 1)):
        _ingerir("con_historial", make_licitacion(organo_ref_fuente=organo))
        assert colisiones() == antes + nuevas
