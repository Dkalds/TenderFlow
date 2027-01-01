"""``scripts/inventario_uso.py``: el dato para decidir qué superficie sobra.

Los fixtures tienen la forma de las fuentes reales: CSV exportado de Vercel
Analytics, respuesta de ``/api/v1/query`` de Prometheus y texto de ``GET /metrics``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import inventario_uso as inv

_FIX = Path(__file__).parent / "fixtures" / "inventario_uso"
_OPS = [
    "GET /api/v1/radar",
    "GET /api/v1/licitaciones/{id_externo:path}",
    "DELETE /api/v1/etiquetas/{etiqueta_id}",
    "POST /api/v1/nunca",
]


def _fila(tabla: str, espacio: str, vista: str = "—") -> str:
    vista_md = vista if vista == "—" else f"`{vista}`"
    (fila,) = [li for li in tabla.splitlines() if li.startswith(f"| `{espacio}` | {vista_md} |")]
    return fila


def _prometheus() -> dict[str, float]:
    return inv.contar_prom_json(json.loads((_FIX / "prom_query.json").read_text("utf-8")))


def test_catalogo_real_del_frontend() -> None:
    espacios = inv.leer_espacios()
    vistas = inv.leer_vistas()
    assert espacios[0] == "resumen"
    assert {"radar", "mercado", "competencia", "ops"} <= set(espacios)
    assert len(espacios) == len(set(espacios))
    assert vistas["mercado"][:2] == ["panorama", "tecnologias"]
    assert "agenda" in vistas["mi-pipeline"]  # la entrada de una sola línea
    assert set(vistas) <= set(espacios)


def test_catalogo_real_de_la_api() -> None:
    ops = inv.leer_operaciones()
    assert "DELETE /api/v1/etiquetas/{etiqueta_id}" in ops  # línea base
    assert "GET /api/v1/admin/api-keys" in ops  # NUEVAS de check_api_surface
    assert not any(op.startswith("#") for op in ops)


def test_csv_prefiere_visitantes_y_separa_vistas() -> None:
    uso = inv.leer_csv_espacios(_FIX / "vercel_espacio_abierto.csv")
    assert uso.metrica == "visitors"
    assert uso.por_espacio["radar"] == 980
    assert uso.por_vista[("mercado", "tiempo")] == 90


def test_csv_sin_columna_espacio_falla(tmp_path: Path) -> None:
    roto = tmp_path / "roto.csv"
    roto.write_text("pagina,visitors\n/radar,3\n", encoding="utf-8")
    with pytest.raises(ValueError, match="espacio"):
        inv.leer_csv_espacios(roto)


def test_tabla_espacios_marca_lo_que_queda_bajo_el_umbral() -> None:
    uso = inv.leer_csv_espacios(_FIX / "vercel_espacio_abierto.csv")
    vistas = {"mercado": ["tiempo", "cpv", "calendario"]}
    tabla = inv.tabla_espacios(["radar", "mercado", "ops", "resumen"], vistas, uso)

    assert _fila(tabla, "radar").endswith("| 980 | 97.9 |  |")
    assert "**sí**" in _fila(tabla, "mercado")  # 15 de 1001 = 1,5 %
    assert "**sí**" in _fila(tabla, "ops")
    # Un espacio sin ninguna apertura sale con 0, no desaparece.
    assert "| 0 | 0.0 | **sí**" in _fila(tabla, "resumen")
    # Un espacio retirado que aún llega en el CSV se señala, no se mezcla.
    assert "fuera del catálogo" in _fila(tabla, "empresas")
    # Las vistas se miden sobre las aperturas de vista de su espacio (94).
    assert "| 90 | 95.7 |  |" in _fila(tabla, "mercado", "tiempo")
    assert "**sí**" in _fila(tabla, "mercado", "cpv")
    assert "| 0 | 0.0 | **sí**" in _fila(tabla, "mercado", "calendario")
    assert "fuera del catálogo" in _fila(tabla, "mercado", "inventada")
    assert "Total de aperturas de espacio: 1001." in tabla


def test_tabla_espacios_sin_datos_no_inventa_cifras() -> None:
    tabla = inv.tabla_espacios(["radar", "mercado"], {"mercado": ["tiempo"]}, None)
    assert inv.PENDIENTE in _fila(tabla, "radar")
    assert inv.PENDIENTE in _fila(tabla, "mercado", "tiempo")
    assert not any(c.isdigit() for c in tabla.split("|---|")[-1])


def test_prom_json_suma_por_operacion_y_normaliza_convertidores() -> None:
    cuentas = _prometheus()
    assert cuentas["GET /api/v1/licitaciones/{id_externo}"] == 33
    assert inv.sin_uso(_OPS, cuentas) == [
        "DELETE /api/v1/etiquetas/{etiqueta_id}",  # 0,2 por extrapolación de increase
        "POST /api/v1/nunca",  # ninguna serie en la ventana
    ]


def test_prom_json_con_error_falla() -> None:
    with pytest.raises(ValueError):
        inv.contar_prom_json({"status": "error", "error": "bad_data"})


def test_metrics_texto_junta_codigos_de_estado() -> None:
    assert inv.contar_metrics_texto((_FIX / "metrics.txt").read_text("utf-8")) == {
        "GET /api/v1/radar": 12.0,
        "GET /api/v1/licitaciones/{id_externo}": 1.0,
    }


def test_tabla_api_lista_candidatas_y_handlers_fuera() -> None:
    tabla = inv.tabla_api(_OPS, _prometheus(), "fixture")
    assert "**sin ninguna: 2**" in tabla
    assert "- `POST /api/v1/nunca`" in tabla
    assert "- `GET /api/v1/radar`" not in tabla
    assert "`GET /api/v1/fantasma` (7)" in tabla
    assert "none" not in tabla


def test_tabla_api_sin_fuente_queda_pendiente() -> None:
    assert inv.PENDIENTE in inv.tabla_api(_OPS, None, "")


def test_consultar_prometheus_rechaza_esquemas_raros() -> None:
    with pytest.raises(ValueError):
        inv.consultar_prometheus("file:///etc/passwd")


def test_main_con_fixtures(capsys: pytest.CaptureFixture[str]) -> None:
    assert inv.main(["api", "--metrics", str(_FIX / "metrics.txt")]) == 0
    salida = capsys.readouterr().out
    assert "desde el último arranque" in salida
    assert "Candidatas a encoger" in salida


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [
        pytest.param(
            'apiMutate<R>("POST", conOrganizacion(`/api/v1/webhooks/${id}/ping`, org))',
            ("POST", "/api/v1/webhooks/{}/ping"),
            id="apiMutate-con-hueco",
        ),
        pytest.param(
            'a ? apiMutate("DELETE", `/api/v1/x/${id}`)\n  : apiMutate("POST", "/api/v1/x", {})',
            ("POST", "/api/v1/x"),
            id="ternario-gana-el-mas-cercano",
        ),
        pytest.param(
            'fetch(`/api/v1/x/${id}${qs}`, { method: "PUT" })',
            ("PUT", "/api/v1/x/{}"),
            id="fetch-con-method-y-query-pegada",
        ),
        pytest.param(
            'url().endsWith("/api/v1/me") && c.request().method() === "DELETE"',
            ("DELETE", "/api/v1/me"),
            id="e2e-waitForResponse",
        ),
        pytest.param(
            "Se rota con `POST /api/v1/webhooks/{id}/rotate-secret`.",
            ("POST", "/api/v1/webhooks/{}/rotate-secret"),
            id="doc",
        ),
        pytest.param(
            'apiGet("/api/v1/radar?limit=5")', (inv.SIN_METODO, "/api/v1/radar"), id="sin-metodo"
        ),
    ],
)
def test_referencias_deduce_metodo_y_normaliza_la_ruta(
    texto: str, esperada: tuple[str, str]
) -> None:
    assert inv.referencias(texto)[-1] == esperada


@pytest.mark.parametrize(
    ("texto", "esperadas"),
    [
        pytest.param(
            'const RUTA = "/api/v1/me/consultas";\n'
            'apiMutate("POST", RUTA, {});\n'
            "fetchWithAuth(`${RUTA}/ultima`);\n",
            [
                ("POST", "/api/v1/me/consultas"),
                (inv.SIN_METODO, "/api/v1/me/consultas/ultima"),
            ],
            id="constante-por-nombre-y-en-plantilla",
        ),
        # La definición no es un GET: cuenta donde se usa, con su método.
        pytest.param(
            "const url = `/api/v1/organizations/${organizationId}/settings`;\n"
            'return apiMutate<Out>("PUT", url, cuerpo);\n',
            [("PUT", "/api/v1/organizations/{}/settings")],
            id="plantilla-en-variable",
        ),
        pytest.param(
            "function a() { const ruta = `/api/v1/cartera/${id}`;\n"
            '  return apiMutate("PATCH", o ? `${ruta}?org=${o}` : ruta, {}); }\n'
            "function b() { const ruta = `/api/v1/cartera/${id}/renovacion`;\n"
            '  return apiMutate("POST", o ? `${ruta}?org=${o}` : ruta, {}); }\n',
            [("PATCH", "/api/v1/cartera/{}"), ("POST", "/api/v1/cartera/{}/renovacion")] * 2,
            id="variable-homonima-en-dos-funciones",
        ),
        pytest.param(
            'function kitUrl(id: number, sufijo = ""): string {\n'
            "  return `/api/v1/pursuits/${id}/kit${sufijo}${query}`;\n}\n"
            "fetchWithAuth<Kit>(kitUrl(id));\n"
            'apiMutate("POST", kitUrl(id, "/responsable"), body);\n'
            'fetchWithAuth<void>(kitUrl(id, `/${itemId}?x=1`), { method: "DELETE" });\n',
            [
                (inv.SIN_METODO, "/api/v1/pursuits/{}/kit"),
                ("POST", "/api/v1/pursuits/{}/kit/responsable"),
                ("DELETE", "/api/v1/pursuits/{}/kit/{}"),
            ],
            id="helper-que-construye-la-url-con-sufijo",
        ),
        pytest.param(
            "async function pedir<T>(ruta: string): Promise<T | null> {\n"
            "  const url = `${origenApi()}/api/v1/publico${ruta}`;\n}\n"
            'pedir<Hubs>("/hubs"); pedir(`/sitemap/entradas?offset=${o}`);\n',
            [
                (inv.SIN_METODO, "/api/v1/publico/hubs"),
                (inv.SIN_METODO, "/api/v1/publico/sitemap/entradas"),
            ],
            id="helper-cliente-con-prefijo",
        ),
        pytest.param(
            "fetchWithAuth(\n  `/api/v1/x/${a}/documentos/` +\n    `${b}/paginas/${c}`,\n);",
            [(inv.SIN_METODO, "/api/v1/x/{}/documentos/{}/paginas/{}")],
            id="dos-plantillas-concatenadas",
        ),
    ],
)
def test_referencias_sigue_variables_y_helpers(
    texto: str, esperadas: list[tuple[str, str]]
) -> None:
    assert sorted(inv.referencias(texto)) == sorted(esperadas)


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [
        (
            'sesion.delete(f"/pursuits/{pid}/tasks/{tid}")',
            ("DELETE", "/api/v1/pursuits/{}/tasks/{}"),
        ),
        (
            'ajustes = f"/organizations/{oid}/settings"\nsesion.put(ajustes, json={})\n',
            ("PUT", "/api/v1/organizations/{}/settings"),
        ),
    ],
    ids=["directa", "en-variable"],
)
def test_referencias_relativas_de_los_escenarios(texto: str, esperada: tuple[str, str]) -> None:
    assert inv.referencias(texto, relativas=True) == [esperada]


_CATALOGO = [
    "GET /api/v1/licitaciones/cursor",
    "GET /api/v1/licitaciones/{id_externo:path}",
    "GET /api/v1/licitaciones/{id_externo:path}/documentos",
    "GET /api/v1/licitaciones/{id_externo:path}/documentos/{documento_id}/paginas/{page_number}",
    "POST /api/v1/webhooks/{webhook_id}/ping",
    "PATCH /api/v1/tareas/{tarea_id}",
    "DELETE /api/v1/tareas/{tarea_id}",
]


@pytest.mark.parametrize(
    ("metodo", "ruta", "esperada"),
    [
        ("GET", "/api/v1/licitaciones/cursor", _CATALOGO[0]),
        ("GET", "/api/v1/licitaciones/{}", _CATALOGO[1]),
        ("GET", "/api/v1/licitaciones/{}/documentos", _CATALOGO[2]),
        # `{id_externo:path}` también casa toda la cola: gana la más literal.
        ("GET", "/api/v1/licitaciones/{}/documentos/{}/paginas/{}", _CATALOGO[3]),
        (inv.SIN_METODO, "/api/v1/webhooks/{}/ping", _CATALOGO[4]),
        ("GET", "/api/v1/webhooks/{}/ping", None),
        (inv.SIN_METODO, "/api/v1/tareas/{}", None),
        ("DELETE", "/api/v1/tareas/{}", _CATALOGO[6]),
    ],
)
def test_resolver_prefiere_lo_literal_y_no_adivina_entre_metodos(
    metodo: str, ruta: str, esperada: str | None
) -> None:
    assert inv.resolver(metodo, ruta, _CATALOGO) == esperada


def test_leer_consumidores_separa_tests_docstrings_y_rutas_que_no_existen(tmp_path: Path) -> None:
    ficheros = {
        "web/src/hooks/use-x.ts": (
            "// GET /api/v1/licitaciones/cursor en un comentario no cuenta\n"
            'apiGet("/api/v1/licitaciones/cursor");\napiGet("/api/v1/borrada");\n'
        ),
        "web/src/hooks/use-x.test.ts": 'apiMutate("DELETE", "/api/v1/tareas/1");',
        "services/correo.py": (
            '"""Docstring: POST /api/v1/webhooks/1/ping no es un enlace."""\n'
            'def url(base):\n    return f"{base}/api/v1/tareas/{base}"\n'
        ),
    }
    for ruta, texto in ficheros.items():
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text(texto, encoding="utf-8")

    consumo, sueltas = inv.leer_consumidores(_CATALOGO, tmp_path)

    assert consumo["GET /api/v1/licitaciones/cursor"] == {"web"}
    assert consumo["DELETE /api/v1/tareas/{tarea_id}"] == set()
    assert consumo["POST /api/v1/webhooks/{webhook_id}/ping"] == set()
    assert sueltas == [("web", "web/src/hooks/use-x.ts", "? /api/v1/borrada")]
    # Desde un enlace sin método visible y con PATCH y DELETE, no se adivina.
    assert consumo["PATCH /api/v1/tareas/{tarea_id}"] == set()


def test_candidatas_separan_lo_que_solo_llama_la_plataforma() -> None:
    catalogo = ["GET /api/v1/a", "GET /api/v1/b", "GET /api/v1/c", "GET /metrics"]
    consumo = {"GET /api/v1/a": {"web"}, "GET /api/v1/b": {"enlaces"}, "GET /api/v1/c": set()}
    lista = inv.candidatas(catalogo, consumo, {"GET /api/v1/c": "r"}, {"GET /api/v1/c"})
    assert [(c.operacion, c.otro_consumidor) for c in lista] == [
        ("GET /api/v1/b", "enlaces"),
        ("GET /api/v1/c", ""),
    ]
    sin_nadie = [c for c in lista if not c.otro_consumidor]
    bloque = inv.bloque_candidatas(sin_nadie, "2026-12-01")
    assert bloque.splitlines()[-1] == "# GET /api/v1/c  (r)  [pública]"
    assert all(linea.startswith("#") for linea in bloque.splitlines())


def test_routers_publicas_y_consumidores_externos_del_arbol_real() -> None:
    catalogo = inv.leer_operaciones()
    claves = {inv._clave(*op.split(" ", 1)) for op in catalogo}
    routers = inv.leer_routers()
    assert {clave for clave in claves if " /api/v1/" in clave} - set(routers) == set()
    assert routers["GET /api/v1/auth/me"] == "auth/sesion"
    assert routers["GET /metrics"] == "metrics"
    publicas = inv.leer_publicas()
    assert "GET /api/v1/health" in publicas
    assert publicas <= claves
    assert set(inv.CONSUMIDORES_FUERA_DEL_REPO) <= claves


def test_main_consumidores_sobre_el_repo(capsys: pytest.CaptureFixture[str]) -> None:
    assert inv.main(["consumidores"]) == 0
    salida = capsys.readouterr().out
    assert "### Contrato público" in salida
    assert "### Internas" in salida
    # La web las llama (por ficha, variable, helper o `+`): si alguna sale como
    # candidata, el extractor se rompió.
    llamadas = (
        "GET /api/v1/licitaciones/{id_externo:path}",
        "PUT /api/v1/organizations/{organization_id}/settings",
        "POST /api/v1/pursuits/{pursuit_id}/kit",
        "POST /api/v1/pursuits/{pursuit_id}/kit/responsable",
        "DELETE /api/v1/pursuits/{pursuit_id}/comments/{comment_id}",
        "GET /api/v1/licitaciones/{id_externo:path}/documentos/{documento_id}/paginas/{page_number}",
    )
    assert [llamada for llamada in llamadas if f"`{llamada}` |" in salida] == []
