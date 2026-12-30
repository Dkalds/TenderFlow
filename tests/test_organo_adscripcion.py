"""La tabla ``organo_adscripcion`` y quién la lee y la escribe."""

from __future__ import annotations

from dataclasses import replace
from types import ModuleType

import pytest

from db.repositories import organo_adscripcion as repo
from db.repositories.organo_adscripcion import FilaAdscripcion

_FILA = FilaAdscripcion(
    clave="10000380051262",
    nombre="Agencia Tributaria",
    cadena=("Ministerio de Hacienda", "Sector Público"),
    actividades=(4,),
    ministerio="Ministerio de Hacienda",
    sector="economia",
    visto_en="2026-10-23T14:05:36.408+02:00",
)


@pytest.fixture()
def bd(tmp_db) -> ModuleType:
    return tmp_db[0]


def _licitacion(bd: ModuleType, id_externo: str, **campos: object) -> None:
    fila: dict[str, object] = {
        "id_externo": id_externo,
        "titulo": "x",
        "fuente": "placsp",
        "estado": "PUB",
        "fecha_extraccion": "2026-12-30T00:00:00+00:00",
        **campos,
    }
    with bd.connect() as c:
        c.execute(
            f"INSERT INTO licitaciones ({', '.join(fila)}) "  # noqa: S608 - columnas del test
            f"VALUES ({', '.join(['%s'] * len(fila))})",
            tuple(fila.values()),
        )


def test_guardar_dos_veces_no_cambia_nada(bd: ModuleType) -> None:
    assert repo.guardar([_FILA]) == 1
    assert repo.guardar([_FILA]) == 0
    assert repo.todas() == [_FILA]


def test_lo_visto_hoy_no_lo_pisa_un_anuncio_intermedio(bd: ModuleType) -> None:
    """El mismo dato en un anuncio posterior adelanta su fecha."""
    repo.guardar([_FILA])
    repo.guardar([replace(_FILA, visto_en="2026-12-20T00:00:00+01:00")])
    assert repo.guardar([replace(_FILA, visto_en="2026-11-15T00:00:00+01:00", cadena=())]) == 0
    assert repo.todas()[0].cadena == _FILA.cadena


def test_un_anuncio_mas_viejo_no_pisa_al_nuevo(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, visto_en="2026-12-01T00:00:00+01:00", cadena=("Nuevo",))])
    repo.guardar([replace(_FILA, visto_en="2025-01-01T00:00:00+01:00", cadena=("Viejo",))])
    assert repo.todas()[0].cadena == ("Nuevo",)


def test_uno_mas_nuevo_si_lo_cambia(bd: ModuleType) -> None:
    nueva = replace(
        _FILA, visto_en="2026-12-01T00:00:00+01:00", ministerio=None, cadena=("Junta de Aragón",)
    )
    repo.guardar([_FILA])
    assert repo.guardar([nueva]) == 1
    assert repo.todas() == [nueva]


def test_una_fila_sin_cadena_no_borra_la_que_la_tiene(bd: ModuleType) -> None:
    sin_cadena = replace(_FILA, visto_en="2026-12-01T00:00:00+01:00", ministerio=None, cadena=())
    repo.guardar([_FILA])
    assert repo.guardar([sin_cadena]) == 0
    assert repo.guardar([_FILA, sin_cadena]) == 0
    assert repo.todas() == [_FILA]


def test_la_cadena_completa_una_fila_sin_ella_aunque_sea_mas_vieja(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, visto_en="2026-12-01T00:00:00+01:00", ministerio=None, cadena=())])
    assert repo.guardar([_FILA]) == 1
    assert repo.todas() == [_FILA]


def test_dentro_del_lote_gana_el_mas_reciente(bd: ModuleType) -> None:
    vieja = replace(_FILA, visto_en="2025-01-01T00:00:00+01:00", nombre="Viejo")
    assert repo.guardar([_FILA, vieja]) == 1
    assert repo.todas() == [_FILA]
    assert repo.guardar([]) == 0


def test_una_fecha_ilegible_no_tumba_el_lote(bd: ModuleType) -> None:
    assert repo.guardar([replace(_FILA, clave="X", visto_en="ayer"), _FILA]) == 1
    assert repo.todas() == [_FILA]


def test_pendientes_son_las_claves_del_corpus_sin_fila(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, clave="A")])
    _licitacion(bd, "placsp:1", organo_ref_fuente="A")
    _licitacion(bd, "placsp:2", organo_ref_fuente="B")
    _licitacion(bd, "pscp:1", fuente="pscp", organo_contratacion="Ajuntament de Reus")
    _licitacion(bd, "ted:1", fuente="ted", organo_contratacion="Ajuntament de Reus")
    _licitacion(bd, "placsp:3", organo_ref_fuente="C", estado="AGR")
    assert repo.claves_pendientes() == {"B", "pscp:Ajuntament de Reus"}


_NOMBRE = "Dirección General del INTA"


def _cadena_de(clave: str) -> tuple[str, ...] | None:
    return next((f.cadena for f in repo.todas() if f.clave == clave), None)


def test_cruza_el_nif_antiguo_y_ted_por_nombre(bd: ModuleType) -> None:
    """Antes de octubre de 2021 PLACSP daba el NIF, y TED no da ningún código."""
    repo.guardar([replace(_FILA, nombre=_NOMBRE)])
    _licitacion(bd, "placsp:1", organo_ref_fuente="Q2822003F", organo_contratacion=_NOMBRE)
    _licitacion(bd, "ted:1", fuente="ted", organo_contratacion=_NOMBRE)
    _licitacion(bd, "ted:2", fuente="ted", organo_contratacion="Otro")
    assert repo.cruzar_por_nombre() == 2
    assert _cadena_de("Q2822003F") == _cadena_de(f"nombre:{_NOMBRE}") == _FILA.cadena
    assert _cadena_de("nombre:Otro") is None
    assert repo.claves_pendientes() == set()


def test_cruza_por_un_nombre_que_el_organismo_ya_no_usa(bd: ModuleType) -> None:
    """La tabla guarda el último nombre; los anteriores están en sus contratos."""
    viejo = "Jefatura Económica de Infraestructura"
    repo.guardar([replace(_FILA, nombre="Dirección Económica de Infraestructura")])
    _licitacion(
        bd, "placsp:1", organo_ref_fuente=_FILA.clave, organo_contratacion=viejo, ccaa="Madrid"
    )
    _licitacion(
        bd, "placsp:2", organo_ref_fuente="S2800643E", organo_contratacion=viejo, ccaa="Madrid"
    )
    assert repo.cruzar_por_nombre() == 1
    assert _cadena_de("S2800643E") == _FILA.cadena


def test_medio_propio_no_es_otro_organismo(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, nombre=_NOMBRE)])
    _licitacion(bd, "p:1", organo_ref_fuente="Q28", organo_contratacion=f"{_NOMBRE} M.P.")
    assert repo.cruzar_por_nombre() == 1
    assert _cadena_de("Q28") == _FILA.cadena


def test_un_nombre_con_dos_cadenas_no_cruza(bd: ModuleType) -> None:
    repo.guardar(
        [
            replace(_FILA, clave="A", nombre="Alcaldía", cadena=("Burlada",)),
            replace(_FILA, clave="B", nombre="Alcaldía", cadena=("Ronda",)),
        ]
    )
    _licitacion(bd, "ted:1", fuente="ted", organo_contratacion="Alcaldía")
    assert repo.cruzar_por_nombre() == 0


def test_un_nif_con_dos_organos_distintos_no_cruza(bd: ModuleType) -> None:
    repo.guardar(
        [
            replace(_FILA, clave="A", nombre="Uno", cadena=("Armada",)),
            replace(_FILA, clave="B", nombre="Dos", cadena=("Ejército de Tierra",)),
        ]
    )
    _licitacion(bd, "placsp:1", organo_ref_fuente="S28", organo_contratacion="Uno")
    _licitacion(bd, "placsp:2", organo_ref_fuente="S28", organo_contratacion="Dos")
    assert repo.cruzar_por_nombre() == 0


def test_un_nombre_ambiguo_impide_cruzar_por_otro(bd: ModuleType) -> None:
    repo.guardar(
        [
            replace(_FILA, clave="A", nombre="Uno", cadena=("Armada",)),
            replace(_FILA, clave="B", nombre="Dos", cadena=("Ejército de Tierra",)),
            replace(_FILA, clave="C", nombre="Tres", cadena=("Ejército del Aire",)),
        ]
    )
    _licitacion(bd, "placsp:0", organo_ref_fuente="C", organo_contratacion="Dos")
    _licitacion(bd, "placsp:1", organo_ref_fuente="S28", organo_contratacion="Uno")
    _licitacion(bd, "placsp:2", organo_ref_fuente="S28", organo_contratacion="Dos")
    assert repo.cruzar_por_nombre() == 0


def test_un_nombre_anterior_sin_comunidad_no_basta(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, clave="A", nombre="Hospital A")])
    _licitacion(bd, "placsp:0", organo_ref_fuente="A", organo_contratacion="Gerencia")
    _licitacion(
        bd, "placsp:1", organo_ref_fuente="Q15", organo_contratacion="Gerencia", ccaa="Galicia"
    )
    assert repo.cruzar_por_nombre() == 0


def test_otra_comunidad_no_cruza(bd: ModuleType) -> None:
    """La «Consejería de Sanidad» de Madrid no es la de Cantabria."""
    nombre = "Consejería de Sanidad"
    repo.guardar([replace(_FILA, nombre=nombre, cadena=("Cantabria",))])
    _licitacion(
        bd,
        "placsp:1",
        organo_ref_fuente=_FILA.clave,
        organo_contratacion=nombre,
        ccaa="Cantabria",
    )
    for i, ccaa in enumerate(("Madrid", "Madrid", "Cantabria")):
        _licitacion(bd, f"ted:{i}", fuente="ted", organo_contratacion=nombre, ccaa=ccaa)
    assert repo.cruzar_por_nombre() == 0


def test_una_comunidad_suelta_mal_puesta_no_lo_impide(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, nombre=_NOMBRE)])
    _licitacion(
        bd, "p:1", organo_ref_fuente=_FILA.clave, organo_contratacion=_NOMBRE, ccaa="Madrid"
    )
    for i, ccaa in enumerate(("Madrid", "Madrid", "Galicia", None, None, None)):
        _licitacion(bd, f"ted:{i}", fuente="ted", organo_contratacion=_NOMBRE, ccaa=ccaa)
    assert repo.cruzar_por_nombre() == 1


def test_un_anuncio_pisa_lo_cruzado(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, nombre=_NOMBRE)])
    _licitacion(bd, "placsp:1", organo_ref_fuente="Q28", organo_contratacion=_NOMBRE)
    repo.cruzar_por_nombre()
    leida = replace(_FILA, clave="Q28", visto_en="2019-01-01T00:00:00+01:00", cadena=("Leído",))
    assert repo.guardar([leida]) == 1
    repo.cruzar_por_nombre()
    assert _cadena_de("Q28") == ("Leído",)


def test_el_cruce_sigue_a_su_fuente(bd: ModuleType) -> None:
    repo.guardar([replace(_FILA, nombre=_NOMBRE)])
    _licitacion(bd, "ted:1", fuente="ted", organo_contratacion=_NOMBRE)
    assert repo.cruzar_por_nombre() == 1
    assert repo.cruzar_por_nombre() == 0
    # El ministerio cambia de nombre: lo cruzado no cuenta como una segunda cadena.
    nueva = replace(_FILA, nombre=_NOMBRE, visto_en="2026-12-01T00:00:00+01:00", cadena=("Nuevo",))
    repo.guardar([nueva])
    assert repo.cruzar_por_nombre() == 1
    assert _cadena_de(f"nombre:{_NOMBRE}") == ("Nuevo",)
    # Aparece otro organismo con el mismo nombre: ya no se sabe cuál es.
    repo.guardar([replace(_FILA, clave="Z", nombre=_NOMBRE, cadena=("Otro",))])
    assert repo.cruzar_por_nombre() == 1
    assert _cadena_de(f"nombre:{_NOMBRE}") is None


def test_vincular_toma_el_organo_mas_frecuente_de_la_clave(bd: ModuleType) -> None:
    with bd.connect() as c:
        ids = [
            c.execute(
                "INSERT INTO organos (nombre_canonico, nombre_normalizado) "
                "VALUES (%s, %s) RETURNING organo_id",
                (n, n),
            ).fetchone()[0]
            for n in ("uno", "dos")
        ]
    repo.guardar([_FILA])
    for i, organo_id in enumerate((ids[0], ids[0], ids[1])):
        _licitacion(bd, f"placsp:{i}", organo_ref_fuente=_FILA.clave, organo_id=organo_id)

    assert repo.vincular_organos() == 1
    assert repo.vincular_organos() == 0
    with bd.connect() as c:
        assert c.execute("SELECT organo_id FROM organo_adscripcion").fetchone()[0] == ids[0]
    # El vínculo sobrevive a una reescritura de la ingesta.
    repo.guardar([replace(_FILA, visto_en="2026-12-01T00:00:00+01:00", nombre="AEAT")])
    with bd.connect() as c:
        assert c.execute("SELECT organo_id FROM organo_adscripcion").fetchone()[0] == ids[0]


def test_cobertura_cuenta_contratos_por_fuente(bd: ModuleType) -> None:
    repo.guardar(
        [replace(_FILA, clave="A", ministerio="Ministerio de Hacienda", sector="economia")]
    )
    _licitacion(bd, "placsp:1", organo_ref_fuente="A")
    _licitacion(bd, "placsp:2", fuente="bulk_202601", organo_ref_fuente="B")
    _licitacion(bd, "placsp:3", organo_ref_fuente="C", estado="AGR")
    _licitacion(bd, "pscp:1", fuente="pscp", organo_contratacion="Ajuntament de Reus")
    assert repo.cobertura() == [
        repo.Cobertura("placsp", 2, 1, 1, 1),
        repo.Cobertura("pscp", 1, 0, 0, 0),
    ]


def test_el_script_de_medida_dice_de_quien_depende_cada_uno(bd: ModuleType, capsys) -> None:
    from scripts.medir_adscripcion import main

    inta = "Instituto Nacional de Técnica Aeroespacial"
    repo.guardar([replace(_FILA, clave="A", nombre=inta, ministerio="Ministerio de Defensa")])
    _licitacion(bd, "placsp:1", organo_ref_fuente="A")
    main()
    salida = capsys.readouterr().out
    assert "placsp" in salida and "100,0 %" in salida
    assert f"{inta}: Ministerio de Defensa" in salida
    assert "ISDEFE: sin guardar" in salida
