"""El reproceso que completa de quién depende cada organismo ya guardado."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

from db.repositories import organo_adscripcion as repo
from db.repositories.organo_adscripcion import FilaAdscripcion
from scheduler.reprocesos import REPROCESOS, correr
from scraper.reproceso_adscripcion import completar_mes, completar_pscp, recalcular

_AEAT = "10000380051262"
_BILBAO = "24446_24448_25089"
_FIXTURES = Path(__file__).parent / "fixtures"
_ENTRY = (_FIXTURES / "placsp" / "09_deadline_hora_local.xml").read_text("utf-8")
_AGREGADAS = (_FIXTURES / "placsp_sindicaciones" / "agregadas_1044.atom").read_text("utf-8")


def _atom(*entries: str) -> str:
    cuerpo = "".join(e[e.index("<entry") :] for e in entries)
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{cuerpo}</feed>'


_FECHA = "2026-10-23T14:05:36.408+02:00"
_DESCARGA = "scraper.bulk_downloader.download_month"


@pytest.fixture()
def bd(tmp_db: tuple[ModuleType, Path]) -> ModuleType:
    return tmp_db[0]


def _contrato(
    bd: ModuleType, ref: str | None, *, fuente: str = "placsp", organo: str = "x"
) -> None:
    with bd.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, organo_ref_fuente, "
            "organo_contratacion, fecha_extraccion) VALUES (%s, 'x', %s, %s, %s, '2026-12-01')",
            (f"{fuente}:{ref or organo}", fuente, ref, organo),
        )


@pytest.fixture()
def zips(tmp_path: Path) -> Callable[..., Path | None]:
    """``download_month`` con un ZIP por sindicación, y los meses que se pidieron."""
    contenido = {"placsp": _atom(_ENTRY), "placsp_agregadas": _AGREGADAS}

    def descargar(year: int, month: int, *, prefijo: str = "placsp", **_: object) -> Path | None:
        descargar.pedidos.append((f"{year}-{month:02d}", prefijo))
        if prefijo not in contenido:
            return None
        ruta = tmp_path / f"{prefijo}_{year}{month:02d}.zip"
        with zipfile.ZipFile(ruta, "w") as z:
            z.writestr("feed.atom", contenido[prefijo])
        return ruta

    descargar.pedidos = []
    descargar.contenido = contenido
    return descargar


def test_sin_pendientes_no_descarga_nada(bd: ModuleType, zips) -> None:
    with patch(_DESCARGA, zips):
        assert completar_mes("2026-10").pendientes == 0
    assert zips.pedidos == []


def test_solo_guarda_organismos_que_ya_estan_en_el_corpus(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    _contrato(bd, _BILBAO, fuente="placsp_agregadas")
    with patch(_DESCARGA, zips):
        resumen = completar_mes("2026-10")
    assert (resumen.pendientes, resumen.escritas) == (2, 2)
    # El feed de agregadas trae más organismos: los que no compran aquí no entran.
    guardadas = {f.clave: f.cadena for f in repo.todas()}
    assert set(guardadas) == {_AEAT, _BILBAO}
    assert guardadas[_BILBAO][-1] == "Ayuntamiento de Bilbao"
    assert repo.claves_pendientes() == set()


def test_dentro_de_un_mes_gana_el_anuncio_mas_reciente(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    vieja = _ENTRY.replace(_FECHA, "2026-10-01T00:00:00+02:00").replace(
        "Ministerio de Hacienda", "Ministerio Antiguo"
    )
    zips.contenido["placsp"] = _atom(_ENTRY, vieja)
    with patch(_DESCARGA, zips):
        completar_mes("2026-10")
    assert repo.todas()[0].ministerio == "Ministerio de Hacienda"


def test_repetir_el_mes_no_escribe(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    _contrato(bd, "sin-anuncio")
    with patch(_DESCARGA, zips):
        completar_mes("2026-10")
        assert completar_mes("2026-10").escritas == 0


def test_el_mes_en_curso_sin_publicar_se_salta(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    zips.contenido.clear()
    with patch(_DESCARGA, zips):
        assert completar_mes(datetime.now(UTC).strftime("%Y-%m")).escritas == 0
    assert len(zips.pedidos) == 2


def test_un_mes_pasado_sin_ningun_zip_no_se_da_por_leido(bd: ModuleType, zips) -> None:
    """Una página de mantenimiento llega como ``None``, igual que un mes sin publicar."""
    _contrato(bd, _AEAT)
    zips.contenido.clear()
    with patch(_DESCARGA, zips), pytest.raises(RuntimeError, match="2026-10"):
        completar_mes("2026-10")


def test_un_mes_pasado_con_un_solo_zip_vale(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    del zips.contenido["placsp_agregadas"]
    with patch(_DESCARGA, zips):
        assert completar_mes("2026-10").escritas == 1


def test_completar_pscp_solo_los_del_corpus(bd: ModuleType) -> None:
    fila = FilaAdscripcion(
        "pscp:ICS", "ICS", ("Departament de Salut",), (), None, "sanidad", _FECHA
    )
    leer = "scraper.connectors.pscp.PscpConnector.leer_organismos"
    with patch(leer, return_value=[fila, replace(fila, clave="pscp:Otro")]) as leido:
        assert completar_pscp() == 0
        assert not leido.called  # sin nada de PSCP pendiente no se pide
        _contrato(bd, None, fuente="pscp", organo="ICS")
        assert completar_pscp() == 1
    assert repo.todas() == [fila]


def test_recalcular_corrige_una_fila_con_regla_vieja(bd: ModuleType) -> None:
    fila = FilaAdscripcion("A", "Hospital", ("Consejería de Sanidad",), (), None, "cultura", _FECHA)
    repo.guardar([fila])
    assert recalcular() == 1
    assert repo.todas() == [replace(fila, sector="sanidad")]
    assert recalcular() == 0


# ── En la pasada nocturna ────────────────────────────────────────────────────

_REGISTRO = tuple(r for r in REPROCESOS if r.nombre == "adscripcion-organos")
_CURSOR = "reproceso_adscripcion-organos"


def _noche() -> bool:
    return correr(presupuesto_s=1e9, ceder=lambda: False, registro=_REGISTRO)


def test_corre_solo_al_estrenarse_del_mes_mas_nuevo_al_mas_viejo(bd: ModuleType, zips) -> None:
    _contrato(bd, "sin-anuncio")  # nunca aparece: recorre todos los meses y termina
    with patch(_DESCARGA, zips):
        assert _noche()
        meses = [mes for mes, prefijo in zips.pedidos if prefijo == "placsp"]
        assert meses[0] == datetime.now(UTC).strftime("%Y-%m")
        assert meses[-1] == "2025-01"
        assert meses == sorted(meses, reverse=True)
        pedidos = len(zips.pedidos)
        assert _noche()  # ya hecho: la noche siguiente no vuelve a leer
    assert len(zips.pedidos) == pedidos


def test_para_cuando_no_queda_ninguno(bd: ModuleType, zips) -> None:
    _contrato(bd, _AEAT)
    with patch(_DESCARGA, zips):
        assert _noche()
    assert len({mes for mes, _ in zips.pedidos}) == 1


def test_un_zip_caido_conserva_el_cursor(bd: ModuleType, zips) -> None:
    _contrato(bd, "sin-anuncio")
    este_mes = datetime.now(UTC).strftime("%Y-%m")

    def cae_en_el_segundo(year: int, month: int, **kw: str) -> Path | None:
        if f"{year}-{month:02d}" != este_mes:
            raise ConnectionError("503")
        return zips(year, month, **kw)

    with patch(_DESCARGA, cae_en_el_segundo), patch("scheduler.reprocesos.notify") as aviso:
        assert not _noche()
    assert aviso.called
    fila = bd.get_cursor(_CURSOR)
    version = str(_REGISTRO[0].version)
    assert (fila["last_entry_id"], fila["etag"], fila["last_modified"]) == (este_mes, version, "0")
