"""La superficie pública no puede servir dos veces el mismo contrato.

Auditoría de 2026-08: el hub de Cataluña mostraba el mismo expediente en las
posiciones #2 y #5 de la primera página. La exclusión que había
(``exclude_duplicados_sql``) solo tapa lo que el job de dedupe ya marcó como
``confirmed``, y ese job empareja fuentes **distintas** por expediente natural
— con lo cual no puede ver el caso real: una fuente que reemite el mismo
contrato con otro ``id_externo`` (TED acuña un ``publication-number`` por
anuncio; PSCP cae al ``id`` de la fila sin ``codi_expedient``).

Estos tests fijan las dos mitades del arreglo, y ninguno necesita Postgres:
capturan el SQL en la frontera del repositorio sin ejecutarlo, y ejercitan las
funciones puras del detector.

Dos modos de fallo silencioso, que son los que justifican el fichero:

1. **Divergencia entre superficies.** ``listar``, ``contar``,
   ``ultima_incorporacion``, los dos hubs y el sitemap tienen que aplicar el
   mismo filtro. Si el sitemap publica una URL que el listado no muestra —o al
   revés— Search Console lo reporta como error de cobertura y el hub pagina
   hacia páginas vacías. Nada de eso falla en tiempo de ejecución.
2. **Desalineación de ``%s`` con los parámetros.** Sembrar una condición en un
   constructor de ``WHERE`` desplaza todos los valores posteriores si la
   condición lleva un placeholder. La query no da error: da resultados
   incorrectos. Mismo precedente que ``tests/test_adjudicaciones_dedupe_sql.py``.
"""

from __future__ import annotations

import re
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories import publico as publico_mod
from db.repositories.publico import PublicoRepository
from db.sql_fragments import (
    cpv4_sql,
    fila_canonica_sql,
    organo_normalizado_sql,
    periodo_canonico,
    periodo_publicacion_sql,
    plegar_organo,
    rango_de_fuente_sql,
    titulo_normalizado_sql,
)
from services.dedupe import (
    _clave_de_fila,
    _pick_canonical,
    _rango_canonico,
    normalize_titulo,
    republicacion_key,
)

# ---------------------------------------------------------------------------
# Captura del SQL en la frontera
# ---------------------------------------------------------------------------


def _capture(metodo: str, **kwargs: Any) -> tuple[str, list[Any]]:
    """Ejecuta un método del repositorio y devuelve el ``(sql, params)`` que emitió."""
    capturado: dict[str, Any] = {}

    def _execute(sql: str, params: Any = None) -> MagicMock:
        capturado["sql"] = sql
        capturado["params"] = list(params) if params is not None else []
        cursor = MagicMock()
        # `contar` hace int(fila[0]) y `ultima_incorporacion` lee fila[0]: un
        # cero sirve a los dos (el segundo lo trata como falsy → None).
        cursor.fetchone.return_value = (0,)
        return cursor

    ctx = MagicMock()
    ctx.__enter__.return_value.execute.side_effect = _execute

    with (
        patch("db.repositories.publico.connect_read", return_value=ctx),
        patch("db.repositories.publico.rows_to_dicts", return_value=[]),
    ):
        getattr(PublicoRepository(), metodo)(**kwargs)

    return capturado["sql"], capturado["params"]


#: Las seis superficies indexables, con y sin filtros donde los admiten.
#:
#: Desde la revisión `v94` las seis leen de la vista materializada
#: `licitaciones_canonicas` en vez de aplicar el filtro cada una por su cuenta.
#: Que lean del MISMO sitio es lo que impide que discrepen: si `contar` dijera un
#: número que el hub no puede paginar, Search Console lo reportaría como error de
#: cobertura. El histórico de por qué se llegó aquí está en el comentario de
#: `db/repositories/publico.py`.
_INDEXABLES: list[tuple[str, dict[str, Any]]] = [
    ("listar", {}),
    ("listar", {"ccaa_slug": "cataluna", "cpv_prefijo": "72"}),
    ("contar", {}),
    ("contar", {"ccaa_slug": "cataluna"}),
    ("ultima_incorporacion", {}),
    ("hubs_ccaa", {}),
    ("hubs_cpv", {}),
    ("pagina_de_sitemap", {"desplazamiento": 0, "tamano": 100}),
]


def _normalizar(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


# ---------------------------------------------------------------------------
# El filtro llega, y llega igual, a las seis superficies
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("metodo", "kwargs"), _INDEXABLES)
def test_las_seis_superficies_leen_de_la_vista_canonica(
    metodo: str, kwargs: dict[str, Any]
) -> None:
    """Ninguna puede volver a resolver la canónica por su cuenta.

    Es el invariante que sustituye al viejo «todas aplican `_CANONICA_SQL`».
    Da igual la forma —anti-join, agrupación, lo que sea—: si una superficie
    dejara de leer de la vista, vería un conjunto distinto del que ven las otras
    cinco, y esa discrepancia es la que produce recuentos que no se pueden
    paginar.
    """
    sql, _ = _capture(metodo, **kwargs)

    assert publico_mod.VISTA_CANONICAS in sql, f"{metodo}({kwargs}) no lee de la vista canónica"


@pytest.mark.parametrize(("metodo", "kwargs"), _INDEXABLES)
def test_ninguna_superficie_recalcula_la_canonica_en_vivo(
    metodo: str, kwargs: dict[str, Any]
) -> None:
    """El anti-join y la agrupación no pueden volver por la puerta de atrás.

    Los dos costaban lo que costaban —~200 s el primero, 9-30 s el segundo según
    si había worker paralelo— y por eso existe la vista. Volver a colar
    cualquiera de las dos en una consulta de esta lista devolvería el problema
    sin que ningún test de comportamiento lo notara: el resultado sería
    correcto, sólo que a veces tardaría más de 30 s.
    """
    sql, _ = _capture(metodo, **kwargs)

    assert "NOT EXISTS" not in sql, f"{metodo}({kwargs}) volvió al anti-join"
    assert "DISTINCT ON" not in sql, f"{metodo}({kwargs}) volvió a agrupar en vivo"


# `test_las_superficies_indexables_siguen_excluyendo_los_duplicados_marcados` y
# `test_la_subconsulta_filtra_la_fila_gemela_igual_que_la_exterior` vivían aquí
# hasta la revisión `v94`. Sus dos propiedades siguen siendo ciertas, pero
# dejaron de ser propiedades de estas consultas: al materializar, ninguna vuelve
# a nombrar `licitaciones_duplicados` ni tiene fila gemela que filtrar. Se
# comprueban ahora sobre la definición de la vista, en
# `tests/test_mv_canonicas_definicion.py`, que es donde viven.


def test_la_ficha_no_aplica_el_filtro_de_canonica() -> None:
    """Asimetría deliberada: toda URL del sitemap tiene ficha, no al revés.

    Si ``ficha`` aplicara el filtro, la fila gemela no canónica pasaría a 404 —
    y como la superficie ya está publicada, eso sería una oleada de errores de
    cobertura sobre URLs que el índice ya conoce. Dejarla en 200 no crea
    contenido duplicado: no la enlaza nadie ni entra en el sitemap.
    """
    sql, _ = _capture("ficha", id_externo="ted:123-2026")

    assert "NOT EXISTS" not in sql
    assert _normalizar(publico_mod._BASE_WHERE) in _normalizar(sql)


# ---------------------------------------------------------------------------
# Composición del SQL: placeholders y WHERE bien formado
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("metodo", "kwargs"), [*_INDEXABLES, ("ficha", {"id_externo": "X"})])
def test_los_placeholders_cuadran_con_los_parametros(metodo: str, kwargs: dict[str, Any]) -> None:
    """El fallo silencioso: un ``%s`` de más desplaza todos los valores siguientes."""
    sql, params = _capture(metodo, **kwargs)

    assert sql.count("%s") == len(params), (
        f"{metodo}({kwargs}): {sql.count('%s')} placeholders y {len(params)} "
        f"parámetros. El filtro sembrado no debe llevar placeholders.\nSQL: {sql}"
    )


def test_el_filtro_de_canonica_no_lleva_ningun_porcentaje() -> None:
    """Un ``%`` suelto en el fragmento rompería psycopg, no solo el conteo de ``%s``.

    Con paramstyle ``pyformat`` cualquier ``%`` literal del SQL tiene que ir
    escapado como ``%%`` cuando se pasan parámetros. El filtro usa una regex
    (``~ '^[0-9]{4}'``) justamente para no necesitar un ``LIKE '...%'``.
    """
    assert "%" not in publico_mod._CANONICA_SQL


@pytest.mark.parametrize(("metodo", "kwargs"), [*_INDEXABLES, ("ficha", {"id_externo": "X"})])
def test_el_where_queda_bien_formado(metodo: str, kwargs: dict[str, Any]) -> None:
    """Sin ``WHERE AND``, sin ``AND AND`` y sin un WHERE vacío antes de ORDER/GROUP."""
    sql, _ = _capture(metodo, **kwargs)
    normalizado = _normalizar(sql)

    assert " WHERE AND " not in normalizado, f"{metodo}: WHERE colgando\n{normalizado}"
    assert " AND AND " not in normalizado, f"{metodo}: AND duplicado\n{normalizado}"
    assert not re.search(r"WHERE\s+(ORDER|GROUP|LIMIT|\))", normalizado), (
        f"{metodo}: WHERE sin condiciones\n{normalizado}"
    )
    assert normalizado.count("(") == normalizado.count(")"), (
        f"{metodo}: paréntesis descuadrados\n{normalizado}"
    )


def test_el_filtro_de_canonica_es_conjuntivo_y_no_va_dentro_de_un_or() -> None:
    """Un ``OR`` de nivel superior impediría el anti-join y lo dejaría en O(n²).

    Postgres solo convierte un ``NOT EXISTS`` en anti-join cuando es un
    conyunto de nivel superior. Metido en un ``OR`` pasa a evaluarse como
    subplan por fila: ~586k barridos completos por consulta. La guarda de
    "fila sin órgano" viaja por eso **dentro** de la clave, como ``NULL`` que
    no compara igual contra nada, y no como un ``OR`` fuera.

    (El ``OR`` que sí hay dentro de la subconsulta es el del umbral de
    sustancia —importe o descripción larga— y va entre paréntesis: no es un
    disyunto de nivel superior.)
    """
    assert publico_mod._CANONICA_SQL.startswith("NOT EXISTS (")
    assert publico_mod._WHERE_INDEXABLE.endswith(" AND " + publico_mod._CANONICA_SQL)
    assert "nullif(" in organo_normalizado_sql("l")


# ---------------------------------------------------------------------------
# La clave y el criterio de canónica
# ---------------------------------------------------------------------------


def test_la_clave_de_la_proyeccion_usa_organo_cpv_periodo_y_titulo() -> None:
    """Y no el expediente natural, que en una reemisión difiere por construcción."""
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    for fragmento in (
        organo_normalizado_sql("l2"),
        cpv4_sql("l2"),
        periodo_publicacion_sql("l2"),
        titulo_normalizado_sql("l2"),
    ):
        assert fragmento in clausula
    assert "id_externo" in clausula  # solo como desempate del rango, ver abajo


def test_la_clave_lleva_una_componente_temporal_en_los_dos_alias() -> None:
    """Sin ella, la edición viva de una convocatoria anual desaparece.

    Un órgano que licita todos los años el mismo objeto con el mismo título y el
    mismo CPV4 produce filas cuya clave coincidía byte a byte. Como el rango
    prefiere la publicación más antigua, el anuncio de 2019 tapaba el de 2026 y
    la convocatoria abierta se caía del listado, de `contar`, de los dos hubs y
    del sitemap: el error caro, el de esconder un contrato que existe.

    Antes esto contaba apariciones de ``substr(coalesce(`` y exigía exactamente
    dos, una por alias. Dejó de valer cuando la cláusula pasó a llevar también
    el hash de :func:`clave_canonica_sql`, que repite las cuatro componentes: la
    cuenta subió a cuatro sin que la propiedad cambiara. Se comprueba ahora
    contra el fragmento mismo, que es más fuerte —compara la expresión entera,
    no un prefijo— y no vuelve a romperse porque la cláusula crezca.
    """
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    assert periodo_publicacion_sql("l") in clausula
    assert periodo_publicacion_sql("l2") in clausula


def test_el_desempate_final_es_la_clave_primaria() -> None:
    """Sin él, la canónica la decide el plan de ejecución y la URL se mueve.

    Un sitemap cuyo tramo devuelve URLs distintas en cada regeneración es peor
    que no tener sitemap: Google reindexa y desindexa las mismas fichas en
    bucle. El orden tiene que ser total, y ``id_externo`` es la única columna
    que lo garantiza.
    """
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    assert "l2.id_externo) < (" in clausula
    assert clausula.rstrip().endswith("l.id_externo))")


def test_el_rango_de_python_espeja_el_de_sql() -> None:
    """Las dos definiciones tienen que ordenar igual o el detector y la
    proyección elegirían canónicas distintas para el mismo contrato.

    El tercer criterio pasó a ser ``coalesce(primera_extraccion,
    fecha_extraccion, '9999')`` en la revisión ``v100`` —``fecha_extraccion`` la
    reescribe el upsert en cada pasada, así que no sirve de desempate estable— y
    el gemelo Python se quedó mirando sólo a ``fecha_extraccion``. Este test
    falló por esa desalineación real, no porque describiera el mundo viejo: se
    reescribe contra el fragmento vigente y se le añade abajo el caso que
    distingue las dos definiciones, que el anterior no tenía.
    """
    clausula = fila_canonica_sql(alias="l", gemelo="l2", filtro_gemelo="true")

    # Mismo orden de criterios, y el mismo relleno para las fechas ausentes.
    assert rango_de_fuente_sql("l") in clausula
    assert "coalesce(l.fecha_publicacion, '9999')" in clausula
    assert "coalesce(l.primera_extraccion, l.fecha_extraccion, '9999')" in clausula

    fila = {
        "id_externo": "ted:1",
        "fuente": "ted",
        "fecha_publicacion": None,
        "primera_extraccion": None,
        "fecha_extraccion": None,
    }
    assert _rango_canonico(fila) == (2, "9999", "9999", "ted:1")


@pytest.mark.parametrize(
    ("fuente", "rango"),
    [
        ("placsp", 0),
        ("bulk_202606", 0),
        ("pscp", 1),
        ("galicia_rss", 1),
        ("placsp_watched_company_awards", 1),
        # `bulk` sin guion bajo no es la etiqueta del carril bulk: el SQL compara
        # el prefijo exacto, no un LIKE cuyo `_` sería comodín.
        ("bulkx", 1),
        (None, 1),
        ("ted", 2),
    ],
)
def test_el_rango_de_fuente_pone_placsp_primero_y_ted_al_final(
    fuente: str | None, rango: int
) -> None:
    """PLACSP (con su carril ``bulk_YYYYMM``) → el resto → TED.

    Los dos defectos que cierra el criterio de ``v157``: el upsert reescribe
    ``fuente`` con la etiqueta del carril que refrescó la fila, así que una
    fila de PLACSP traída por el bulk dejaba de contar como PLACSP; y TED, que
    republica lo que el comprador ya publicó en su plataforma, ganaba a PSCP o
    a un RSS autonómico solo por ser más antigua. El dedupe por referencia ya
    aplicaba las dos reglas (ADR-026); la vista no.
    """
    fila = {"id_externo": "X", "fuente": fuente, "fecha_publicacion": None}

    assert _rango_canonico(fila)[0] == rango


def test_ted_pierde_frente_a_otra_fuente_aunque_sea_mas_antigua() -> None:
    ted = _fila("ted:0001", fuente="ted", fecha_publicacion="2020-01-01")
    pscp = _fila("pscp:A", fuente="pscp", fecha_publicacion="2026-12-31")

    assert _pick_canonical(ted, pscp)[0]["id_externo"] == "pscp:A"
    assert _pick_canonical(pscp, ted)[0]["id_externo"] == "pscp:A"


def test_el_bulk_cuenta_como_placsp() -> None:
    bulk = _fila("EXP-1", fuente="bulk_202606", fecha_publicacion="2026-12-31")
    pscp = _fila("pscp:A", fuente="pscp", fecha_publicacion="2020-01-01")

    assert _pick_canonical(pscp, bulk)[0]["id_externo"] == "EXP-1"


def test_el_rango_prefiere_la_primera_extraccion_sobre_la_ultima() -> None:
    """El caso que separa las dos definiciones, y el que hace caro equivocarse.

    Dos gemelas sin ``fecha_publicacion`` —PSCP no la trae en la mayoría de sus
    avisos—: la vista desde hace tiempo y la recién aparecida. El SQL ordena por
    el **primer** avistamiento, que es inmutable; mirar ``fecha_extraccion``
    —que ``db/upsert.py`` reescribe en cada pasada— hacía que el detector
    prefiriera la otra. Con las dos definiciones discrepando, el job marcaba
    como duplicada justo la fila que la superficie publica y escondía la URL
    viva: el error caro, el de hacer desaparecer un contrato que existe.
    """
    veterana = {
        "id_externo": "pscp:A",
        "fuente": "pscp",
        "fecha_publicacion": None,
        "primera_extraccion": "2024-01-05T00:00:00+00:00",
        "fecha_extraccion": "2026-09-01T00:00:00+00:00",
    }
    recien_vista = {
        "id_externo": "pscp:B",
        "fuente": "pscp",
        "fecha_publicacion": None,
        "primera_extraccion": "2026-08-30T00:00:00+00:00",
        "fecha_extraccion": "2026-08-30T00:00:00+00:00",
    }

    assert _pick_canonical(recien_vista, veterana)[0]["id_externo"] == "pscp:A"
    assert _pick_canonical(veterana, recien_vista)[0]["id_externo"] == "pscp:A"


def test_el_rango_conserva_fecha_extraccion_como_respaldo() -> None:
    """El tercer término del ``coalesce`` no es decorativo.

    Mientras ``db/upsert.py`` no escriba ``primera_extraccion`` en el INSERT
    (ver el docstring de la revisión ``v100``), las filas nuevas la traen a
    ``NULL``. Si el gemelo dejara de mirar ``fecha_extraccion``, esas filas
    perderían el desempate entero y volverían a decidirse por ``id_externo``.
    """
    sin_columna = {
        "id_externo": "ted:9",
        "fuente": "ted",
        "fecha_publicacion": None,
        "primera_extraccion": None,
        "fecha_extraccion": "2026-04-01T00:00:00+00:00",
    }

    assert _rango_canonico(sin_columna)[2] == "2026-04-01T00:00:00+00:00"


def _fila(id_externo: str, **campos: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id_externo": id_externo,
        "fuente": "ted",
        "fecha_publicacion": "2026-05-01",
        "fecha_extraccion": "2026-05-01T00:00:00+00:00",
    }
    base.update(campos)
    return base


def test_la_canonica_no_depende_del_orden_de_los_argumentos() -> None:
    """El bug que arregla ``_rango_canonico``: antes decidía el orden de la query.

    Dos reemisiones con las mismas fechas empataban, y ``_pick_canonical``
    devolvía ``(a, b)`` — o sea, la que Postgres hubiera puesto primera. La
    canónica cambiaba entre ejecuciones sin que cambiara ni un dato.
    """
    a, b = _fila("ted:0002"), _fila("ted:0001")

    assert _pick_canonical(a, b)[0]["id_externo"] == "ted:0001"
    assert _pick_canonical(b, a)[0]["id_externo"] == "ted:0001"


def test_placsp_sigue_ganando_sobre_las_demas_fuentes() -> None:
    """El criterio anterior no se pierde: PLACSP lleva más detalle de adjudicación."""
    placsp = _fila("ZZZ-9999", fuente="placsp", fecha_publicacion="2026-12-31")
    pscp = _fila("pscp:AAA-0001", fuente="pscp", fecha_publicacion="2020-01-01")

    canonica, duplicada = _pick_canonical(pscp, placsp)

    assert canonica["id_externo"] == "ZZZ-9999"
    assert duplicada["id_externo"] == "pscp:AAA-0001"


def test_entre_iguales_gana_la_publicacion_mas_antigua() -> None:
    """Preferir la más antigua es lo que mantiene quieta la URL ante corrigendos."""
    original = _fila("ted:0009", fecha_publicacion="2026-01-10")
    corrigendo = _fila("ted:0001", fecha_publicacion="2026-03-02")

    assert _pick_canonical(corrigendo, original)[0]["id_externo"] == "ted:0009"


# ---------------------------------------------------------------------------
# El índice de candidatas del detector
# ---------------------------------------------------------------------------


def test_el_indice_del_detector_se_filtra_como_la_superficie_publica() -> None:
    """Si no, el job puede proponer como canónica una fila que no se publica.

    Secuencia del fallo: el detector marca B como duplicada de A, un humano
    confirma el par en ``resolver_pendiente``, ``exclude_duplicados_sql`` esconde B
    — y como A no supera el umbral de sustancia, el contrato desaparece entero
    de la superficie pública. Es el mismo fallo que
    ``test_la_subconsulta_filtra_la_fila_gemela_igual_que_la_exterior`` protege
    en el lado SQL.

    Y tampoco se acota a una sola fuente: ``fila_canonica_sql`` compara
    ``licitaciones l2`` sin filtro de fuente, así que un índice por fuente no
    veía los pares PLACSP↔PSCP que el SQL sí colapsa.
    """
    from db.repositories import dedupe as dedupe_repo

    capturado: dict[str, Any] = {}

    def _execute(sql: str, params: Any = None) -> MagicMock:
        capturado["sql"] = sql
        cursor = MagicMock()
        cursor.description = [("id_externo",)]
        cursor.__iter__.return_value = iter([])
        return cursor

    ctx = MagicMock()
    ctx.__enter__.return_value.execute.side_effect = _execute

    with patch("db.repositories.dedupe.connect_read", return_value=ctx):
        assert list(dedupe_repo.iter_filas_publicables_de_organos(["organ a"])) == []

    sql = _normalizar(capturado["sql"])
    assert _normalizar(publico_mod._publicable_sql("l")) in sql
    assert "fuente = %s" not in sql


def _fila_repub(id_externo: str, **campos: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id_externo": id_externo,
        "organo_contratacion": "Òrgan A",
        "titulo": "Servei de manteniment de la infraestructura",
        "cpv": "72000000",
        "fuente": "pscp",
        "fecha_publicacion": "2026-03-02",
        "fecha_extraccion": "2026-03-02T00:00:00",
    }
    base.update(campos)
    return base


def _correr_detector(nuevas: list[dict[str, Any]], indice: list[dict[str, Any]]) -> list[Any]:
    """Ejecuta ``detect_republicaciones`` con el repositorio doblado y devuelve las marcas."""
    import services.dedupe as sd

    capturadas: list[Any] = []
    with (
        patch.object(sd.dedupe_repo, "filas_nuevas_de_fuente", return_value=nuevas),
        patch.object(
            sd.dedupe_repo, "iter_filas_publicables_de_organos", return_value=iter(indice)
        ),
        patch.object(sd.dedupe_repo, "marcar_duplicados", side_effect=capturadas.extend),
        patch.object(sd, "get_cursor", return_value=None),
        patch.object(sd, "set_cursor"),
    ):
        sd.detect_republicaciones(fuente="pscp")
    return capturadas


def test_una_fila_nueva_no_publicable_se_marca_contra_su_gemela_buena() -> None:
    """El caso que el `len(grupo) < 2` de antes no podía ver.

    La fila nueva puede no superar el umbral de sustancia y por tanto no estar
    en el índice. Es justo cuando hay que marcarla: esconde la copia pobre y
    deja viva la buena.
    """
    nueva = _fila_repub("pscp:B", fecha_publicacion="2026-03-19")
    publicable = _fila_repub("pscp:A")

    marcas = _correr_detector([nueva], [publicable])

    assert [(m[0], m[1]) for m in marcas] == [("pscp:B", "pscp:A")]


def _consulta(id_externo: str = "placsp_consultas:L01:1/2026", **campos: Any) -> dict[str, Any]:
    return _fila_repub(id_externo, fuente="placsp_consultas", estado="CPM", **campos)


def test_una_consulta_anterior_no_tapa_a_la_licitacion_que_anuncia() -> None:
    """Más antigua que la licitación de TED (rango 2), la consulta (rango 1) era su canónica."""
    ted = _fila_repub("ted:1-2026", fuente="ted", fecha_publicacion="2026-03-25")

    assert _correr_detector([ted], [_consulta(), ted]) == []


def test_una_licitacion_no_publicable_tampoco_queda_detras_de_la_consulta() -> None:
    """Fuera del índice, la licitación nueva solo tenía a la consulta por gemela."""
    ted = _fila_repub("ted:1-2026", fuente="ted", fecha_publicacion="2026-03-25")

    assert _correr_detector([ted], [_consulta()]) == []


def test_la_consulta_nueva_no_se_marca_contra_la_licitacion() -> None:
    """La consulta sigue visible en los listados; «Próximas» no filtra duplicados de todos modos."""
    consulta = _consulta()
    placsp = _fila_repub("placsp:L01:EXP-1", fuente="placsp", fecha_publicacion="2026-03-25")

    assert _correr_detector([consulta], [consulta, placsp]) == []


def test_dos_pasadas_sobre_el_mismo_par_no_dejan_marcas_reciprocas() -> None:
    """El criterio no puede depender de algo que cambie sobre la misma fila.

    Las marcas no se reescriben (``ON CONFLICT DO NOTHING``): si la canónica de
    un par cambiara entre pasadas, cada fila quedaría marcada como duplicada de
    la otra y el contrato desaparecería entero.
    """
    consulta = _consulta()
    ted = _fila_repub("ted:1-2026", fuente="ted", fecha_publicacion="2026-03-25")

    marcas = _correr_detector([consulta], [consulta, ted]) + _correr_detector(
        [ted], [consulta, ted]
    )

    assert marcas == []


def test_dos_consultas_reemitidas_siguen_colapsando() -> None:
    """Entre consultas la regla es la de siempre: la más antigua es la canónica."""
    vieja = _consulta("placsp_consultas:L01:1/2026")
    nueva = _consulta("placsp_consultas:L01:1-2026", fecha_publicacion="2026-03-20")

    marcas = _correr_detector([nueva], [vieja, nueva])

    assert [(m[0], m[1]) for m in marcas] == [(nueva["id_externo"], vieja["id_externo"])]


# ---------------------------------------------------------------------------
# Una licitación no se marca detrás de su anuncio previo
# ---------------------------------------------------------------------------


def test_la_licitacion_de_ted_no_queda_detras_de_su_anuncio_previo() -> None:
    """El caso de producción: el anuncio previo y la licitación de TED, mismo mes y título."""
    previo = _fila_repub("ted:428851-2026", fuente="ted", estado="PRE")
    licitacion = _fila_repub(
        "ted:445089-2026", fuente="ted", estado="PUB", fecha_publicacion="2026-03-29"
    )

    assert _correr_detector([licitacion], [previo, licitacion]) == []


def test_la_reemision_de_la_licitacion_sigue_colapsando_aunque_haya_un_previo() -> None:
    """Sin el previo en el grupo, la licitación más antigua vuelve a ser la canónica."""
    previo = _fila_repub("ted:1-2026", fuente="ted", estado="PRE", fecha_publicacion="2026-03-01")
    original = _fila_repub("ted:2-2026", fuente="ted", estado="PUB", fecha_publicacion="2026-03-10")
    corrigendo = _fila_repub(
        "ted:3-2026", fuente="ted", estado="PUB", fecha_publicacion="2026-03-20"
    )

    marcas = _correr_detector([corrigendo], [previo, original, corrigendo])

    assert [(m[0], m[1]) for m in marcas] == [("ted:3-2026", "ted:2-2026")]


def test_el_anuncio_previo_si_se_marca_detras_de_la_licitacion() -> None:
    """Al revés no esconde nada que se pueda presentar: «Próximas» no filtra duplicados."""
    licitacion = _fila_repub(
        "placsp:L01:EXP-1", fuente="placsp", estado="PUB", fecha_publicacion="2026-03-20"
    )
    previo = _fila_repub("pscp:previo", estado="PRE", fecha_publicacion="2026-03-02")

    marcas = _correr_detector([previo], [previo, licitacion])

    assert [(m[0], m[1]) for m in marcas] == [("pscp:previo", "placsp:L01:EXP-1")]


def _correr_por_expediente(nuevas: list[dict[str, Any]], otras: list[dict[str, Any]]) -> list[Any]:
    """Ejecuta ``detect_duplicates`` con el repositorio doblado y devuelve las marcas."""
    import services.dedupe as sd

    capturadas: list[Any] = []
    with (
        patch.object(sd.dedupe_repo, "filas_nuevas_de_fuente", return_value=nuevas),
        patch.object(
            sd.dedupe_repo, "iter_filas_de_otras_fuentes_por_expediente", return_value=iter(otras)
        ),
        patch.object(sd.dedupe_repo, "marcar_duplicados", side_effect=capturadas.extend),
        patch.object(sd, "get_cursor", return_value=None),
        patch.object(sd, "set_cursor"),
    ):
        sd.detect_duplicates(fuente=str(nuevas[0]["fuente"]))
    return capturadas


def _agregada_previa() -> dict[str, Any]:
    return _fila_repub(
        "placsp_agregadas:81774653:1033/25",
        fuente="placsp_agregadas",
        estado="PRE",
        fecha_publicacion="2026-10-22",
    )


def _pscp_licitacion(estado: str = "PUB") -> dict[str, Any]:
    return _fila_repub(
        "pscp:e75718c8-d377-4870-b389-df00e58140ff:1033/25",
        estado=estado,
        fecha_publicacion="2026-10-29",
    )


def test_por_expediente_la_licitacion_no_queda_detras_de_la_agregada_en_pre() -> None:
    """El caso de producción: la agregada se quedó en ``PRE`` y PSCP ya publicó la licitación."""
    assert _correr_por_expediente([_pscp_licitacion()], [_agregada_previa()]) == []


def test_cuando_el_previo_pasa_a_pub_se_marca_una_sola_vez_y_sin_reciproca() -> None:
    """La canónica no cambia con el estado: solo se escribe la marca cuando ya no tapa nada."""
    agregada = _agregada_previa()
    pscp = _pscp_licitacion()

    antes = _correr_por_expediente([pscp], [agregada])
    agregada["estado"] = "PUB"
    despues = _correr_por_expediente([agregada], [pscp])

    assert antes == []
    assert [(m[0], m[1]) for m in despues] == [(pscp["id_externo"], agregada["id_externo"])]


def test_la_edicion_de_hace_siete_anos_no_tapa_la_convocatoria_viva() -> None:
    """El mismo objeto licitado en 2019 no es reemisión del licitado en 2026."""
    nueva = _fila_repub("pscp:2026")
    vieja = _fila_repub("pscp:2019", fecha_publicacion="2019-03-02")

    assert _correr_detector([nueva], [vieja]) == []


def test_una_pasada_sin_pares_mueve_igualmente_el_watermark() -> None:
    """Si no, la misma pasada se repite para siempre sobre las mismas filas."""
    import services.dedupe as sd

    sin_organo = _fila_repub("pscp:C", organo_contratacion=None)
    with (
        patch.object(sd.dedupe_repo, "filas_nuevas_de_fuente", return_value=[sin_organo]),
        patch.object(sd.dedupe_repo, "iter_filas_publicables_de_organos", return_value=iter([])),
        patch.object(sd.dedupe_repo, "marcar_duplicados"),
        patch.object(sd, "get_cursor", return_value=None),
        patch.object(sd, "set_cursor") as set_cursor,
    ):
        resultado = sd.detect_republicaciones(fuente="pscp")

    assert resultado.evaluadas == 1
    assert set_cursor.call_args.kwargs["last_seen_updated"] == "2026-03-02T00:00:00"


def test_sin_cursor_la_pasada_arranca_en_el_inicio_que_le_dan() -> None:
    """Activado sobre una fuente sin cursor, no evalúa el corpus entero."""
    import services.dedupe as sd

    with (
        patch.object(sd.dedupe_repo, "filas_nuevas_de_fuente", return_value=[]) as nuevas,
        patch.object(sd, "get_cursor", return_value=None),
    ):
        sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-11-07T06:00:00+00:00")

    nuevas.assert_called_once_with("pscp", "2026-11-07T06:00:00+00:00")


def test_con_cursor_manda_el_cursor() -> None:
    import services.dedupe as sd

    with (
        patch.object(sd.dedupe_repo, "filas_nuevas_de_fuente", return_value=[]) as nuevas,
        patch.object(sd, "get_cursor", return_value={"last_seen_updated": "2026-11-01T00:00:00"}),
    ):
        sd.detect_republicaciones(fuente="pscp", sin_cursor_desde="2026-11-07T06:00:00+00:00")

    nuevas.assert_called_once_with("pscp", "2026-11-01T00:00:00")


def test_sin_organos_el_indice_no_toca_la_base() -> None:
    """Una pasada sin órganos no puede degenerar en un SELECT sin WHERE útil."""
    from db.repositories import dedupe as dedupe_repo

    with patch("db.repositories.dedupe.connect_read") as conectar:
        assert list(dedupe_repo.iter_filas_publicables_de_organos([])) == []

    conectar.assert_not_called()


# ---------------------------------------------------------------------------
# Clave de reemisión en Python
# ---------------------------------------------------------------------------


def test_la_clave_de_reemision_ignora_mayusculas_y_bordes() -> None:
    """Es lo mismo que hace ``lower(btrim(...))`` en SQL."""
    a = republicacion_key("Departament de Salut", "  Servei de manteniment  ", "72000000")
    b = republicacion_key("DEPARTAMENT DE SALUT", "servei de manteniment", "72004000")

    assert a is not None
    assert a == b  # el CPV baja a 4 dígitos: 7200 en los dos


def test_la_clave_de_reemision_separa_lo_que_no_es_el_mismo_contrato() -> None:
    """Distinto órgano, distinto CPV4 o distinto título ⇒ claves distintas."""
    base = republicacion_key("Òrgan A", "Servei de manteniment", "72000000")

    assert base != republicacion_key("Òrgan B", "Servei de manteniment", "72000000")
    assert base != republicacion_key("Òrgan A", "Servei de manteniment", "48000000")
    assert base != republicacion_key("Òrgan A", "Servei de neteja", "72000000")


def test_sin_organo_o_sin_titulo_no_hay_clave() -> None:
    """Equivale al ``NULL`` del SQL: una fila así no colapsa contra ninguna otra.

    Es la mitad conservadora del diseño. Ante la duda, la fila se publica: el
    error caro no es enseñar un duplicado, es esconder un contrato que existe.
    """
    assert republicacion_key(None, "Servei de manteniment", "72000000") is None
    assert republicacion_key("   ", "Servei de manteniment", "72000000") is None
    assert republicacion_key("Òrgan A", None, "72000000") is None
    assert republicacion_key("Òrgan A", "   ", "72000000") is None


def test_sin_cpv_la_clave_sigue_existiendo() -> None:
    """Un CPV ausente no impide reconocer la reemisión; solo la hace menos estricta.

    Mismo criterio que ``match_key``, que también deja el hueco vacío en vez de
    rendirse. Dos filas sin CPV que coincidan en órgano y título son la misma
    página aunque ninguna declare el código.
    """
    sin_cpv = republicacion_key("Òrgan A", "Servei de manteniment", None)
    cpv_basura = republicacion_key("Òrgan A", "Servei de manteniment", "no-es-un-cpv")

    assert sin_cpv is not None
    assert sin_cpv == cpv_basura


def test_normalize_titulo_devuelve_none_para_lo_vacio() -> None:
    assert normalize_titulo(None) is None
    assert normalize_titulo("   ") is None
    assert normalize_titulo("  Servei  ") == "servei"


def test_la_clave_separa_las_ediciones_anuales_de_la_misma_convocatoria() -> None:
    """El gemelo Python del arreglo de arriba, y por el mismo motivo.

    "Servei de manteniment de la infraestructura X" del mismo órgano y el mismo
    CPV4, licitado en 2019 y en 2026, son dos contratos, no una reemisión.
    """
    edicion_2019 = republicacion_key(
        "Òrgan A", "Servei de manteniment", "72000000", periodo="2019-03"
    )
    edicion_2026 = republicacion_key(
        "Òrgan A", "Servei de manteniment", "72000000", periodo="2026-03"
    )

    assert edicion_2019 != edicion_2026


def test_la_clave_sigue_colapsando_el_corrigendo_del_mismo_mes() -> None:
    """Lo que la componente temporal NO puede romper: la reemisión real.

    Un corrigendo o el anuncio de adjudicación del mismo expediente llegan en
    días. Si el año-mes los separase, el arreglo habría cambiado un fallo caro
    por el barato en todos los casos en vez de solo en el borde del mes.
    """
    anuncio = _clave_de_fila(
        {
            "organo_contratacion": "Òrgan A",
            "titulo": "Servei de manteniment",
            "cpv": "72000000",
            "fecha_publicacion": "2026-03-02",
            "fecha_extraccion": "2026-03-02T00:00:00+00:00",
        }
    )
    corrigendo = _clave_de_fila(
        {
            "organo_contratacion": "ÒRGAN A",
            "titulo": "  Servei de manteniment  ",
            "cpv": "72004000",
            "fecha_publicacion": "2026-03-19",
            "fecha_extraccion": "2026-03-19T00:00:00+00:00",
        }
    )

    assert anuncio is not None
    assert anuncio == corrigendo


def test_el_periodo_de_python_espeja_el_coalesce_del_sql() -> None:
    """`coalesce` salta los NULL, no los vacíos: la cadena vacía gana igual."""
    assert periodo_canonico("2026-03-19", "2026-04-01T00:00:00+00:00") == "2026-03"
    assert periodo_canonico(None, "2026-04-01T00:00:00+00:00") == "2026-04"
    assert periodo_canonico("", "2026-04-01T00:00:00+00:00") == ""
    assert periodo_canonico(None, None) == ""
    # `primera_extraccion` va en medio, igual que en `periodo_publicacion_sql`.
    assert (
        periodo_canonico(
            None, "2026-09-01T00:00:00+00:00", primera_extraccion="2024-01-05T00:00:00+00:00"
        )
        == "2024-01"
    )


def test_la_clave_del_detector_usa_la_primera_extraccion_de_la_fila() -> None:
    """La otra mitad de la desalineación de ``v100``, y la más cara de las dos.

    ``periodo_publicacion_sql`` pasó a respaldar la ``fecha_publicacion``
    ausente con ``primera_extraccion``, pero ``_clave_de_fila`` seguía llamando
    a ``periodo_canonico`` sin ese argumento. Como ``fecha_extraccion`` la
    reescribe el upsert en cada pasada, el año-mes que calculaba el detector
    **se movía solo al cruzar de mes** mientras el de la proyección quedaba
    fijo: las dos partían el mismo grupo de gemelas de forma distinta y el job
    proponía pares que la superficie no colapsa (o dejaba de ver los que sí).
    """
    fila = {
        "organo_contratacion": "Òrgan A",
        "titulo": "Servei de manteniment",
        "cpv": "72000000",
        "fecha_publicacion": None,
        "primera_extraccion": "2024-01-05T00:00:00+00:00",
        # El upsert la reescribió el mes pasado; no puede decidir la clave.
        "fecha_extraccion": "2026-09-01T00:00:00+00:00",
    }

    clave = _clave_de_fila(fila)

    assert clave is not None
    assert "|2024-01|" in clave


def test_el_repositorio_trae_la_columna_que_el_gemelo_necesita() -> None:
    """Sin ella en el ``SELECT`` el gemelo no puede espejar nada.

    ``_clave_de_fila`` y ``_rango_canonico`` leen ``primera_extraccion`` del
    dict de la fila: si la consulta no la trae, ``.get`` devuelve ``None`` y los
    dos caen al respaldo antiguo en silencio, que es exactamente la divergencia
    que los dos tests de arriba existen para impedir.
    """
    from db.repositories import dedupe as dedupe_repo

    assert "l.primera_extraccion" in dedupe_repo._COLUMNAS


def test_el_organo_se_pliega_como_en_sql_y_no_mas() -> None:
    """El detector no puede plegar más que el filtro que decide qué se publica.

    `normalize_organo` retira formas societarias; el SQL solo baja a minúsculas
    y quita acentos. Usar el primero hacía que el detector propusiera a revisión
    pares que la proyección no colapsa.
    """
    assert plegar_organo("  Òrgan de Contractació  ") == "organ de contractacio"
    assert plegar_organo("ACME S.A.") != plegar_organo("ACME")
    assert plegar_organo(None) is None
    assert plegar_organo("   ") is None


def test_la_clave_es_estable_entre_procesos() -> None:
    """Un valor literal y no dos llamadas: `hash()` coincide consigo mismo dentro de un
    proceso y cambia en el siguiente, y el sitemap cambiaría de URL en cada regeneración."""
    assert (
        republicacion_key("Departament de Salut", "Servei de manteniment", "72000000")
        == "departament de salut|7200||servei de manteniment"
    )


@pytest.mark.parametrize(
    ("canonica", "duplicada", "tapa"),
    [
        ({"estado": "PRE"}, {"estado": "PUB"}, True),
        ({"estado": "PRE"}, {"estado": None}, True),  # sin estado cuenta como licitación
        ({"estado": "PRE"}, {"estado": "CPM"}, False),
        ({"estado": "PUB"}, {"estado": "PRE"}, False),
        # La consulta anulada sigue siendo una consulta, como en `anuncio_previo_sql`.
        ({"fuente": "placsp_consultas", "estado": "ANUL"}, {"estado": "PUB"}, True),
        ({"estado": "PUB"}, {"fuente": "placsp_consultas", "estado": "ANUL"}, False),
    ],
)
def test_que_marca_tapa_a_una_licitacion(
    canonica: dict[str, Any], duplicada: dict[str, Any], tapa: bool
) -> None:
    from services.dedupe import _tapa_a_una_licitacion

    assert _tapa_a_una_licitacion(canonica, duplicada) is tapa


_CERRADA = {"estado": "RES", "fuente": "placsp", "fecha_publicacion": "2026-11-10"}
_VIVA = {"estado": "PUB", "fuente": "placsp", "fecha_publicacion": "2026-11-26"}
_PSCP_CERRADA = {**_CERRADA, "estado": "ANUL", "fuente": "pscp", "id_externo": "pscp:u1:X1"}
_PSCP_VIVA = {**_VIVA, "fuente": "pscp", "id_externo": "pscp:u2:X1.1"}


@pytest.mark.parametrize(
    ("canonica", "duplicada", "relanza"),
    [
        (_CERRADA, _VIVA, True),
        ({**_CERRADA, "estado": "ANUL"}, _VIVA, True),
        # La canónica sigue abierta: es una reemisión, no un relanzamiento.
        ({**_CERRADA, "estado": "PUB"}, _VIVA, False),
        # La duplicada también está cerrada.
        (_CERRADA, {**_VIVA, "estado": "ADJ"}, False),
        # PLACSP entra como `placsp` y como `bulk_*`: es la misma fuente.
        ({**_CERRADA, "fuente": "bulk_202611"}, {**_VIVA, "fuente": "bulk_202612"}, True),
        (_CERRADA, {**_VIVA, "fuente": "bulk_202612"}, True),
        # En PLACSP, la regla de la vista de canónicas (`cerrada_relanzada_sql`): las
        # fechas no cuentan y vale cualquier estado que no cierre ni anuncie.
        (_CERRADA, {**_VIVA, "fecha_publicacion": "2026-11-10"}, True),
        ({**_CERRADA, "fecha_publicacion": None}, _VIVA, True),
        (_CERRADA, {**_VIVA, "estado": "EV"}, True),
        (_CERRADA, {**_VIVA, "estado": None}, True),
        (_CERRADA, {**_VIVA, "estado": "PRE"}, False),
        # En PSCP, la regla de la vista desde v208: abierta, otro código y un día
        # posterior (Collserola: X2026000761 anulado, X2026000761.1 relanzado).
        (_PSCP_CERRADA, _PSCP_VIVA, True),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "estado": "EV"}, True),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "estado": "PRE"}, False),
        # Mismo código: otra ficha de fase del mismo expediente, no un relanzamiento.
        (_PSCP_CERRADA, {**_PSCP_VIVA, "id_externo": "pscp:u2:X1"}, False),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "id_externo": "pscp:u2"}, False),
        # Publicada el mismo día, también con la hora completa.
        (_PSCP_CERRADA, {**_PSCP_VIVA, "fecha_publicacion": "2026-11-10"}, False),
        (_PSCP_CERRADA, {**_PSCP_VIVA, "fecha_publicacion": "2026-11-10T10:11:12+01:00"}, False),
        # Sin fecha en la canónica, nula o vacía, no hay orden que comparar.
        ({**_PSCP_CERRADA, "fecha_publicacion": None}, _PSCP_VIVA, False),
        ({**_PSCP_CERRADA, "fecha_publicacion": ""}, _PSCP_VIVA, False),
        # En el resto de fuentes, en PUB y un día posterior.
        (
            {**_CERRADA, "fuente": "placsp_agregadas"},
            {**_VIVA, "fuente": "placsp_agregadas"},
            True,
        ),
        (
            {**_CERRADA, "fuente": "placsp_agregadas"},
            {**_VIVA, "fuente": "placsp_agregadas", "estado": "EV"},
            False,
        ),
        # Copia de otra fuente: su fecha es la suya y su estado puede ir atrasado.
        (_CERRADA, {**_VIVA, "fuente": "regional_rss_andalucia"}, False),
        # TED deja el estado en PUB aunque el contrato esté adjudicado.
        (_CERRADA, {**_VIVA, "fuente": "ted"}, False),
        ({**_CERRADA, "fuente": "ted"}, {**_VIVA, "fuente": "ted"}, False),
    ],
)
def test_que_marca_esconde_un_relanzamiento_tras_la_cerrada(
    canonica: dict[str, Any], duplicada: dict[str, Any], relanza: bool
) -> None:
    from services.dedupe import _relanza_una_cerrada

    assert _relanza_una_cerrada(canonica, duplicada, [canonica, duplicada]) is relanza


def test_la_ficha_de_fase_atrasada_de_otro_expediente_no_relanza() -> None:
    """La ficha en PUB de un expediente ya adjudicado es una fase atrasada (v208)."""
    from services.dedupe import _relanza_una_cerrada

    adjudicada = {**_PSCP_VIVA, "id_externo": "pscp:u3:X1.1", "estado": "ADJ"}
    assert not _relanza_una_cerrada(
        _PSCP_CERRADA, _PSCP_VIVA, [_PSCP_CERRADA, _PSCP_VIVA, adjudicada]
    )
    # Otra fuente con el mismo código no cuenta: la regla es dentro de PSCP.
    copia = {**adjudicada, "fuente": "placsp_agregadas"}
    assert _relanza_una_cerrada(_PSCP_CERRADA, _PSCP_VIVA, [_PSCP_CERRADA, _PSCP_VIVA, copia])
