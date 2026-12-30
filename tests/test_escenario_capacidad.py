"""CU-07, CU-24 — De la estimación de tareas al plan del equipo."""

import pytest

from tests.escenarios import abrir_sesion, sembrar_licitacion


@pytest.mark.usefixtures("kdf_barato")
def test_cu24_capacidad_y_dependencias(client, api_db):
    sembrar_licitacion("EXP-CAP", "Soporte TI")
    duena = abrir_sesion("direccion@example.com", client)
    org = {"organization_id": duena.organization_id}
    pid = duena.post("/pursuits", json={**org, "licitacion_id": "EXP-CAP"}).json()["id"]
    ruta = f"/pursuits/{pid}/tasks"
    base = {"responsable_user_id": duena.user_id, "horas_estimadas": 2.5}
    previa = duena.post(ruta, json={**base, "titulo": "Calcular"}).json()["id"]
    revisar = {**base, "titulo": "Revisar", "dependencias": [previa]}
    tarea = duena.post(ruta, json=revisar).json()["id"]
    assert duena.patch(f"{ruta}/{previa}", json={"dependencias": [tarea]}).status_code == 422
    assert duena.patch(f"{ruta}/{tarea}", json={"estado": "hecha"}).status_code == 422

    carga = "/pursuits/direccion/carga"
    datos = {"user_id": duena.user_id, "horas_semanales": 20, "ausencias": ["2026-12-31"]}
    assert duena.put(carga, params=org, json=datos).json() == datos
    otra = abrir_sesion("ajena@example.com")
    assert otra.put(carga, params=org, json=datos).status_code == 403
    assert duena.put(carga, params=org, json={**datos, "user_id": otra.user_id}).status_code == 403
    simular = {"simular_persona": duena.user_id, "simular_horas": 4, "simular_cierre": "2026-12-31"}
    plan = duena.get(carga, params={**org, **simular}).json()["plan"]
    assert plan["simulacion"]["horas"] == 4
    assert [t["horas"] for t in plan["tareas"]] == [2.5, 2.5]
    assert {t["oportunidad"] for t in plan["tareas"]} == {"Soporte TI"}
    assert plan["personas"][0]["ausencias"] == datos["ausencias"]
    assert duena.get(carga, params=org).json()["plan"]["simulacion"] is None

    assert duena.delete(f"{ruta}/{previa}").status_code == 204
    hecha = duena.patch(f"{ruta}/{tarea}", json={"estado": "hecha"}).json()
    assert hecha["dependencias"] == []
    assert duena.get(carga, params=org).json()["plan"]["tareas"] == []
    nueva = duena.post(ruta, json={**base, "titulo": "Nuevo cálculo"}).json()["id"]
    assert duena.patch(f"{ruta}/{tarea}", json={"dependencias": [nueva]}).status_code == 422
