"""``shared/object_store.py``: el contrato en cada backend y cómo se elige uno (ADR-029).

Sin red: el backend de ficheros cumple el contrato entero, Supabase Storage se
simula en memoria con sus endpoints y sus formas de «no existe», y en S3 se
verifica la llamada a boto3, no que AWS funcione.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from config.settings import settings
from shared.object_store import (
    FilesystemObjectStore,
    NullObjectStore,
    ObjectStore,
    ObjectStoreError,
    ObjectStoreStats,
    S3ObjectStore,
    SupabaseStorageObjectStore,
    blob_prefix,
    build_object_store,
    document_blob_key,
    get_object_store,
    load_config,
    model_artifact_key,
    purge_keys,
    reset_object_store_cache,
    store_stats,
)
from tests.recorridos import almacen as almacen

BASE = "https://proyecto.supabase.co"
CLAVE = "clave-servidor-de-prueba"


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch):
    """Sin variables en el entorno y con ``settings`` en sus defaults."""
    for var, defecto in (
        ("BACKEND", "auto"),
        ("BUCKET", ""),
        ("DIR", ""),
        ("PREFIX", "documentos/"),
        ("SUPABASE_URL", ""),
    ):
        monkeypatch.setattr(settings, f"DOCUMENT_BLOB_{var}", defecto)
        monkeypatch.delenv(f"DOCUMENT_BLOB_{var}", raising=False)
    for var in (
        "DOCUMENT_BLOB_ENDPOINT_URL",
        "DOCUMENT_BLOB_REGION",
        "DOCUMENT_BLOB_SUPABASE_KEY",
        "MODEL_BLOB_PREFIX",
    ):
        monkeypatch.delenv(var, raising=False)
    reset_object_store_cache()
    yield
    reset_object_store_cache()


@dataclass
class _Respuesta:
    status_code: int
    cuerpo: bytes = b""
    cerrada: bool = False

    def iter_content(self, chunk_size: int = 8192) -> Iterator[bytes]:
        for i in range(0, len(self.cuerpo), chunk_size):
            yield self.cuerpo[i : i + chunk_size]

    def close(self) -> None:
        self.cerrada = True


@dataclass
class _SupabaseFalso:
    """Supabase Storage en memoria, con la forma de respuesta real."""

    objetos: dict[str, bytes] = field(default_factory=dict)
    peticiones: list[tuple[str, str, dict[str, str]]] = field(default_factory=list)
    respuestas: list[_Respuesta] = field(default_factory=list)
    #: Si se fija, toda petición devuelve este status.
    forzar_status: int | None = None
    #: «No existe» llega como 404 a secas o como 400 con el 404 en el cuerpo.
    no_encontrado: tuple[int, bytes] = (404, b'{"error":"not_found"}')

    def __call__(
        self, metodo: str, url: str, cabeceras: Mapping[str, str], cuerpo: bytes | None
    ) -> _Respuesta:
        self.peticiones.append((metodo, url, dict(cabeceras)))
        respuesta = _Respuesta(*self._responder(metodo, url, cuerpo or b""))
        self.respuestas.append(respuesta)
        return respuesta

    def _responder(self, metodo: str, url: str, cuerpo: bytes) -> tuple[int, bytes]:
        if self.forzar_status is not None:
            return self.forzar_status, b'{"error":"boom"}'
        raiz = f"{BASE}/storage/v1/object"
        if (metodo, url) == ("POST", f"{raiz}/list/pliegos"):
            return 200, self._listar(json.loads(cuerpo))
        tramo = f"{raiz}/authenticated/pliegos/" if metodo == "GET" else f"{raiz}/pliegos/"
        if not url.startswith(tramo):
            return 405, b""
        clave = url.removeprefix(tramo)
        if metodo == "POST":
            self.objetos[clave] = cuerpo
            return 200, b'{"Key":"ok"}'
        if clave not in self.objetos:
            return self.no_encontrado
        return 200, self.objetos[clave] if metodo == "GET" else self.objetos.pop(clave)

    def _listar(self, peticion: dict[str, object]) -> bytes:
        """Listado de un nivel, como la API: las carpetas llevan ``id`` nulo."""
        base = f"{peticion['prefix']}/" if peticion["prefix"] else ""
        filas: dict[str, dict[str, object]] = {}
        for clave, datos in sorted(self.objetos.items()):
            if not clave.startswith(base):
                continue
            nombre, _, mas = clave.removeprefix(base).partition("/")
            if mas:
                filas[nombre] = {"name": nombre, "id": None, "metadata": None}
            else:
                filas[nombre] = {"name": nombre, "id": clave, "metadata": {"size": len(datos)}}
        offset, limite = int(str(peticion["offset"])), int(str(peticion["limit"]))
        return json.dumps(list(filas.values())[offset : offset + limite]).encode()


def _supabase(transporte: Callable[..., _Respuesta]) -> SupabaseStorageObjectStore:
    return SupabaseStorageObjectStore(BASE, "pliegos", CLAVE, transporte=transporte)


# ── El contrato, igual en ficheros y en Supabase ────────────────────────────


@pytest.fixture(params=["filesystem", "supabase", "supabase-404-como-400"])
def store(request, tmp_path) -> ObjectStore:
    if request.param == "filesystem":
        return FilesystemObjectStore(tmp_path)
    if request.param == "supabase":
        return _supabase(_SupabaseFalso())
    cuerpo = json.dumps({"statusCode": "404", "error": "not_found"}).encode()
    return _supabase(_SupabaseFalso(no_encontrado=(400, cuerpo)))


def test_guardar_sobrescribir_leer_y_borrar(store):
    """«No está» es ``None``/``False``, no un error."""
    assert store.get("documentos/abc123") is None
    store.put("documentos/abc123", b"v1", content_type="application/pdf")
    store.put("documentos/abc123", b"contenido del pliego")

    assert store.get("documentos/abc123") == b"contenido del pliego"
    assert store.delete("documentos/abc123") is True
    assert store.get("documentos/abc123") is None
    assert store.delete("documentos/abc123") is False


def test_stats_recorre_carpetas_y_acota_al_prefijo(store):
    store.PAGINA_LISTADO = 2  # en Supabase, obliga a paginar
    for i in range(3):
        store.put(f"documentos/{i}", b"12345")
    store.put("documentos/sub/profundo", b"123")
    store.put("modelos/m", b"9")

    assert store.stats(prefix="documentos/") == ObjectStoreStats(objetos=4, bytes=18)
    assert store.stats() == ObjectStoreStats(objetos=5, bytes=19)


@pytest.mark.parametrize(
    "clave", ["../fuera", "documentos/../../etc/passwd", "/absoluta", "", "con espacio"]
)
def test_una_clave_que_se_escapa_de_la_raiz_se_rechaza(tmp_path, clave):
    """En ficheros una clave es una ruta; en Supabase no llega a salir a la red."""
    falso = _SupabaseFalso()
    for backend in (FilesystemObjectStore(tmp_path), _supabase(falso)):
        with pytest.raises(ObjectStoreError):
            backend.put(clave, b"x")
    assert falso.peticiones == []


def test_el_temporal_de_escritura_no_queda_visible(tmp_path):
    FilesystemObjectStore(tmp_path).put("documentos/a", b"x")
    assert [p.name for p in (tmp_path / "documentos").iterdir()] == ["a"]


def test_sin_almacen_se_guarda_en_nada_y_no_lanza():
    store = NullObjectStore()
    assert store.enabled is False
    store.put("documentos/a", b"x")
    assert store.get("documentos/a") is None
    assert store.delete("documentos/a") is False
    assert store.stats().objetos == 0


# ── Supabase Storage ────────────────────────────────────────────────────────


def test_supabase_hace_upsert_con_cabeceras_de_servidor():
    falso = _SupabaseFalso()
    _supabase(falso).put("documentos/x", b"v1", content_type="application/pdf")

    assert falso.peticiones == [
        (
            "POST",
            f"{BASE}/storage/v1/object/pliegos/documentos/x",
            {
                "Authorization": f"Bearer {CLAVE}",
                "apikey": CLAVE,
                "x-upsert": "true",
                "Content-Type": "application/pdf",
            },
        )
    ]


def test_supabase_cierra_siempre_las_respuestas():
    falso = _SupabaseFalso()
    store = _supabase(falso)
    store.put("documentos/x", b"v1")
    store.get("documentos/x")
    store.get("documentos/otra")
    assert [r.cerrada for r in falso.respuestas] == [True] * 3


@pytest.mark.parametrize(
    "operar",
    [
        pytest.param(lambda s: s.put("documentos/x", b"v"), id="put"),
        pytest.param(lambda s: s.get("documentos/x"), id="get"),
        pytest.param(lambda s: s.delete("documentos/x"), id="delete"),
        pytest.param(lambda s: s.stats(), id="stats"),
    ],
)
def test_un_500_de_supabase_es_error_no_ausencia(operar):
    with pytest.raises(ObjectStoreError, match="HTTP 500"):
        operar(_supabase(_SupabaseFalso(forzar_status=500)))


def test_un_fallo_de_transporte_no_filtra_la_clave():
    def transporte_roto(_metodo, _url, cabeceras, _cuerpo):
        raise RuntimeError(f"conexión rechazada con {cabeceras['Authorization']}")

    with pytest.raises(ObjectStoreError, match="RuntimeError") as exc:
        _supabase(transporte_roto).get("documentos/x")
    assert CLAVE not in str(exc.value)


@pytest.mark.parametrize(
    ("url", "bucket", "clave"),
    [
        ("http://proyecto.supabase.co", "pliegos", CLAVE),
        ("no-es-url", "pliegos", CLAVE),
        (BASE, "bucket/con/barras", CLAVE),
        (BASE, "pliegos", ""),
    ],
)
def test_supabase_mal_configurado_falla_al_construir(url, bucket, clave):
    with pytest.raises(ObjectStoreError):
        SupabaseStorageObjectStore(url, bucket, clave)


def test_el_transporte_por_defecto_solo_sale_al_host_del_proyecto(monkeypatch):
    llamadas: list[dict[str, object]] = []

    def pinned(_metodo, _url, **kwargs):
        llamadas.append(kwargs)
        return _Respuesta(200, b"datos")

    monkeypatch.setattr("shared.object_store.pinned_https_request", pinned)
    store = SupabaseStorageObjectStore(BASE, "pliegos", CLAVE)
    assert store.get("documentos/x") == b"datos"
    assert llamadas[0]["allowed_hosts"] == frozenset({"proyecto.supabase.co"})
    assert llamadas[0]["timeout_seconds"] == SupabaseStorageObjectStore.TIMEOUT_SECONDS


# ── S3 ──────────────────────────────────────────────────────────────────────


@pytest.fixture()
def s3() -> S3ObjectStore:
    """Con un cliente boto3 doble en ``_client``."""
    store = S3ObjectStore("pliegos", endpoint_url="https://r2.example")
    store._client = MagicMock()
    return store


def _error_s3(codigo: str) -> Exception:
    error = Exception(codigo)
    error.response = {"Error": {"Code": codigo}}
    return error


def test_s3_guarda_con_put_object(s3):
    s3.put("documentos/a", b"x", content_type="application/pdf")
    s3._client.put_object.assert_called_once_with(
        Bucket="pliegos", Key="documentos/a", Body=b"x", ContentType="application/pdf"
    )


def test_s3_no_confunde_un_fallo_del_bucket_con_que_no_exista(s3):
    s3._client.get_object.side_effect = _error_s3("NoSuchKey")
    assert s3.get("documentos/a") is None

    s3._client.get_object.side_effect = _error_s3("AccessDenied")
    with pytest.raises(ObjectStoreError):
        s3.get("documentos/a")


def test_s3_stats_suma_las_paginas_del_listado(s3):
    s3._client.get_paginator.return_value.paginate.return_value = [
        {"Contents": [{"Size": 10}, {"Size": 5}]},
        {"Contents": [{"Size": 1}]},
    ]
    assert s3.stats(prefix="documentos/") == ObjectStoreStats(objetos=3, bytes=16)


def test_s3_pasa_endpoint_y_region_al_cliente(monkeypatch):
    """Es lo que hace que el mismo código valga para R2, Supabase o MinIO."""
    boto3 = SimpleNamespace(client=MagicMock())
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    S3ObjectStore("b", endpoint_url="https://r2.example", region_name="auto")._cliente()
    boto3.client.assert_called_once_with(
        "s3", endpoint_url="https://r2.example", region_name="auto"
    )


# ── Resolución del backend ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("entorno", "backend"),
    [
        ({}, "disabled"),
        ({"DIR": "/almacen"}, "filesystem"),
        ({"BUCKET": "pliegos"}, "s3"),
        ({"BUCKET": "pliegos", "SUPABASE_URL": BASE, "SUPABASE_KEY": CLAVE}, "supabase"),
    ],
)
def test_auto_elige_segun_lo_configurado(monkeypatch, entorno, backend):
    """Con la caché ya resuelta a «deshabilitado»: no puede quedarse pegada."""
    assert get_object_store().enabled is False
    for var, valor in entorno.items():
        monkeypatch.setenv(f"DOCUMENT_BLOB_{var}", valor)
    assert build_object_store().backend == backend
    assert get_object_store().backend == backend


@pytest.mark.parametrize(
    ("entorno", "mensaje"),
    [
        ({"BACKEND": "s3"}, "DOCUMENT_BLOB_BUCKET"),
        ({"BACKEND": "supabase", "BUCKET": "pliegos"}, "DOCUMENT_BLOB_SUPABASE_URL"),
        ({"BACKEND": "dropbox"}, "desconocido"),
    ],
)
def test_un_backend_explicito_sin_su_configuracion_falla(monkeypatch, entorno, mensaje):
    for var, valor in entorno.items():
        monkeypatch.setenv(f"DOCUMENT_BLOB_{var}", valor)
    with pytest.raises(ObjectStoreError, match=mensaje):
        build_object_store()


def test_settings_cuenta_y_el_entorno_le_gana(monkeypatch, tmp_path):
    """Lo que ``settings`` cargó del ``.env`` vale aunque no esté en ``os.environ``."""
    monkeypatch.setattr(settings, "DOCUMENT_BLOB_DIR", str(tmp_path))
    assert get_object_store().backend == "filesystem"
    monkeypatch.setenv("DOCUMENT_BLOB_DIR", "")
    assert get_object_store().backend == "disabled"


def test_la_clave_no_sale_en_el_repr_de_la_configuracion(monkeypatch):
    monkeypatch.setenv("DOCUMENT_BLOB_SUPABASE_KEY", CLAVE)
    cfg = load_config()
    assert cfg.supabase_key == CLAVE
    assert CLAVE not in repr(cfg)


# ── Claves, medición y purga ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source_hash", "fallback", "clave"),
    [
        ("abc123", None, "documentos/abc123"),
        (None, "deadbeef", "documentos/deadbeef"),
        # Guardar bajo el id de la fila rompería la deduplicación en silencio.
        (None, None, None),
        ("   ", None, None),
        ("../../etc/passwd", None, None),
    ],
)
def test_clave_del_binario_de_un_pliego(source_hash, fallback, clave):
    assert document_blob_key(source_hash, fallback=fallback) == clave


def test_el_prefijo_es_configurable_y_lleva_barra(monkeypatch):
    monkeypatch.setenv("DOCUMENT_BLOB_PREFIX", "pliegos")
    assert blob_prefix() == "pliegos/"
    assert document_blob_key("abc") == "pliegos/abc"


def test_los_modelos_viven_bajo_otro_prefijo():
    """Su ciclo de vida no es el de un pliego: la retención no los toca."""
    assert model_artifact_key("baja_model.pkl") == "modelos/baja_model.pkl"
    assert model_artifact_key("../x") is None


def test_store_stats_mide_solo_el_prefijo_de_pliegos(almacen):
    store = get_object_store()
    store.put("documentos/a", b"1234")
    store.put("modelos/m", b"1234567890")
    assert store_stats() == ObjectStoreStats(objetos=1, bytes=4)


def test_sin_almacen_no_se_mide_ni_se_purga():
    """``None`` es NO MEDIDO; un 0 se leería como «bucket vacío»."""
    assert store_stats() is None
    assert purge_keys(["documentos/a"]) == 0


def test_purge_keys_cuenta_lo_que_existia_y_sigue_ante_una_clave_invalida(almacen):
    store = get_object_store()
    store.put("documentos/a", b"x")
    store.put("documentos/b", b"y")
    assert purge_keys(["../rota", "documentos/a", "documentos/fantasma", "documentos/b"]) == 2
    assert store.stats().objetos == 0
