"""Comparación de versiones de un pliego (CU-47): lo que cambia y lo que no lo parece."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from db.repositories.documentos import PaginaDocumento, VersionPliego
from db.repositories.licitaciones.filas import HistorialRow
from services import cambios_pliego
from services.cambios_pliego import (
    CambioClausula,
    MaterialPliego,
    comparar_material,
    comparar_textos,
)

CLAUSULAS = [
    "1. Objeto del contrato. El objeto es el mantenimiento evolutivo de la plataforma de"
    " tramitación electrónica del Ayuntamiento.",
    "2. Presupuesto base de licitación. El presupuesto base asciende a 120.000,00 euros, IVA"
    " excluido.",
    "3. Plazo de presentación. Las proposiciones se presentarán en el plazo de 15 días naturales"
    " desde la publicación del anuncio.",
    "4. Solvencia técnica. El licitador acreditará tres servicios similares por importe de"
    " 80.000 euros en los últimos tres años.",
    "5. Criterios de adjudicación. La oferta económica se valorará hasta 60 puntos.",
    "6. Garantía definitiva. El adjudicatario constituirá una garantía del 5 % del precio final"
    " ofertado.",
    "7. Penalidades. El incumplimiento del tiempo de respuesta se penalizará con 200 euros por"
    " cada hora de retraso.",
    "8. Protección de datos. El contratista tratará los datos personales según las instrucciones"
    " del responsable y los devolverá al terminar el servicio.",
]


def paginas(doc_id: int, texto: str, *, por_pagina: int = 300, ocr: bool = False) -> Any:
    """Trocea ``texto`` en líneas de ~70 y páginas, con cabecera y pie como un PDF real."""
    lineas: list[str] = []
    for parrafo in texto.split("\n"):
        actual = ""
        for palabra in parrafo.split():
            if len(actual) + len(palabra) > 70:
                lineas.append(actual)
                actual = palabra
            else:
                actual = f"{actual} {palabra}".strip()
        lineas.append(actual)
    trozos: list[list[str]] = [[]]
    for linea in lineas:
        if sum(map(len, trozos[-1])) > por_pagina:
            trozos.append([])
        trozos[-1].append(linea)
    salida: list[PaginaDocumento] = []
    offset = 0
    for n, trozo in enumerate(trozos, start=1):
        cuerpo = "\n".join(
            ["AYUNTAMIENTO DE PRUEBAS", *trozo, f"Página {n} de {len(trozos)}", "CSV: AB12CD34EF56"]
        )
        salida.append(
            PaginaDocumento(
                documento_id=doc_id,
                page_number=n,
                texto=cuerpo,
                start_offset=offset,
                end_offset=offset + len(cuerpo),
                ocr=ocr,
            )
        )
        offset += len(cuerpo) + 1
    return salida


def _comparar(antes: list[str], despues: list[str], **kw: Any) -> list[CambioClausula]:
    return comparar_textos(
        1, paginas(1, "\n".join(antes)), 2, paginas(2, "\n".join(despues), **kw)
    )[0]


def _texto(tramos: list[Any]) -> str:
    return " ".join(t.texto for t in tramos)


def _cambia(tramos: list[Any]) -> str:
    return " ".join(t.texto for t in tramos if t.cambia)


# ── Lo que no es un cambio ─────────────────────────────────────────────────


_INDICE = "Presupuesto base de licitación ........................ {}"


@pytest.mark.parametrize(
    ("antes", "despues", "por_pagina"),
    [
        pytest.param(CLAUSULAS, CLAUSULAS, 140, id="repaginacion"),
        pytest.param(CLAUSULAS, [*CLAUSULAS[1:], CLAUSULAS[0]], 300, id="cambia-de-sitio"),
        pytest.param(
            [_INDICE.format(4), *CLAUSULAS], [_INDICE.format(9), *CLAUSULAS], 300, id="indice"
        ),
    ],
)
def test_no_es_un_cambio(antes: list[str], despues: list[str], por_pagina: int) -> None:
    assert _comparar(antes, despues, por_pagina=por_pagina) == []


def test_ni_las_tildes_ni_los_guiones_de_corte_ni_la_numeracion() -> None:
    antes = paginas(1, "\n".join(CLAUSULAS))
    despues = paginas(2, "\n".join(CLAUSULAS))
    for pagina in despues:
        pagina["texto"] = (
            pagina["texto"]
            .replace("mantenimiento", "manteni-\nmiento")
            .replace("licitación", "licitacion")
            .replace("8. Protección", "9.- Protección")
        )
    assert comparar_textos(1, antes, 2, despues) == ([], None)


def test_una_tabla_al_borde_de_la_pagina_no_se_toma_por_pie() -> None:
    """«Perfil N: X €» al final de cada página se parece a un pie, y es el contrato."""
    tabla = [f"Perfil {n}: {n * 10} euros la hora." for n in range(20, 60)]
    [cambio] = _comparar(tabla, [t.replace("300 euros", "330 euros") for t in tabla])
    assert _cambia(cambio.despues) == "330"


# ── Lo que sí ──────────────────────────────────────────────────────────────


def test_modificada_con_antes_despues_pagina_y_familia() -> None:
    nuevas = [c.replace("15 días", "10 días") for c in CLAUSULAS]
    [cambio] = _comparar(CLAUSULAS, nuevas, por_pagina=140)
    assert (cambio.tipo, cambio.familia, cambio.cambia_cifra) == ("modificada", "plazo", True)
    assert _cambia(cambio.antes) == "15"
    assert _cambia(cambio.despues) == "10"
    assert cambio.cita_antes and cambio.cita_despues
    assert cambio.cita_antes.documento_id == 1
    assert cambio.cita_despues.documento_id == 2
    # Con páginas más cortas la misma cláusula cae más adelante.
    assert cambio.cita_despues.page_number > cambio.cita_antes.page_number


def test_el_apartado_es_el_titulo_que_abre_la_clausula() -> None:
    antes = [
        "1. Objeto del contrato. Desarrollo de la plataforma.",
        "4. Solvencia económica. Se exigirá un volumen anual de al menos 900.000 euros en el mejor"
        " de los tres últimos ejercicios.",
    ]
    despues = [antes[0], antes[1].replace("900.000", "700.000")]
    (cambio,) = _comparar(antes, despues)
    assert cambio.apartado == "4. Solvencia económica."
    # El texto no nombra la solvencia: la familia sale del título.
    assert cambio.familia == "solvencia"


def test_la_cita_apunta_al_texto_de_su_pagina() -> None:
    nuevas = [c.replace("200 euros", "350 euros") for c in CLAUSULAS]
    despues = paginas(2, "\n".join(nuevas), por_pagina=400)
    [cambio] = comparar_textos(1, paginas(1, "\n".join(CLAUSULAS)), 2, despues)[0]
    cita = cambio.cita_despues
    assert cita and cita.start_offset is not None and cita.end_offset is not None
    pagina = despues[cita.page_number - 1]
    trozo = pagina["texto"][
        cita.start_offset - pagina["start_offset"] : cita.end_offset - pagina["start_offset"]
    ]
    assert "350 euros" in " ".join(trozo.split())


def test_los_decimales_cuentan() -> None:
    [cambio] = _comparar(CLAUSULAS, [c.replace("120.000,00", "120.000,50") for c in CLAUSULAS])
    assert cambio.familia == "presupuesto"
    assert _cambia(cambio.despues) == "120.000,50"


@pytest.mark.parametrize(
    "frase", ["La oferta sumará hasta {}. Los empates", "Tope: {}. Los empates"]
)
def test_una_cifra_al_final_de_la_frase_no_se_toma_por_numeracion(frase: str) -> None:
    resto = " se resolverán por sorteo ante la mesa de contratación."
    [cambio] = _comparar([frase.format(60) + resto], [frase.format(50) + resto])
    assert (_cambia(cambio.antes), _cambia(cambio.despues)) == ("60.", "50.")


@pytest.mark.parametrize(
    ("indice", "familia"),
    [
        (1, "presupuesto"),
        (2, "plazo"),
        (3, "solvencia"),
        (4, "criterios"),
        (5, "garantias"),
        (6, "penalidades"),
        (7, "otros"),
    ],
)
def test_anadida_y_quitada_llevan_su_familia(indice: int, familia: str) -> None:
    sin_ella = [c for n, c in enumerate(CLAUSULAS) if n != indice]
    quitadas = _comparar(CLAUSULAS, sin_ella)
    anadidas = _comparar(sin_ella, CLAUSULAS)
    assert [(c.tipo, c.familia) for c in quitadas] == [("quitada", familia)]
    assert [(c.tipo, c.familia) for c in anadidas] == [("anadida", familia)]
    assert quitadas[0].cita_despues is None and anadidas[0].cita_antes is None


def test_primero_lo_que_importa_y_dentro_lo_que_mueve_cifras() -> None:
    nuevas = [
        c.replace("al terminar el servicio", "en cuanto termine el servicio")
        .replace("200 euros", "300 euros")
        .replace("120.000,00", "150.000,00")
        .replace("15 días naturales", "15 días hábiles")
        for c in CLAUSULAS
    ]
    cambios = _comparar(CLAUSULAS, nuevas)
    assert [c.familia for c in cambios] == ["plazo", "presupuesto", "penalidades", "otros"]
    assert [c.cambia_cifra for c in cambios] == [False, True, True, False]


def test_el_contexto_sin_cambios_se_recorta() -> None:
    larga = " ".join(f"palabra{n}" for n in range(400))
    [cambio] = _comparar(
        [f"Descripción {larga} final 5 meses"], [f"Descripción {larga} final 6 meses"]
    )
    assert len(_texto(cambio.antes)) < 400
    assert _cambia(cambio.antes) == "5"


def test_por_encima_del_tope_dice_hasta_donde_comparo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cambios_pliego, "MAX_CLAUSULAS", 40)
    antes = [f"{t} del puesto {n} de la relación." for n in range(60) for t in ("Alta", "Baja")]
    despues = [t.replace("puesto 3 ", "puesto 777 ") for t in antes]
    despues[-1] = "Cierre distinto del final."
    cambios, hasta = comparar_textos(
        1, paginas(1, "\n".join(antes)), 2, paginas(2, "\n".join(despues))
    )
    assert hasta is not None
    assert cambios and all("777" in _texto(c.despues) for c in cambios)


def test_comparar_no_depende_de_lo_largo_del_renglon() -> None:
    """De menos a más: si vuelve a crecer de más, falla en el primero en vez de no acabar."""

    def _pagina(texto: str) -> list[PaginaDocumento]:
        return [
            PaginaDocumento(
                documento_id=1,
                page_number=1,
                texto=texto,
                start_offset=0,
                end_offset=len(texto),
                ocr=False,
            )
        ]

    for relleno, renglones in (
        ("." * 10_000, 1),
        (" " * 20_000, 1),
        ("." * 100_000, 1),
        (" " * 100_000, 1),
        ("." * 200, 200),
    ):
        antes = "\n".join([f"El plazo es de{relleno}diez días"] * renglones)
        inicio = time.process_time()
        [cambio], _ = comparar_textos(1, _pagina(antes), 2, _pagina(f"{antes} hábiles"))
        assert time.process_time() - inicio < 1, (relleno[:6], len(relleno), renglones)
        assert _cambia(cambio.despues) == "hábiles"


# ── Emparejado de versiones ────────────────────────────────────────────────


def version(id_: int, creado: str, retirado: str | None = None, **campos: Any) -> VersionPliego:
    fila: dict[str, Any] = {
        "id": id_,
        "tipo": "legal",
        "origen": "placsp",
        "uri": f"https://contrataciondelestado.es/{id_}",
        "filename": "PCAP.pdf",
        "status": "extracted",
        "sha256": f"h{id_}",
        "created_at": creado,
        "retirado_at": retirado,
        **campos,
    }
    return VersionPliego(**fila)  # type: ignore[typeddict-item]  # campos fijados arriba


def resultado(versiones: list[VersionPliego], *textos: Any, **campos: Any) -> Any:
    """Compara las versiones 1, 2, …; cada texto es un ``str`` o sus páginas ya montadas."""
    base: dict[str, Any] = {
        "id_externo": "EXP-1",
        "historial": [],
        "fecha_limite": None,
        "importe": None,
        **campos,
    }
    paginas_por_doc = {
        n: paginas(n, texto) if isinstance(texto, str) else texto
        for n, texto in enumerate(textos, start=1)
    }
    return comparar_material(MaterialPliego(versiones=versiones, paginas=paginas_por_doc, **base))


T0, T1, T2 = "2026-10-01T08:00:00+00:00", "2026-10-10T08:00:00+00:00", "2026-10-20T08:00:00+00:00"
TEXTO = "\n".join(CLAUSULAS)
TEXTO_2 = TEXTO.replace("15 días", "10 días")


def test_empareja_la_sustituta_y_no_la_da_por_documento_nuevo() -> None:
    r = resultado(
        [version(1, T0, T1), version(2, T1, filename="PCAP_rectificado.pdf")], TEXTO, TEXTO_2
    )
    [c] = r.comparaciones
    assert (c.anterior.id, c.nueva.id, c.estado, c.total_cambios) == (1, 2, "con_cambios", 1)
    assert r.sin_sustituto == [] and r.documentos_nuevos == []


def test_rectificado_dos_veces_compara_cada_paso() -> None:
    r = resultado(
        [version(1, T0, T1), version(2, T1, T2), version(3, T2)],
        TEXTO,
        TEXTO_2,
        TEXTO_2.replace("120.000,00", "130.000,00"),
    )
    assert [(c.anterior.id, c.nueva.id) for c in r.comparaciones] == [(2, 3), (1, 2)]


@pytest.mark.parametrize(
    ("versiones", "textos", "sin_sustituto"),
    [
        pytest.param(
            [version(1, T0, T1), version(2, T1), version(3, T1)],
            [TEXTO_2] * 3,
            [(1, "ambiguo")],
            id="dos-candidatas-igual-de-parecidas",
        ),
        pytest.param(
            [version(1, T0, T1), version(2, T0, T1), version(3, T1)],
            [TEXTO] * 3,
            [(1, "ambiguo"), (2, "ambiguo")],
            id="una-nueva-para-dos-retiradas",
        ),
        pytest.param(
            [version(1, T0, T1), version(2, T1), version(3, T1, status="pending")],
            [TEXTO, TEXTO_2],
            [(1, "ambiguo")],
            id="una-por-el-nombre-y-otra-por-el-texto",
        ),
    ],
)
def test_lo_ambiguo_no_se_empareja_ni_se_da_por_nuevo(
    versiones: list[VersionPliego], textos: list[str], sin_sustituto: list[tuple[int, str]]
) -> None:
    r = resultado(versiones, *textos)
    assert r.comparaciones == []
    assert sorted((s.documento.id, s.motivo) for s in r.sin_sustituto) == sin_sustituto
    assert r.documentos_nuevos == []


@pytest.mark.parametrize(
    "nueva",
    [
        pytest.param(version(2, T1, tipo="technical"), id="otro-tipo"),
        pytest.param(version(2, T1, origen="ted"), id="otro-origen"),
        pytest.param(version(2, T0), id="misma-tanda"),
    ],
)
def test_no_cruza_tipo_ni_origen_ni_documentos_de_la_misma_tanda(nueva: VersionPliego) -> None:
    r = resultado([version(1, T0, T1), nueva], TEXTO, TEXTO)
    assert r.comparaciones == []
    assert [s.motivo for s in r.sin_sustituto] == ["sin_candidato"]


@pytest.mark.parametrize(
    ("filename", "texto"),
    [
        (
            "Respuestas a consultas.pdf",
            "Respuestas a las consultas de los licitadores. Se aclara el alcance del soporte.",
        ),
        ("Anexo_II.pdf", TEXTO),
    ],
)
def test_un_anexo_distinto_sale_como_nuevo_y_no_como_diff(filename: str, texto: str) -> None:
    r = resultado(
        [
            version(1, T0, T1, tipo="additional", filename="Anexo I.pdf"),
            version(2, T1, tipo="additional", filename=filename),
        ],
        TEXTO,
        texto,
    )
    assert r.comparaciones == []
    assert [d.id for d in r.documentos_nuevos] == [2]


@pytest.mark.parametrize(
    ("estado", "texto", "motivo"),
    [
        pytest.param("extracted", TEXTO, "ocr", id="ocr"),
        # El OCR sale tan mal que el texto no se parece: se empareja por el nombre.
        pytest.param("extracted", "P1ieg0 de c1áu5u1a5 i1egib1e", "ocr", id="ocr-ilegible"),
        ("sin_texto", None, "sin_texto"),
        ("pending", None, "sin_leer"),
        ("error", None, "no_legible"),
    ],
)
def test_sin_texto_fiable_se_declara_no_comparable(
    estado: str, texto: str | None, motivo: str
) -> None:
    textos = [TEXTO] if texto is None else [TEXTO, paginas(2, texto, ocr=True)]
    r = resultado([version(1, T0, T1), version(2, T1, status=estado)], *textos)
    [c] = r.comparaciones
    assert (c.estado, c.motivo_anterior, c.motivo_nueva) == ("no_comparable", None, motivo)
    assert c.cambios == []


def test_republicado_sin_tocar_el_texto() -> None:
    r = resultado([version(1, T0, T1), version(2, T1)], TEXTO, paginas(2, TEXTO, por_pagina=150))
    assert [c.estado for c in r.comparaciones] == ["sin_cambios"]


def test_el_mismo_fichero_con_otro_enlace_no_es_nuevo() -> None:
    r = resultado([version(1, T0), version(2, T1, sha256="h1", filename="copia.pdf")])
    assert r.documentos_nuevos == []


# ── Datos del anuncio ──────────────────────────────────────────────────────


def _historial(*estados: tuple[str, dict[str, Any]]) -> list[HistorialRow]:
    return [
        HistorialRow(
            id=n,
            id_externo="EXP-1",
            captured_at=cuando,
            source="placsp",
            snapshot_json=json.dumps(snapshot),
            changed_fields="[]",
        )
        for n, (cuando, snapshot) in reversed(list(enumerate(estados)))
    ]


def test_cambios_del_anuncio_desde_el_historial() -> None:
    r = resultado(
        [],
        historial=_historial(
            (T0, {"fecha_limite": None, "importe": 100000.0}),
            (T1, {"fecha_limite": "2026-11-01", "importe": 100000.0}),
            (T2, {"fecha_limite": "2026-11-01T13:00:00+00:00", "importe": 100000.0}),
        ),
        fecha_limite="2026-11-15T13:00:00+00:00",
        importe=90000.0,
    )
    # El hueco que se rellena y la hora que se publica después no son cambios.
    assert len(r.acciones) == 2
    assert "vencimientos" in r.acciones[0] and "margen" in r.acciones[1]
    assert [(c.campo, c.antes, c.despues, c.detectado_at) for c in r.cambios_anuncio] == [
        ("importe", 100000.0, 90000.0, T2),
        ("fecha_limite", "2026-11-01T13:00:00+00:00", "2026-11-15T13:00:00+00:00", T2),
    ]
    assert r.con_documentos is False


def test_un_snapshot_ilegible_no_rompe_el_resto() -> None:
    historial = _historial((T0, {"importe": 1.0}), (T1, {"importe": 2.0}))
    historial[0]["snapshot_json"] = "{roto"
    r = resultado([], historial=historial, importe=3.0)
    assert [(c.antes, c.despues) for c in r.cambios_anuncio] == [(1.0, 3.0)]
