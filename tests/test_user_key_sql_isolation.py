"""Test de arquitectura: aisla queries contra tablas user-scoped por ``user_key``.

Contexto (auditoría de multi-tenencia, AGENTS.md invariante §3.4/§3.10): el
aislamiento entre usuarios de esta app depende ENTERAMENTE de que cada query
que toca una tabla de usuario incluya ``WHERE user_key = %s`` (o un predicado
equivalente). RLS en Postgres (``db/alembic/versions/v52_rls_lockdown.py``)
cierra el acceso público vía PostgREST/Data API de Supabase, pero el rol de
runtime tiene la política ``tenderflow_app_full_access`` -- ``USING (true)
WITH CHECK (true)`` (ver ``scripts/setup_pg_roles.sql``, sección 3): full
access, sin aislamiento por fila entre tenants. Antes de este archivo, nada
verificaba automáticamente que cada query nueva respete la disciplina de
``user_key``.

Tablas user-scoped (confirmadas con
``grep -rn 'sa.Column("user_key"' db/alembic/versions/*.py`` -- 10 columnas,
no ~9 como sugería la investigación previa -- y lectura completa de
``v51_pg_legacy_tables_backfill.py`` / ``v55_pg_v27_v49_tables_backfill.py``
para confirmar a qué ``CREATE TABLE`` pertenece cada una):

    v51_pg_legacy_tables_backfill.py:
        audit_log            (línea 57)
        notification_reads   (línea 152)
        pending_digests      (línea 163)
        saved_filters        (línea 191)
        watchlist_cpv        (línea 203)
    v55_pg_v27_v49_tables_backfill.py:
        watchlist_empresas   (línea 193)
        watchlist_rules      (línea 338)
        watchlist_items      (línea 363)
        user_notifications   (línea 390)
        user_profiles        (línea 406, user_key es la PK, no solo columna)

Alcance de ESTE test (según el encargo original): escanea literales SQL en
``db/*.py`` y ``db/repositories/*.py`` (ADR-022: "todo el SQL vive en db/").

IMPORTANTE -- gap de cobertura descubierto durante la auditoría: de las 10
tablas de arriba, DOS (``watchlist_rules``, ``user_notifications``) no tienen
NINGÚN literal SQL dentro de ``db/*.py`` ni ``db/repositories/*.py``: su CRUD
completo vive en ``services/watchlist_rules.py``, ``services/notifications.py``,
``scheduler/watchlist_rules_alerts.py`` y ``api/routes/watchlist_rules.py`` --
los 4 archivos que el ratchet TID251 (``pyproject.toml``) tiene grandfathered
como excepción a ADR-022. Escaneando solo ``db/`` este test sería VACUAMENTE
verde para esas 2 tablas (nada que escanear = "0 violaciones", pero NO
"protegido"). Por eso hay un SEGUNDO test en este archivo
(``test_grandfathered_non_db_sql_scopes_by_user_key``) que extiende el
escaneo a esos 4 archivos -- una decisión deliberada más allá de la
instrucción literal ("escanea db/"), documentada aquí para que sea visible y
fácil de revertir si se prefiere restringir el alcance solo a ``db/``.

Heurística (mismo espíritu que el ratchet TID251 / scripts/check_openapi_
contract.py: parseo estructural best-effort con AST + regex sobre literales
de código fuente, NO un parser SQL completo):

  1. Para cada función/método definido en los archivos escaneados, se
     recolectan sus literales de cadena PROPIOS (``ast.Constant`` de tipo
     ``str``, incluyendo trozos de f-strings) -- sin bajar a funciones
     anidadas, que se escanean por separado con su propio qualname. Esto
     evita que una asignación Python como ``user_key = _user_key(ctx)``
     (que no es un literal de cadena) se confunda con un predicado SQL.
  1-bis. A esos literales propios se SUMAN las constantes de cadena que la
     función referencia por nombre (``_FRAGMENTO``, ``self._FRAGMENTO``) y
     que están definidas en el módulo o en la clase que la contiene.
     Sin esto el escáner era ciego a una refactorización legítima y
     frecuente: factorizar a un atributo de clase el ``WHERE`` que comparten
     dos métodos. Pasó en 2026-09 con
     ``WatchlistRepository._ITEMS_SCOPE_WHERE``: ``list_items`` y
     ``calendar_items`` seguían emitiendo ``wi.user_key = %s`` en el SQL que
     ejecutan --se comprobó concatenando el fragmento-- pero el predicado ya
     no estaba en el cuerpo de la función y el test las denunció. La salida
     fácil habría sido meterlas en la allowlist; sería la peor, porque una
     allowlist con entradas falsas deja de avisar el día que esa query pierda
     su predicado DE VERDAD. Se arregla la vista del escáner, no la lista de
     excepciones.
  2. Si esos literales contienen una referencia ``FROM``/``JOIN``/``UPDATE``/
     ``DELETE FROM`` a una tabla user-scoped, se considera que la función
     ejecuta un SELECT/UPDATE/DELETE contra esa tabla.
  3. Si esos MISMOS literales no contienen un predicado ``user_key = ...`` en
     ningún punto (cubre también WHERE dinámicos construidos con listas de
     cláusulas, cuyo fragmento ``"user_key = %s"`` vive en un
     ``clauses.append(...)`` separado del SELECT), se marca como violación.
  4. INSERTs no se verifican (el encargo original solo pide SELECT/UPDATE/
     DELETE) -- un INSERT que grabe mal su ``user_key`` es un bug distinto
     (de integridad de datos, no de falta de predicado de aislamiento).

Limitaciones conocidas (no es un parser SQL real -- igual que TID251/
check_openapi_contract.py no lo son):
  - Granularidad de función: si una función tuviera dos statements contra la
    misma tabla, uno con predicado y otro sin él, este test no los
    distingue (ninguna función auditada hoy hace esto).
  - No sigue nombres de tabla pasados como variable entre funciones. P. ej.
    ``db/repositories/base.py::count_where`` recibe el nombre de tabla como
    parámetro de runtime; hoy su único call site
    (``db/repositories/adjudicaciones.py``) pasa ``"adjudicaciones"``, que no
    es user-scoped, así que no hay corte real -- pero un futuro call site
    con una tabla de ``_TARGET_TABLES`` no sería detectado por este test.
  - Un ``user_key`` OPCIONAL en un WHERE dinámico cuenta como predicado:
    este test solo verifica que la query TENGA la capacidad de filtrar por
    user_key, no que todo caller la use siempre -- eso es responsabilidad de
    la capa de autorización de esa ruta, fuera del alcance de un test
    estático sobre ``db/``.
  - La resolución de constantes (1-bis) es de UN nivel y por nombre, no un
    análisis de alcance real: una constante definida a partir de otra no se
    despliega, y dos clases del mismo archivo con un atributo homónimo no se
    distinguen entre sí (sí se distingue clase de módulo: lo de la clase
    tiene prioridad). Es el mismo compromiso best-effort que el resto del
    archivo; el coste de equivocarse aquí es un falso positivo o un falso
    negativo puntual, no un cambio de la disciplina que se exige.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]

# ── Tablas user-scoped confirmadas (ver docstring del módulo) ───────────────
_TARGET_TABLES: tuple[str, ...] = (
    "audit_log",
    "notification_reads",
    "pending_digests",
    "saved_filters",
    "watchlist_cpv",
    "watchlist_empresas",
    "watchlist_rules",
    "watchlist_items",
    "user_notifications",
    "user_profiles",
)

_USER_KEY_PREDICATE = re.compile(r"user_key\s*=", re.IGNORECASE)


def _table_patterns(table: str) -> list[re.Pattern[str]]:
    escaped = re.escape(table)
    return [
        re.compile(rf'\b(?:FROM|JOIN)\s+"?{escaped}"?\b', re.IGNORECASE),
        re.compile(rf'\bUPDATE\s+"?{escaped}"?\b', re.IGNORECASE),
        re.compile(rf'\bDELETE\s+FROM\s+"?{escaped}"%s\b', re.IGNORECASE),
    ]


_TABLE_PATTERNS: dict[str, list[re.Pattern[str]]] = {t: _table_patterns(t) for t in _TARGET_TABLES}


def _own_string_constants(node: ast.AST) -> list[str]:
    """Literales de cadena del cuerpo de ``node``, SIN bajar a funciones
    anidadas (esas se recolectan aparte, como su propio qualname)."""
    out: list[str] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            out.append(child.value)
        out.extend(_own_string_constants(child))
    return out


def _own_referenced_names(node: ast.AST) -> set[str]:
    """Nombres referenciados en el cuerpo de ``node`` -- tanto ``FRAGMENTO``
    como ``self.FRAGMENTO`` o ``Clase.FRAGMENTO`` --, SIN bajar a funciones
    anidadas (mismo criterio que :func:`_own_string_constants`)."""
    out: set[str] = set()
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        if isinstance(child, ast.Name):
            out.add(child.id)
        elif isinstance(child, ast.Attribute):
            out.add(child.attr)
        out |= _own_referenced_names(child)
    return out


def _string_value(node: ast.expr) -> str | None:
    """Valor de un literal de cadena, plegando la concatenación con ``+``.

    La concatenación implícita (``"a" "b"``) ya la funde el parser en un solo
    ``ast.Constant``; la explícita llega como ``BinOp`` y hay que plegarla
    aquí -- es la forma en la que este repo escribe los fragmentos SQL largos.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        izquierda = _string_value(node.left)
        derecha = _string_value(node.right)
        if izquierda is not None and derecha is not None:
            return izquierda + derecha
    if isinstance(node, ast.JoinedStr):
        # Un f-string que compone fragmentos (``_DEMANDA_SQL``): cuentan sus
        # trozos literales; lo interpolado no se despliega (un solo nivel).
        return "".join(_string_value(trozo) or "" for trozo in node.values)
    return None


def _string_constants_defined_in(body: list[ast.stmt]) -> dict[str, str]:
    """Constantes de cadena asignadas en ``body`` (cuerpo de módulo o clase),
    indexadas por nombre."""
    out: dict[str, str] = {}
    for stmt in body:
        targets: list[ast.expr]
        if isinstance(stmt, ast.Assign):
            targets = list(stmt.targets)
            value: ast.expr | None = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets = [stmt.target]
            value = stmt.value
        else:
            continue
        if value is None:
            continue
        text = _string_value(value)
        if text is None:
            continue
        for target in targets:
            if isinstance(target, ast.Name):
                out[target.id] = text
    return out


def _iter_functions(
    node: ast.AST, prefix: str = "", consts: dict[str, str] | None = None
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef, dict[str, str]]]:
    """Recorre módulo/clases y produce ``(qualname, nodo, constantes)`` de cada
    función o método, incluyendo funciones anidadas (con su qualname punteado).

    ``constantes`` son las de cadena visibles desde esa función: las del módulo,
    tapadas por las de la clase que la contiene si comparten nombre.
    """
    scope = dict(consts or {})
    body = getattr(node, "body", None)
    if isinstance(body, list):
        scope.update(_string_constants_defined_in(body))
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            yield from _iter_functions(child, prefix=f"{prefix}{child.name}.", consts=scope)
        elif isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef):
            qualname = f"{prefix}{child.name}"
            yield qualname, child, scope
            yield from _iter_functions(child, prefix=f"{qualname}.", consts=scope)


def _scan_file(path: Path) -> set[str]:
    """Identificadores ``ruta::qualname`` de funciones con un SELECT/UPDATE/
    DELETE contra una tabla user-scoped sin predicado ``user_key``."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    rel = path.relative_to(_REPO_ROOT).as_posix()

    violations: set[str] = set()
    for qualname, func_node, consts in _iter_functions(tree):
        literales = _own_string_constants(func_node)
        # Constantes que la función referencia por nombre: el fragmento SQL
        # factorizado a atributo de clase cuenta como texto propio (ver 1-bis).
        literales += [
            consts[name] for name in sorted(_own_referenced_names(func_node)) if name in consts
        ]
        pool = "\n".join(literales)
        if not pool:
            continue
        touches_target_table = any(
            any(pattern.search(pool) for pattern in patterns)
            for patterns in _TABLE_PATTERNS.values()
        )
        if not touches_target_table:
            continue
        if _USER_KEY_PREDICATE.search(pool):
            continue
        violations.add(f"{rel}::{qualname}")
    return violations


def _scan_files(paths: list[Path]) -> set[str]:
    found: set[str] = set()
    for path in paths:
        found |= _scan_file(path)
    return found


def _db_layer_files() -> list[Path]:
    db_dir = _REPO_ROOT / "db"
    # `rglob` en repositorios: un repositorio partido en paquete sigue escaneado,
    # también su `__init__.py` (el de `licitaciones/` lleva consultas).
    files = sorted(db_dir.glob("*.py")) + sorted((db_dir / "repositories").rglob("*.py"))
    return [f for f in files if f.name != "__init__.py" or f.parent.parent.name == "repositories"]


# ── Allowlist: SOLO puede encoger (mismo espíritu que el ratchet TID251 /
# scripts/check_openapi_contract.py). Se divide en dos grupos con semántica
# distinta -- ver el test de abajo, que verifica AMBAS direcciones (nuevas
# violaciones sin listar Y entradas obsoletas que ya no corresponden a nada).
#
#   _LEGITIMATE_SWEEPS: queries que POR DISEÑO operan sobre todos los
#   usuarios (jobs de scheduler, integridad del hash chain de auditoría).
#   Se espera que permanezcan aquí indefinidamente -- no son errores.
#
#   _KNOWN_GAPS_PENDING_FIX: violaciones REALES encontradas durante esta
#   auditoría que NO son barridos legítimos por diseño -- son huecos de
#   aislamiento en la capa SQL que deberían corregirse añadiendo
#   ``AND user_key = ?`` a la query (cambio de runtime code, fuera del
#   alcance de este frente, que es aditivo-solo sobre tests/ -- ver informe
#   final). Se documentan aquí, con su razón, para que el ratchet no bloquee
#   la introducción de este test; se espera que este grupo se vacíe con el
#   tiempo a medida que se corrijan.
_LEGITIMATE_SWEEPS: frozenset[str] = frozenset(
    {
        # `load_pending_digests` estuvo aquí hasta 2026-09-02: sigue siendo un
        # barrido global (agrupa los digests pendientes de TODOS los usuarios
        # antes de enviarlos), pero ya no dispara la heurística porque su JOIN
        # correlaciona la regla con el `user_key` del propio digest. Esa
        # correlación no es cosmética: `pending_digests.entry_id` apunta a dos
        # tablas distintas (`watchlist_rules` y el legado `watchlist_cpv`) sin
        # discriminador, y unirla sólo por `id` mezclaba los criterios de un
        # usuario en el correo de otro.
        # Marca como enviados unos ids que vinieron del barrido global de
        # arriba -- nunca de input de usuario final.
        "db/repositories/watchlist.py::WatchlistRepository.mark_digests_sent",
        # Actualiza el timestamp de una entrada tras el barrido global del
        # scheduler (scheduler/watchlist_alerts.py, corre tras cada pipeline);
        # no tiene ningún caller vía api/routes/*.py.
        "db/watchlist.py::update_last_notified",
        # Barrido global de watchlist de empresas con email configurado, para
        # el job scheduler/competitor_alerts.py.
        "db/watchlist_empresas.py::list_all",
        # Mismo patrón que db/watchlist.py::update_last_notified, para el job
        # de alertas de competidores (scheduler/competitor_alerts.py).
        "db/watchlist_empresas.py::update_last_notified",
        # Barrido global de NIF canónicos vigilados por CUALQUIER usuario:
        # scraper/connectors/watched_company_awards.py necesita saber qué
        # empresas buscar en la fuente PLACSP durante la ingesta, no los
        # favoritos de un usuario concreto. Sin caller vía api/routes/*.py.
        "db/repositories/watched_companies.py::WatchedCompanyRepository.list_canonical_nifs",
        # Priorización por demanda real de los lotes nocturnos de pliegos
        # (scheduler/jobs/documentos_embeddings.py). Miran `watchlist_items` y
        # `pursuits` de TODOS los usuarios a propósito: la pregunta que
        # responden es «¿este expediente le importa a alguien?», no «¿a quién?».
        # Acotarlas a un user_key no tendría sentido -- el job no corre en
        # nombre de nadie -- y el resultado es un orden, no un dato que se
        # devuelva a un usuario.
        "db/repositories/documentos.py::DocumentosRepository.list_pendientes",
        # El mismo orden (`_DEMANDA_SQL`) para la cola de trocear y embeber.
        "db/repositories/documentos.py::DocumentosRepository._por_trocear",
        "db/repositories/tender_fact_sheets.py::"
        "TenderFactSheetsRepository.list_pending_licitaciones",
        # La misma pregunta para el tercer nivel de ese orden (D52 del plan
        # 2026-10): las reglas de vigilancia activas de todos los usuarios, para
        # saber qué expediente abierto casa con alguna. Devuelve solo los
        # criterios (sin `user_key`, `user_id` ni `email`); su único llamador es
        # `services/watchlist_rules.py::reglas_activas`, que usa el job y no
        # alcanza ninguna ruta (`grep -rn "reglas_activas\|ids_abiertas_que_casan"
        # api/` vacío).
        "db/repositories/watchlist_rules.py::filas_de_reglas_activas",
        # El job de avisos de reglas (scheduler/watchlist_rules_alerts.py)
        # carga todas las activas en cada corrida y apunta la última
        # notificación con un id que salió de ese barrido, nunca de input de
        # usuario. Vivían en el job hasta que su SQL bajó a db/ (2026-11-04).
        "db/repositories/watchlist_rules.py::filas_de_reglas_a_evaluar",
        "db/repositories/watchlist_rules.py::marcar_regla_notificada",
        # El despachador del outbox (scheduler/jobs/event_dispatch.py) lee el
        # dueño, el correo y la frecuencia de la regla o de la entrada de
        # `watchlist_match` al repartir. El id sale del evento que escribió el
        # job a partir de su propio barrido, nunca de input de usuario, y
        # ninguna ruta las alcanza (2026-11-10).
        "db/repositories/watchlist_rules.py::fila_de_regla",
        "db/watchlist.py::entradas_por_id",
        # La misma pregunta para la fase 5 de ese job (pre-generación del
        # resumen IA, 2026-09-18): devuelve solo ids de licitación ordenados
        # por demanda, y el resumen que se calienta es el del expediente, no el
        # de un usuario.
        "db/resumen_pregen.py::licitaciones_seguidas_abiertas",
        # Borrado de operación de la re-key PLACSP (runbook
        # rekey-placsp-organo.md): mira `pursuits`, `follows` y `watchlist_items`
        # de TODOS los usuarios para NO borrar una licitación que alguien sigue.
        # No devuelve nada de esas tablas ni las escribe; su único llamador es
        # `scripts/borrar_colisiones_rekey_placsp.py` (`grep -rn
        # borrar_licitaciones_en_colision api/` vacío).
        "db/repositories/identidad.py::borrar_licitaciones_en_colision",
        # Su lectura previa, del mismo script de operador. El escáner no la veía
        # hasta el 2026-12-25: su SQL vive en una constante f-string.
        "db/repositories/identidad.py::colisiones_del_rekey_placsp",
        # Fan-out del outbox (S4.5 del plan 2026-09 v2). A diferencia de las dos
        # de arriba, ésta SÍ contesta «¿a quién?»: es la consulta que, cuando un
        # expediente seguido cambia, dice a qué seguidores hay que avisar. Un
        # `WHERE user_key = %s` la dejaría sin sentido —no corre en nombre de
        # nadie, sino ANTES de saber en nombre de quién—.
        #
        # Por qué es segura, comprobado y no supuesto: (1) devuelve sólo
        # identificadores de destinatario (`organization_id`, `user_id`),
        # nunca contenido de la watchlist ni de la oportunidad; (2) sus
        # llamadores son los productores del outbox (`services/contract_events.py`
        # y `services/avisos_outbox.py`), y no la alcanza ninguna ruta de
        # `api/routes/` —`grep -rn
        # seguidores api/routes/*.py` no devuelve nada—; (3) lo que hace el
        # consumidor con cada fila es dirigirle a ESE usuario su propia
        # notificación, que es el aislamiento hecho aguas abajo.
        #
        # Si algún día una ruta HTTP la llama, esta entrada deja de ser cierta
        # y hay que quitarla: la comprobación es el grep de (2).
        "db/events.py::seguidores_de_licitaciones",
        # Candidatos de los avisos F5.1/F5.2 del outbox (2026-09-19). Tocan
        # `watchlist_items` sólo en un `EXISTS` que pregunta «¿este expediente
        # lo sigue alguien?» —el mismo barrido que `list_pendientes` de arriba—
        # y devuelven filas de `documentos`/`resoluciones_recurso`, nunca
        # contenido de la watchlist ni identidades. A quién se avisa lo decide
        # después `seguidores_de_licitaciones`. Su único llamador es
        # `services/avisos_outbox.py`, dentro del paso `event_dispatch` del
        # cierre; ninguna ruta de `api/routes/` las alcanza (`grep -rn
        # AvisosSeguidosRepository api/` vacío). `recursos_vinculados_tarde`
        # (2026-11-21) es el mismo barrido leído por `vinculada_en`.
        "db/repositories/novedades.py::AvisosSeguidosRepository.documentos_nuevos_seguidos",
        "db/repositories/novedades.py::AvisosSeguidosRepository.recursos_seguidos",
        "db/repositories/novedades.py::AvisosSeguidosRepository.recursos_vinculados_tarde",
        # Integridad de la cadena de hashes de auditoría (v26): es UNA
        # cadena global (no una por usuario) -- necesita leer la cola/COUNT
        # de audit_log sin filtrar por usuario para verificar continuidad.
        "db/audit.py::_assert_or_bootstrap_chain_state",
        # Verificación completa de la cadena -- GET /api/v1/security/audit/
        # verify, superficie de operaciones/seguridad (no un endpoint de
        # usuario final); recorre TODO audit_log en orden para detectar
        # manipulación, no puede acotarse a un usuario.
        "db/audit.py::verify_hash_chain",
        # Purga de retención de la cadena global: borra el extremo antiguo por
        # `id` (nunca por usuario: una cadena con huecos por usuario no
        # verificaría) y firma el ancla. Solo la llama `db/retention.py`, el
        # job `retention_cleanup`; no tiene ruta HTTP.
        "db/audit.py::purgar_extremo_antiguo",
        # Reconocer una rotura de esa misma cadena global: lee la fila hasta la
        # que se investigó, la cola y el recuento para volver a firmar la
        # cabecera. Solo la llama `scripts/verify_audit_chain.py`; sin ruta HTTP.
        "db/audit.py::reconocer_rotura",
        # log_action() repite inline la misma lectura de la cola de la cadena
        # que _assert_or_bootstrap_chain_state() (rama de fallback cuando
        # `audit_chain_state` todavía no existe, p. ej. BD pre-migración de
        # ese estado): `SELECT this_hash FROM audit_log ORDER BY id DESC
        # LIMIT 1`. Mismo razonamiento -- integridad de la cadena global, no
        # dato de un usuario. Detectado por este mismo test al ejecutarlo
        # (no estaba en el análisis manual previo): confirma que el escaneo
        # tiene dientes incluso para el propio autor del test.
        "db/audit.py::_escribir",
        # Rastro de auditoría **de una organización** (GET /organizations/{id}/
        # audit). Es un barrido por organización y no por usuario, y tiene que
        # serlo: el propietario de un espacio compartido pide ver quién invitó,
        # quién cambió un rol y quién exportó, lo cual incluye por definición a
        # otras personas. Acotarlo por `user_key` devolvería sólo los eventos
        # propios y el panel no serviría para lo único que existe.
        #
        # La frontera que sí tiene que haber es la de organización, y está: el
        # `WHERE detail ~ 'resource=org:<id>'` con la regex anclada a los
        # separadores (para que `org:12` no case con `org:123`), más el control
        # de quién puede pedirlo —owner/admin— en `api/routes/organization_audit.py`.
        # `audit_log` no tiene columna `organization_id`, así que ese predicado
        # sobre `detail` es la frontera; el día que la tenga, esta entrada sale
        # de aquí y pasa a ser un filtro normal.
        "db/repositories/audit.py::AuditRepository.list_for_organization",
        # Rastro de administración (GET /admin/auditoria). Barrido de toda la
        # instancia por diseño: un administrador pregunta qué hizo OTRO. La
        # frontera es `require_admin` en `api/routes/admin_auditoria.py` y el
        # filtro por `action`, que deja fuera la actividad de los usuarios.
        "db/repositories/audit.py::AuditRepository.list_administracion",
        # Alerta por defecto (D53, B1 del plan 2026-10). Las dos preguntan
        # «¿tiene ESTA organización alguna regla, de quien sea?» —`SELECT 1 …
        # WHERE organization_id = %s LIMIT 1` y su `EXISTS` gemelo— porque la
        # alerta se crea solo si nadie en la organización vigila nada todavía.
        # Acotarlo por `user_key` cambiaría la regla: cada miembro que guardara
        # los ajustes recibiría la suya. Devuelven un booleano, nunca contenido
        # de una regla; la primera la llama `services/watchlist_rules.py` tras
        # la autorización owner/admin de `update_settings`, y la segunda solo
        # `scripts/crear_alertas_por_defecto.py` (`grep -rn
        # para_alerta_por_defecto api/` vacío). La frontera es la organización.
        "db/repositories/watchlist_rules.py::crear_reglas_por_defecto",
        "db/repositories/organizations.py::OrganizationRepository.para_alerta_por_defecto",
        # Baja de un miembro (auditoría 2026-11): pasa a `private` el perfil de
        # scoring que esa persona compartía con la organización. No es un
        # barrido: toca una sola fila, la de ese `user_id` (la PK desde v135;
        # `user_key` ya no se escribe) en ESA organización, dentro de la
        # transacción de la baja. Lo llaman `salir` (la persona misma) y
        # `add_membership` con estado distinto de `active` (owner/admin), y
        # ninguna ruta lo alcanza con un `user_id` que no sea el de la baja.
        "db/repositories/organizations.py::OrganizationRepository._retirar_huellas",
        # Visita a la ficha de un expediente (CU-35): lee una sola fila, la de
        # ese `user_id` y esa ficha (`notification_id = '__ficha__:<id>'`). Es
        # una marca nueva que nace sin `user_key` (ADR-030 fase 3, como las
        # escrituras de v165), así que no hay filas heredadas que leer por
        # clave; el predicado de aislamiento es `user_id = %s`. Su único
        # llamador es `services/novedades.py::visita_a_ficha`, con el
        # `user_id` del principal de la sesión.
        "db/notifications.py::ultima_visita_ficha",
        # Todos los perfiles de la persona, para el export RGPD (2026-12-26):
        # toda fila de `user_profiles` tiene `user_id` desde v135, y la mitad
        # por clave del predicado dual no encontraba nada más. El predicado de
        # aislamiento es `user_id = %s`; su llamador pasa el `user_id` del
        # principal.
        "db/repositories/user_profiles.py::list_own_user_profiles",
        # El perfil de una persona en una organización: el predicado es la PK
        # entera de v203, `organization_id = %s AND user_id = %s`, más estricto
        # que la clave. Su llamador pasa el `user_id` del principal y la
        # organización ya validada contra su membresía.
        "db/repositories/user_profiles.py::delete_own_user_profile",
        # Pausa las reglas que escriben a un buzón que rebotó o se quejó. Lo
        # dice el proveedor de correo, no un principal: lo único que se conoce
        # es la dirección, y puede ser destino de reglas de varias personas.
        "db/email_supresion.py::_suprimir",
    }
)

# Vacío, y el grupo no admite entradas nuevas: un hueco de aislamiento se
# corrige, no se documenta.
_KNOWN_GAPS_PENDING_FIX: frozenset[str] = frozenset()

_ALLOWLIST: frozenset[str] = _LEGITIMATE_SWEEPS | _KNOWN_GAPS_PENDING_FIX


def test_db_layer_queries_scope_by_user_key() -> None:
    """Todo SELECT/UPDATE/DELETE en ``db/*.py`` y ``db/repositories/*.py``
    contra una tabla user-scoped debe filtrar por ``user_key`` -- salvo la
    allowlist explícita documentada arriba."""
    found = _scan_files(_db_layer_files())

    nuevas = sorted(found - _ALLOWLIST)
    assert not nuevas, (
        "Query(s) nueva(s) sin predicado `user_key` contra tabla(s) "
        "user-scoped (ver AGENTS.md invariante de multi-tenencia y el "
        f"docstring de este archivo): {nuevas}"
    )

    obsoletas = sorted(_ALLOWLIST - found)
    assert not obsoletas, (
        "Entrada(s) en la allowlist que ya no corresponden a ninguna "
        f"violación real -- el ratchet solo puede encoger, bórralas: {obsoletas}"
    )


# ── Extensión: SQL fuera de db/ para watchlist_rules / user_notifications ──
# Ver nota "IMPORTANTE -- gap de cobertura" en el docstring del módulo.
_GRANDFATHERED_NON_DB_FILES: tuple[str, ...] = (
    "services/watchlist_rules.py",
    "services/notifications.py",
    "api/routes/watchlist_rules.py",
)

_GRANDFATHERED_LEGITIMATE_SWEEPS: frozenset[str] = frozenset()

_GRANDFATHERED_KNOWN_GAPS_PENDING_FIX: frozenset[str] = frozenset()

_GRANDFATHERED_ALLOWLIST: frozenset[str] = (
    _GRANDFATHERED_LEGITIMATE_SWEEPS | _GRANDFATHERED_KNOWN_GAPS_PENDING_FIX
)


def test_grandfathered_non_db_sql_scopes_by_user_key() -> None:
    """Cobertura para ``watchlist_rules``/``user_notifications``, cuyo SQL
    vive fuera de ``db/`` por la excepción TID251 grandfathered (ver
    docstring del módulo)."""
    paths = [_REPO_ROOT / rel for rel in _GRANDFATHERED_NON_DB_FILES]
    found = _scan_files(paths)

    nuevas = sorted(found - _GRANDFATHERED_ALLOWLIST)
    assert not nuevas, f"Query(s) nueva(s) sin predicado `user_key`: {nuevas}"

    obsoletas = sorted(_GRANDFATHERED_ALLOWLIST - found)
    assert not obsoletas, f"Entrada(s) de allowlist ya sin violación real (bórralas): {obsoletas}"
