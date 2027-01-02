"""Siembra de expedientes para los tests de los modelos de baja (Postgres).

Inserta con SQL y no por ``db.upsert``: hacen falta fechas imposibles, importes
nulos y adjudicaciones sin lote que la ingesta no dejaría pasar.
"""

from __future__ import annotations

from typing import Any

from db.model_registry import register_version
from services.ml.baja_model import MODEL_NAME
from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS, FilaDataset


def fila_sintetica(
    lic_id: str = "L",
    fecha: str = "2026-01-01",
    baja: float | None = None,
    lote: str | None = None,
    **features: Any,
) -> FilaDataset:
    """Fila con el layout canónico: categóricas a ``"x"``, numéricas a 1.0."""
    base: dict[str, Any] = dict.fromkeys(FEATURE_COLUMNS, 1.0)
    base.update(dict.fromkeys(CATEGORICAL_COLUMNS, "x"))
    return FilaDataset(lic_id, fecha, {**base, **features}, baja, lote)


def _insertar(c: Any, tabla: str, retorno: str = "", **fila: Any) -> Any:
    return c.execute(
        f"INSERT INTO {tabla} ({', '.join(fila)}, fecha_extraccion) "  # noqa: S608 -- nombres fijados por el test
        f"VALUES ({', '.join(['%s'] * len(fila))}, CURRENT_TIMESTAMP) {retorno}",
        tuple(fila.values()),
    )


def sembrar_licitacion(c: Any, lic_id: str, importe: float = 100_000.0, **campos: Any) -> None:
    """Una licitación del Órgano A, CPV 72000000, publicada el 2025-06-01."""
    base = {
        "titulo": f"Contrato {lic_id}",
        "organo_contratacion": "Organo A",
        "cpv": "72000000",
        "ccaa": "Madrid",
        "tipo_contrato": "Servicios",
        "fuente": "placsp",
        "fecha_publicacion": "2025-06-01",
    }
    _insertar(c, "licitaciones", **{**base, **campos}, id_externo=lic_id, importe=importe)


def sembrar_lote(
    c: Any,
    lic_id: str,
    numero: str,
    importe: float,
    cpv: str | None = None,
    titulo: str | None = None,
) -> int:
    fila = {"licitacion_id": lic_id, "numero": numero, "importe": importe, "cpv": cpv}
    fila["titulo"] = titulo
    fila["importe_tipo"] = "sin_iva"  # sin declarar la base, el importe no cuenta para la baja
    return int(_insertar(c, "lotes", "RETURNING id", **fila).fetchone()[0])


def sembrar_adjudicacion(
    c: Any,
    lic_id: str,
    importe: float,
    *,
    fecha: str = "2025-09-01",
    lote_id: int | None = None,
    nombre: str = "Empresa X",
    n_ofertas: int | None = 3,
) -> None:
    _insertar(
        c,
        "adjudicaciones",
        licitacion_id=lic_id,
        nombre=nombre,
        importe_adjudicado=importe,
        fecha_adjudicacion=fecha,
        lote_id=lote_id,
        n_ofertas_recibidas=n_ofertas,
    )


def sembrar_expediente(
    c: Any, lic_id: str, lotes: dict[str, float], *adjudicado: tuple[str | None, float]
) -> dict[str, int]:
    """Expediente de 100.000 € con sus ``lotes`` (número → presupuesto).

    Cada adjudicación es ``(número de lote o None, importe)``, a una empresa
    distinta. Devuelve el ``id`` de cada lote.
    """
    sembrar_licitacion(c, lic_id)
    ids = {numero: sembrar_lote(c, lic_id, numero, importe) for numero, importe in lotes.items()}
    for i, (numero, importe) in enumerate(adjudicado):
        lote_id = ids[numero] if numero else None
        sembrar_adjudicacion(c, lic_id, importe, lote_id=lote_id, nombre=f"Empresa {i}")
    return ids


def sembrar_pares(
    c: Any,
    reales: list[float],
    p10: float = 0.10,
    p50: float = 0.20,
    p90: float = 0.30,
    *,
    prefijo: str = "L",
    **prediccion: Any,
) -> None:
    """Un expediente predicho y adjudicado por cada baja real, sin lotes."""
    for i, real in enumerate(reales):
        sembrar_expediente(c, f"{prefijo}{i}", {}, (None, 100_000 * (1 - real)))
        sembrar_prediccion(c, f"{prefijo}{i}", p10, p50, p90, **prediccion)


def marcar_duplicado(c: Any, lic_id: str, canonica: str) -> None:
    c.execute(
        "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, status, "
        " clave_match) VALUES (%s, %s, 1.0, 'confirmed', 'test')",
        (lic_id, canonica),
    )


def registrar_version_de_baja(*, con_cifra: bool) -> None:
    """La v1 activa, que ganó un 15 % al entrenarse; la v2, que la midió, lo confirma o no."""
    metricas = {"promocionable": True, "mejora_relativa": 0.15}
    register_version(name=MODEL_NAME, path="x", sha256="", metrics=metricas, activate=True)
    medida = {
        "version_activa": 1,
        "mae_p50_activa": 0.10 if con_cifra else 0.115,
        "mae_baseline_activa": 0.12,
    }
    register_version(name=MODEL_NAME, path="y", sha256="", metrics=medida, activate=False)


def sembrar_prediccion(
    c: Any,
    lic_id: str,
    p10: float = 0.10,
    p50: float = 0.20,
    p90: float = 0.30,
    *,
    version: int | None = 1,
    lote_numero: str | None = None,
    computed_at: str = "2026-04-01T00:00:00+00:00",
) -> None:
    """Fila de ``predicciones_baja``; ``version=None`` es lo que sirve el baseline."""
    c.execute(
        "INSERT INTO predicciones_baja (licitacion_id, lote_numero, p10, p50, p90, "
        " model_version, computed_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (lic_id, lote_numero, p10, p50, p90, version, computed_at),
    )
