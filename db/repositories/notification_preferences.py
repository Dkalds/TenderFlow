"""Preferencias de notificación por usuario, tipo y canal (C2.7).

Ninguna tabla ni servicio las modelaba (hecho 13 del plan complementario), y el
despachador de eventos de v2 S4.6 las necesita. Sin un sitio único, cada canal
acabaría inventando el suyo — que es como se llega a tener el mismo ajuste en
tres pantallas con tres valores distintos.

El esquema lo crea ``v118``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from shared.events import CATALOGO, GRUPOS_AJUSTES, EspecificacionEvento

#: Vocabulario cerrado, espejo del `CHECK` de `v118`.
FRECUENCIAS = ("immediate", "daily", "off")
CANALES = ("email", "in_app", "webhook")

#: Qué se hace cuando el usuario no ha dicho nada.
#:
#: **`immediate` para in-app y `daily` para email**, y no `off`: apagar por
#: omisión es la clase de decisión que hace que nadie se entere de nada y nadie
#: sepa por qué. Un usuario que no quiere correos lo dice; uno que nunca entró
#: en Ajustes no está pidiendo silencio.
#:
#: `webhook` también: el webhook es una suscripción de la organización (tabla
#: `webhooks`, sin `user_id`) y sale mientras no lo apaguen **todos** los
#: destinatarios del aviso (`scheduler.jobs.event_dispatch._canal_webhook`).
#: Hasta 2026-12 aquí ponía `off`, y Ajustes enseñaba «No avisar» en un canal
#: que sí entregaba.
DEFECTOS: dict[str, str] = {
    "in_app": "immediate",
    "email": "daily",
    "webhook": "immediate",
}


@dataclass(frozen=True)
class CanalDeAviso:
    """Un canal por el que sale un aviso, con lo que se puede elegir en él."""

    canal: str
    #: Solo las que cambian algo: la campana y el webhook no tienen resumen, así
    #: que ofrecer `daily` ahí sería un control sin efecto.
    frecuencias: tuple[str, ...]
    defecto: str


@dataclass(frozen=True)
class AvisoConfigurable:
    """Un aviso que Ajustes deja configurar, y los canales que de verdad tiene."""

    tipo: str
    etiqueta: str
    grupo: str
    canales: tuple[CanalDeAviso, ...]


#: El opt-out del informe semanal (T6). No es un evento de dominio: lo programa
#: la organización (día, hora, destinatarios) y decir «a mí no» es de cada
#: persona. Lo lee `scheduler.jobs.informes_programados`, y solo sale por correo.
INFORME_SEMANAL = "informe_semanal"

#: El opt-out del correo agrupado de empresas vigiladas. Tampoco es un evento:
#: cada cuánto sale es de cada empresa vigilada, y aquí se apaga entero. Lo lee
#: `scheduler.competitor_alerts`.
EMPRESAS_VIGILADAS = "empresas_vigiladas"

_ENCENDIDO_APAGADO = ("immediate", "off")


def _canales_de(spec: EspecificacionEvento) -> tuple[CanalDeAviso, ...]:
    canales: list[CanalDeAviso] = []
    if "in_app" in spec.canales:
        canales.append(CanalDeAviso("in_app", _ENCENDIDO_APAGADO, DEFECTOS["in_app"]))
    if "digest" in spec.canales:
        canales.append(CanalDeAviso("email", FRECUENCIAS, spec.email_por_defecto))
    if spec.webhook_en_ajustes:
        canales.append(CanalDeAviso("webhook", _ENCENDIDO_APAGADO, DEFECTOS["webhook"]))
    return tuple(canales)


#: Los avisos sobre los que se puede expresar una preferencia, **derivados del
#: catálogo de eventos** (ADR-027): los que llevan `clave_ajustes`, con los
#: canales por los que salen. Escrita a mano, la lista ofrecía avisos que nadie
#: lee y callaba once que sí llegan. Lo que avisa una regla de seguimiento no
#: está: su frecuencia es de cada regla, en Mi Watchlist.
AVISOS: tuple[AvisoConfigurable, ...] = tuple(
    sorted(
        (
            *(
                AvisoConfigurable(
                    spec.clave_ajustes, spec.etiqueta_ajustes, spec.grupo_ajustes, _canales_de(spec)
                )
                for spec in CATALOGO.values()
                if spec.clave_ajustes is not None
            ),
            AvisoConfigurable(
                EMPRESAS_VIGILADAS,
                "Novedades de las empresas que vigilas",
                "Cuentas y competidores",
                (CanalDeAviso("email", ("daily", "off"), DEFECTOS["email"]),),
            ),
            AvisoConfigurable(
                INFORME_SEMANAL,
                "Informe semanal de oportunidades",
                GRUPOS_AJUSTES[-1],
                (CanalDeAviso("email", ("daily", "off"), DEFECTOS["email"]),),
            ),
        ),
        key=lambda aviso: GRUPOS_AJUSTES.index(aviso.grupo),
    )
)

#: `(tipo, etiqueta)` de cada aviso.
TIPOS: tuple[tuple[str, str], ...] = tuple((a.tipo, a.etiqueta) for a in AVISOS)

_DEFECTO_DE_AVISO = {(a.tipo, c.canal): c.defecto for a in AVISOS for c in a.canales}


def frecuencia_por_defecto(canal: str, tipo: str | None = None) -> str:
    """Frecuencia cuando no hay fila: la del aviso o, sin él, la del canal."""
    return _DEFECTO_DE_AVISO.get((tipo or "", canal)) or DEFECTOS.get(canal, "off")


def listar(user_id: int, *, organization_id: int | None = None) -> list[dict[str, Any]]:
    """Preferencias explícitas del usuario.

    Devuelve **solo las que existen**: las que faltan valen su defecto
    (:data:`AVISOS`), y rellenarlas confundiría «lo eligió» con «no dijo nada».
    """
    condiciones = ["user_id = %s"]
    params: list[object] = [user_id]
    if organization_id is not None:
        # Las globales (organization_id NULL) también aplican en esa
        # organización: son el ajuste "en todas partes" del usuario.
        condiciones.append("(organization_id = %s OR organization_id IS NULL)")
        params.append(organization_id)
    with connect_read() as c:
        return rows_to_dicts(
            c.execute(
                "SELECT user_id, organization_id, tipo, canal, frecuencia, updated_at "
                "FROM notification_preferences WHERE " + " AND ".join(condiciones) + " "
                "ORDER BY tipo, canal",
                params,
            )
        )


def resolver_explicita(
    user_id: int, *, tipo: str, canal: str, organization_id: int | None = None
) -> str | None:
    """Frecuencia que el usuario **fijó** para `(tipo, canal)`, o `None` si no hay fila.

    Precedencia: la preferencia **de esa organización** gana sobre la global.
    A diferencia de :func:`resolver`, no rellena con el defecto: lo necesita
    quien tiene que distinguir «lo apagó» de «nunca dijo nada», como el canal
    `webhook` del despachador, donde solo cuenta lo que cada persona fijó.
    """
    with connect_read() as c:
        fila = c.execute(
            "SELECT frecuencia FROM notification_preferences "
            "WHERE user_id = %s AND tipo = %s AND canal = %s "
            "  AND (organization_id = %s OR organization_id IS NULL) "
            # `NULLS LAST`: la fila con organización concreta gana.
            "ORDER BY organization_id NULLS LAST LIMIT 1",
            (user_id, tipo, canal, organization_id),
        ).fetchone()
    if fila and fila[0]:
        return str(fila[0])
    return None


def resolver(user_id: int, *, tipo: str, canal: str, organization_id: int | None = None) -> str:
    """Frecuencia efectiva para un `(usuario, tipo, canal)`.

    Precedencia: la preferencia **de esa organización** gana sobre la global, y
    la global sobre el defecto. Alguien que quiere el digest diario de su
    consultora y nada de su cooperativa necesita justamente eso.
    """
    explicita = resolver_explicita(user_id, tipo=tipo, canal=canal, organization_id=organization_id)
    return explicita if explicita is not None else frecuencia_por_defecto(canal, tipo)


_SQL_GUARDAR = (
    "INSERT INTO notification_preferences "
    "(user_id, organization_id, tipo, canal, frecuencia, created_at, updated_at) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (user_id, COALESCE(organization_id, 0), tipo, canal) DO UPDATE SET "
    "  frecuencia = excluded.frecuencia, updated_at = excluded.updated_at"
)


def _validar(canal: str, frecuencia: str) -> None:
    if frecuencia not in FRECUENCIAS:
        raise ValueError(f"frecuencia inválida: {frecuencia!r} (válidas: {FRECUENCIAS})")
    if canal not in CANALES:
        raise ValueError(f"canal inválido: {canal!r} (válidos: {CANALES})")


def guardar_varias(user_id: int, preferencias: Sequence[tuple[str, str, str, int | None]]) -> None:
    """Fija varias preferencias ``(tipo, canal, frecuencia, organization_id)`` de golpe.

    Idempotente por `(usuario, org, tipo, canal)`. Todas o ninguna: se validan antes de escribir y van en una transacción. El
    `PUT` de Ajustes las guardaba de una en una —hasta 24 transacciones— y una
    inválida a mitad dejaba guardadas las anteriores.
    """
    for _tipo, canal, frecuencia, _org in preferencias:
        _validar(canal, frecuencia)
    if not preferencias:
        return
    ahora = now_utc_iso()
    with connect() as c:
        c.executemany(
            _SQL_GUARDAR,
            [
                (user_id, org, tipo, canal, frecuencia, ahora, ahora)
                for tipo, canal, frecuencia, org in preferencias
            ],
        )


def apagar_canal(user_id: int, *, tipo: str, canal: str) -> int:
    """Apaga ``(tipo, canal)`` para el usuario **en todas sus organizaciones**.

    Es lo que ejecuta el enlace de baja de un correo, y tiene que ser «todas»
    por cómo funciona :func:`resolver`: la preferencia de una organización
    concreta gana sobre la global. Escribir sólo la global —que es lo que hacía
    la primera versión de la baja por tipo— dejaba sin efecto el enlace para
    quien alguna vez hubiera guardado su preferencia desde una organización:
    la fila con `organization_id` seguía diciendo `daily` y el correo seguía
    llegando. Un enlace de baja que no da de baja es peor que no tenerlo.

    Escribe además la fila global, para que el defecto del canal tampoco lo
    reactive, y devuelve cuántas filas quedaron apagadas.
    """
    if canal not in CANALES:
        raise ValueError(f"canal inválido: {canal!r} (válidos: {CANALES})")
    ahora = now_utc_iso()
    with connect() as c:
        c.execute(
            "UPDATE notification_preferences SET frecuencia = 'off', updated_at = %s "
            "WHERE user_id = %s AND tipo = %s AND canal = %s AND frecuencia <> 'off'",
            (ahora, user_id, tipo, canal),
        )
        c.execute(
            "INSERT INTO notification_preferences "
            "(user_id, organization_id, tipo, canal, frecuencia, created_at, updated_at) "
            "VALUES (%s, NULL, %s, %s, 'off', %s, %s) "
            "ON CONFLICT (user_id, COALESCE(organization_id, 0), tipo, canal) DO UPDATE SET "
            "  frecuencia = 'off', updated_at = excluded.updated_at",
            (user_id, tipo, canal, ahora, ahora),
        )
        fila = c.execute(
            "SELECT COUNT(*) FROM notification_preferences "
            "WHERE user_id = %s AND tipo = %s AND canal = %s AND frecuencia = 'off'",
            (user_id, tipo, canal),
        ).fetchone()
    return int(fila[0]) if fila else 0


def borrar_de_usuario(user_id: int) -> int:
    """Borra las preferencias del usuario. Lo llama el borrado GDPR."""
    with connect() as c:
        cur = c.execute("DELETE FROM notification_preferences WHERE user_id = %s", (user_id,))
        return int(getattr(cur, "rowcount", 0) or 0)
