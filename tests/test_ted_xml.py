"""Criterios, solvencia, garantía y lotes de un aviso TED, desde el paquete diario.

Las dos fixtures son avisos reales de diciembre de 2026, recortados a lo que se
lee y sin los datos de contacto. El 900640-2026 tiene sus dos primeros lotes,
que PLACSP numera 1 y 10; el 841713-2026 es de un solo lote y exige garantía.

Los ``test_integration_*`` corren la pasada entera contra Postgres, con la API y
el paquete doblados.
"""

from __future__ import annotations

import gzip
import io
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from scraper.connectors.ted import TedConnector
from scraper.ted_xml import avisos_del_paquete, leer_aviso, url_paquete

_FIXTURES = Path(__file__).parent / "fixtures" / "ted"
_LOTES = "900640-2026"
_UNICO = "841713-2026"


def _xml(numero: str) -> bytes:
    return (_FIXTURES / f"aviso_{numero}.xml").read_bytes()


def _paquete(*numeros: str) -> bytes:
    salida = io.BytesIO()
    with tarfile.open(fileobj=salida, mode="w:gz") as tar:
        for numero in ("111111-2026", *numeros):
            contenido = _xml(numero) if numero in numeros else b"<Otro/>"
            n, anio = numero.split("-")
            info = tarfile.TarInfo(f"20261224_250/{int(n):08d}_{anio}.xml")
            info.size = len(contenido)
            tar.addfile(info, io.BytesIO(contenido))
    return salida.getvalue()


def test_con_varios_lotes_cada_condicion_lleva_el_numero_del_organo() -> None:
    aviso = leer_aviso(f"ted:{_LOTES}", _xml(_LOTES))

    # `LOT-0002` es el lote 10 del órgano: por posición se atribuiría a otro.
    assert [lote.numero for lote in aviso.lotes] == ["1", "10"]
    assert aviso.lotes[0].cpv == "71312000"
    assert aviso.lotes[0].fecha_limite == "2027-01-25"
    # El aviso publica el valor estimado del lote, no su presupuesto base (ADR-032).
    assert aviso.lotes[0].importe is None
    assert aviso.procedimiento == "1"
    assert aviso.peso_precio_pct is None

    del_1 = [c for c in aviso.condiciones.criterios if c.lote_numero == "1"]
    assert [c.orden for c in del_1] == list(range(1, len(del_1) + 1))
    # La calidad se publica en dos partes (30 y 21): pesa la suma, no la primera.
    assert [(c.peso, c.peso_pct, c.es_precio) for c in del_1] == [
        (51.0, 51.0, False),
        (49.0, 49.0, True),
    ]
    assert {c.lote_numero for c in aviso.condiciones.criterios} == {"1", "10"}


def test_la_solvencia_no_incluye_exclusiones_ni_registro() -> None:
    solvencia = leer_aviso(f"ted:{_LOTES}", _xml(_LOTES)).condiciones.solvencia

    assert [(s.clase, s.descripcion) for s in solvencia if s.lote_numero == "1"] == [
        ("economica", "Cifra anual de negocio"),
        ("tecnica", "Trabajos realizados"),
    ]
    assert all(s.umbral_importe is None for s in solvencia)


def test_con_un_solo_lote_las_condiciones_son_del_expediente() -> None:
    aviso = leer_aviso(f"ted:{_UNICO}", _xml(_UNICO))

    assert aviso.lotes == []
    assert {c.lote_numero for c in aviso.condiciones.criterios} == {None}
    # Sin pesos publicados no hay porcentaje que dar.
    assert all(c.peso is None and c.peso_pct is None for c in aviso.condiciones.criterios)
    assert aviso.peso_precio_pct is None
    assert [g.descripcion for g in aviso.condiciones.garantias] == ["5%"]


@pytest.mark.parametrize(
    ("codigo", "pesos", "esperado"),
    [
        ("per-exa", (60, 40), [60.0, 40.0]),
        ("dec-exa", (0.6, 0.4), [60.0, 40.0]),
        ("poi-exa", (30, 49), [None, None]),
        # Un orden de importancia no es un peso.
        ("ord-imp", (1, 2), [None, None]),
    ],
)
def test_el_porcentaje_solo_sale_si_los_pesos_declaran_su_escala(
    codigo: str, pesos: tuple[float, float], esperado: list[float | None]
) -> None:
    criterios = "".join(
        f"""<SubordinateAwardingCriterion>
          <AwardCriterionParameter>
            <ParameterCode listName="number-weight">{codigo}</ParameterCode>
            <ParameterNumeric>{peso}</ParameterNumeric>
          </AwardCriterionParameter>
          <AwardingCriterionTypeCode>{tipo}</AwardingCriterionTypeCode>
          <Description languageID="CAT">Preu</Description>
          <Description languageID="SPA">{texto}</Description>
        </SubordinateAwardingCriterion>"""
        for peso, tipo, texto in zip(
            pesos, ("price", "quality"), ("Oferta", "Memoria"), strict=True
        )
    )
    xml = f"""<ContractNotice><ProcurementProjectLot><ID>LOT-0001</ID><TenderingTerms>
        <AwardingTerms><AwardingCriterion>{criterios}</AwardingCriterion></AwardingTerms>
        <RequiredFinancialGuarantee><GuaranteeTypeCode>false</GuaranteeTypeCode>
        </RequiredFinancialGuarantee></TenderingTerms></ProcurementProjectLot>
        <TenderingProcess><ProcedureCode>nuevo</ProcedureCode></TenderingProcess>
        </ContractNotice>"""

    aviso = leer_aviso("ted:1-2026", xml.encode())

    assert [c.peso_pct for c in aviso.condiciones.criterios] == esperado
    assert [c.descripcion for c in aviso.condiciones.criterios] == ["Oferta", "Memoria"]
    assert aviso.peso_precio_pct == esperado[0]
    assert aviso.condiciones.garantias == []
    # Un código que no se conoce se guarda como llega, no como otro parecido.
    assert aviso.procedimiento == "nuevo"


def test_url_del_paquete_diario() -> None:
    assert url_paquete("248/2026") == "https://ted.europa.eu/packages/daily/202600248"
    assert url_paquete("3/2027") == "https://ted.europa.eu/packages/daily/202700003"
    assert url_paquete("") is None


def test_del_paquete_solo_salen_los_avisos_pedidos() -> None:
    flujo = io.BytesIO(_paquete(_LOTES, _UNICO))

    assert dict(avisos_del_paquete(flujo, [_UNICO, "999999-2026"])) == {_UNICO: _xml(_UNICO)}


# ── La pasada, contra Postgres ───────────────────────────────────────────────


class _Respuesta:
    def __init__(self, *, json: Any = None, cuerpo: bytes = b"", error: bool = False) -> None:
        self._json, self.raw, self._error = json, io.BytesIO(cuerpo), error

    def json(self) -> Any:
        return self._json

    def raise_for_status(self) -> None:
        if self._error:
            raise RuntimeError("404")

    def __enter__(self) -> _Respuesta:
        return self

    def __exit__(self, *_: object) -> None:
        return None


class _Sesion:
    """La API da el número del Diario de cada aviso; ``get`` sirve su paquete."""

    def __init__(self, diario: dict[str, str], paquetes: dict[str, bytes]) -> None:
        self.diario, self.paquetes, self.bajados = diario, paquetes, list[str]()

    def post(self, _url: str, *, json: dict[str, Any], timeout: float) -> _Respuesta:
        avisos = [
            {"publication-number": n, "ojs-number": ojs}
            for n, ojs in self.diario.items()
            if n in json["query"]
        ]
        return _Respuesta(json={"notices": avisos})

    def get(self, url: str, *, stream: bool, timeout: float) -> _Respuesta:
        self.bajados.append(url)
        cuerpo = self.paquetes.get(url)
        return _Respuesta(cuerpo=cuerpo or b"", error=cuerpo is None)


@pytest.fixture()
def db(tmp_db: tuple[ModuleType, Path], monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr("scraper.connectors.ted.time.sleep", lambda _s: None)
    return tmp_db[0]


def _sembrar(db: Any, *ids: str, fuente: str = "ted", estado: str = "PUB") -> None:
    hoy = datetime.now(UTC).date()
    with db.connect() as c:
        for id_externo in ids:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fecha_publicacion, fecha_limite, "
                "estado, fuente, fecha_extraccion) VALUES (%s, 'Servicio', %s, %s, %s, %s, %s)",
                (
                    id_externo,
                    (hoy - timedelta(days=1)).isoformat(),
                    (hoy + timedelta(days=20)).isoformat(),
                    estado,
                    fuente,
                    hoy.isoformat(),
                ),
            )


def _emparejar(db: Any, aviso: str, canonica: str) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, clave_match, confianza, status) "
            "VALUES (%s, %s, 'expediente', 1.0, 'confirmed')",
            (aviso, canonica),
        )


_PAQUETE_250 = "https://ted.europa.eu/packages/daily/202600250"
_PAQUETE_251 = "https://ted.europa.eu/packages/daily/202600251"


def test_integration_la_pasada_lee_cada_aviso_una_sola_vez(db: Any) -> None:
    from db.repositories.condiciones_oficiales import CondicionesOficialesRepository

    _sembrar(db, f"ted:{_LOTES}", f"ted:{_UNICO}")
    _sembrar(db, "ted:700000-2026", estado="PRE")
    sesion = _Sesion(
        {_LOTES: "250/2026", _UNICO: "250/2026", "700000-2026": "250/2026"},
        {_PAQUETE_250: _paquete(_LOTES, _UNICO)},
    )
    conector = TedConnector(session=sesion)  # type: ignore[arg-type]  # doble de la sesión

    primera = conector.leer_condiciones()
    segunda = conector.leer_condiciones()

    assert primera == {"pendientes": 2, "leidos": 2, "paquetes": 1, "fallos": 0}
    assert segunda == {"pendientes": 0, "leidos": 0, "paquetes": 0, "fallos": 0}
    assert sesion.bajados == [_PAQUETE_250]
    datos = CondicionesOficialesRepository().get(f"ted:{_LOTES}")
    assert datos["aviso_ted"] == f"ted:{_LOTES}"
    assert set(datos["lotes"]) == {"1", "10"}
    assert len(datos["solvencia"]) == 4


def test_integration_un_paquete_que_falla_no_tapa_a_los_demas_y_se_reintenta(db: Any) -> None:
    from db.repositories.condiciones_oficiales import ted_sin_condiciones_leidas

    _sembrar(db, f"ted:{_LOTES}", f"ted:{_UNICO}")
    truncado = gzip.compress(b"no es un tar")
    sesion = _Sesion(
        {_LOTES: "250/2026", _UNICO: "251/2026"},
        {_PAQUETE_250: truncado, _PAQUETE_251: _paquete(_UNICO)},
    )

    resumen = TedConnector(session=sesion).leer_condiciones()  # type: ignore[arg-type]  # doble

    assert (resumen["leidos"], resumen["fallos"]) == (1, 1)
    assert ted_sin_condiciones_leidas() == [f"ted:{_LOTES}"]


def test_integration_un_aviso_que_no_esta_en_su_paquete_cuenta_como_fallo(db: Any) -> None:
    _sembrar(db, f"ted:{_UNICO}", "ted:700001-2026")
    sesion = _Sesion(
        {_UNICO: "250/2026", "700001-2026": "250/2026"}, {_PAQUETE_250: _paquete(_UNICO)}
    )

    resumen = TedConnector(session=sesion).leer_condiciones()  # type: ignore[arg-type]  # doble

    assert (resumen["leidos"], resumen["fallos"]) == (1, 1)


def test_un_rotulo_de_ted_no_da_un_indicio_de_certificado_sin_equivalente() -> None:
    from services.condiciones_oficiales import construir_condiciones

    fila = {"orden": 1, "clase": "tecnica", "descripcion": "Certificado ISO 9001"}

    assert construir_condiciones("A", {"solvencia": [fila]}).indicios
    assert (
        construir_condiciones("A", {"solvencia": [fila], "aviso_ted": "ted:1-2026"}).indicios == []
    )


def test_integration_sin_presupuesto_no_baja_paquetes(db: Any) -> None:
    _sembrar(db, f"ted:{_UNICO}")
    sesion = _Sesion({_UNICO: "250/2026"}, {_PAQUETE_250: _paquete(_UNICO)})
    # El primer instante, el del relector y el de su primer lote; después, vencido.
    instantes = iter([0.0, 0.0, 0.0])

    resumen = TedConnector(session=sesion).leer_condiciones(  # type: ignore[arg-type]  # doble
        presupuesto_s=10, reloj=lambda: next(instantes, 11.0)
    )

    assert (resumen["pendientes"], resumen["leidos"], sesion.bajados) == (1, 0, [])


def test_integration_la_pareja_sin_condiciones_ensena_las_de_ted_y_las_propias_mandan(
    db: Any,
) -> None:
    from db.upsert import (
        CondicionesCodice,
        CondicionesDeAviso,
        CriterioAdjudicacion,
        guardar_condiciones_de_avisos,
    )
    from services.condiciones_oficiales import condiciones_oficiales, condiciones_oficiales_de
    from services.expediente import expediente_completo

    ted = f"ted:{_LOTES}"
    _sembrar(db, ted)
    _sembrar(db, "AGREGADA-1", fuente="placsp_agregadas")
    _emparejar(db, ted, "AGREGADA-1")
    guardar_condiciones_de_avisos([leer_aviso(ted, _xml(_LOTES))])

    # Desde el expediente y desde el aviso, lo mismo, y dice que sale de TED.
    for id_externo in ("AGREGADA-1", ted):
        leidas = condiciones_oficiales(id_externo)
        assert leidas is not None
        assert (leidas.fuente, leidas.licitacion_id) == ("ted", ted)
        assert leidas.url_publicacion == f"https://ted.europa.eu/es/notice/{_LOTES}/pdf"
        assert [a.lote_numero for a in leidas.ambitos] == ["1", "10"]
        assert leidas.ambitos[0].lote_titulo
        assert condiciones_oficiales_de([id_externo]) == {id_externo: leidas}
    completo = expediente_completo("AGREGADA-1")
    assert completo is not None and completo["condiciones_de"] == ted

    propio = CriterioAdjudicacion(orden=1, descripcion="Precio", peso=100.0, peso_pct=100.0)
    guardar_condiciones_de_avisos(
        [CondicionesDeAviso("AGREGADA-1", CondicionesCodice(criterios=[propio]))]
    )
    leidas = condiciones_oficiales("AGREGADA-1")
    assert leidas is not None
    assert (leidas.fuente, leidas.licitacion_id) == ("placsp", "AGREGADA-1")
    # Todo o nada: la solvencia del aviso no se mezcla con los criterios propios.
    assert leidas.ambitos[0].solvencia == []


def test_integration_el_resumen_diario_no_usa_la_solvencia_de_ted(db: Any) -> None:
    from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
    from db.upsert import guardar_condiciones_de_avisos

    ted = f"ted:{_LOTES}"
    _sembrar(db, ted)
    guardar_condiciones_de_avisos([leer_aviso(ted, _xml(_LOTES))])

    assert CondicionesOficialesRepository().solvencia_de([ted]) == {}


def test_integration_reingerir_el_aviso_conserva_lo_leido(db: Any) -> None:
    """La Search API vuelve a traer el aviso 14 días seguidos, sin nada de esto."""
    from db.repositories.condiciones_oficiales import (
        CondicionesOficialesRepository,
        ted_sin_condiciones_leidas,
    )
    from db.upsert import (
        Licitacion,
        guardar_condiciones_de_avisos,
        upsert_licitaciones_with_history,
    )

    ted = f"ted:{_LOTES}"
    _sembrar(db, ted)
    guardar_condiciones_de_avisos([leer_aviso(ted, _xml(_LOTES))])
    antes = CondicionesOficialesRepository().get(ted)

    upsert_licitaciones_with_history(
        [Licitacion(id_externo=ted, titulo="Servicio", estado="PUB", fuente="ted")], source="ted"
    )

    despues = CondicionesOficialesRepository().get(ted)
    assert (despues["criterios"], despues["lotes"]) == (antes["criterios"], antes["lotes"])
    assert ted_sin_condiciones_leidas() == []
