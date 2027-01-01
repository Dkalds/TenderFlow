#!/usr/bin/env bash
# Copia la base de un proyecto de Supabase a otro vacío, para cambiar de región.
#
#     bash scripts/mudar_region.sh
#
# Pide las dos conexiones y sus contraseñas: no las muestra ni las guarda. Copia,
# restaura, repone los permisos y compara las dos bases; se para al primer error.
#
# Sin terminal (`mudar-region.yml`), las conexiones llegan en `MUDANZA_ORIGEN` y
# `MUDANZA_DESTINO`, con la contraseña dentro, y el modo en `MUDANZA_MODO`.
#
# Del origen solo lee. Si sus roles `tenderflow_*` pueden entrar, es un ensayo. El
# día del cambio se cierran antes a mano, y entonces exige que las filas cuadren
# exactas y pide las contraseñas de los roles en el destino.
#
# Por qué no basta `pg_restore`: la copia va sin permisos y un proyecto nuevo puede
# darlos todos a `anon` y `authenticated`. Tampoco lleva los roles ni el disparador
# `ensure_rls`, que no pertenece a ningún esquema.
set -euo pipefail
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/.."

ROLES=(tenderflow_app tenderflow_mcp tenderflow_mcp_app)
MODO_PEDIDO=${MUDANZA_MODO:-}

morir() {
    echo "ERROR: $*" >&2
    exit 1
}

paso() {
    echo
    echo "[$((SECONDS / 60)) min] $*"
}

# Un error de COPY o de un índice único cita la fila, y el log de GitHub es público:
# solo salen las líneas que nombran objetos.
sin_filas() {
    "$@" 2>"$CARPETA/errores" && return
    sed -nE '/^pg_(dump|restore): /{s/(COPY failed.*ERROR:).*/\1 (…)/;s/\(.*/(…)/;p}' "$CARPETA/errores" | head -30 >&2
    return 1
}

# Deja en CONEXION la cadena sin contraseña y en CLAVE la contraseña. $2: la cadena,
# si no hay terminal.
pedir() {
    local url=${2//[[:space:]]/} patron='^postgres(ql)?://([A-Za-z0-9._-]+)(:.*)?@([A-Za-z0-9.-]+):([0-9]+)/([A-Za-z0-9_]+)'
    if [[ -z $MODO_PEDIDO ]]; then
        echo
        echo "Proyecto $1: Supabase → Connect → Session pooler. Pegá la cadena tal cual,"
        read -rp "con [YOUR-PASSWORD] sin cambiar: " url
    fi
    [[ $url =~ $patron ]] || morir "$1: falta la conexión o no es postgresql://usuario@host:puerto/base"
    USUARIO=${BASH_REMATCH[2]}
    CLAVE=${BASH_REMATCH[3]#:}
    local host=${BASH_REMATCH[4]} puerto=${BASH_REMATCH[5]} base=${BASH_REMATCH[6]}
    if [[ -n $MODO_PEDIDO ]]; then
        printf -v CLAVE '%b' "${CLAVE//%/\\x}" # en una URL va codificada: %40 es @
        # GitHub tapa el secreto entero, no sus trozos, y `psql` los cita si no conecta.
        [[ -z ${GITHUB_ACTIONS:-} ]] || printf '::add-mask::%s\n' "$CLAVE" "$USUARIO" "${USUARIO#*.}" "$host"
    fi
    [[ $puerto != 6543 ]] || morir "el puerto 6543 no sirve para copiar: elegí Session pooler (5432)"
    [[ $host != db.*.supabase.co ]] || morir "$1: es la conexión directa, que solo va por IPv6: elegí Session pooler"
    local tls="sslmode=verify-full sslrootcert=db/certs/prod-ca-2021.crt"
    [[ $host != localhost ]] || tls="sslmode=disable"
    CONEXION="host=$host port=$puerto user=$USUARIO dbname=$base connect_timeout=15 $tls"
    # Mientras se hacen los índices no hay tráfico, y un NAT corta la conexión sin avisar.
    CONEXION+=" keepalives=1 keepalives_idle=30 keepalives_interval=10 keepalives_count=3"
    [[ -z $MODO_PEDIDO ]] || return 0
    read -rsp "Contraseña de la base (no se ve al escribir): " CLAVE
    echo
}

origen() { PGPASSWORD=$CLAVE_ORIGEN "$1" --dbname="$ORIGEN" "${@:2}"; }
destino() { PGPASSWORD=$CLAVE_DESTINO "$1" --dbname="$DESTINO" "${@:2}"; }

# El rol `postgres` de Supabase corta a los 2 minutos; contar y ANALYZE tardan más.
SQL=(psql -X -q -A -t -v ON_ERROR_STOP=1 -c "SET statement_timeout = 0"
    -c "SET search_path = public, extensions")
LEER=("${SQL[@]}" -c "SET default_transaction_read_only = on")

# ── 1. Comprobaciones previas ───────────────────────────────────────────────

for programa in pg_dump pg_restore psql; do
    [[ $("$programa" --version 2>/dev/null) == *" 17."* ]] || morir "hace falta $programa 17"
done

pedir "ACTUAL (origen)" "${MUDANZA_ORIGEN:-}"
ORIGEN=$CONEXION CLAVE_ORIGEN=$CLAVE USUARIO_ORIGEN=$USUARIO
pedir "NUEVO (destino)" "${MUDANZA_DESTINO:-}"
DESTINO=$CONEXION CLAVE_DESTINO=$CLAVE USUARIO_DESTINO=$USUARIO
[[ $ORIGEN != "$DESTINO" ]] || morir "las dos conexiones son la misma"

paso "Comprobando las dos bases"
CUENTA_TABLAS="SELECT count(*) FROM pg_class
    WHERE relnamespace = 'public'::regnamespace AND relkind IN ('r', 'p', 'v', 'm')"
hay=$(destino "${SQL[@]}" -c "$CUENTA_TABLAS") || morir "no conecta con el destino"
[[ $hay == 0 ]] || morir "el destino ya tiene $hay tablas: tiene que ser un proyecto recién creado"
tablas=$(origen "${LEER[@]}" -c "$CUENTA_TABLAS") || morir "no conecta con el origen"
revision=$(origen "${LEER[@]}" -c "SELECT version_num FROM alembic_version")

# Los permisos salen de este checkout: si no es el de producción, faltarían tablas.
grep -rqE "^revision\b.*[\"']${revision}[\"']" db/alembic/versions ||
    morir "este checkout no conoce la migración $revision: actualizalo con git pull"
! grep -rqE "^down_revision\b.*[\"']${revision}[\"']" db/alembic/versions ||
    morir "este checkout lleva migraciones que producción no tiene: esperá a que se apliquen"

abiertos=$(origen "${LEER[@]}" -c "SELECT count(*) FROM pg_roles
    WHERE rolcanlogin AND rolname = ANY (string_to_array('${ROLES[*]}', ' '))")
if [[ $abiertos == 0 ]]; then
    MODO=real
    vivas=$(origen "${LEER[@]}" -c "SELECT count(*) FROM pg_stat_activity
        WHERE usename = ANY (string_to_array('${ROLES[*]}', ' '))")
    [[ $vivas == 0 ]] || morir "quedan $vivas sesiones de la aplicación en el origen: cerralas antes"
else
    MODO=ensayo
fi

CARPETA=$(mktemp -d "$HOME/mudanza-outvey.XXXXXX")
al_salir() {
    local codigo=$?
    rm -rf "$CARPETA" # lleva datos de usuarios: no se queda en el disco
    [[ $codigo == 0 ]] || echo "No ha terminado. El origen no se ha tocado. Si el destino ya tiene tablas, para repetir creá otro proyecto vacío." >&2
}
trap al_salir EXIT
necesita=$(origen "${LEER[@]}" -c "SELECT pg_database_size(current_database()) / 1024")
libre=$(df -Pk "$CARPETA" | awk 'NR == 2 { print $4 }')
((libre > necesita)) || morir "hacen falta $((necesita / 1048576 + 1)) GB libres en $HOME"

[[ -n $MODO_PEDIDO ]] || echo "  De $USUARIO_ORIGEN a $USUARIO_DESTINO"
echo "  Origen:  $tablas tablas y vistas · $((necesita / 1024)) MB · $revision"
echo "  Destino: vacío"
if [[ $MODO == ensayo ]]; then
    echo "  Modo:    ENSAYO (la aplicación sigue pudiendo escribir en el origen)"
else
    echo "  Modo:    REAL (el origen está cerrado)"
fi
respuesta=$MODO_PEDIDO
[[ -n $respuesta ]] || read -rp "Escribí «$MODO» para empezar: " respuesta
[[ $respuesta == "$MODO" ]] || morir "se pidió «$respuesta» y toca «$MODO»: no se ha tocado nada"

# ── 2. Copiar y restaurar ───────────────────────────────────────────────────

paso "Preparando el destino: roles públicos cerrados, extensiones y roles"
destino "${SQL[@]}" --single-transaction -f - <<'SQL'
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON FUNCTIONS FROM anon, authenticated;
REVOKE ALL ON SCHEMA public FROM anon, authenticated;
-- Si el proyecto nació con «RLS automática»: los dos vienen en la copia.
DROP EVENT TRIGGER IF EXISTS ensure_rls;
DROP FUNCTION IF EXISTS public.rls_auto_enable();
CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;
CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;
CREATE EXTENSION IF NOT EXISTS unaccent SCHEMA public;
-- Antes de restaurar: las políticas de RLS los nombran. Si una copia se cortó, ya existen.
SELECT format('CREATE ROLE %I NOLOGIN', rol)
FROM unnest(ARRAY['tenderflow_app', 'tenderflow_mcp', 'tenderflow_mcp_clientes', 'tenderflow_mcp_app']) rol
WHERE to_regrole(rol) IS NULL
\gexec
SQL

paso "Copiando el origen"
sin_filas origen pg_dump --schema=public --format=directory --jobs=4 --compress=zstd:3 \
    --no-owner --no-privileges --lock-wait-timeout=30s --file="$CARPETA/copia"
# `public` ya existe en el destino, con las extensiones dentro.
pg_restore --list "$CARPETA/copia" | grep -v " SCHEMA - public" >"$CARPETA/lista"

paso "Restaurando en el destino (lo más largo: rehace los índices)"
sin_filas destino pg_restore --exit-on-error --no-owner --no-privileges --jobs=4 \
    --use-list="$CARPETA/lista" "$CARPETA/copia"

# ── 3. Permisos ─────────────────────────────────────────────────────────────

paso "Reponiendo permisos"
destino "${SQL[@]}" -f scripts/setup_pg_roles.sql # hace COMMIT: no admite transacción única
destino "${SQL[@]}" --single-transaction -f scripts/setup_pg_role_mcp.sql

# Postgres deja que cualquiera ejecute una función nueva: se cierran las que lo estaban.
origen "${LEER[@]}" -c "SELECT format('REVOKE EXECUTE ON FUNCTION %s FROM PUBLIC;', p.oid::regprocedure)
    FROM pg_proc p
    WHERE p.pronamespace = 'public'::regnamespace AND p.proacl IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM aclexplode(p.proacl) a WHERE a.grantee = 0)
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')" \
    >"$CARPETA/cerrar.sql"
destino "${SQL[@]}" --single-transaction -f "$CARPETA/cerrar.sql"

# Solo si el origen lo tiene; su función ya viajó en la copia.
hay=$(origen "${LEER[@]}" -c "SELECT count(*) FROM pg_event_trigger WHERE evtname = 'ensure_rls'")
if [[ $hay == 1 ]]; then
    destino "${SQL[@]}" -c "CREATE EVENT TRIGGER ensure_rls ON ddl_command_end
        WHEN TAG IN ('CREATE TABLE', 'CREATE TABLE AS', 'SELECT INTO')
        EXECUTE FUNCTION public.rls_auto_enable()"
fi

paso "Calculando estadísticas"
destino "${SQL[@]}" -c "SET client_min_messages = error" -c "ANALYZE"

# ── 4. Comparar ─────────────────────────────────────────────────────────────

paso "Comparando estructura, seguridad y permisos"
# Una línea por objeto, para que el diff diga cuál falta. `service_role` queda fuera:
# la aplicación no lo usa y sus permisos dependen de cómo se cree el proyecto.
cat >"$CARPETA/estructura.sql" <<'SQL'
WITH rel AS (SELECT * FROM pg_class WHERE relnamespace = 'public'::regnamespace),
fun AS (SELECT p.* FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
        AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')),
acl AS (
    SELECT 'tabla ' || relname AS objeto, a.* FROM rel, aclexplode(relacl) a
    UNION ALL
    SELECT 'columna ' || relname || '.' || attname, a.*
    FROM rel JOIN pg_attribute t ON t.attrelid = rel.oid, aclexplode(t.attacl) a
    UNION ALL
    SELECT 'función ' || oid::regprocedure, a.*
    FROM fun, aclexplode(COALESCE(proacl, acldefault('f', proowner))) a
    UNION ALL
    SELECT 'esquema ' || nspname, a.* FROM pg_namespace, aclexplode(nspacl) a
    WHERE nspname = 'public'
      AND (a.grantee = 0 OR a.grantee::regrole::text ~ '^(anon|authenticated|tenderflow_.*)$')
)
SELECT linea FROM (
    SELECT 'migración ' || version_num AS linea FROM alembic_version
    UNION ALL SELECT format('relación %s tipo=%s rls=%s forzada=%s', relname, relkind,
                            relrowsecurity, relforcerowsecurity) FROM rel
    UNION ALL SELECT format('columna %s.%s %s obligatoria=%s defecto=%s', rel.relname, attname,
                            format_type(atttypid, atttypmod), attnotnull, pg_get_expr(adbin, adrelid))
              FROM rel JOIN pg_attribute t ON t.attrelid = rel.oid AND attnum > 0 AND NOT attisdropped
              LEFT JOIN pg_attrdef ON adrelid = rel.oid AND adnum = attnum
    UNION ALL SELECT format('índice %s válido=%s', pg_get_indexdef(i.indexrelid), i.indisvalid)
              FROM pg_index i JOIN rel ON rel.oid = i.indrelid
    UNION ALL SELECT format('restricción %s.%s %s', rel.relname, conname, pg_get_constraintdef(k.oid))
              FROM pg_constraint k JOIN rel ON rel.oid = k.conrelid
    UNION ALL SELECT 'disparador ' || pg_get_triggerdef(t.oid) || ' ' || t.tgenabled::text
              FROM pg_trigger t JOIN rel ON rel.oid = t.tgrelid WHERE NOT t.tgisinternal
    UNION ALL SELECT 'disparador de evento ' || evtname FROM pg_event_trigger WHERE evtname = 'ensure_rls'
    UNION ALL SELECT format('función %s %s', oid::regprocedure, md5(prosrc)) FROM fun
    UNION ALL SELECT format('política %s.%s %s %s %s usa=%s comprueba=%s', tablename, policyname,
                            permissive, cmd, roles, qual, with_check)
              FROM pg_policies WHERE schemaname = 'public'
    UNION ALL SELECT format('permiso %s %s → %s', privilege_type, objeto,
                            CASE WHEN grantee = 0 THEN 'PUBLIC' ELSE grantee::regrole::text END)
              FROM acl WHERE grantee = 0 OR grantee::regrole::text NOT IN ('postgres', 'service_role')
    UNION ALL SELECT format('rol %s %s conexiones=%s salta_rls=%s', rolname, rolconfig, rolconnlimit,
                            rolbypassrls) FROM pg_roles WHERE rolname LIKE 'tenderflow%'
    UNION ALL SELECT format('miembro %s de %s', member::regrole, roleid::regrole) FROM pg_auth_members
              WHERE member::regrole::text LIKE 'tenderflow%' AND roleid::regrole::text LIKE 'tenderflow%'
) x ORDER BY linea COLLATE "C"
SQL
origen "${LEER[@]}" -f "$CARPETA/estructura.sql" >"$CARPETA/estructura.origen"
destino "${SQL[@]}" -f "$CARPETA/estructura.sql" >"$CARPETA/estructura.destino"
if ! diff "$CARPETA/estructura.origen" "$CARPETA/estructura.destino" >"$CARPETA/diff"; then
    echo "  «<» solo está en el origen; «>», solo en el destino:"
    head -40 "$CARPETA/diff"
    morir "las dos bases no tienen la misma estructura o permisos"
fi
echo "  Iguales: $(wc -l <"$CARPETA/estructura.origen") objetos y permisos"

publicos=$(destino "${SQL[@]}" -c "SELECT count(*) FROM pg_class c, unnest(ARRAY['anon', 'authenticated']) r
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p', 'v', 'm')
      AND has_table_privilege(r, c.oid, 'SELECT, INSERT, UPDATE, DELETE')")
[[ $publicos == 0 ]] || morir "los roles públicos de Supabase llegan a $publicos tablas del destino"
echo "  Los roles públicos no llegan a ninguna tabla"

paso "Contando filas"
cat >"$CARPETA/filas.sql" <<'SQL'
SELECT CASE c.relkind WHEN 'm' THEN 'vista ' ELSE '' END || c.relname || '|' || (xpath('/row/n/text()', query_to_xml(
           format('SELECT count(*) AS n FROM public.%I', c.relname), false, true, '')))[1]::text
FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'm')
UNION ALL
SELECT 'secuencia ' || sequencename || '|' || COALESCE(last_value, 0)
FROM pg_sequences WHERE schemaname = 'public'
SQL
origen "${LEER[@]}" -f "$CARPETA/filas.sql" >"$CARPETA/filas.origen"
destino "${SQL[@]}" -f "$CARPETA/filas.sql" >"$CARPETA/filas.destino"
# Sin terminal no salen las cifras: el log es público.
# Una vista materializada se rehace al restaurar: si en el origen iba atrasada, difiere.
# En un ensayo el origen sigue recibiendo filas: se tolera un 1 % o 100.
awk -F'|' -v modo="$MODO" -v callar="$MODO_PEDIDO" '
    NR == FNR { antes[$1] = $2; next }
    { ahora[$1] = $2 }
    END {
        for (t in antes) {
            total++
            d = antes[t] - ahora[t]; if (d < 0) d = -d
            margen = modo == "real" && t !~ /^vista / ? 0 : (antes[t] * 0.01 > 100 ? antes[t] * 0.01 : 100)
            if (!(t in ahora) || d > margen || (antes[t] > 0 && ahora[t] == 0)) { mal++; printf "  MAL %s%s\n", t, callar ? "" : ": " antes[t] " en el origen, " ahora[t] " en el destino" }
            else if (d) { distintas++; printf "  (diferencia esperable) %s%s\n", t, callar ? "" : ": " antes[t] " → " ahora[t] }
        }
        printf "  %d tablas y secuencias; %d con diferencias pequeñas; %d mal\n", total, distintas, mal
        exit mal > 0
    }' "$CARPETA/filas.origen" "$CARPETA/filas.destino" || morir "faltan filas en el destino"

# ── 5. Abrir el destino, solo el día del cambio ─────────────────────────────

if [[ $MODO == real && -z $MODO_PEDIDO ]]; then
    paso "Contraseñas de los roles en el destino (guardalas: van en Render y GitHub)"
    for rol in "${ROLES[@]}"; do
        echo "Contraseña nueva para $rol:"
        # Una errata aquí no puede tirar la copia entera.
        until destino psql -X -q -v ON_ERROR_STOP=1 -c "\\password $rol" -c "ALTER ROLE $rol LOGIN"; do
            echo "No se ha guardado. Otra vez (Ctrl+C para salir):"
            sleep 1
        done
    done
fi

paso "TERMINADO sin errores en $((SECONDS / 60)) min ($MODO)"
if [[ $MODO == ensayo ]]; then
    echo "Apuntá ese tiempo: es lo que duraría el corte. Este proyecto es de ensayo:"
    echo "no apuntes nada a él, y para el día del cambio creá otro vacío."
    echo "Borralo ya: lleva los datos de los usuarios. Su conexión guardada en GitHub, también."
else
    [[ -z $MODO_PEDIDO ]] || echo "Los roles ${ROLES[*]} siguen cerrados: falta ponerles contraseña y LOGIN."
    echo "Falta cambiar las conexiones en GitHub y Render, y reactivar los servicios."
fi
