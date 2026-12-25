#!/usr/bin/env python3
"""Ratchet de ``user_key``: la lista de ficheros que la usan solo puede encoger.

D18 del plan de arquitectura 2026-09 v2, fase 1. La identidad interna de
TenderFlow se deriva hoy del correo (``shared.identity.user_key_from_email``),
así que cambiar de dirección pierde favoritos, reglas, vistas, descartes,
notificaciones y oportunidades. La fase 2 (T4) migra a ``user_id`` con columna
doble y lectura dual; hasta entonces lo que hay que impedir es que el problema
siga creciendo, que es exactamente lo que hace este script:

* Un fichero de la lista congelada puede seguir usando ``user_key``.
* Un fichero **nuevo** que la use falla el gate.
* Un fichero que deja de usarla se borra de la lista y esta encoge. Si sigue en
  la lista sin usarla, el script también falla: una whitelist que no se limpia
  acumula fósiles y miente sobre el tamaño real de la deuda (misma lección que
  ``_stale_whitelist_entries`` en ``scripts/gen_status.py``).

Qué se escanea y qué no
-----------------------

Solo código de producción. Quedan fuera:

* ``tests/`` — un test que verifica el comportamiento de ``user_key`` **tiene**
  que nombrarla; congelar los tests castigaría escribir cobertura sobre la
  deuda que se quiere retirar.
* ``db/alembic/versions/`` — las migraciones son append-only e históricas.
  Además T4 necesitará escribir migraciones que nombren la columna para
  poder eliminarla, y un gate que lo prohibiera bloquearía su propia solución.

Uso::

    python scripts/check_user_key_ratchet.py           # falla si hay ficheros nuevos
    python scripts/check_user_key_ratchet.py --list    # imprime los que la usan hoy
    python scripts/check_user_key_ratchet.py --count   # solo el número (make status)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

#: Símbolo que se persigue. Se busca como subcadena a propósito: ``user_key``,
#: ``_user_key``, ``user_key_from_email`` y ``export_by_user_key`` son la misma
#: deuda y todas empiezan por lo mismo.
_SIMBOLO = "user_key"

#: Directorios excluidos del escaneo (ver el docstring del módulo).
_EXCLUIDOS = ("tests/", "db/alembic/versions/")

#: Ficheros que *informan* sobre el ratchet en vez de usar `user_key`. Este
#: script y el generador de `docs/STATUS.md` nombran el símbolo para poder
#: contarlo: incluirlos sería contar el termómetro como parte de la fiebre.
_REPORTEROS = frozenset(
    {
        "scripts/gen_status.py",
        # Llega con #272. Su docstring nombra ``user_key`` para decir que
        # ninguna consulta del módulo la acepta —cuentas objetivo y etiquetas
        # son de organización, no de usuario—. Mencionar la deuda para negarla
        # no es tenerla, y congelarlo habría inflado el conteo de STATUS.md con
        # un fichero que no tiene nada que migrar.
        "db/repositories/cuentas.py",
        # El catálogo del MCP interno lista nombres reales de columna para decidir
        # su visibilidad (``user_key`` de ``audit_log``, ``notification_reads``…
        # figura en ``COLUMNAS_REVISADAS``). Nombrar la columna para clasificarla no es
        # usar la identidad: ninguna consulta del módulo la lee ni la acepta, y
        # congelarlo inflaría el conteo de STATUS.md con un fichero sin nada
        # que migrar.
        "mcp_server/catalogo.py",
        # El runner de `make gates` nombra este script para ejecutarlo
        # (``check_user_key_ratchet.py``): es el termómetro llamando al
        # termómetro, no una identidad que migrar.
        "scripts/run_gates.py",
    }
)

# ── RATCHET: ficheros de producción que todavía usan ``user_key`` ───────────
# Medido con este mismo script el 2026-09-06 sobre la cabeza del repo.
# Remedido el 2026-09-18 (ADR-030 fase 3): 69 → 63 entradas.
# Remedido el 2026-10-25 (ADR-030 fase 3, v162): 59 → 53 entradas.
# **Añadir líneas está prohibido.** Para quitar una: deja de usar ``user_key``
# en ese fichero y borra su entrada.
#
# Excepción anotada a mano el 2026-09-06, el único camino que este script admite
# (ver el docstring): ``db/events.py`` y ``services/contract_events.py`` entraron
# el mismo día desde S4, y su uso no es identidad nueva sino la lectura de
# ``watchlist_items.user_key`` —una columna que ya existe y que el despachador de
# eventos tiene que consultar para saber a quién notificar—. Sin ellas, el gate
# habría bloqueado el stream que las trae sin ofrecerle alternativa: la columna
# la retira T4, y estas dos entradas se van con ella. Se anotan aquí, y no se
# ocultan ampliando el escaneo, para que el conteo de ``docs/STATUS.md`` siga
# diciendo la verdad sobre el tamaño de la deuda.
#
# Segunda tanda de excepciones del 2026-09-07, por el mismo motivo y el mismo
# camino. Las destapó CI, no una revisión: el ratchet hizo exactamente su
# trabajo el primer día que corrió.
#
#   - ``scheduler/jobs/event_dispatch.py`` es el ÚNICO punto donde el
#     despachador traduce ``user_id`` a ``user_key``, y está centralizado ahí a
#     propósito: los eventos de ``pursuit.*`` viajan con ids de usuario, pero
#     ``user_notifications`` y ``pending_digests`` se indexan por ``user_key``.
#     La alternativa que pide D18 —usar el ``user_id`` del principal— no existe
#     hasta que T4 añada la columna a esas dos tablas. Tener la traducción en un
#     solo sitio es además lo que hará barato quitarla: T4 borra esta función,
#     no treinta llamadas repartidas.
#   - ``shared/events.py`` no usa ``user_key`` como identidad: lo nombra como
#     CAMPO del payload de ``watchlist_rule.matched``, un evento de webhook que
#     ya existía antes del catálogo. Renombrar esa clave sería un cambio
#     breaking del contrato publicado para quien tenga ese webhook suscrito, así
#     que se retira cuando se retire la columna, y no antes.
#
# Tercera tanda del 2026-09-07, al fusionar master: la trae #272 (plan de
# funcionalidades), que creció en paralelo a este gate y por tanto sin poder
# respetarlo. El criterio no es nuevo, es el de las dos tandas anteriores:
#
#   - ``db/repositories/novedades.py`` y ``services/novedades.py`` leen
#     ``watchlist_items.user_key`` para contestar «qué ha cambiado en lo que
#     sigo». Es la misma columna que consulta ``db/events.py`` y se retira con
#     ella en T4; hasta entonces no hay ``user_id`` por el que filtrar.
#   - ``services/cuentas.py`` traduce ``user_id`` a ``user_key`` en un único
#     punto —``_copiar_para_miembro``— porque ``create_rule`` y ``save_filter``
#     siguen tecleadas por ``user_key``. Cuando T4 les cambie la clave, la
#     traducción se va con ellas: es una línea, no treinta.
#
# La alternativa era rehacer código de producto ya fusionado para satisfacer un
# gate que se escribió después: eso no retira deuda, la muda de sitio y arriesga
# funcionalidad que ya está en master.
#
# Cuarta tanda del 2026-09-08, al fusionar el plan complementario. Las dos
# entradas son **el mismo caso**, y es el más benigno de todos los de esta lista:
# ninguna de las dos usa `user_key` como identidad. Las dos escriben
#
#     log_event(..., user_key=str(<el user_id del principal>))
#
# o sea que ya hacen exactamente lo que D18 pide —«usa el `user_id` del
# principal»— y lo que lleva el nombre viejo es el **parámetro de
# `db/audit.py::log_event`**, que está congelado desde la primera medición y
# cuyo renombrado es trabajo de T4, no de estos dos ficheros.
#
#   - ``api/routes/tecnologias_keywords.py`` (C5.6): tres llamadas de auditoría
#     al editar el diccionario.
#   - ``services/go_no_go_puntuacion.py`` (C6.4): una, al cambiar los pesos.
#
# El escaneo es por subcadena a propósito (ver arriba), así que no distingue
# «usa la identidad vieja» de «pasa la nueva a un parámetro con el nombre
# viejo». Anotarlo es más honesto que ampliar el escaneo para esconderlo: el
# día que `log_event` cambie de firma, estas dos salen solas.
#
# **Salieron el 2026-09-18** (ADR-030 fase 3, v135), y con ellas otras cuatro
# del mismo caso: `log_event` recibe ahora al autor como `actor` —`user_key`
# queda como alias deprecado para los llamadores que siguen en esta lista por
# otros motivos— y los seis ficheros que sólo nombraban el símbolo en ese
# parámetro (`admin_users`, `admin_solicitudes`, `feature_flags`,
# `tecnologias_keywords`, `empresas` y `go_no_go_puntuacion`) pasan `actor=`
# con el mismo valor de antes. Lo que se guarda en `audit_log` no cambia.
#
# `db/idempotency.py` **no** está en la lista: llegó con el mismo plan y su
# `scope()` recibía la identidad en un parámetro propio, así que ahí sí había
# algo que arreglar y se llama `actor`. Un fichero que se puede sacar de este
# ratchet se saca; solo se anota lo que no.
#
# ── Los tres de `follows` (T1, v130), añadidos el 2026-09-15 ────────────────
#
# Son la excepción que el propio encabezado contempla («si de verdad no hay
# alternativa»), y el motivo es que `follows` **es** la migración de identidad,
# no un consumidor más de la vieja:
#
#   - La tabla nace con `user_key` y `user_id` juntos porque su backfill sale de
#     tres tablas tecleadas por `user_key`, y porque su `UNIQUE (user_key,
#     target_type, target_id, kind)` es lo que impide duplicar un seguimiento
#     durante la ventana de escritura doble. Sin la columna no hay migración
#     que medir.
#   - El predicado de lectura es el dual de ADR-030 fase 2, el mismo que v129
#     puso en las otras once tablas: la fila es tuya por `user_id`, o por
#     `user_key` si el backfill no pudo resolver el id.
#   - `scripts/check_follows_paridad.py` compara por `user_key` porque es la
#     única clave que las cuatro tablas comparten hoy; ésa es justamente la
#     medición que ADR-031 §B exige antes de mover una lectura.
#
# Las tres salen de aquí con la fase 3 de ADR-030, que es cuando `user_key` se
# retira de verdad — no antes, y no fichero a fichero.
#
# ── Segunda tanda de la fase 3 (v162), 2026-10-25: 59 → 53 ─────────────────
#
# `user_notifications` pasa a teclearse por `(user_id, licitacion_id, type)` y
# `insert_user_notification` deja de escribir la clave cuando conoce el id. Con
# eso salen los productores que sólo la derivaban del correo para poder
# insertar (`services/pursuit_awards.py`) y los que la nombraban en un
# docstring que ya no era verdad (`db/repositories/pursuits.py`,
# `scheduler/jobs/watchlist_rules.py`, `services/analytics/quality.py`). Los
# dos restantes (`api/routes/webhooks.py`, `api/routes/feedback.py`) eran el
# caso de la cuarta tanda —`log_event(user_key=…)` con un actor que no era la
# clave— y pasan `actor=shared.identity.actor_del_principal(ctx)`, la
# convención única del autor en `audit_log` (ADR-030 §D).
#
# ── Primera tanda tras v181, 2026-11-14: 47 → 45 ───────────────────────────
#
# `db/saved_filters.py` solo recibe `user_id` y resuelve la mitad legacy del
# predicado con `clave_legada_de_usuario(user_id)` en la base, como
# `db/repositories/follows.py`. Salen sus dos llamadores que derivaban la clave
# para pasársela: `api/routes/saved_filters.py` y `services/cuentas.py`
# (copia de plantillas de vista). `db/saved_filters.py` sigue aquí porque su
# SQL nombra la columna, y `services/gdpr.py` y `api/routes/me.py` por sus
# otras tablas.
#
# ── Segunda tanda tras v181, 2026-11-16: 45 → 40 ──────────────────────────
#
# Sin migración: `user_profiles` y `radar_dismissals` tienen PK por `user_id`
# desde v135, así que sus lecturas van solo por id; las marcas de lectura y la
# bandeja de `notification_reads`/`user_notifications` y los favoritos que lee
# el diff de novedades resuelven la mitad legacy con `clave_legada_de_usuario`.
# Salen los llamadores que solo pasaban la clave: `api/routes/notifications.py`,
# `api/routes/analytics.py`, `services/analytics/scoring.py`,
# `services/novedades.py` y `db/repositories/agenda.py` (descartes por id).
# `db/notifications.py`, `db/radar_dismissals.py`, `db/repositories/novedades.py`
# y `db/repositories/user_profiles.py` siguen: su SQL nombra la columna (el
# borrado GDPR por clave, la escritura doble para la paridad de `follows`, el
# campo `user_key` de `GET /me/profile`).
#
# ── Tercera tanda tras v181, 2026-11-18: 40 → 36 ──────────────────────────
#
# Sin migración: la caché `user_scoped` y el tope de gasto LLM por sujeto se
# teclean por el `user_id` del principal (`shared.identity.sujeto_del_principal`).
# Los dos viven en memoria o Redis y se rehacen solos: tras el despliegue las
# entradas viejas caducan por TTL y el contador diario de cada usuario empieza
# de cero ese día. Salen `shared/cache.py`, `llm/budget.py`, `api/routes/ask.py`
# y `api/routes/licitaciones/pliegos.py`. `api/routes/radar.py`, `api/routes/me.py`,
# `api/routes/pursuits.py` y `services/pursuits.py` ya invalidan por id, pero
# siguen: `radar_dismissals.add` aún escribe la clave, y el ámbito de
# idempotencia del descarte y la auditoría (`log_event(user_key=…)`) la usan.
#
# ── Cuarta tanda tras v181, 2026-11-23: 36 → 33 ───────────────────────────
#
# Sin migración. `radar_dismissals.add` ya no recibe la clave: la columna la
# llena la base con `clave_legada_de_usuario(user_id)`, el mismo valor que el
# principal traía, y el ámbito de idempotencia del descarte va por id (un
# reintento en vuelo durante el despliegue repite un upsert idempotente). La
# auditoría de aplicar pesos pasa `user_id=` a `log_event`, que escribe el id
# en texto (ADR-030 §D). Salen `api/routes/radar.py`, `api/routes/pursuits.py`
# y `services/pursuits.py`.
#
# ── Quinta tanda tras v181, 2026-11-23: 33 → 30 ───────────────────────────
#
# El principal deja de llevar `user_key` (`shared.identity.Principal`): su
# único lector era `api/routes/me.py`, que la deriva ahora del correo y el id
# del principal para lo que el RGPD y el borrado del perfil aún alcanzan por
# clave. Que el principal no la ofrezca impide que una ruta nueva la use como
# identidad. Salen `api/routes/auth/comun.py` y `api/routes/dual_auth.py`.
# Sale también `services/deadline_reminders.py`: su rama `k:{user_key}` era
# para aplazamientos del Radar sin `user_id`, que la PK de v135 hace imposibles.
#
# ── Sexta tanda tras v181, 2026-11-23: 30 → 29 ────────────────────────────
#
# `db.events.seguidores_de_licitaciones` devuelve `(organization_id, user_id)` y
# resuelve en SQL el favorito legado sin id (`clave_legada_de_usuario`, el
# patrón de `usuarios_con_favoritos`). Con eso `services/contract_events.py`
# emite seguidores solo por id, que es lo que el despachador ya aceptaba de
# los productores nuevos, y sale. Un favorito cuya clave no es de nadie deja de
# avisar: su alerta solo se podía leer por esa clave, que la bandeja (por id)
# ya no acepta. Medido el 2026-11-23: 0 de 4 favoritos en producción sin id.
CONGELADOS: frozenset[str] = frozenset(
    {
        "db/repositories/follows.py",
        "scripts/check_follows_paridad.py",
        "api/routes/me.py",
        "api/routes/watchlist_rules.py",
        "db/audit.py",
        "db/events.py",
        "db/notifications.py",
        "db/radar_dismissals.py",
        "db/repositories/audit.py",
        "db/repositories/novedades.py",
        "db/repositories/organizations.py",
        "db/repositories/user_profiles.py",
        "db/repositories/watchlist.py",
        "db/repositories/watchlist_rules.py",
        "db/saved_filters.py",
        "db/watchlist.py",
        "db/watchlist_empresas.py",
        "scheduler/jobs/event_dispatch.py",
        "scheduler/watchlist_alerts.py",
        "scheduler/watchlist_rules_alerts.py",
        "services/email_digest.py",
        "services/gdpr.py",
        "services/watchlist.py",
        "services/watchlist_rules.py",
        "shared/dto/watchlist.py",
        "shared/events.py",
        "shared/identity.py",
        "shared/user_key.py",
    }
)


def _ficheros_con_user_key() -> list[str]:
    """Ficheros ``.py`` del repo que nombran ``user_key``, sin los excluidos.

    Se pregunta a git (y no a un ``Path.rglob``) por la misma razón que el resto
    de gates del repo: lo ignorado - ``.venv``, artefactos, caches - no es código
    del proyecto y no debe contar, mientras que ``--others --exclude-standard``
    sí incluye ficheros nuevos aún sin ``git add``.
    """
    git = shutil.which("git")
    if git is None:  # pragma: no cover - CI y pre-commit siempre lo tienen
        raise RuntimeError("Este gate necesita git en el PATH para enumerar el repo.")
    # argv fijo, sin shell y sin ninguna entrada del usuario. `--others
    # --exclude-standard` suma los ficheros nuevos aún sin `git add`: un módulo
    # recién creado tiene que pasar el gate antes de su primer commit, no después.
    salida = subprocess.run(
        [git, "ls-files", "--cached", "--others", "--exclude-standard", "--", "*.py"],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    encontrados: list[str] = []
    propio = Path(__file__).resolve().relative_to(_ROOT).as_posix()
    for linea in salida.splitlines():
        ruta = linea.strip()
        if not ruta or ruta.startswith(_EXCLUIDOS) or ruta == propio or ruta in _REPORTEROS:
            continue
        try:
            texto = (_ROOT / ruta).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if _SIMBOLO in texto:
            encontrados.append(ruta)
    return sorted(set(encontrados))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="imprime los ficheros actuales")
    parser.add_argument("--count", action="store_true", help="imprime solo el conteo")
    args = parser.parse_args(argv)

    actuales = _ficheros_con_user_key()

    if args.count:
        print(len(actuales))
        return 0
    if args.list:
        print("\n".join(actuales))
        return 0

    nuevos = sorted(set(actuales) - CONGELADOS)
    fosiles = sorted(CONGELADOS - set(actuales))

    if nuevos:
        print(
            f"{len(nuevos)} fichero(s) NUEVO(s) usan `user_key` (D18 lo prohíbe en código nuevo):",
            file=sys.stderr,
        )
        for ruta in nuevos:
            print(f"  - {ruta}", file=sys.stderr)
        print(
            "\nLa identidad interna se está migrando a `user_id` (D18/T4). Usa el "
            "`user_id` del principal; si de verdad no hay alternativa, la excepción "
            "se discute en el PR y se anota aquí a mano.",
            file=sys.stderr,
        )
    if fosiles:
        print(
            f"\n{len(fosiles)} entrada(s) de la lista ya no usan `user_key`: "
            "bórralas de CONGELADOS, el ratchet solo puede encoger.",
            file=sys.stderr,
        )
        for ruta in fosiles:
            print(f"  - {ruta}", file=sys.stderr)

    if nuevos or fosiles:
        return 1

    print(f"Ratchet user_key OK: {len(actuales)} ficheros de producción, ninguno nuevo.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
