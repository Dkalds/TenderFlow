"""El camino precalculado del overview cuenta lo mismo que el camino en vivo.

`/analytics/overview` y `/analytics/resumen/hoy` dejaron de agregar la tabla
entera en cada fallo de caché: los valores globales los deja el precálculo de
KPIs tras cada ingesta y las ventanas de horas se resuelven por índice. Eso solo
es aceptable si las dos ramas dan el mismo número, así que aquí se comparan
entre sí sobre el mismo corpus — nunca contra cifras escritas a mano, que se
quedarían obsoletas en cuanto cambie el seed.

El corpus incluye a propósito los casos que distinguen una rama de la otra: un
importe justo por debajo del P75, un expediente cerrado con importe alto, un
plazo ya vencido, fechas malformadas que el guard tiene que excluir, y una CCAA
en blanco (que `COUNT(DISTINCT)` sí cuenta y un selector de filtros no).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters

# Instantes de referencia: fijos, para que el resultado no dependa del reloj.
HOY_ISO = "2026-08-12T10:00:00+00:00"
LIMITE_48H_ISO = "2026-08-14T10:00:00+00:00"
HACE_24H_ISO = "2026-08-11T10:00:00+00:00"

# (id, estado, fecha_publicacion, fecha_limite, importe, ccaa)
_FILAS = (
    # Abierta, en plazo y por encima del P75: la única "caliente".
    ("SNAP-CALIENTE", "ADM", "2026-08-01", "2026-09-01", 1_000_000.0, "Madrid"),
    # Publicada y vence dentro de 48 h, pero su importe queda bajo el P75.
    (
        "SNAP-VENCE",
        "PUB",
        "2026-08-11T12:00:00+00:00",
        "2026-08-13T00:00:00+00:00",
        950_000.0,
        "Cataluña",
    ),
    # Abierta y en plazo, importe irrelevante.
    ("SNAP-BARATA", "PUB", "2026-08-01", "2026-09-01", 10.0, "Madrid"),
    # Importe alto pero adjudicada: el estado la deja fuera de "calientes".
    ("SNAP-CERRADA", "ADJ", "2026-08-01", "2026-09-01", 900_000.0, ""),
    # Plazo ya pasado.
    ("SNAP-VENCIDA", "PUB", "2026-07-01", "2026-08-01", 700_000.0, "Andalucía"),
    # Cerrada con el plazo dentro de las 48 h: "vencen_48h" no la cuenta. Antes
    # contaba por plazo sin mirar el estado, y una resuelta salía en la cola
    # roja del Resumen.
    ("SNAP-48H", "RES", "2026-08-01", "2026-08-13T09:00:00+00:00", 5.0, None),
    # Fechas fuera de rango: el _iso_guard tiene que descartarla pese al importe.
    ("SNAP-FECHA-MALA", "PUB", "0001-01-01", "9999-12-31", 999_999.0, "Madrid"),
    # Publicada en las últimas 24 h y sin plazo propio.
    ("SNAP-NUEVA", "PUB", "2026-08-11T18:00:00+00:00", None, 400_000.0, "Galicia"),
)


@pytest.fixture()
def snapshot_db(tmp_db):
    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        for id_externo, estado, pub, limite, importe, ccaa in _FILAS:
            conn.execute(
                "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
                "fecha_limite, fecha_extraccion, tecnologia, importe, ccaa, cpv, "
                "organo_contratacion) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    id_externo,
                    f"Licitación {id_externo}",
                    estado,
                    pub,
                    limite,
                    "2026-08-11T00:00:00+00:00",
                    "SAP",
                    importe,
                    ccaa,
                    "72000000",
                    "Ministerio",
                ),
            )
    return db_mod


# ---------------------------------------------------------------------------
# overview_para_hoy: rama rápida contra rama en vivo
# ---------------------------------------------------------------------------


def test_para_hoy_precalculado_cuenta_lo_mismo_que_en_vivo(snapshot_db):
    """Inyectar P75 y activas no cambia ninguno de los cuatro contadores.

    Es el invariante de la partición: se cambió el plan de ejecución —de un CTE
    materializado sobre 1,64 M filas a tres consultas por rango— y no la
    pregunta. El oráculo es la propia rama en vivo sobre el mismo corpus.
    """
    repo = AggregateRepository()
    sin_filtros = LicitacionesFilters()

    en_vivo = repo.overview_para_hoy(
        sin_filtros, hoy_iso=HOY_ISO, limite_48h_iso=LIMITE_48H_ISO, hace_24h_iso=HACE_24H_ISO
    )
    precalculado = repo.overview_para_hoy(
        sin_filtros,
        hoy_iso=HOY_ISO,
        limite_48h_iso=LIMITE_48H_ISO,
        hace_24h_iso=HACE_24H_ISO,
        p75=repo.importe_p75(),
        total_activas=repo.count_total_activas(),
    )
    con_la_lista = repo.overview_para_hoy(
        sin_filtros,
        hoy_iso=HOY_ISO,
        limite_48h_iso=LIMITE_48H_ISO,
        hace_24h_iso=HACE_24H_ISO,
        p75=repo.importe_p75(),
        total_activas=repo.count_total_activas(),
        vivos=repo.plazos_vivos(desde_iso=HOY_ISO[:10]),
    )

    assert precalculado == con_la_lista == en_vivo
    # Que no sea todo cero: un corpus donde ambas ramas devuelven nada no
    # demostraría gran cosa.
    assert en_vivo["calientes_hoy"] == 1, (
        "solo SNAP-CALIENTE supera el P75 estando abierta y en plazo"
    )
    assert en_vivo["vencen_48h"] == 1, "SNAP-VENCE sí; SNAP-48H está resuelta"
    assert en_vivo["nuevas_24h"] == 2
    # Las dos ramas publican el umbral con que contaron, y es el mismo.
    assert en_vivo["importe_p75"] == repo.importe_p75()
    assert en_vivo["total_activas"] == 6


@pytest.mark.parametrize(
    ("ahora", "limite", "en_plazo", "vence"),
    [
        # Sin hora publicada cuenta por días: de hoy a pasado mañana.
        ("2026-12-30T17:00:00+00:00", "2026-12-29", False, False),
        ("2026-12-30T17:00:00+00:00", "2026-12-30", True, True),
        ("2026-12-30T17:00:00+00:00", "2027-01-01", True, True),
        ("2026-12-30T17:00:00+00:00", "2027-01-02", True, False),
        # Una medianoche sin zona es una fecha sola, no una hora.
        ("2026-12-30T17:00:00+00:00", "2026-12-30T00:00:00", True, True),
        # Con hora, por el instante.
        ("2026-12-30T17:00:00+00:00", "2026-12-30T16:59:00+00:00", False, False),
        ("2026-12-30T17:00:00+00:00", "2026-12-30T17:30:00+00:00", True, True),
        ("2026-12-30T17:00:00+00:00", "2027-01-01T17:00:00+00:00", True, True),
        ("2026-12-30T17:00:00+00:00", "2027-01-01T17:01:00+00:00", True, False),
        # 00:10 del 31 en Madrid, todavía 30 en UTC: ayer ya no cuenta, y lo que
        # cierra a las 00:30 sí, aunque su texto en UTC lleve el día 30.
        ("2026-12-30T23:10:00+00:00", "2026-12-30", False, False),
        ("2026-12-30T23:10:00+00:00", "2026-12-30T23:30:00+00:00", True, True),
        ("2026-12-30T23:10:00+00:00", "2027-01-02", True, True),
        # En verano son dos horas, y el cambio de hora no mueve la cuenta de días.
        ("2026-08-12T22:10:00+00:00", "2026-08-12", False, False),
        ("2027-03-26T23:30:00+00:00", "2027-03-29", True, True),
        ("2027-03-26T23:30:00+00:00", "2027-03-30", True, False),
    ],
)
def test_un_plazo_sin_hora_cuenta_por_dias_en_los_tres_caminos(
    tmp_db, ahora, limite, en_plazo, vence
):
    """Comparado como texto, lo que cerraba hoy sin hora salía del recuento."""
    db_mod, _ = tmp_db
    with db_mod.connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
            "fecha_limite, fecha_extraccion, importe) "
            "VALUES ('PLAZO', 'Plazo', 'PUB', '2026-01-01', %s, '2026-01-01', 1000)",
            (limite,),
        )
    repo = AggregateRepository()
    momento = datetime.fromisoformat(ahora)
    ventana = {
        "hoy_iso": ahora,
        "limite_48h_iso": (momento + timedelta(hours=48)).isoformat(),
        "hace_24h_iso": (momento - timedelta(hours=24)).isoformat(),
    }
    globales = {"p75": repo.importe_p75(), "total_activas": repo.count_total_activas()}
    vivos = repo.plazos_vivos(desde_iso=momento.date().isoformat())
    filtros = LicitacionesFilters()

    for extra in ({}, globales, {**globales, "vivos": vivos}):
        contado = repo.overview_para_hoy(filtros, **ventana, **extra)
        assert (contado["calientes_hoy"], contado["vencen_48h"]) == (en_plazo, vence), extra


@pytest.mark.parametrize("status", ["pending", "confirmed"])
def test_una_republicacion_no_mueve_ninguna_cifra(snapshot_db, status):
    """El listado esconde la copia (ADR-026 D23): ni contadores ni percentiles la ven.

    La copia entraría en los tres contadores, en el P75 y en los percentiles del
    Radar, así que basta con que una sola consulta la olvide para que falle.
    """
    repo = AggregateRepository()

    def _cifras():
        rama = {
            "hoy_iso": HOY_ISO,
            "limite_48h_iso": LIMITE_48H_ISO,
            "hace_24h_iso": HACE_24H_ISO,
        }
        globales = {"p75": repo.importe_p75(), "total_activas": repo.count_total_activas()}
        vivos = repo.plazos_vivos(desde_iso=HOY_ISO[:10])
        filtros = LicitacionesFilters()
        return (
            repo.overview_para_hoy(filtros, **rama),
            repo.overview_para_hoy(filtros, **rama, **globales),
            repo.overview_para_hoy(filtros, **rama, **globales, vivos=vivos),
            repo.importe_percentiles_universo(hoy_iso=HOY_ISO[:10]),
            repo.importe_percentiles(),
        )

    antes = _cifras()
    assert antes[0] == antes[1] == antes[2]
    with snapshot_db.connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
            "fecha_limite, fecha_extraccion, importe) VALUES ('SNAP-COPIA', 'Copia', 'PUB', "
            "'2026-08-11T18:00:00+00:00', '2026-08-13T00:00:00+00:00', "
            "'2026-08-11T00:00:00+00:00', 2000000)"
        )
        conn.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, status) "
            "VALUES ('SNAP-COPIA', 'SNAP-CALIENTE', %s)",
            (status,),
        )

    assert _cifras() == antes


@pytest.mark.parametrize(("status", "cuenta"), [("confirmed", False), ("pending", True)])
def test_un_duplicado_confirmado_no_mueve_los_indicadores_de_competencia(
    snapshot_db, status, cuenta
):
    """Métrica (ADR-026 D23): solo ``confirmed`` sale; ``pending`` sigue contando."""
    repo = AggregateRepository()
    adjudicacion = (
        "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
        "fecha_adjudicacion, n_ofertas_recibidas, es_pyme, fecha_extraccion) "
        "VALUES (%s, %s, %s, %s, %s, %s, '2026-02-01')"
    )
    with snapshot_db.connect() as conn:
        conn.execute(
            "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
            "fecha_extraccion) VALUES ('COMP-A', 'A', 'ADJ', '2026-01-01', '2026-01-01'), "
            "('COMP-B', 'B', 'ADJ', '2026-01-01', '2026-01-01'), "
            "('COMP-COPIA', 'A', 'ADJ', '2025-01-01', '2026-01-01')"
        )
        conn.execute(adjudicacion, ("COMP-A", "ALFA SA", 100.0, "2026-02-01", 1, 1))
        conn.execute(adjudicacion, ("COMP-B", "BETA SL", 100.0, "2026-02-01", 4, 0))
    antes = repo.overview_adjudicaciones_indicadores()
    with snapshot_db.connect() as conn:
        conn.execute(adjudicacion, ("COMP-COPIA", "ALFA SA", 100.0, "2026-02-01", 1, 1))
        conn.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, status) "
            "VALUES ('COMP-COPIA', 'COMP-A', %s)",
            (status,),
        )
    despues = repo.overview_adjudicaciones_indicadores()

    # Con la copia contada se mueven los seis: ninguna consulta puede olvidarla.
    assert {k for k in antes if antes[k] != despues[k]} == (set(antes) if cuenta else set())


def test_los_plazos_vivos_se_guardan_y_quitan_el_recorrido(snapshot_db, monkeypatch):
    """Lo leído es lo que da la consulta, y ni el Resumen ni el Radar la repiten."""
    from db.repositories.kpi_snapshots import read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute
    from services.analytics import scoring_signals

    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat(timespec="seconds")
    with snapshot_db.connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET fecha_limite = %s WHERE id_externo IN "
            "('SNAP-CALIENTE', 'SNAP-VENCE', 'SNAP-BARATA', 'SNAP-CERRADA')",
            (manana,),
        )
    hoy = datetime.now(UTC).date().isoformat()
    repo = AggregateRepository()
    en_vivo = repo.importe_percentiles_universo(hoy_iso=hoy)

    run_kpi_precompute()
    snap = read_overview_snapshot()

    assert snap is not None
    assert snap.vivos == repo.plazos_vivos(desde_iso=hoy)
    assert scoring_signals._percentiles_de(snap.vivos, hoy) == pytest.approx(en_vivo)
    assert en_vivo[2] == 3

    def _recalculado(*_a, **_kw):
        raise AssertionError("recalculado en vivo")

    monkeypatch.setattr(AggregateRepository, "importe_percentiles_universo", _recalculado)
    assert not scoring_signals._load_importe_percentiles_raw().degradada


def test_para_hoy_con_filtros_ignora_los_valores_precalculados(snapshot_db):
    """Con un filtro activo, el P75 global no aplica y se recalcula todo.

    Aplicarlo sería servir el umbral de la tabla entera a una pregunta sobre un
    subconjunto: el número saldría plausible y sería falso.
    """
    repo = AggregateRepository()
    filtrado = LicitacionesFilters(ccaa="Madrid")

    con_snapshot = repo.overview_para_hoy(
        filtrado,
        hoy_iso=HOY_ISO,
        limite_48h_iso=LIMITE_48H_ISO,
        hace_24h_iso=HACE_24H_ISO,
        p75=repo.importe_p75(),
        total_activas=repo.count_total_activas(),
    )
    en_vivo = repo.overview_para_hoy(
        filtrado, hoy_iso=HOY_ISO, limite_48h_iso=LIMITE_48H_ISO, hace_24h_iso=HACE_24H_ISO
    )

    assert con_snapshot == en_vivo
    assert con_snapshot["total_activas"] == 3, "Madrid tiene tres abiertas, no las seis globales"


@pytest.mark.parametrize("importe", [None, 0.0])
def test_para_hoy_sin_p75_no_toma_el_atajo(snapshot_db, importe):
    """Un corpus sin importes deja el P75 en None y la rama rápida no aplica.

    Un 0 es «no informado»: con él el umbral salía 0 y contaba todas las filas.
    """
    repo = AggregateRepository()
    with snapshot_db.connect() as conn:
        conn.execute("UPDATE licitaciones SET importe = %s", (importe,))

    assert repo.importe_p75() is None
    resultado = repo.overview_para_hoy(
        LicitacionesFilters(),
        hoy_iso=HOY_ISO,
        limite_48h_iso=LIMITE_48H_ISO,
        hace_24h_iso=HACE_24H_ISO,
        p75=repo.importe_p75(),
        total_activas=repo.count_total_activas(),
    )
    assert resultado["calientes_hoy"] == 0


# ---------------------------------------------------------------------------
# loose index scan
# ---------------------------------------------------------------------------


def test_ccaa_cubiertas_equivale_a_count_distinct(snapshot_db):
    """El salto por el btree cuenta lo mismo que COUNT(DISTINCT), con '' incluida.

    La cadena vacía es justo donde las dos semillas del loose scan divergen:
    ``COUNT(DISTINCT)`` solo ignora NULL, así que ``SNAP-CERRADA`` con
    ``ccaa = ''`` cuenta como un valor más. Arrancar en ``ccaa > ''`` —lo que
    hace la variante que alimenta los selectores de filtro— devolvería uno
    menos.
    """
    repo = AggregateRepository()
    with snapshot_db.connect() as conn:
        esperado = conn.execute("SELECT COUNT(DISTINCT ccaa) FROM licitaciones").fetchone()[0]

    assert repo.overview_ccaa_cubiertas(LicitacionesFilters()) == esperado
    assert esperado == 5, "Madrid, Cataluña, Andalucía, Galicia y la cadena vacía"


def test_filtros_excluyen_la_ccaa_vacia(snapshot_db):
    """El selector de filtros no ofrece la cadena vacía como opción."""
    from db.repositories.licitaciones import LicitacionRepository

    opciones = LicitacionRepository().get_filter_options()

    assert opciones["ccaa"] == ["Andalucía", "Cataluña", "Galicia", "Madrid"]
    assert "" not in opciones["ccaa"]


def test_get_filter_options_usa_los_cpv_inyectados(snapshot_db):
    """La lista de CPV precalculada sustituye al cálculo, sin tocar las otras."""
    from db.repositories.licitaciones import LicitacionRepository

    repo = LicitacionRepository()
    en_vivo = repo.get_filter_options()
    inyectado = repo.get_filter_options(cpv_values=["11111111", "22222222"])

    assert en_vivo["cpv"] == ["72000000"]
    assert inyectado["cpv"] == ["11111111", "22222222"]
    assert inyectado["ccaa"] == en_vivo["ccaa"]


# ---------------------------------------------------------------------------
# Ida y vuelta por kpi_snapshots
# ---------------------------------------------------------------------------


def test_snapshot_persistido_coincide_con_el_calculo_en_vivo(snapshot_db):
    """Tras el precálculo, lo leído es lo mismo que devuelve el repository."""
    from db.repositories.kpi_snapshots import read_meta_cpv, read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()

    repo = AggregateRepository()
    snap = read_overview_snapshot()

    assert snap is not None
    assert snap.kpis == repo.overview_kpis(LicitacionesFilters())
    assert snap.importe_p75 == repo.importe_p75()
    assert snap.total_activas == repo.count_total_activas()
    assert snap.adj_indicadores == repo.overview_adjudicaciones_indicadores()
    assert read_meta_cpv() == ["72000000"]


def test_snapshot_caducado_se_ignora(snapshot_db):
    """Pasado el umbral de frescura se vuelve al cálculo en vivo.

    Servir cifras de anteayer como si fueran de hoy es peor que tardar: el
    consumidor tiene que poder distinguir "no hay snapshot" de "hay uno viejo".
    """
    from db.repositories.kpi_snapshots import read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        conn.execute("UPDATE kpi_snapshots SET computed_at = %s", ("2020-01-01T00:00:00+00:00",))

    assert read_overview_snapshot() is None
    assert read_overview_snapshot(max_age_seconds=10**9) is not None


def test_snapshot_incompleto_se_ignora(snapshot_db):
    """Si falta una métrica no se sirve un snapshot a medias."""
    from db.repositories.kpi_snapshots import OV_IMPORTE_P75, read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        conn.execute("DELETE FROM kpi_snapshots WHERE metrica = %s", (OV_IMPORTE_P75,))

    assert read_overview_snapshot() is None


def test_snapshot_con_json_corrupto_degrada_esa_pieza(snapshot_db):
    """Un JSON ilegible anula su métrica, no el snapshot entero ni el endpoint."""
    from db.repositories.kpi_snapshots import OV_KPIS, read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        conn.execute(
            "UPDATE kpi_snapshots SET valor_text = %s WHERE metrica = %s",
            ("{esto no es json", OV_KPIS),
        )

    snap = read_overview_snapshot()
    assert snap is not None
    assert snap.kpis is None
    assert snap.importe_p75 is not None, "las demás métricas siguen siendo utilizables"


def test_snapshot_al_que_le_faltan_claves_se_descarta(snapshot_db):
    """Un JSON válido pero incompleto tampoco vale: el servicio haría KeyError."""
    from db.repositories.kpi_snapshots import OV_KPIS, read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        conn.execute(
            "UPDATE kpi_snapshots SET valor_text = %s WHERE metrica = %s",
            (json.dumps({"total": 1}), OV_KPIS),
        )

    snap = read_overview_snapshot()
    assert snap is not None
    assert snap.kpis is None


def test_snapshot_no_aplica_con_filtros(snapshot_db):
    """`read_overview_snapshot_for` solo devuelve algo si la pregunta es global."""
    from db.repositories.kpi_snapshots import read_overview_snapshot_for
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()

    assert read_overview_snapshot_for(LicitacionesFilters()) is not None
    assert read_overview_snapshot_for(LicitacionesFilters(ccaa="Madrid")) is None


_REPARTOS = (
    "overview_por_estado_y_embudo",
    "overview_por_mes",
    "overview_por_ccaa",
    "overview_top_organos",
    "overview_concentracion_organos",
)


def test_el_desglose_precalculado_es_lo_que_devuelve_cada_reparto(snapshot_db):
    """Ida y vuelta por JSON incluida: mismos valores y mismos tipos."""
    from db.repositories.kpi_snapshots import read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    snap = read_overview_snapshot()

    assert snap is not None
    assert snap.desglose is not None
    repo = AggregateRepository()
    sin_filtros = LicitacionesFilters()
    assert (
        snap.desglose["por_estado"],
        snap.desglose["conteos_embudo"],
    ) == repo.overview_por_estado_y_embudo(sin_filtros)
    assert snap.desglose["por_mes"] == repo.overview_por_mes(sin_filtros)
    assert snap.desglose["por_ccaa"] == repo.overview_por_ccaa(sin_filtros)
    assert snap.desglose["top_organos"] == repo.overview_top_organos(sin_filtros)
    assert snap.desglose["concentracion_organos"] == repo.overview_concentracion_organos(
        sin_filtros
    )


def test_con_desglose_los_repartos_no_se_recalculan(snapshot_db, monkeypatch):
    from scheduler.kpi_precompute import run_kpi_precompute
    from services.analytics.overview import OverviewFilters, get_overview

    en_vivo = get_overview(OverviewFilters())
    run_kpi_precompute()

    def _recalculado(*_a, **_kw):
        raise AssertionError("recalculado en vivo")

    for metodo in _REPARTOS:
        monkeypatch.setattr(AggregateRepository, metodo, _recalculado)

    assert get_overview(OverviewFilters()).model_dump() == en_vivo.model_dump()


@pytest.mark.parametrize("valor_text", [None, "{roto", '{"por_estado": []}'])
def test_sin_desglose_utilizable_el_resto_del_snapshot_sirve(snapshot_db, valor_text):
    """Lo que deja la versión anterior del código, o una fila ilegible, no tira el snapshot."""
    from db.repositories.kpi_snapshots import OV_DESGLOSE, read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute
    from services.analytics.overview import OverviewFilters, get_overview

    en_vivo = get_overview(OverviewFilters())
    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        if valor_text is None:
            conn.execute("DELETE FROM kpi_snapshots WHERE metrica = %s", (OV_DESGLOSE,))
        else:
            conn.execute(
                "UPDATE kpi_snapshots SET valor_text = %s WHERE metrica = %s",
                (valor_text, OV_DESGLOSE),
            )

    snap = read_overview_snapshot()
    assert snap is not None
    assert snap.desglose is None
    assert snap.kpis is not None
    assert get_overview(OverviewFilters()).model_dump() == en_vivo.model_dump()


def test_un_desglose_que_falla_no_deja_la_pasada_sin_snapshot(snapshot_db, monkeypatch):
    """El fallo es de SQL de verdad: sin punto de guardado abortaría la transacción."""
    from db.repositories.kpi_snapshots import read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    def _roto(_self, _filtros, *, conn):
        conn.execute("SELECT 1 / 0")

    monkeypatch.setattr(AggregateRepository, "overview_por_mes", _roto)
    run_kpi_precompute()

    snap = read_overview_snapshot()
    assert snap is not None
    assert snap.desglose is None
    assert snap.kpis is not None


def test_overview_da_el_mismo_resultado_con_y_sin_snapshot(snapshot_db):
    """El endpoint completo no cambia de respuesta por leer el precálculo."""
    from services.analytics.overview import OverviewFilters, get_overview

    # El corpus es de fechas fijas: sin esto, la comparación de 30 días sería 0 con 0.
    with snapshot_db.connect() as conn:
        for id_externo, dias in (("SNAP-CALIENTE", 5), ("SNAP-BARATA", 6), ("SNAP-VENCE", 40)):
            conn.execute(
                "UPDATE licitaciones SET fecha_publicacion = %s WHERE id_externo = %s",
                ((datetime.now(UTC) - timedelta(days=dias)).date().isoformat(), id_externo),
            )
    sin_snapshot = get_overview(OverviewFilters())
    assert (sin_snapshot.licitaciones_30d, sin_snapshot.yoy_delta) == (2, 100.0)

    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    con_snapshot = get_overview(OverviewFilters())

    assert con_snapshot.model_dump() == sin_snapshot.model_dump()

    # Y sale de lo guardado: con la tabla vacía, la comparación sigue siendo la de la pasada.
    with snapshot_db.connect() as conn:
        conn.execute("DELETE FROM licitaciones")
    guardado = get_overview(OverviewFilters())
    assert (guardado.licitaciones_30d, guardado.importe_30d, guardado.yoy_delta) == (
        sin_snapshot.licitaciones_30d,
        sin_snapshot.importe_30d,
        sin_snapshot.yoy_delta,
    )


@pytest.mark.parametrize("horas", [0, 12])
def test_la_comparacion_de_30_dias_sale_del_snapshot_con_los_mismos_bordes(
    snapshot_db, monkeypatch, horas
):
    """Los cortes son los de la petición, aunque la pasada sea de ``horas`` antes."""
    from db.repositories.aggregates import overview as repo_overview
    from db.repositories.kpi_snapshots import read_overview_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute

    ahora = datetime.now(UTC) + timedelta(hours=horas)
    cortes = {
        "hace_30d_iso": (ahora - timedelta(days=30)).isoformat(),
        "hace_60d_iso": (ahora - timedelta(days=60)).isoformat(),
    }
    corte_30, corte_60 = cortes.values()
    filas = [
        # Dos con la misma fecha: el snapshot las guarda sumadas.
        ("YOY-FUTURA-A", (ahora + timedelta(days=5)).date().isoformat(), 7.0),
        ("YOY-FUTURA-B", (ahora + timedelta(days=5)).date().isoformat(), 5.0),
        ("YOY-SIN-IMPORTE", (ahora - timedelta(days=2)).isoformat(), None),
        # Justo en cada corte, y el mismo día un instante antes. Un día sin hora
        # queda por debajo del corte de ese día.
        ("YOY-EN-30", corte_30, 10.0),
        ("YOY-ANTES-30", (ahora - timedelta(days=30, seconds=1)).isoformat(), 100.0),
        ("YOY-DIA-30", corte_30[:10], 100.0),
        ("YOY-EN-60", corte_60, 100.0),
        ("YOY-ANTES-60", (ahora - timedelta(days=60, seconds=1)).isoformat(), 1000.0),
        ("YOY-DIA-60", corte_60[:10], 1000.0),
        ("YOY-ILEGIBLE", "9999-01-01", 1000.0),
    ]
    with snapshot_db.connect() as conn:
        conn.execute("DELETE FROM licitaciones")
        for id_externo, publicada, importe in filas:
            conn.execute(
                "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
                "importe, fecha_extraccion) VALUES (%s, 'x', 'PUB', %s, %s, '2026-09-01')",
                (id_externo, publicada, importe),
            )
    repo = AggregateRepository()
    en_vivo = repo.overview_yoy_and_recent(LicitacionesFilters(), **cortes)
    assert en_vivo == {"lics_30d": 4.0, "lics_prev30d": 3.0, "importe_30d": 22.0}

    run_kpi_precompute()
    snap = read_overview_snapshot()
    assert snap is not None
    assert snap.publicadas is not None

    def _abre_la_base():
        raise AssertionError("recalculado en vivo")

    monkeypatch.setattr(repo_overview, "connect_read", _abre_la_base)
    precalculado = repo.overview_yoy_and_recent(
        LicitacionesFilters(), **cortes, publicadas=snap.publicadas
    )
    assert precalculado == en_vivo


def test_la_comparacion_de_30_dias_con_filtros_ignora_el_snapshot(snapshot_db):
    """La lista es de la tabla entera: con un filtro daría la cifra de otra pregunta."""
    cortes = {"hace_30d_iso": "2026-07-13", "hace_60d_iso": "2026-06-13"}
    filtros = LicitacionesFilters(ccaa="Galicia")
    repo = AggregateRepository()
    publicadas = repo.publicadas_por_fecha(desde_iso="2026-06-13")

    assert repo.overview_yoy_and_recent(filtros, **cortes, publicadas=publicadas) == {
        "lics_30d": 1.0,
        "lics_prev30d": 0.0,
        "importe_30d": 400_000.0,
    }


# ---------------------------------------------------------------------------
# Indicadores de adjudicaciones con filtros y variantes por tecnología (2026-09)
# ---------------------------------------------------------------------------


def test_con_filtros_los_indicadores_salen_del_snapshot(snapshot_db):
    """Con cualquier filtro, la fila global de indicadores sustituye al cálculo en vivo.

    El doble del cálculo en vivo revienta si se le llama: si el overview
    filtrado siguiera recalculando la pieza, el test caería aquí.
    """
    from unittest.mock import patch

    from db.repositories.kpi_snapshots import read_adj_indicadores_snapshot
    from scheduler.kpi_precompute import run_kpi_precompute
    from services.analytics.overview import OverviewFilters, get_overview

    run_kpi_precompute()
    repo = AggregateRepository()

    assert read_adj_indicadores_snapshot() == repo.overview_adjudicaciones_indicadores()
    with patch(
        "services.analytics.overview._adj_indicadores",
        side_effect=AssertionError("recalculado en vivo"),
    ):
        resultado = get_overview(OverviewFilters(ccaa="Madrid"))
    assert resultado.hhi == repo.overview_adjudicaciones_indicadores()["hhi"]


def test_variante_por_tecnologia_coincide_con_el_calculo_en_vivo(snapshot_db):
    """La variante precalculada de SAP es lo que el repositorio devuelve con ese filtro."""
    from datetime import UTC, datetime, timedelta

    from db.repositories.kpi_snapshots import read_overview_snapshot_for
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    repo = AggregateRepository()
    filtros = LicitacionesFilters(tecnologia="SAP")

    snap = read_overview_snapshot_for(filtros)

    assert snap is not None
    assert snap.dimension == "tecnologia:SAP"
    assert snap.kpis == repo.overview_kpis(filtros)
    hace_365d = (datetime.now(UTC) - timedelta(days=365)).isoformat()
    assert snap.tasa_anulacion == repo.overview_tasa_anulacion(filtros, hace_365d_iso=hace_365d)
    assert snap.adj_indicadores == repo.overview_adjudicaciones_indicadores()
    assert snap.importe_p75 is None
    assert snap.total_activas is None


def test_la_variante_no_se_sirve_a_otras_preguntas(snapshot_db):
    from db.repositories.kpi_snapshots import read_overview_snapshot_for
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()

    assert read_overview_snapshot_for(LicitacionesFilters(tecnologia="SAP")) is not None
    assert read_overview_snapshot_for(LicitacionesFilters(tecnologia="SAP", ccaa="Madrid")) is None
    assert read_overview_snapshot_for(LicitacionesFilters(tecnologia="SAP,ORACLE")) is None
    assert read_overview_snapshot_for(LicitacionesFilters(tecnologia="ORACLE")) is None


def test_overview_con_tecnologia_da_lo_mismo_con_y_sin_variante(snapshot_db):
    """Leer la variante no cambia la respuesta del endpoint con ese filtro."""
    from scheduler.kpi_precompute import run_kpi_precompute
    from services.analytics.overview import OverviewFilters, get_overview

    sin_variante = get_overview(OverviewFilters(tecnologia="SAP"))
    run_kpi_precompute()
    con_variante = get_overview(OverviewFilters(tecnologia="SAP"))

    assert con_variante.model_dump() == sin_variante.model_dump()


def test_las_variantes_comparten_computed_at_con_el_snapshot_global(snapshot_db):
    """Mismo ``computed_at``: ``get_all_latest`` y el healthcheck siguen viendo una pasada."""
    from scheduler.kpi_precompute import run_kpi_precompute

    run_kpi_precompute()
    with snapshot_db.connect() as conn:
        filas = conn.execute(
            "SELECT DISTINCT computed_at FROM kpi_snapshots WHERE dimension IN (%s, %s)",
            ("global", "tecnologia:SAP"),
        ).fetchall()
    assert len(filas) == 1
