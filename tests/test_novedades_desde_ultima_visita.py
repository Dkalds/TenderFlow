"""«Qué cambió desde tu última visita» (``services/novedades.py``), contra Postgres.

Las marcas son relativas a ahora: el servicio recorta la ventana a ``DIAS_MAXIMOS``
contra el reloj real, y una fecha fija acabaría saliéndose de ella.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest

from db.database import connect
from db.repositories.documentos import DocumentosRepository
from db.repositories.novedades import NovedadesRepository
from db.upsert import DocumentoReferencia, Licitacion, upsert_licitaciones_with_history
from services.novedades import DIAS_MAXIMOS, NovedadesDesdeUltimaVisita, desde_ultima_visita
from services.pursuits import create_pursuit
from shared.dto import PursuitCreate
from shared.identity import user_key_from_email
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

#: Ana y Bea siguen por favoritos anteriores a v129, sin ``user_id``: la base
#: los resuelve a quien tiene hoy ese correo (``clave_legada_de_usuario``).
_EMAIL_ANA = "ana@novedades.test"
_EMAIL_BEA = "bea@novedades.test"
_UK_ANA = user_key_from_email(_EMAIL_ANA, 0)
_UK_BEA = user_key_from_email(_EMAIL_BEA, 0)

_LIC = "NOV-1"

#: Estado vigente de las licitaciones sembradas. Un snapshot con estos mismos
#: valores no tiene nada que nombrar y cae al aviso genérico.
_VIGENTE = {"estado": "PUB", "fecha_limite": "2026-12-01", "importe": 100_000.0}


def _hace(**delta: float) -> datetime:
    return datetime.now(UTC) - timedelta(**delta)


def _medianoche(momento: datetime) -> datetime:
    return momento.replace(hour=0, minute=0, second=0, microsecond=0)


@pytest.fixture()
def novedades(tmp_db) -> Callable[..., NovedadesDesdeUltimaVisita]:
    """El diff de Ana desde una visita (``datetime``, o la marca tal como llega)."""
    ana = crear_usuario(_EMAIL_ANA)

    def _desde(visita: datetime | str | None, **kwargs: int) -> NovedadesDesdeUltimaVisita:
        marca = visita.isoformat() if isinstance(visita, datetime) else visita
        return desde_ultima_visita(user_id=ana, last_seen=marca, **kwargs)

    return _desde


# ── Siembra ──────────────────────────────────────────────────────────────────


def _licitacion(id_externo: str = _LIC, **vigente: object) -> None:
    fila = {**_VIGENTE, **vigente}
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, estado, fecha_limite, importe, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, '2026-09-01')",
            (
                id_externo,
                f"Expediente {id_externo}",
                fila["estado"],
                fila["fecha_limite"],
                fila["importe"],
            ),
        )


def _seguir(id_externo: str = _LIC, user_key: str = _UK_ANA) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, id_externo, created_at) "
            "VALUES (%s, %s, '2026-09-01')",
            (user_key, id_externo),
        )


def _seguida(id_externo: str = _LIC, user_key: str = _UK_ANA, **vigente: object) -> None:
    _licitacion(id_externo, **vigente)
    _seguir(id_externo, user_key)


def _historial(
    cuando: datetime,
    cambiados: str = "estado",
    *,
    snapshot: dict[str, object] | str = _VIGENTE,
    id_externo: str = _LIC,
) -> None:
    crudo = snapshot if isinstance(snapshot, str) else json.dumps(snapshot)
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_history "
            "(id_externo, captured_at, snapshot_json, changed_fields) VALUES (%s, %s, %s, %s)",
            (id_externo, cuando.isoformat(), crudo, cambiados),
        )


def _documento(creado: datetime, *, id_externo: str = _LIC) -> None:
    """``created_at`` con espacio y offset corto, como lo dejaba ``now()`` antes de v151."""
    with connect() as c:
        c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, filename, created_at) "
            "VALUES (%s, 'technical', %s, 'pliego.pdf', %s)",
            (
                id_externo,
                f"https://placsp.test/{id_externo}/{creado:%d}.pdf",
                creado.strftime("%Y-%m-%d %H:%M:%S.%f+00"),
            ),
        )


def _ingerir_documento(tipo: str, uri: str, source_hash: str | None = None) -> datetime:
    """Por el camino real, que rellena ``created_at`` con ``now()``. Devuelve la
    medianoche UTC de ese día: anterior al documento y en su misma fecha."""
    DocumentosRepository().upsert_meta(
        _LIC, [DocumentoReferencia(tipo=tipo, uri=uri, source_hash=source_hash)]
    )
    with connect() as c:
        creado = c.execute("SELECT created_at FROM documentos").fetchone()[0]
    return datetime.fromisoformat(f"{str(creado)[:10]}T00:00:00+00:00")


def _recurso(
    fecha: datetime,
    *,
    id_externo: str = _LIC,
    llegada: datetime | None = None,
    vinculada: datetime | None = None,
) -> None:
    """Sin ``llegada``, la resolución entra a la medianoche UTC de su ``fecha``."""
    with connect() as c:
        c.execute(
            "INSERT INTO resoluciones_recurso "
            "(numero_resolucion, fecha, sentido, licitacion_id, fecha_extraccion, "
            " llegada_en, vinculada_en) "
            "VALUES (%s, %s, 'estimado', %s, %s, %s, %s)",
            (
                f"R-{id_externo}-{fecha:%Y%m%d}",
                f"{fecha:%Y-%m-%d}",
                id_externo,
                _hace().isoformat(),
                llegada or _medianoche(fecha),
                vinculada,
            ),
        )


def _tres_fuentes(id_externo: str = _LIC, user_key: str | None = _UK_ANA) -> None:
    """Un expediente con un cambio, un pliego y un recurso recientes."""
    _licitacion(id_externo)
    if user_key is not None:
        _seguir(id_externo, user_key)
    _historial(_hace(hours=5), id_externo=id_externo)
    _documento(_hace(days=1), id_externo=id_externo)
    _recurso(_hace(days=1), id_externo=id_externo)


def _abrir_oportunidad(user_id: int, organization_id: int, licitacion_id: str = _LIC) -> None:
    """Por el servicio, que es quien escribe el evento del ledger."""
    create_pursuit(
        user_id, PursuitCreate(licitacion_id=licitacion_id, organization_id=organization_id)
    )


def _evento(
    pursuit_id: int,
    user_id: int,
    organization_id: int,
    cuando: datetime,
    **cambios: tuple[str | None, str],
) -> None:
    """Una edición de ``cuando``, con el payload que escribe el servicio: ``pursuit_events``
    es append-only, así que no se puede mover una escrita por él."""
    payload = {"changes": {campo: {"from": de, "to": a} for campo, (de, a) in cambios.items()}}
    with connect() as c:
        c.execute(
            "INSERT INTO pursuit_events "
            "(pursuit_id, organization_id, event_type, actor_user_id, created_at, payload_json) "
            "VALUES (%s, %s, 'pursuit.updated', %s, %s, %s)",
            (pursuit_id, organization_id, user_id, cuando.isoformat(), json.dumps(payload)),
        )


def _evento_fechado(
    user_id: int, organization_id: int, cuando: datetime, licitacion_id: str = _LIC
) -> int:
    """Una oportunidad cuyo único movimiento es de ``cuando``."""
    with connect() as c:
        pursuit_id = c.execute(
            "INSERT INTO pursuits (organization_id, licitacion_id, responsible_user_id, status) "
            "VALUES (%s, %s, %s, 'qualifying') RETURNING id",
            (organization_id, licitacion_id, user_id),
        ).fetchone()[0]
    _evento(pursuit_id, user_id, organization_id, cuando, status=("identified", "qualifying"))
    return int(pursuit_id)


def _expedientes(resultado: NovedadesDesdeUltimaVisita) -> set[str | None]:
    return {n.licitacion_id for n in resultado.items}


def _detalles(resultado: NovedadesDesdeUltimaVisita) -> list[str | None]:
    return [n.detalle for n in resultado.items]


def _subtipos(resultado: NovedadesDesdeUltimaVisita) -> list[str]:
    return [n.subtipo for n in resultado.items]


# ── Qué cuenta como novedad ──────────────────────────────────────────────────


def test_las_cuatro_fuentes_llegan_fusionadas_y_con_nombre(novedades):
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    _seguida(fecha_limite="2026-12-10")
    _historial(_hace(hours=20), snapshot={"fecha_limite": "2026-12-01"})
    _documento(_hace(days=1))
    _recurso(_hace(days=1))
    _abrir_oportunidad(user_id, org_id)

    resultado = novedades(_hace(days=2), organization_id=org_id)

    assert resultado.por_subtipo == dict.fromkeys(
        ("plazo_ampliado", "documento_nuevo", "recurso", "pursuit"), 1
    )
    assert _expedientes(resultado) == {_LIC}
    # El tipo de adjunto y el sentido van en el titular: deciden si hay que dejarlo todo.
    assert {n.subtipo: n.titulo for n in resultado.items} == {
        "plazo_ampliado": "Plazo ampliado al 10/12/2026",
        "documento_nuevo": "Documento nuevo: Pliego técnico (PPT)",
        "recurso": "Recurso estimado",
        "pursuit": f"Expediente {_LIC}",
    }
    pursuit = next(n for n in resultado.items if n.subtipo == "pursuit")
    assert pursuit.detalle == "Tu equipo abrió la oportunidad."


def test_una_oportunidad_es_una_novedad_con_su_ultimo_cambio_de_fase(novedades):
    """Editar un campo no es moverla, y el límite cuenta oportunidades, no eventos."""
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    for lic in (_LIC, "NOV-2", "NOV-3"):
        _licitacion(lic)
    movida = _evento_fechado(user_id, org_id, _hace(hours=9))
    _evento(movida, user_id, org_id, _hace(hours=5), status=("qualifying", "lost"))
    _evento(movida, user_id, org_id, _hace(hours=1), offer_price_eur=(None, "1000"))
    _evento_fechado(user_id, org_id, _hace(hours=7), "NOV-2")
    editada = _evento_fechado(user_id, org_id, _hace(days=9), "NOV-3")
    _evento(editada, user_id, org_id, _hace(hours=2), next_action=(None, "Llamar"))

    resultado = novedades(_hace(days=2), organization_id=org_id)

    assert [(n.titulo, n.detalle) for n in resultado.items] == [
        (f"Expediente {_LIC}", "Tu equipo la pasó a Perdida."),
        ("Expediente NOV-2", "Tu equipo la pasó a En cualificación."),
    ]
    filas = NovedadesRepository().pursuits_movidos(
        org_id, desde_iso=_hace(days=2).isoformat(), limit=2
    )
    assert [f["licitacion_id"] for f in filas] == [_LIC, "NOV-2"]


def test_sin_novedades_la_banda_llega_igual_con_su_corte(novedades):
    """La UI necesita ``desde`` para decir «sin novedades desde el jueves»."""
    visita = _hace(days=3)

    resultado = novedades(visita)

    assert resultado.items == []
    assert resultado.por_subtipo == {}
    assert resultado.desde == visita.isoformat()
    assert resultado.ventana_recortada is False


def test_la_rotacion_del_token_de_placsp_no_se_anuncia_como_documento_nuevo(novedades):
    """PLACSP re-emite el token de sus enlaces: el mismo pliego con otra URL (y el
    mismo ``source_hash``) no es un pliego nuevo."""
    _seguida()
    _ingerir_documento("legal", "https://placsp.test/doc?t=AAA", "H1")
    with connect() as c:
        c.execute("UPDATE documentos SET created_at = %s", (_hace(days=5).isoformat(),))

    _ingerir_documento("legal", "https://placsp.test/doc?t=BBB", "H1")

    assert novedades(_hace(days=2)).items == []


@pytest.mark.parametrize(
    ("metodo", "subtipo_perdido"),
    [
        ("cambios_en_seguidos", "cambio"),
        ("documentos_nuevos_en_seguidos", "documento_nuevo"),
        ("recursos_en_seguidos", "recurso"),
        ("pursuits_movidos", "pursuit"),
    ],
)
def test_una_fuente_caida_no_esconde_las_demas(novedades, monkeypatch, metodo, subtipo_perdido):
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    _tres_fuentes()
    _abrir_oportunidad(user_id, org_id)

    def _fuente_caida(*_args: object, **_kwargs: object) -> list[dict[str, object]]:
        raise RuntimeError(f"{metodo} no responde")

    monkeypatch.setattr(NovedadesRepository, metodo, _fuente_caida)

    esperado = {"cambio": 1, "documento_nuevo": 1, "recurso": 1, "pursuit": 1}
    del esperado[subtipo_perdido]
    assert novedades(_hace(days=2), organization_id=org_id).por_subtipo == esperado


# ── Snapshot y campos cambiados ──────────────────────────────────────────────


def test_el_cambio_que_escribe_la_ingesta_llega_con_nombre(novedades):
    """De punta a punta: el historial lo escribe la ingesta con su formato real."""

    def _ingerir(fecha_limite: str, source: str) -> None:
        version = Licitacion(
            id_externo=_LIC,
            titulo="Soporte SAP S/4HANA",
            estado="PUB",
            fecha_limite=fecha_limite,
            importe=250_000.0,
        )
        upsert_licitaciones_with_history([version], source=source)

    _ingerir("2026-11-15T21:59:00+00:00", "pub")
    _seguir()
    _ingerir("2026-11-30T21:59:00+00:00", "atom_live")

    resultado = novedades(_hace(hours=1))

    [novedad] = resultado.items
    assert novedad.subtipo == "plazo_ampliado"
    assert novedad.titulo == "Plazo ampliado al 30/11/2026 a las 22:59 (hora peninsular)"
    assert novedad.detalle == "Antes cerraba el 15/11/2026 a las 22:59 (hora peninsular)."
    assert novedad.licitacion_id == _LIC
    assert novedad.cuando >= resultado.desde


# La clasificación la fija `test_avisos_y_novedades.py`; aquí, que el «antes» salga
# del snapshot y el «después» de la fila vigente, y que nada se pierda por no saber nombrarlo.
@pytest.mark.parametrize(
    ("vigente", "snapshot", "cambiados", "subtipo", "titulo", "detalle"),
    [
        pytest.param(
            {"estado": "ANUL"},
            {"estado": "PUB", "fecha_limite": "2026-11-01"},
            "estado,fecha_limite",
            "anulado",
            "Expediente anulado",
            "Ya no se puede presentar oferta.",
            id="la anulación gana al plazo",
        ),
        pytest.param(
            {"fecha_limite": "2026-11-20"},
            {"fecha_limite": "2026-12-01"},
            "fecha_limite",
            "plazo_acortado",
            "Plazo acortado al 20/11/2026",
            "Antes cerraba el 01/12/2026.",
            id="plazo acortado",
        ),
        pytest.param(
            {"importe": 120_000.0},
            {"importe": 100_000.0},
            "importe",
            "importe_corregido",
            "Importe corregido a 120.000 €",
            "Antes era 100.000 €.",
            id="importe corregido",
        ),
        pytest.param(
            {},
            "{no es json",
            "url,organo_contratacion",
            "cambio",
            "Cambio en el expediente",
            "organo_contratacion, url",
            id="snapshot ilegible",
        ),
        # `changed_fields` llegó en dos formatos según la época.
        pytest.param(
            {},
            _VIGENTE,
            "url, organo_contratacion",
            "cambio",
            "Cambio en el expediente",
            "organo_contratacion, url",
            id="campos en CSV",
        ),
        pytest.param(
            {},
            _VIGENTE,
            '["url", "organo_contratacion"]',
            "cambio",
            "Cambio en el expediente",
            "organo_contratacion, url",
            id="campos en JSON",
        ),
    ],
)
def test_el_snapshot_anterior_contra_la_fila_vigente_decide_el_nombre(
    novedades, vigente, snapshot, cambiados, subtipo, titulo, detalle
):
    _seguida(**vigente)
    _historial(_hace(hours=2), cambiados, snapshot=snapshot)

    [novedad] = novedades(_hace(days=1)).items

    assert (novedad.subtipo, novedad.titulo, novedad.detalle) == (subtipo, titulo, detalle)


def test_rellenar_un_hueco_no_es_novedad_y_corregir_un_dato_si(novedades):
    """Que el conector empiece a leer un campo no es algo que haya hecho el órgano."""
    _seguida()
    vacio = {**_VIGENTE, "descripcion": None, "duracion_valor": None}
    _historial(_hace(hours=3), "duracion_valor,descripcion", snapshot=vacio)
    assert novedades(_hace(days=1)).items == []

    lleno = {**vacio, "descripcion": "Serveis", "duracion_valor": 12.0}
    _historial(_hace(hours=2), "duracion_valor", snapshot=lleno)
    [novedad] = novedades(_hace(days=1)).items
    assert (novedad.subtipo, novedad.detalle) == ("cambio", "duracion_valor")


# ── Corte por la última visita ───────────────────────────────────────────────


def test_solo_entra_lo_posterior_a_la_ultima_visita(novedades):
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    _seguida()
    _seguida("NOV-VIEJO")
    for dias, campo in ((3, "url"), (1, "organo_contratacion")):
        _historial(_hace(days=dias), campo)
        _documento(_hace(days=dias))
        _recurso(_hace(days=dias))
    _evento_fechado(user_id, org_id, _hace(days=3), "NOV-VIEJO")
    _abrir_oportunidad(user_id, org_id)

    visita = _hace(days=2)
    resultado = novedades(visita, organization_id=org_id)

    assert resultado.desde == visita.isoformat()
    assert resultado.por_subtipo == {"cambio": 1, "documento_nuevo": 1, "recurso": 1, "pursuit": 1}
    cambio = next(n for n in resultado.items if n.subtipo == "cambio")
    assert cambio.detalle == "organo_contratacion"
    assert _expedientes(resultado) == {_LIC}


@pytest.mark.parametrize(
    ("visita", "recortada"),
    [
        pytest.param(None, False, id="primera visita"),
        pytest.param("el jueves por la tarde", False, id="marca ilegible"),
        pytest.param(DIAS_MAXIMOS + 16, True, id="más antigua que la ventana"),
    ],
)
def test_sin_una_visita_reciente_se_usa_la_ventana_maxima(novedades, visita, recortada):
    """Decir «nada» sería falso; y si se recorta, la UI tiene que poder decirlo."""
    _seguida()
    _historial(_hace(days=DIAS_MAXIMOS - 4), "url")
    _historial(_hace(days=DIAS_MAXIMOS + 6), "titulo")

    resultado = novedades(_hace(days=visita) if isinstance(visita, int) else visita)

    assert _detalles(resultado) == ["url"]
    assert resultado.ventana_recortada is recortada
    desde = datetime.fromisoformat(resultado.desde)
    assert abs(desde - _hace(days=DIAS_MAXIMOS)) < timedelta(minutes=1)


@pytest.mark.parametrize(
    "formato",
    [
        lambda m: m.isoformat(),
        lambda m: m.strftime("%Y-%m-%dT%H:%M:%SZ"),
        lambda m: m.replace(tzinfo=None).isoformat(),
        lambda m: m.astimezone(timezone(timedelta(hours=2))).isoformat(),
    ],
    ids=["utc_con_offset", "utc_con_z", "sin_zona", "madrid_en_verano"],
)
def test_la_marca_corta_por_instante_en_cualquier_grafia(novedades, formato):
    """Una hora antes y una después: en ``+02:00`` la hora de pared de la marca va por
    delante de la de las dos filas."""
    marca = _hace(days=2).replace(microsecond=0)
    _seguida()
    _historial(marca - timedelta(hours=1), "titulo")
    _historial(marca + timedelta(hours=1), "url")

    resultado = novedades(formato(marca))

    assert resultado.desde == marca.isoformat()
    assert _detalles(resultado) == ["url"]


def test_el_diff_va_del_mas_reciente_al_mas_antiguo_y_respeta_el_limite(novedades):
    """El pliego y el recurso van **entre** los dos cambios: ni el orden en que el
    servicio concatena las fuentes ni un límite aplicado antes de ordenar aciertan."""
    _seguida()
    _historial(_hace(minutes=5), "reciente")
    _documento(_hace(hours=25))
    _recurso(_hace(days=3))
    _historial(_hace(days=5), "viejo")

    completo = novedades(_hace(days=6))
    recortado = novedades(_hace(days=6), limit=2)

    assert _subtipos(completo) == ["cambio", "documento_nuevo", "recurso", "cambio"]
    assert (completo.items[0].detalle, completo.items[-1].detalle) == ("reciente", "viejo")
    assert _subtipos(recortado) == ["cambio", "documento_nuevo"]
    assert recortado.items[0].detalle == "reciente"
    assert recortado.por_subtipo == {"cambio": 1, "documento_nuevo": 1}


def test_dentro_del_mismo_dia_el_orden_tambien_es_por_hora(novedades):
    """El historial se concatena primero y el ledger el último: con un orden solo por
    fecha el cambio de las 08:00 quedaría delante del movimiento de las 20:00."""
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    _seguida()
    dia = _medianoche(_hace(days=2))
    _historial(dia + timedelta(hours=8))
    _evento_fechado(user_id, org_id, dia + timedelta(hours=20))
    visita = dia - timedelta(days=1)

    assert _subtipos(novedades(visita, organization_id=org_id)) == ["pursuit", "cambio"]
    assert _subtipos(novedades(visita, organization_id=org_id, limit=1)) == ["pursuit"]


def test_un_pliego_de_hoy_cuenta_y_ordena_por_su_hora(novedades):
    """Miro el Resumen por la mañana y el órgano publica el pliego por la tarde."""
    _seguida()
    dia = _ingerir_documento("technical", "https://placsp.test/ppt.pdf")
    assert _subtipos(novedades(dia)) == ["documento_nuevo"]

    # Un cambio del mismo día, anterior al pliego sea cual sea la hora de la suite.
    _historial(dia, "url")
    visita = dia - timedelta(days=2)
    assert _subtipos(novedades(visita)) == ["documento_nuevo", "cambio"]
    assert _subtipos(novedades(visita, limit=1)) == ["documento_nuevo"]


def test_un_pliego_con_la_fecha_antigua_de_now_cuenta_y_ordena_por_instante(novedades):
    """La consulta no depende de que v151 haya normalizado ``created_at``, y ``cuando``
    sale en ISO con ``T``: el formato antiguo no vale para el ``<time>`` del Resumen."""
    _seguida()
    dia = _medianoche(_hace(days=2))
    _historial(dia + timedelta(hours=8))
    _documento(dia + timedelta(hours=16))

    resultado = novedades(dia)

    assert _subtipos(resultado) == ["documento_nuevo", "cambio"]
    assert resultado.items[0].cuando == (dia + timedelta(hours=16)).isoformat()


def test_una_resolucion_que_llega_tarde_es_novedad_una_sola_vez(novedades):
    """Dictada hace diez días e ingerida hace una hora: manda la llegada, en la banda
    del Resumen y en la de la ficha; en la visita siguiente ya no sale."""
    _seguida()
    llegada = _hace(hours=1)
    _recurso(_hace(days=10), llegada=llegada)

    def _en_la_ficha(desde: datetime) -> list[str]:
        filas = NovedadesRepository().recursos_de(_LIC, desde_iso=desde.isoformat())
        return [f["licitacion_id"] for f in filas]

    resumen = novedades(_hace(days=1))
    assert resumen.por_subtipo == {"recurso": 1}
    assert resumen.items[0].cuando == llegada.isoformat()
    assert _en_la_ficha(_hace(days=1)) == [_LIC]

    assert novedades(_hace(minutes=30)).items == []
    assert _en_la_ficha(_hace(minutes=30)) == []


def test_una_resolucion_vinculada_tarde_es_novedad(novedades):
    """Entró hace una semana sin licitación (feed de jurisprudencia) y se vinculó
    hace una hora: para quien sigue el expediente es nueva ahora."""
    _seguida()
    _recurso(_hace(days=9), llegada=_hace(days=7), vinculada=_hace(hours=1))

    ayer = _hace(days=1)
    assert novedades(ayer).por_subtipo == {"recurso": 1}
    ficha = NovedadesRepository().recursos_de(_LIC, desde_iso=ayer.isoformat())
    assert [f["licitacion_id"] for f in ficha] == [_LIC]


# ── Aislamiento entre usuarios y organizaciones ──────────────────────────────


def test_cada_usuario_ve_solo_lo_que_el_sigue(novedades):
    _tres_fuentes("NOV-DE-ANA", _UK_ANA)
    _tres_fuentes("NOV-DE-BEA", _UK_BEA)
    _tres_fuentes("NOV-DE-NADIE", None)

    visita = _hace(days=2)
    de_ana = novedades(visita)
    de_bea = desde_ultima_visita(user_id=crear_usuario(_EMAIL_BEA), last_seen=visita.isoformat())

    assert _expedientes(de_ana) == {"NOV-DE-ANA"}
    assert _expedientes(de_bea) == {"NOV-DE-BEA"}
    tres = {"cambio": 1, "documento_nuevo": 1, "recurso": 1}
    assert de_ana.por_subtipo == de_bea.por_subtipo == tres


def test_un_expediente_seguido_por_dos_no_duplica_la_novedad(novedades):
    _seguida()
    _seguir(user_key=_UK_BEA)
    _historial(_hace(hours=4))

    assert [n.licitacion_id for n in novedades(_hace(days=1)).items] == [_LIC]


def test_sin_organizacion_no_se_lee_ningun_ledger(novedades):
    """``organization_id=None`` es «sin banda del equipo», no «el ledger de todas las
    organizaciones». Qué organización se pide lo decide la ruta
    (``test_novedades_ruta_ultima_visita.py``)."""
    user_id, org_id = crear_usuario_con_organizacion("equipo@novedades.test")
    _licitacion()
    _abrir_oportunidad(user_id, org_id)

    assert novedades(_hace(days=1)).items == []
    # Control: la oportunidad sembrada sí sale al pedir la organización.
    assert novedades(_hace(days=1), organization_id=org_id).por_subtipo == {"pursuit": 1}


def test_la_banda_del_equipo_es_solo_la_de_esa_organizacion(novedades):
    """El pipeline de otro equipo no asoma aunque toque el mismo expediente."""
    uno, org_uno = crear_usuario_con_organizacion("uno@novedades.test")
    otro, org_otro = crear_usuario_con_organizacion("otro@novedades.test")
    _licitacion("NOV-UNO")
    _licitacion("NOV-OTRO")
    _abrir_oportunidad(uno, org_uno, "NOV-UNO")
    _abrir_oportunidad(otro, org_otro, "NOV-OTRO")
    _abrir_oportunidad(otro, org_otro, "NOV-UNO")

    resultado = novedades(_hace(days=1), organization_id=org_uno)

    assert resultado.por_subtipo == {"pursuit": 1}
    assert _expedientes(resultado) == {"NOV-UNO"}
