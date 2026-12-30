"""El ciclo del modelo «es TI» contra Postgres, con los dos lectores simulados.

El simulacro completo es ``test_simulacro_…``: examen, entrenamiento, sombra,
activación, empeoramiento y retirada, sin tocar nada a mano entre medias. Solo se
simulan lo que contesta NVIDIA, la Release de GitHub y el paso de los días.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import UTC, datetime, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from config import settings
from db.model_registry import (
    activate_version,
    get_active,
    historial,
    list_versions,
    register_version,
)
from db.repositories import examen_nivel1 as repo
from db.repositories import ml_dataset
from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.tecnologia_pliego import ES_TI_SENTINEL, NO_ES_TI_SENTINEL
from llm.budget import LLMBudgetExceeded
from llm.providers import LLMAuthError, LLMModelUnavailableError
from scheduler.jobs import nivel1 as job
from services import examen_nivel1 as examen
from services.ml import nivel1_ciclo as ciclo
from services.ml.classifier_pipeline import _clave_grupo
from services.ml.senal_clasificador import MODEL_NAME
from shared.model_integrity import ArtefactoIncompatible

_LECTORES = ("casa-a/uno", "casa-b/dos")
_CLAVE = "|".join(_LECTORES)
_TI = ["aplicacion", "programa", "servidores", "plataforma", "alojamiento", "licencias"]
_NO_TI = ["limpieza", "jardineria", "mobiliario", "catering", "vigilancia", "obras"]
_AZAR = random.Random(7)


def _reserva(titulo: str) -> int:
    """La cuenta de ``reserva_sql``, para fabricar títulos a un lado o al otro."""
    clave = re.sub("[^a-z]+", " ", titulo.lower())[:120].strip()
    return int(hashlib.md5(clave.encode(), usedforsecurity=False).hexdigest()[:7], 16)


def _titulo(palabras: list[str], *, reservado: bool) -> str:
    while True:
        cola = "".join(_AZAR.choices("bcdfghjklmnpqrstvwxyz", k=9))
        titulo = " ".join([*_AZAR.sample(palabras, 3), cola])
        if (_reserva(titulo) % 10 == 0) is reservado:
            return titulo


@pytest.fixture()
def bd(tmp_db) -> ModuleType:
    return tmp_db[0]


def _sembrar(bd: ModuleType, filas: list[dict[str, Any]]) -> None:
    """Expedientes con lo que les falte: pliego (``pliego``) o etiqueta diaria (``llm``)."""
    with bd.connect() as c:
        for f in filas:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, cpv, tecnologia, fuente, estado, "
                "fecha_publicacion, fecha_extraccion) VALUES "
                "(%s, %s, %s, %s, 'placsp', 'PUB', %s, '2026-12-30T00:00:00+00:00')",
                (f["id"], f["titulo"], f["cpv"], f.get("kw"), f.get("fecha", "2025-06-01")),
            )
            if "pliego" in f:
                doc = c.execute(
                    "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
                    "VALUES (%s, 'technical', %s, 'extracted') RETURNING id",
                    (f["id"], f"https://example.com/{f['id']}.pdf"),
                ).fetchone()
                c.execute(
                    "INSERT INTO documento_pages (documento_id, page_number, texto, start_offset, "
                    "end_offset) VALUES (%s, 1, %s, 0, 10)",
                    (doc[0], f["pliego"]),
                )
            if "llm" in f:
                c.execute(
                    "INSERT INTO licitacion_tecnologia_pliego (licitacion_id, tecnologia, method, "
                    "score, signal_version, computed_at) VALUES "
                    "(%s, %s, 'llm_metadata', 0.0, 'v1', '2026-01-01T00:00:00+00:00')",
                    (f["id"], ES_TI_SENTINEL if f["llm"] else NO_ES_TI_SENTINEL),
                )


def _controles(bd: ModuleType, *, por_clase: int = 65) -> None:
    _sembrar(
        bd,
        [
            {
                "id": f"C{clase}{i}",
                "titulo": _titulo(["contrato", "anual", "marco"], reservado=False),
                "cpv": "30213000" if clase else "45000000",
                "pliego": "informatica" if clase else "ladrillos",
            }
            for clase in (1, 0)
            for i in range(por_clase)
        ],
    )


def _casos(n: int, *, reservado: bool, prefijo: str, fecha: str) -> list[dict[str, Any]]:
    """Mitad y mitad de «sí» y «no», con la palabra clave y el CPV sin decir cuál es."""
    casos = []
    for i in range(n):
        es_ti = i % 2 == 0
        casos.append(
            {
                "id": f"{prefijo}{i}",
                "titulo": _titulo(_TI if es_ti else _NO_TI, reservado=reservado),
                "cpv": "72000000" if i % 6 < 5 else "50000000",
                "kw": "ERP" if i % 4 >= 2 else None,
                "fecha": f"{fecha}-{1 + i % 28:02d}",
                "llm": es_ti,
                **({"pliego": "informatica" if es_ti else "escobas"} if reservado else {}),
            }
        )
    return casos


@pytest.fixture()
def lectores(monkeypatch) -> dict[str, Any]:
    """Los dos lectores. ``pareja`` y ``leer`` se pueden cambiar a mitad del test."""
    estado: dict[str, Any] = {
        "pareja": _LECTORES,
        "reserva": None,
        "leer": lambda texto, model: "informatica" in texto,
        "leidos": 0,
    }

    def leer(texto: str, *, model: str) -> bool | None:
        estado["leidos"] += 1
        return estado["leer"](texto, model)

    monkeypatch.setattr(
        "services.modelos_llm.lectores",
        lambda salvo=(): next(
            (p for p in (estado["pareja"], estado["reserva"]) if p and frozenset(p) not in salvo),
            None,
        ),
    )
    monkeypatch.setattr("services.lectura_pliego.leer", leer)
    monkeypatch.setattr(job, "provider_key_available", lambda _p: True)
    return estado


@pytest.fixture()
def release(monkeypatch, tmp_path) -> dict[str, str]:
    """Lo publicado en ``ml-models``. Los artefactos se escriben fuera del repo."""
    assets: dict[str, str] = {}
    monkeypatch.setattr(
        "services.ml.model_artifacts.fetch_model_releases",
        lambda: [
            {
                "id": 1,
                "tag_name": "ml-models",
                "assets": [
                    {"id": i, "name": n, "digest": f"sha256:{s}"}
                    for i, (n, s) in enumerate(assets.items(), start=1)
                ],
            }
        ],
    )
    monkeypatch.setattr("scheduler.jobs.ml_training_run._ESPERA_VERIFICACION_SEGUNDOS", 0.0)
    monkeypatch.setattr(ciclo, "_RUTA", tmp_path / "data" / "models" / "nivel1.pkl")
    monkeypatch.chdir(tmp_path)
    return assets


def _publicar(release: dict[str, str], hecho: ciclo.Entrenamiento) -> None:
    pkl = hecho.artefactos[0]
    release[pkl.name] = hashlib.sha256(pkl.read_bytes()).hexdigest()


def _pasan_dias(bd: ModuleType, dias: int) -> None:
    with bd.connect() as c:
        c.execute(
            "UPDATE nivel1_sombra SET computed_at = computed_at - %s * interval '1 day'", (dias,)
        )


def _activa() -> int | None:
    fila = get_active(MODEL_NAME)
    return fila["version"] if fila else None


def _ml_proba(bd: ModuleType) -> dict[str, float | None]:
    with bd.connect() as c:
        return dict(c.execute("SELECT id_externo, ml_proba FROM licitaciones").fetchall())


# ── El simulacro ────────────────────────────────────────────────────────────


def test_simulacro_examen_entrena_sombra_activa_empeora_y_se_retira(
    bd, lectores, release, monkeypatch
) -> None:
    avisos: list[str] = []
    monkeypatch.setattr("observability.alerts.notify", lambda _n, t, *_a, **_k: avisos.append(t))
    _controles(bd)
    _sembrar(bd, _casos(300, reservado=False, prefijo="E", fecha="2025-06"))
    _sembrar(bd, _casos(170, reservado=True, prefijo="R", fecha="2026-02"))
    with bd.connect() as c:
        c.execute("UPDATE licitaciones SET ml_proba = 0.99")  # lo que dejó el binario SAP

    # Sin examen no se entrena, y no se toca lo que había.
    assert "el holdout tiene 0 ejemplos" in ciclo.entrenar().detalle
    job.revisar()
    assert set(_ml_proba(bd).values()) == {0.99}

    # Las noches de lectura, hasta acabar con la reserva.
    noches = [job.examen() for _ in range(6)]
    assert noches[0].controles == 80
    assert noches[0].aptos
    assert noches[0].corte is None
    assert noches[-1].leidos == 0

    # Entrena y registra sin activar; con el artefacto subido empieza la sombra.
    hecho = ciclo.entrenar()
    assert hecho.version == 1, hecho.detalle
    assert hecho.artefactos, hecho.detalle
    _publicar(release, hecho)
    [v1] = list_versions(MODEL_NAME)
    assert v1["metrics"]["examen"]["del_pliego"] == 170
    assert v1["metrics"]["etiquetado_diario"]["apto"] is True
    revision = job.revisar()["revision"]
    assert "lleva 0 de 7 días en sombra" in str(revision)
    assert "está en sombra" in ciclo.entrenar().detalle
    assert _activa() is None
    assert set(_ml_proba(bd).values()) == {0.99}

    # A los siete días se activa, y la columna pasa a ser suya entera.
    _pasan_dias(bd, 6)
    job.revisar()
    assert _activa() is None
    _pasan_dias(bd, 1)
    assert "ya puede activarse" in ciclo.entrenar().detalle
    job.revisar()
    assert _activa() == 1
    assert historial(list_versions(MODEL_NAME)[0])[-1]["por"] == "auto:gate_superado"
    proba = _ml_proba(bd)
    assert proba["R0"] > 0.8
    assert proba["R1"] < 0.2
    assert repo.desfase_servido(1) == 0.0

    # Otra noche igual: no cambia nada.
    job.revisar()
    assert _activa() == 1

    # Cambian las palabras: lo que era de informática deja de serlo. Las reglas sí lo ven.
    nuevos = _casos(260, reservado=True, prefijo="N", fecha="2026-11")
    for caso in nuevos:
        caso["llm"] = not caso["llm"]
        caso["pliego"] = "informatica" if caso["llm"] else "escobas"
        caso["kw"] = "ERP" if caso["llm"] else None
    _sembrar(bd, nuevos)
    for _ in range(12):
        job.examen()
    job.revisar()
    assert _activa() is None
    ultimo = historial(list_versions(MODEL_NAME)[0])[-1]
    assert ultimo["accion"] == "retirada"
    assert ultimo["por"] == "auto:empeora"
    assert set(_ml_proba(bd).values()) == {None}
    assert len(avisos) == 2

    # Retirada se queda.
    _pasan_dias(bd, 30)
    job.revisar()
    assert _activa() is None


# ── Una versión que aprueba y no se puede servir ────────────────────────────


@pytest.fixture()
def entrenada(bd, release) -> ciclo.Entrenamiento:
    """Una v1 que pasó el gate, sin publicar todavía."""
    _aprobar_control()
    _sembrar(bd, _casos(300, reservado=False, prefijo="E", fecha="2025-06"))
    reservados = _casos(170, reservado=True, prefijo="R", fecha="2026-02")
    _sembrar(bd, reservados)
    for caso in reservados:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"]))
    hecho = ciclo.entrenar()
    assert hecho.artefactos, hecho.detalle
    return hecho


def _envejecer_entrenamiento(bd: ModuleType, dias: int) -> None:
    antes = (datetime.now(UTC) - timedelta(days=dias)).isoformat()
    with bd.connect() as c:
        c.execute("UPDATE model_versions SET trained_at = %s", (antes,))


@pytest.fixture()
def revisar_cli(monkeypatch):
    monkeypatch.setattr(job, "init_db", lambda: None)
    monkeypatch.setattr(job, "configure_logging", lambda: None)
    monkeypatch.setattr("observability.alerts.notify", lambda *_a, **_k: None)
    return lambda: job.main(["revisar"])


def test_sin_publicar_no_empieza_la_sombra_avisa_y_se_entrena_otra(
    bd, entrenada, release, revisar_cli
) -> None:
    """Falló la subida a la Release. El fichero sigue en este disco, así que cargaría."""
    release["otro-modelo.pkl"] = "0" * 64
    assert revisar_cli() == 1
    assert repo.sombra_desde(1) is None
    assert "se entrenó hace" in ciclo.entrenar().detalle

    _pasan_dias(bd, 8)
    _envejecer_entrenamiento(bd, 8)
    otra = ciclo.entrenar()
    assert otra.version == 2, otra.detalle
    _publicar(release, otra)
    assert revisar_cli() == 0
    assert repo.sombra_desde(2) is not None


def test_si_las_librerias_ya_no_la_leen_se_retira_avisa_y_se_entrena_otra(
    bd, entrenada, release, revisar_cli, monkeypatch
) -> None:
    _publicar(release, entrenada)
    assert revisar_cli() == 0
    _pasan_dias(bd, 7)
    assert revisar_cli() == 0
    assert _activa() == 1

    def ilegible(*_a: object, **_k: object) -> None:
        raise ArtefactoIncompatible("nivel1.pkl: otra versión de scikit-learn")

    with monkeypatch.context() as m:
        m.setattr(ciclo.ModeloNivel1, "load", ilegible)
        assert revisar_cli() == 1
        assert _activa() is None
        assert historial(list_versions(MODEL_NAME)[0])[-1]["por"] == "auto:no_servible"
        # Vuelve a ser la candidata, y ni así bloquea el relevo.
        _envejecer_entrenamiento(bd, 8)
        assert ciclo.entrenar().version == 2


def test_con_github_caido_se_espera_a_la_candidata_en_vez_de_relevarla(
    bd, entrenada, release, monkeypatch
) -> None:
    _publicar(release, entrenada)
    ciclo.puntuar_sombra()
    _envejecer_entrenamiento(bd, 8)
    monkeypatch.setattr("services.ml.model_artifacts.fetch_model_releases", list)
    assert ciclo.entrenar().detalle == "la v1 está en sombra"


def test_con_github_caido_la_candidata_no_se_salta_los_casos_nuevos(
    bd, entrenada, release, monkeypatch
) -> None:
    """No poder comprobarla no es que le falte una que se pueda servir."""
    _publicar(release, entrenada)
    ciclo.puntuar_sombra()
    _pasan_dias(bd, 8)
    _envejecer_entrenamiento(bd, 8)
    monkeypatch.setattr("services.ml.model_artifacts.fetch_model_releases", list)
    monkeypatch.setattr(ciclo, "motivo_para_no_activar", lambda *_a, **_k: "ya no pasa el gate")
    hecho = ciclo.entrenar()
    assert hecho.version is None
    assert "hacen falta" in hecho.detalle


def test_si_la_activa_no_carga_la_pasada_sale_en_rojo(
    bd, entrenada, release, revisar_cli, monkeypatch
) -> None:
    _publicar(release, entrenada)
    activate_version(MODEL_NAME, 1)
    assert revisar_cli() == 0
    monkeypatch.setattr(ciclo, "cargar", lambda _v: None)
    assert "no se encuentra la v1 activa" in str(job.revisar()["fallos"])
    assert revisar_cli() == 1


# ── Lo que impide entrenar ──────────────────────────────────────────────────


def test_el_etiquetado_diario_empieza_por_el_examen_y_asi_se_acaba_entrenando(
    bd, release, monkeypatch
) -> None:
    """Un expediente viejo no llegaba nunca a su turno, y sin él no se entrena."""
    from scheduler.jobs import llm_tech_labeling
    from scheduler.jobs.informe_mensual import _clasificador_ti

    _aprobar_control()
    _sembrar(bd, _casos(300, reservado=False, prefijo="E", fecha="2025-06"))
    reservados = _casos(170, reservado=True, prefijo="R", fecha="2026-02")
    nuevos = _casos(60, reservado=False, prefijo="N", fecha="2026-12")
    dicho = {c["titulo"]: c.pop("llm") for c in reservados + nuevos}
    _sembrar(bd, reservados + nuevos)
    for caso in reservados:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(dicho[caso["titulo"]],) * 2)

    parado = ciclo.entrenar()
    assert (parado.version, parado.bloqueos) == (None, ("etiquetas",))
    assert "comparadas con el examen en 0 de" in parado.detalle
    [medida] = _clasificador_ti()
    assert medida.cumple is False
    assert parado.detalle in medida.nota

    def contesta(*, docs: object, **_k: object):
        es_ti = next(v for titulo, v in dicho.items() if titulo in str(docs))
        return iter([json.dumps({"es_ti": es_ti, "tecnologias": []})])

    def etiquetados() -> list[str]:
        with bd.connect() as c:
            return [
                f[0]
                for f in c.execute(
                    "SELECT DISTINCT licitacion_id FROM licitacion_tecnologia_pliego "
                    "WHERE licitacion_id !~ '^E'"
                ).fetchall()
            ]

    monkeypatch.setattr("services.llm_tech_labeling.stream_llm_response", contesta)
    monkeypatch.setattr(settings, "LLM_TECH_LABELING_ENABLED", True)
    monkeypatch.setattr(settings, "LLM_TECH_LABELING_BATCH", 40)
    llm_tech_labeling.run()
    # Medio lote para el examen y medio para lo que acaba de publicarse.
    primeros = etiquetados()
    del_examen = [c for c in reservados if c["id"] in primeros]
    assert (len(primeros), len(del_examen)) == (40, 20)
    assert all(_reserva(c["titulo"]) // 10 % 2 == 0 for c in del_examen)

    for _ in range(4):
        llm_tech_labeling.run()
    assert ciclo.entrenar().version == 1
    entrenan = {f["id_externo"] for f in ml_dataset.filas_etiquetadas_nivel1()}
    assert not entrenan & {c["id"] for c in reservados}


def test_muchas_pasadas_parado_por_lo_mismo_avisa_y_no_cada_noche(bd, monkeypatch) -> None:
    monkeypatch.setattr(job, "init_db", lambda: None)
    monkeypatch.setattr(job, "configure_logging", lambda: None)

    def pasada(*bloqueos: str) -> int:
        hecho = ciclo.Entrenamiento("falta algo", bloqueos=bloqueos)
        monkeypatch.setattr(ciclo, "entrenar", lambda: hecho)
        return job.main(["entrenar"])

    n = job.PASADAS_PARA_AVISAR
    assert [pasada("examen", "etiquetas") for _ in range(n - 1)] == [0] * (n - 1)
    assert pasada("etiquetas") == 1
    assert [pasada("etiquetas") for _ in range(n - 1)] == [0] * (n - 1)
    # Una espera normal no es un bloqueo: la cuenta vuelve a empezar.
    assert pasada() == 0
    assert [pasada("etiquetas") for _ in range(n - 1)] == [0] * (n - 1)
    assert pasada("etiquetas") == 1


def test_un_examen_que_va_juntando_casos_no_esta_parado(bd) -> None:
    _aprobar_control()
    causas = []
    for prefijo in ("A", "B"):
        casos = _casos(5, reservado=True, prefijo=prefijo, fecha="2026-02")
        _sembrar(bd, casos)
        for caso in casos:
            repo.guardar_lectura(
                caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"])
            )
        causas.append(set(ciclo.entrenar().bloqueos))
    assert all(any(b.startswith("examen") for b in c) for c in causas)
    assert not any(b.startswith("examen") for b in causas[0] & causas[1])


def test_no_se_repite_el_examen_hasta_que_haya_casos_nuevos(bd, entrenada) -> None:
    """Uno que suspendió no vuelve a probar suerte con las mismas preguntas."""
    with bd.connect() as c:
        c.execute(
            "UPDATE model_versions SET metrics_json = "
            "jsonb_set(metrics_json::jsonb, '{promocionable}', 'false')::text"
        )
    _envejecer_entrenamiento(bd, 30)
    antes = len(ciclo.montar_examen().holdout)
    detalle = ciclo.entrenar().detalle
    assert f"la v1 se examinó con {antes}: hacen falta" in detalle

    nuevos = _casos(80, reservado=True, prefijo="N", fecha="2026-03")
    _sembrar(bd, nuevos)
    for caso in nuevos:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"]))
    assert len(ciclo.montar_examen().holdout) >= antes * ciclo.CRECIMIENTO_DEL_EXAMEN
    assert ciclo.entrenar().version == 2


def test_un_modelo_que_contesta_siempre_lo_mismo_se_retira(bd, release, monkeypatch) -> None:
    """La palabra clave no dice nada y el CPV acierta tres de cada cuatro."""
    monkeypatch.setattr("observability.alerts.notify", lambda *_a, **_k: None)
    monkeypatch.setattr("scheduler.jobs.ml_predicciones.cargar_version", lambda *_a: None)
    _aprobar_control()
    casos = _casos(240, reservado=True, prefijo="R", fecha="2026-02")
    for i, caso in enumerate(casos):
        acierta = i % 8 < 6
        caso["cpv"] = "72000000" if caso["llm"] is acierta else "50000000"
    _sembrar(bd, casos)
    metricas = {"evaluacion": {"bandas": {"A": {"umbral_no_ti": 0.4, "umbral_ti": 0.6}}}}
    register_version(name=MODEL_NAME, path="v1", sha256="0", metrics=metricas)
    repo.guardar_sombra(1, [(c["id"], 0.5) for c in casos])
    for caso in casos:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"]))

    # Aunque el gate lo dejara pasar, no entraría: saldría a la noche siguiente.
    _pasan_dias(bd, 7)
    with monkeypatch.context() as m:
        m.setattr(ciclo, "evaluar_nivel1", lambda *_a: SimpleNamespace(apto=True))
        motivo = ciclo.motivo_para_no_activar(list_versions(MODEL_NAME)[0], None)
    assert motivo == "en los expedientes recientes acierta menos que una regla fija"

    activate_version(MODEL_NAME, 1, por="auto:gate_superado")
    job.revisar()
    assert _activa() is None
    assert historial(list_versions(MODEL_NAME)[0])[-1]["por"] == "auto:empeora"


def test_un_recalculo_cortado_a_medias_lo_completa_la_pasada_siguiente(
    bd, entrenada, release, monkeypatch
) -> None:
    from services.ml.classifier_training import precompute_ml_proba

    _publicar(release, entrenada)
    ciclo.puntuar_sombra()
    activate_version(MODEL_NAME, 1)
    with bd.connect() as c:
        # De la versión anterior. La reserva, delante en disco: sin ordenar saldría primero.
        for prefijo in ("R%", "E%"):
            c.execute(
                "UPDATE licitaciones SET ml_proba = 0.123 WHERE id_externo LIKE %s", (prefijo,)
            )
    guardar, veces = ml_dataset.guardar_ml_proba, []

    def se_corta(pares):
        if len(veces) == 9:
            raise KeyboardInterrupt
        veces.append(len(pares))
        return guardar(pares)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(ml_dataset, "guardar_ml_proba", se_corta)
        precompute_ml_proba(batch_size=50, force=True)
    assert 0.123 in _ml_proba(bd).values()

    ciclo.sincronizar_ml_proba()
    assert 0.123 not in _ml_proba(bd).values()


# ── Lectores ────────────────────────────────────────────────────────────────


def test_sin_dos_lectores_no_lee_ni_descarta_lo_leido(bd, lectores) -> None:
    _controles(bd)
    _sembrar(bd, _casos(12, reservado=True, prefijo="R", fecha="2026-02"))
    job.examen()
    antes, leidos = ciclo.montar_examen(), lectores["leidos"]
    assert antes.cuentas == {"del_pliego": 12}

    lectores["pareja"] = None
    pasada = job.examen()
    assert pasada.corte == "no hay dos lectores aptos de familias distintas"
    assert not pasada.avisar
    assert lectores["leidos"] == leidos
    assert ciclo.montar_examen() == antes


def test_quien_no_aprueba_el_control_no_examina(bd, lectores) -> None:
    """Ven informática en todo: aciertan la clase «ti» y fallan la otra."""
    lectores["leer"] = lambda texto, model: True
    _controles(bd)
    _sembrar(bd, _casos(12, reservado=True, prefijo="R", fecha="2026-02"))
    pasada = job.examen()
    assert (pasada.controles, pasada.leidos, pasada.aptos) == (80, 0, False)
    assert ciclo.montar_examen().golden == []
    # Nadie elige otra pareja mientras las dos sigan aptas: hay que avisar cada noche.
    assert (pasada.suspenden, pasada.avisar) == ([_CLAVE], True)
    # Con la misma pareja no se vuelve a pagar el control.
    leidos = lectores["leidos"]
    pasada = job.examen()
    assert lectores["leidos"] == leidos
    assert (pasada.corte, pasada.avisar) == (
        "ninguna pareja aprueba el control de CPV inequívoco",
        True,
    )
    # Otra pareja empieza de cero y sí examina.
    lectores.update(pareja=("casa-c/tres", "casa-d/cuatro"), leer=lambda t, model: "inform" in t)
    assert job.examen().leidos == 12


def test_si_una_pareja_suspende_el_control_se_prueba_la_siguiente(bd, lectores) -> None:
    """La reserva lee la misma noche, y esa noche avisa de que la primera suspendió."""
    lectores["reserva"] = ("casa-a/uno", "casa-c/tres")
    # «dos» ve informática en todo, así que solo hay consenso, y equivocado, si «uno» también.
    lectores["leer"] = lambda texto, model: model == "casa-b/dos" or "informatica" in texto
    _controles(bd)
    _sembrar(bd, _casos(12, reservado=True, prefijo="R", fecha="2026-02"))
    pasada = job.examen()
    assert pasada.suspenden == [_CLAVE]
    assert (pasada.lectores, pasada.controles, pasada.leidos) == ("casa-a/uno|casa-c/tres", 160, 12)
    assert pasada.avisar
    # La noche siguiente ya no hay nada que avisar.
    assert (job.examen().avisar, len(ciclo.montar_examen().golden)) == (False, 12)


@pytest.mark.parametrize(
    ("error", "corte", "avisar"),
    [
        (LLMBudgetExceeded("daily", 1.0, 1.0), "presupuesto daily agotado", False),
        (LLMModelUnavailableError(model="x", status_code=410), "un lector ya no está", False),
        (LLMAuthError(model="x", status_code=401), "NVIDIA rechaza la clave", True),
        (TimeoutError("lento"), "NVIDIA no contesta", False),
    ],
)
def test_lo_que_falla_en_nvidia_corta_la_noche_y_no_suspende_a_nadie(
    bd, lectores, error, corte, avisar
) -> None:
    def leer(_texto: str, _model: str) -> bool:
        raise error

    lectores["leer"] = leer
    _controles(bd)
    pasada = job.examen()
    assert str(pasada.corte).startswith(corte)
    assert pasada.avisar is avisar
    assert repo.controles() == []


@pytest.mark.parametrize("ventana", ["daily", "monthly"])
def test_con_medio_presupuesto_gastado_no_lee(bd, lectores, monkeypatch, ventana) -> None:
    _controles(bd)
    topes = {"daily": settings.LLM_BUDGET_USD_DAILY, "monthly": settings.LLM_BUDGET_USD_MONTHLY}

    class _Gastado:
        def spent(self, v: str) -> float:
            return topes[v] / 2 if v == ventana else 0.0

    monkeypatch.setattr(job, "get_budget_guard", _Gastado)
    assert "presupuesto" in str(job.examen().corte)
    assert lectores["leidos"] == 0


# ── El examen ───────────────────────────────────────────────────────────────


def _aprobar_control() -> None:
    for clase in ("ti", "ajeno"):
        for i in range(examen.CONTROLES_POR_CLASE):
            dicho = clase == "ti"
            repo.guardar_lectura(f"{clase}{i}", _CLAVE, clase=clase, lecturas=(dicho, dicho))


def test_una_persona_que_contradice_al_pliego_saca_el_caso_y_se_cuenta(bd) -> None:
    _aprobar_control()
    casos = _casos(5, reservado=True, prefijo="R", fecha="2026-02")
    _sembrar(bd, casos)
    # R0 coinciden, R1 se contradicen, R2 solo persona, R3 discrepan los lectores, R4 sí.
    for id_, lecturas in {
        "R0": (True, True),
        "R1": (True, True),
        "R3": (True, False),
        "R4": (True, True),
    }.items():
        repo.guardar_lectura(id_, _CLAVE, clase=None, lecturas=lecturas)
    with bd.connect() as c:
        for id_, relevante in (("R0", 1), ("R1", 0), ("R2", 0)):
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
                "VALUES (%s, %s, %s, '2026-09-01T00:00:00+00:00')",
                (id_, relevante, FUENTE_REVISION_TI),
            )
    montado = ciclo.montar_examen()
    assert {e.id_externo: e.es_ti for e in montado.golden} == {"R0": True, "R2": False, "R4": True}
    assert montado.cuentas == {
        "humanas_que_coinciden": 1,
        "humanas_que_contradicen": 1,
        "del_pliego": 2,
        "solo_humanas": 1,
        "sin_consenso": 1,
    }


def test_una_version_nueva_solo_releva_a_la_activa_si_acierta_mas(bd) -> None:
    _aprobar_control()
    casos = _casos(170, reservado=True, prefijo="R", fecha="2026-02")
    _sembrar(bd, casos)
    metricas = {"evaluacion": {"bandas": {"A": {"umbral_no_ti": 0.4, "umbral_ti": 0.6}}}}
    # Las tres ordenan igual de bien, así que las tres pasan el gate.
    for version, seguridad in ((1, 0.7), (2, 0.6), (3, 0.9)):
        register_version(
            name=MODEL_NAME, path=f"v{version}", sha256="0", metrics=metricas, activate=version == 1
        )
        repo.guardar_sombra(
            version, [(c["id"], seguridad if c["llm"] else 1 - seguridad) for c in casos]
        )
    for caso in casos:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"]))
    _pasan_dias(bd, 7)
    v3, v2, v1 = list_versions(MODEL_NAME)
    assert ciclo.motivo_para_no_activar(v2, v1) == "no mejora a la v1, que es la que se sirve"
    assert ciclo.motivo_para_no_activar(v3, v1) is None
    assert ciclo.motivo_para_no_activar(v2, None) is None


def test_cada_estrato_pesa_lo_que_en_la_poblacion(bd) -> None:
    """La zona difícil es el 10 % de lo que se puntúa y la mitad de lo examinado."""
    _aprobar_control()
    reservados = _casos(40, reservado=True, prefijo="R", fecha="2026-02")
    for i, caso in enumerate(reservados):
        caso.update(cpv="72000000", kw=None if i < 20 else "ERP")
    resto = _casos(360, reservado=False, prefijo="E", fecha="2025-06")
    for i, caso in enumerate(resto):
        caso.update(cpv="72000000", kw=None if i < 20 else "ERP")
    _sembrar(bd, reservados + resto)
    for caso in reservados:
        repo.guardar_lectura(caso["id"], _CLAVE, clase=None, lecturas=(caso["llm"], caso["llm"]))
    montado = ciclo.montar_examen()
    for mitad in (montado.tune, montado.holdout):
        dificil = sum(f.peso for f in mitad if not f.tiene_keyword)
        total = sum(f.peso for f in mitad)
        assert total == pytest.approx(len(mitad))
        assert dificil / total == pytest.approx(0.1)


def test_los_negativos_sembrados_no_pesan_ni_se_examinan(bd) -> None:
    """Se insertaron para entrenar al clasificador SAP: el producto no los enseña."""
    casos = _casos(20, reservado=True, prefijo="R", fecha="2026-02")
    _sembrar(bd, casos)
    servida, pendientes = repo.poblacion_por_estrato(), repo.pendientes(_CLAVE, [], examen.CUOTAS)
    sembrados = _casos(60, reservado=True, prefijo="S", fecha="2026-02")
    _sembrar(bd, sembrados)
    with bd.connect() as c:
        c.execute(
            "UPDATE licitaciones SET analysis_universe = 'sap_training_negatives' "
            "WHERE id_externo LIKE 'S%%'"
        )
    assert repo.poblacion_por_estrato() == servida
    assert repo.pendientes(_CLAVE, [], examen.CUOTAS) == pendientes
    assert repo.cobertura() == [{"fuente": "placsp", "poblacion": 20, "con_pliego": 20}]


def test_la_reserva_y_el_entrenamiento_agrupan_por_la_misma_clave(bd) -> None:
    """Con claves distintas, una convocatoria repetida se examinaría y se entrenaría."""
    titulos = [
        "Gestión de la AplicaciÓn, lote 3",
        "GESTION DE LA APLICACION lote 7",
        "Manteniment d'il·lusió i l'Àrea de Güell",
        "Mantenimiento 2ª fase, nº 4 (Año 2025) — Peñíscola",
        "Straße œuvre ŀ ﬁn",
        "  «1.234» ",
        "Suministro de licencias y soporte técnico " * 6,
    ]
    _sembrar(bd, [{"id": f"T{i}", "titulo": t, "cpv": ""} for i, t in enumerate(titulos)])
    with bd.connect() as c:
        filas = c.execute(
            f"SELECT {ml_dataset.clave_convocatoria_sql()} "  # noqa: S608 — fragmento constante
            "FROM licitaciones l ORDER BY id_externo"
        ).fetchall()
    claves = [f[0] for f in filas]
    assert claves[0] == claves[1] == "gestion de la aplicacion lote"
    assert claves[5] == ""
    assert _clave_grupo(titulos[5], "").startswith("vacio-")
    del claves[5], titulos[5]
    assert claves == [_clave_grupo(t, "") for t in titulos]


def test_lo_ilegible_se_deja_de_preguntar_y_lo_leido_no_se_repite(bd) -> None:
    _sembrar(bd, _casos(12, reservado=True, prefijo="R", fecha="2026-02"))
    _sembrar(bd, _casos(12, reservado=False, prefijo="E", fecha="2026-02"))
    pendientes = repo.pendientes(_CLAVE, [_CLAVE], examen.CUOTAS)
    assert sorted(pendientes) == sorted(f"R{i}" for i in range(12))
    assert len(repo.pendientes(_CLAVE, [_CLAVE], {"dificil": 2, "resto": 1})) == 3
    repo.guardar_lectura("R0", _CLAVE, clase=None, lecturas=(None, None))
    for _ in range(3):
        assert "R1" in repo.pendientes(_CLAVE, [_CLAVE], examen.CUOTAS)
        repo.guardar_lectura("R1", _CLAVE, clase=None, lecturas=None)
    quedan = repo.pendientes(_CLAVE, [_CLAVE], examen.CUOTAS)
    assert not {"R0", "R1"} & set(quedan)
    # A otra pareja le vale lo que leyó una apta, no lo que esa no supo leer.
    otra = repo.pendientes("x|y", [_CLAVE], examen.CUOTAS)
    assert "R0" not in otra
    assert "R1" in otra


def test_la_cobertura_dice_cuanto_no_se_puede_examinar(bd) -> None:
    _sembrar(bd, _casos(4, reservado=True, prefijo="R", fecha="2026-02"))
    _sembrar(bd, _casos(6, reservado=False, prefijo="E", fecha="2026-02"))
    assert repo.cobertura() == [{"fuente": "placsp", "poblacion": 10, "con_pliego": 4}]


def test_el_informe_mensual_dice_quien_lee_que_falta_y_que_se_sirve(bd) -> None:
    from scheduler.jobs.informe_mensual import _clasificador_ti

    _sembrar(bd, _casos(4, reservado=True, prefijo="R", fecha="2026-02"))
    repo.guardar_lectura("ti0", _CLAVE, clase="ti", lecturas=(True, True))
    [medida] = _clasificador_ti()
    assert (medida.valor, medida.cumple) == (0, False)
    assert "no sirve ninguna versión; ninguna pareja aprueba el control" in medida.nota
    assert f"{_CLAVE}, control «ti»: 1 de 1 (de 1 leídos)" in medida.nota
    assert "placsp: 4 de 4 con pliego" in medida.nota

    _aprobar_control()
    repo.guardar_lectura("R0", _CLAVE, clase=None, lecturas=(True, True))
    register_version(name=MODEL_NAME, path="v1", sha256="0", metrics={}, activate=True)
    [medida] = _clasificador_ti()
    assert medida.valor == 1
    assert f"sirve la v1; leen {_CLAVE}; el holdout tiene" in medida.nota
