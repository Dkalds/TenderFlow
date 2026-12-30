"""Las rutas de ``/feedback`` sin BD: etiquetas, cola por desacuerdo, taxonomía y voto."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from config.keywords import TECH_CATEGORIAS, TECH_LABEL_TIPO, TECH_LABELS
from services.ml.senal_clasificador import EstadoSenal
from tests.usuarios import autenticado_como

RUTA = "/api/v1/feedback"
VOTO = f"{RUTA}/asistente"


@pytest.fixture
def client() -> Iterator[TestClient]:
    from api.app import app
    from api.routes.dual_auth import require_admin, require_any_auth

    admin = {"user_id": 5, "scopes": ["*"], "is_admin": True}
    with autenticado_como(admin, require_any_auth, require_admin):
        yield TestClient(app)


# Quién escribe etiquetas de relevancia: mandan sobre las keywords al entrenar modelos que
# comparten todas las organizaciones. `feedback:write` lo acuña cualquiera con
# `POST /me/keys`, así que el dueño de la clave tiene que ser administrador hoy; no hace
# falta el scope `admin`, que `scripts/muestra_etiquetado_ti.py` no lleva.


@pytest.mark.parametrize(
    ("principal", "codigo"),
    [
        pytest.param({"is_admin": True, "auth_method": "session"}, 201, id="sesion-admin"),
        pytest.param({"is_admin": False, "auth_method": "session"}, 403, id="sesion-sin-admin"),
        pytest.param(
            {
                "is_admin": False,
                "owner_is_admin": True,
                "auth_method": "api_key",
                "scopes": frozenset({"feedback:write"}),
            },
            201,
            id="clave-estrecha-de-un-admin",
        ),
        pytest.param(
            {
                "is_admin": False,
                "owner_is_admin": False,
                "auth_method": "api_key",
                "scopes": frozenset({"feedback:write"}),
            },
            403,
            id="clave-de-un-usuario",
        ),
        pytest.param(
            {
                "is_admin": False,
                "owner_is_admin": False,
                "auth_method": "api_key",
                "scopes": frozenset({"*"}),
            },
            403,
            id="clave-comodin-de-un-usuario",
        ),
    ],
)
def test_solo_un_administrador_escribe_etiquetas(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, principal: dict[str, Any], codigo: int
) -> None:
    import api.routes.feedback as rutas

    async def _id_vigente(id_licitacion: str, _response: Any) -> str:
        return id_licitacion  # sin BD: ningún id es un alias

    insertar = Mock(return_value="2026-09-27T00:00:00+00:00")
    monkeypatch.setattr(rutas._repo, "insert", insertar)
    monkeypatch.setattr(rutas, "log_event", Mock())
    monkeypatch.setattr(rutas, "id_vigente", _id_vigente)

    with autenticado_como({"user_id": 7, **principal}):
        respuesta = client.post(RUTA, json={"expediente": "EXP-1", "relevante": True})

    assert respuesta.status_code == codigo
    if codigo == 403:
        insertar.assert_not_called()
        return
    insertar.assert_called_once()
    # `human` marcaba «es SAP» en las filas viejas: no se mezclan con «es TI».
    fila = {"expediente": "EXP-1", "user_id": 7, "source": "revision_ti"}
    assert fila.items() <= insertar.call_args.kwargs.items()


def test_el_contrato_dice_que_relevante_es_es_ti() -> None:
    from api.app import app

    campo = app.openapi()["components"]["schemas"]["FeedbackRequest"]["properties"]["relevante"]

    assert "es TI" in campo["description"]
    assert "es relevante" not in campo["description"]


_CANDIDATO: dict[str, Any] = {
    "id_externo": "EXP-9",
    "titulo": "Manteniment del gestor documental",
    "descripcion": "",
    "cpv": "72267000-4",
    "importe": 1000.0,
    "organo_contratacion": "Ajuntament",
    "ccaa": "Cataluña",
    "fecha_publicacion": "2026-09-20",
    "url": None,
    "tecnologia": "GESTION_DOCUMENTAL",
    "ml_tecnologias": None,
    "ml_proba_max": None,
    "ml_tech_principal": None,
    "ml_proba": 0.97,
    "motivo": "llm_no_reglas_si",
    "llm_es_ti": False,
    "llm_confianza_es_ti": 0.7,
    "llm_familias": [],
    "llm_sin_evidencia": False,
}


@pytest.mark.parametrize(
    ("cambios", "llm", "confianza"),
    [
        pytest.param({}, {}, (0.97, False), id="el-llm-contradice-a-las-reglas"),
        pytest.param(
            {"motivo": "llm_si_reglas_no", "llm_es_ti": True, "llm_sin_evidencia": True},
            {"es_ti": True, "sin_evidencia": True},
            (0.97, False),
            id="el-llm-no-sostuvo-sus-citas",
        ),
        # Sin señal del LLM, la propuesta llega vacía: nada que aceptar.
        pytest.param(
            {"motivo": "legado", "llm_es_ti": None, "llm_confianza_es_ti": None},
            {"es_ti": None, "confianza_es_ti": None},
            (0.97, False),
            id="heredada",
        ),
        # `confidence` es obligatorio en el contrato: 0,5 es relleno y `sin_confianza` lo dice.
        pytest.param({"ml_proba": None}, {}, (0.5, True), id="el-modelo-no-la-puntuo"),
    ],
)
def test_la_cola_por_desacuerdo_trae_el_motivo_y_la_propuesta_del_llm(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    cambios: dict[str, Any],
    llm: dict[str, Any],
    confianza: tuple[float, bool],
) -> None:
    candidato = {**_CANDIDATO, **cambios}
    monkeypatch.setattr(
        "db.repositories.revision_ti.candidatos_desacuerdo", lambda limit, **_: [candidato]
    )
    monkeypatch.setattr("api.routes.feedback._cargar_tech_classifier", lambda: None)
    # Con el clasificador validado; sin versión activa manda la regla de D55, que se prueba
    # en `test_unit_senal_clasificador.py`.
    senal = EstadoSenal(validada=True, version=3)
    monkeypatch.setattr("api.routes.feedback._senal_clasificador", lambda: senal)

    cuerpo = client.get(f"{RUTA}/queue?strategy=desacuerdo&limit=5").json()

    assert cuerpo["strategy"] == "desacuerdo"
    (item,) = cuerpo["items"]
    assert item["motivo"] == candidato["motivo"]
    assert item["llm"] == {
        "es_ti": False,
        "confianza_es_ti": 0.7,
        "familias": [],
        "sin_evidencia": False,
        **llm,
    }
    assert (item["confidence"], item["sin_confianza"]) == confianza
    if item["sin_confianza"]:
        assert item["uncertainty"] == 0.0


def test_el_contrato_de_la_cola_describe_sus_estrategias() -> None:
    from api.app import app

    operacion = app.openapi()["paths"][f"{RUTA}/queue"]["get"]

    assert "uncertainty sampling" not in operacion["summary"]
    assert "desacuerdo" in operacion["summary"]
    assert "legado" in operacion["description"]
    parametro = next(p for p in operacion["parameters"] if p["name"] == "strategy")
    assert parametro["schema"]["default"] == "uncertainty"


def test_la_taxonomia_sirve_cada_codigo_con_su_etiqueta_y_su_nivel(client: TestClient) -> None:
    etiquetas = client.get(f"{RUTA}/taxonomia").json()["etiquetas"]

    assert etiquetas == [
        {"codigo": c, "etiqueta": TECH_CATEGORIAS[c], "tipo": TECH_LABEL_TIPO[c]}
        for c in TECH_LABELS
    ]
    assert {
        "codigo": "CLOUD_INFRA",
        "etiqueta": "Infraestructura, cloud y redes",
        "tipo": "categoria",
    } in etiquetas
    assert "fabricante" in {e["tipo"] for e in etiquetas if e["codigo"] == "SAP"}


def test_la_taxonomia_no_se_sirve_sin_credenciales() -> None:
    from api.app import app

    assert TestClient(app).get(f"{RUTA}/taxonomia").status_code == 401


def _voto(**extra: Any) -> dict[str, Any]:
    return {"pregunta": "¿Qué plazo tiene?", "modo": "pregunta", "voto": "no", **extra}


@pytest.mark.parametrize("opt_in", [False, True])
def test_el_voto_llega_en_claro_atribuido_y_con_su_permiso(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, opt_in: bool
) -> None:
    """En claro para hashear la pregunta en el servidor: en el cliente, la sal estaría a la vista."""
    registrar = Mock(return_value=42)
    monkeypatch.setattr("db.repositories.asistente_feedback.registrar", registrar)

    respuesta = client.post(VOTO, json=_voto(guardar_texto=True) if opt_in else _voto())

    assert respuesta.status_code == 201
    assert respuesta.json() == {"registrado": True}
    fila = {"pregunta": "¿Qué plazo tiene?", "user_id": 5, "texto_opt_in": opt_in}
    assert fila.items() <= registrar.call_args.kwargs.items()


def test_si_la_fila_no_se_escribe_sigue_siendo_201(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un fallo de nuestra tabla no puede ser un error en la pantalla de quien vota."""
    monkeypatch.setattr("db.repositories.asistente_feedback.registrar", Mock(return_value=None))

    respuesta = client.post(VOTO, json=_voto())
    assert respuesta.status_code == 201
    assert respuesta.json() == {"registrado": False}


@pytest.mark.parametrize("invalido", [{"modo": "adivinanza"}, {"voto": "quizas"}, {"pregunta": ""}])
def test_el_vocabulario_del_voto_es_cerrado(client: TestClient, invalido: dict[str, Any]) -> None:
    assert client.post(VOTO, json=_voto(**invalido)).status_code == 422


def test_el_panel_publica_ratio_poblacion_y_las_peores(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Votos y total viajan juntos: un 80 % sobre diez y sobre mil no son lo mismo."""
    modo = {"modo": "pregunta", "utiles": 8, "no_utiles": 2, "total": 10}
    peor = {
        "pregunta_hash": "f" * 32,
        "modo": "pregunta",
        "negativos": 12,
        "total": 14,
        "ejemplo": None,
        "ultima_vez": "2026-09-08T10:00:00Z",
    }
    monkeypatch.setattr(
        "db.repositories.asistente_feedback.resumen", lambda dias: {"dias": dias, "modos": [modo]}
    )
    monkeypatch.setattr(
        "db.repositories.asistente_feedback.peores_preguntas", lambda limit, dias: [peor]
    )

    resumen = client.get(f"{VOTO}/resumen", params={"dias": 7}).json()
    assert resumen["dias"] == 7
    assert modo.items() <= resumen["modos"][0].items()

    (pregunta,) = client.get(f"{VOTO}/peores").json()
    assert pregunta["negativos"] == 12
    assert pregunta["ejemplo"] is None


@pytest.mark.parametrize("dias", [0, 400])
def test_la_ventana_del_resumen_esta_acotada(client: TestClient, dias: int) -> None:
    assert client.get(f"{VOTO}/resumen", params={"dias": dias}).status_code == 422
