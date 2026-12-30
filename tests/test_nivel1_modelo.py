"""Modelo de nivel 1, «¿es TI?»: features, dataset y entrenamiento, sin BD.

Los datos de entrenamiento son **sintéticos**: ninguno se parece al golden real.
"""

from __future__ import annotations

import random
from typing import Any

import pytest

from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    es_ti_de_version_vigente,
)
from services.ml import nivel1
from services.ml.golden_ti import EjemploGoldenTi
from services.ml.nivel1 import (
    DatosInsuficientes,
    FilaNivel1,
    codigos_cpv,
    comparar_candidatos,
    cpv_es_ti,
    dataset_entrenamiento,
    entrenar_candidato,
    estructura_nivel1,
    etiqueta_nivel1,
    fila_desde_golden,
    idioma_aproximado,
    texto_nivel1,
    tokens_cpv,
)

_SUMMARY = (
    "Id licitación: 2026/123; Órgano de Contratación: Instituto Nacional de "
    "Ciberseguridad; Importe: 1000 EUR; Estado: PUB"
)


@pytest.mark.parametrize(
    ("titulo", "descripcion", "fuente", "texto"),
    [
        # En PLACSP la descripción es el `<summary>`: metadatos, no texto.
        ("Limpieza de oficinas", _SUMMARY, "placsp", "Limpieza de oficinas"),
        ("Limpieza", "lo que sea", "bulk_202609", "Limpieza"),
        ("Llicències", "Programari de gestió", "pscp", "Llicències Programari de gestió"),
        # Algo con forma de summary no entra venga de donde venga.
        ("Limpieza", _SUMMARY, "ted", "Limpieza"),
    ],
)
def test_texto(titulo: str, descripcion: str, fuente: str, texto: str) -> None:
    assert texto_nivel1(titulo, descripcion, fuente) == texto


def test_tokens_cpv_jerarquicos() -> None:
    """Sin ``CPV_TI``, que en la población puntuada vale siempre lo mismo."""
    assert tokens_cpv("72267000-4||48000000") == [
        "CPV2_72",
        "CPV3_722",
        "CPV4_7226",
        "CPV2_48",
        "CPV3_480",
        "CPV4_4800",
    ]
    assert tokens_cpv(None) == ["CPV_NINGUNO"]
    assert codigos_cpv("sin código") == []


def test_cpv_ti() -> None:
    assert cpv_es_ti("45000000||72000000")
    assert not cpv_es_ti("79000000-4")


@pytest.mark.parametrize(
    ("texto", "idioma"),
    [
        ("Servicio de mantenimiento del sistema de gestión del ayuntamiento", "es"),
        ("Servei de manteniment dels equips amb suport", "ca"),
        ("Servizo de mantemento do sistema de xestión do concello", "gl"),
        ("Udalaren kudeaketa sistemaren mantentze zerbitzua eta hornidura", "eu"),
        ("SAP S/4HANA", "und"),
    ],
)
def test_idioma(texto: str, idioma: str) -> None:
    assert idioma_aproximado(texto) == idioma


def test_la_estructura_junta_cpv_e_idioma() -> None:
    assert estructura_nivel1("72000000", "Servei de manteniment") == (
        "CPV2_72 CPV3_720 CPV4_7200 LANG_ca"
    )


@pytest.mark.parametrize(
    ("humano", "llm", "usar_llm", "esperada"),
    [
        (1, False, True, (True, "humano")),  # manda el humano
        (0, True, True, (False, "humano")),
        (None, True, True, (True, "llm")),
        (None, False, True, (False, "llm")),
        (None, True, False, None),  # LLM no apto: no entrena
        (None, None, True, None),  # nadie se pronunció: no es un negativo
    ],
)
def test_prioridad_de_la_etiqueta(humano, llm, usar_llm, esperada) -> None:
    assert etiqueta_nivel1(humano, llm, usar_llm=usar_llm) == esperada


@pytest.mark.parametrize(
    ("marcadores", "es_ti"),
    [
        ([ES_TI_SENTINEL, "ERP"], True),
        ([NO_ES_TI_SENTINEL], False),
        ([ES_TI_SENTINEL, SIN_EVIDENCIA_SENTINEL], None),  # no se pronunció
        (["ERP"], None),
    ],
)
def test_lo_que_dice_el_llm_se_lee_de_sus_marcadores(marcadores, es_ti) -> None:
    assert es_ti_de_version_vigente(marcadores) is es_ti


# ── Dataset ──────────────────────────────────────────────────────────────────


def _golden(id_externo: str, titulo: str, **campos: Any) -> EjemploGoldenTi:
    base: dict[str, Any] = {
        "fuente": "pscp",
        "fecha": "2026-01-01",
        "descripcion": "",
        "cpv": "72000000",
        "es_ti": True,
        "familias": (),
        "fabricantes": (),
        "etiquetado_por": "humano",
        "etiquetado_at": "2026-10-24T00:00:00+00:00",
        "split": "tune",
    }
    return EjemploGoldenTi(id_externo=id_externo, titulo=titulo, **(base | campos))


def _fila_db(id_: str, titulo: str, *, humano=None, llm=None, tecnologia=None) -> dict:
    return {
        "id_externo": id_,
        "fuente": "pscp",
        "fecha_publicacion": "2026-03-01",
        "titulo": titulo,
        "descripcion": None,
        "cpv": "72000000",
        "tecnologia": tecnologia,
        "humano_es_ti": humano,
        "llm_es_ti": llm,
    }


def test_no_entrenan_ni_el_golden_ni_lo_que_no_tiene_etiqueta() -> None:
    golden = [
        _golden("G1", "Manteniment del gestor documental"),
        _golden(
            "G2", "Revista científica Wiley 2026", es_ti=False, split="holdout", fecha="2026-06-01"
        ),
    ]
    filas = [
        _fila_db("G1", "Manteniment del gestor documental", humano=1),  # mismo id
        _fila_db("X9", "Revista científica Wiley 2027", llm=False),  # misma convocatoria
        _fila_db(
            "T1", "Desarrollo de la sede electrónica", humano=1, tecnologia="ADMIN_ELECTRONICA"
        ),
        _fila_db("T2", "Hosting de la web municipal", llm=True),
        _fila_db("T3", "Limpieza de colegios"),  # sin etiqueta
    ]
    entrenamiento, resumen = dataset_entrenamiento(filas, golden, usar_llm=True)
    assert [f.id_externo for f in entrenamiento] == ["T1", "T2"]
    assert entrenamiento[0].tiene_keyword and not entrenamiento[1].tiene_keyword
    assert entrenamiento[1].origen == "llm"
    assert resumen.excluidas_golden_id == 1
    assert resumen.excluidas_golden_grupo == 1
    assert resumen.as_dict()["n_llm"] == 1


def test_sin_acuerdo_apto_el_llm_no_entrena() -> None:
    filas = [_fila_db("T2", "Hosting de la web municipal", llm=True)]
    entrenamiento, resumen = dataset_entrenamiento(filas, [], usar_llm=False)
    assert entrenamiento == []
    assert resumen.usar_llm is False


def test_el_golden_lleva_las_mismas_features() -> None:
    ejemplo = _golden(
        "G1",
        "Servei de manteniment",
        fecha="2026-01-01T10:00",
        fuente="placsp",
        descripcion=_SUMMARY,
    )
    fila = fila_desde_golden(ejemplo, tiene_keyword=False)
    assert fila.texto == "Servei de manteniment"
    assert fila.estructura.endswith("LANG_ca")
    assert fila.fecha == "2026-01-01"
    assert fila.cpv_ti and not fila.tiene_keyword


# ── Entrenamiento con datos sintéticos ───────────────────────────────────────

_TI = ["desarrollo", "aplicación", "software", "plataforma", "licencias", "servidores", "hosting"]
_NO_TI = ["limpieza", "jardinería", "obras", "revista", "catering", "mobiliario", "vigilancia"]
_RELLENO = ["servicio", "contrato", "municipal", "lote", "anual", "del", "para"]
#: ``(es_ti, keyword, cpv_ti)``: los cuatro tipos de caso que distingue el gate.
_TIPOS = [(True, True, True), (True, False, True), (False, True, False), (False, False, True)]


def _conjunto(n: int, *, semilla: int, anio: int) -> list[FilaNivel1]:
    """Los cuatro tipos de caso, repartidos en un año."""
    rng = random.Random(semilla)
    filas: list[FilaNivel1] = []
    for i in range(n):
        es_ti, keyword, cpv_ti = _TIPOS[i % 4]
        texto = " ".join(rng.sample(_TI if es_ti else _NO_TI, 3) + rng.sample(_RELLENO, 2))
        filas.append(
            FilaNivel1(
                id_externo=f"S{semilla * 10_000 + i}",
                fuente="pscp",
                fecha=f"{anio}-{1 + (i * 12) // n:02d}-{1 + i % 28:02d}",
                titulo=texto,
                texto=texto,
                estructura=estructura_nivel1("72000000" if cpv_ti else "90900000", texto),
                es_ti=es_ti,
                origen="llm",
                tiene_keyword=keyword,
                cpv_ti=cpv_ti,
            )
        )
    return filas


def test_el_candidato_a_separa_y_da_probabilidades() -> None:
    modelo = entrenar_candidato("A", _conjunto(200, semilla=1, anio=2024))
    prueba = _conjunto(40, semilla=2, anio=2026)
    p = modelo.predict_proba(prueba)
    assert all(0.0 <= v <= 1.0 for v in p)
    media_ti = sum(v for v, f in zip(p, prueba, strict=True) if f.es_ti) / 20
    media_no = sum(v for v, f in zip(p, prueba, strict=True) if not f.es_ti) / 20
    assert media_ti > 0.8 > 0.2 > media_no
    assert modelo.metadata["calibracion"] == "isotonic_temporal"
    assert modelo.metadata["n_calibracion"] == 40
    assert modelo.predict_proba([]) == []


def test_lo_que_no_se_puede_entrenar_es_un_error() -> None:
    with pytest.raises(DatosInsuficientes, match="< 50"):
        entrenar_candidato("A", _conjunto(20, semilla=1, anio=2024))
    solo_ti = [f for f in _conjunto(400, semilla=1, anio=2024) if f.es_ti]
    with pytest.raises(DatosInsuficientes, match="0 negativos"):
        entrenar_candidato("A", solo_ti)
    with pytest.raises(ValueError, match="candidato desconocido"):
        entrenar_candidato("C", _conjunto(200, semilla=1, anio=2024))


def test_comparacion_de_punta_a_punta_sin_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nivel1, "embeddings_disponibles", lambda: False)
    resultado = comparar_candidatos(
        _conjunto(240, semilla=1, anio=2024),
        _conjunto(80, semilla=2, anio=2025),
        _conjunto(80, semilla=3, anio=2026),
        candidatos=("A", "B"),
        n_bootstrap=200,
    )
    informe = resultado.informe
    assert set(resultado.modelos) == {"A"}
    assert informe.sin_evaluar == {"B": "sentence-transformers no está instalado"}
    assert informe.ganador == "A"
    assert informe.apto, informe.motivos
    assert resultado.modelos["A"].bandas is not None


def test_sin_datos_de_entrenamiento_nadie_se_evalua() -> None:
    holdout = _conjunto(80, semilla=3, anio=2026)
    resultado = comparar_candidatos([], holdout, holdout, candidatos=("A",), n_bootstrap=50)
    assert resultado.modelos == {}
    assert "A" in resultado.informe.sin_evaluar
    assert not resultado.informe.apto
