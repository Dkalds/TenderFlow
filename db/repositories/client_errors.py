"""Errores de JavaScript del navegador, agregados por huella (C2.6, D26).

``POST /security/client-error`` terminaba en un ``log.warning``. Un log de
Render no es un destino: nadie lo mira salvo durante un incidente, no se puede
agregar y se rota a los pocos días.

**La fila lleva huella, no identidad.** Sin IP, sin email, sin id de usuario,
sin query string. Es el mismo criterio que ya aplica ``csp_violation``, y el
motivo por el que D26 eligió tabla propia antes que un SDK externo: un SDK
recibiría trazas del navegador de cada visitante y añadiría un destinatario al
registro de tratamientos.

Con origen :data:`ORIGEN_API` están los fallos de la propia API, que registra
``api/errores_registrados.py``: la clase de la excepción y la plantilla de la ruta.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from observability.logging import get_logger

log = get_logger(__name__)

#: Tope del mensaje guardado. Un stack entero puede llevar la URL de un script
#: con parámetros, y no hay caso de uso que necesite más para agrupar.
MAX_MENSAJE = 500

#: Tope de filas de cada fuente. El endpoint que alimenta las del navegador es
#: anónimo y cada mensaje distinto crea una huella nueva: sin tope, unos pocos
#: clientes inflan la tabla (y los avisos del healthcheck) a su antojo. Llegado el
#: tope las huellas ya conocidas siguen contando; las nuevas se descartan hasta que
#: la retención libere sitio. Las de la API cuentan aparte: quien llene las del
#: navegador no las deja fuera.
MAX_FILAS = 5000

#: Origen de los fallos de la API. ``POST /security/client-error`` no lo acepta.
ORIGEN_API = "api"

Fuente = Literal["api", "navegador"]
#: Valores de ``origen IS NOT DISTINCT FROM 'api'`` que casan con cada fuente.
_ES_API: dict[Fuente | None, list[bool]] = {
    "api": [True],
    "navegador": [False],
    None: [True, False],
}

#: Números, hexadecimales y UUID que cambian entre ocurrencias del MISMO error.
#: Sin normalizarlos, «Cannot read x of undefined at line 4211» y la misma línea
#: con otro número serían dos errores, y la agregación no agregaría nada.
_VOLATIL = re.compile(r"\b(?:0x)?[0-9a-f]{6,}\b|\b\d+\b", re.IGNORECASE)


def fingerprint(*, mensaje: str | None, ruta: str | None, origen: str | None) -> str:
    """Huella estable de un error, insensible a los números que cambian."""
    normalizado = _VOLATIL.sub("#", (mensaje or "").strip().lower())[:MAX_MENSAJE]
    crudo = f"{origen or ''}|{ruta or ''}|{normalizado}"
    return hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:32]


def registrar(
    *,
    mensaje: str | None,
    ruta: str | None,
    origen: str | None,
    build: str | None,
) -> None:
    """Suma una ocurrencia del error, o crea la fila si es la primera.

    Idempotente por huella: mil ocurrencias del mismo fallo son **una fila con
    `ocurrencias = 1000`**, no mil filas. Esa es la diferencia con el log que
    esto sustituye.
    """
    huella = fingerprint(mensaje=mensaje, ruta=ruta, origen=origen)
    ahora = now_utc_iso()
    with connect() as c:
        conocida = c.execute(
            "UPDATE client_errors SET ocurrencias = ocurrencias + 1, ultima_vez = %s, "
            "build = COALESCE(%s, build) WHERE fingerprint = %s",
            (ahora, build, huella),
        )
        if conocida.rowcount > 0:
            return
        total = c.execute(
            "SELECT COUNT(*) FROM client_errors WHERE (origen IS NOT DISTINCT FROM %s) = %s",
            (ORIGEN_API, origen == ORIGEN_API),
        ).fetchone()
        if total and int(total[0]) >= MAX_FILAS:
            log.warning("client_errors_tope_de_filas", tope=MAX_FILAS)
            return
        c.execute(
            "INSERT INTO client_errors "
            "(fingerprint, origen, ruta, mensaje, build, ocurrencias, primera_vez, ultima_vez) "
            "VALUES (%s, %s, %s, %s, %s, 1, %s, %s) "
            "ON CONFLICT (fingerprint) DO UPDATE SET "
            "  ocurrencias = client_errors.ocurrencias + 1, "
            "  ultima_vez = excluded.ultima_vez, "
            # El build se actualiza: interesa saber en cuál se vio por última
            # vez, que es la pregunta al decidir si un despliegue lo arregló.
            "  build = COALESCE(excluded.build, client_errors.build)",
            (huella, origen, ruta, (mensaje or "")[:MAX_MENSAJE] or None, build, ahora, ahora),
        )


def listar(*, limit: int = 100, fuente: Fuente | None = None) -> list[dict[str, Any]]:
    """Errores más recientes primero, para la vista de `/ops`."""
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT fingerprint, origen, ruta, mensaje, build, ocurrencias, "
                "       primera_vez, ultima_vez "
                "FROM client_errors WHERE (origen IS NOT DISTINCT FROM %s) = ANY(%s) "
                "ORDER BY ultima_vez DESC LIMIT %s",
                (ORIGEN_API, _ES_API[fuente], limit),
            )
        )


def activos_desde(
    *, desde: str, min_ocurrencias: int, fuente: Fuente, limit: int = 5
) -> tuple[int, list[dict[str, Any]]]:
    """Errores que siguen ocurriendo y ya se repitieron: lo que mira el healthcheck.

    «Activo» es que su última ocurrencia cae después de *desde*; «repetido», que
    acumula al menos *min_ocurrencias*. El contador es el de toda la vida de la
    fila —como mucho la retención, 30 días—, no el de la ventana: la tabla
    agrega por huella y no guarda cuándo ocurrió cada vez. Uno suelto no cuenta
    (una extensión del navegador, un corte de red de un visitante).

    Devuelve ``(total, los `limit` con más ocurrencias)``: el total para el
    aviso, los ejemplos para que el correo diga de qué error se trata.
    """
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT fingerprint, origen, ruta, mensaje, build, ocurrencias, "
                "       primera_vez, ultima_vez, COUNT(*) OVER () AS total "
                "FROM client_errors "
                "WHERE ultima_vez >= %s AND ocurrencias >= %s "
                "  AND (origen IS NOT DISTINCT FROM %s) = ANY(%s) "
                "ORDER BY ocurrencias DESC, ultima_vez DESC LIMIT %s",
                (desde, min_ocurrencias, ORIGEN_API, _ES_API[fuente], limit),
            )
        )
    total = int(filas[0]["total"]) if filas else 0
    for fila in filas:
        del fila["total"]
    return total, filas
