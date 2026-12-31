# Runbooks de incidentes

Qué mirar y qué hacer ante los incidentes más comunes. Producción es Vercel
(web), Render (API y MCP), Supabase (base de datos) y GitHub Actions (ingesta):
los comandos `docker compose` solo valen en local. Un bloque de Python de aquí
necesita la `DATABASE_URL` del entorno que se diagnostica; para solo leer basta
el MCP `Tenderflow`.

## Por síntoma

| Qué se ve | Dónde |
|---|---|
| La web no carga o da 5xx | [§1](#1-frontend-web-inaccesible) |
| No entran licitaciones nuevas | [§2](#2-scraper-sin-ejecutarse-36h), y si la ingesta sí corre, [§5](#5-caída-de-frescura-de-datos) |
| Falta una licitación o una adjudicación concreta | [dlq-replay.md](dlq-replay.md), por su expediente |
| Nadie, o una persona, puede entrar | [§6](#6-errores-de-autenticación-en-cascada); si es el alta, [conceder-acceso.md](conceder-acceso.md) |
| Respuestas 429 | [rate-limit-reset.md](rate-limit-reset.md) |
| No llegan los correos | [correo-transaccional.md](correo-transaccional.md); los avisos de reglas, [despachador-eventos.md](despachador-eventos.md) |
| Clasificaciones absurdas de golpe | [model-rollback.md](model-rollback.md) |
| Un pliego no se lee | [documentos-reencolar.md](documentos-reencolar.md) |
| Empresas mezcladas o partidas | [empresas-dudosas.md](empresas-dudosas.md) |
| La base no responde o se perdieron datos | [disaster-recovery.md](disaster-recovery.md) |

---

## Índice

1. [Frontend web inaccesible](#1-frontend-web-inaccesible)
2. [Scraper sin ejecutarse >36h](#2-scraper-sin-ejecutarse-36h)
3. [DLQ con >50 entradas sin resolver](#3-dlq-con-50-entradas-sin-resolver)
4. [Base de datos corrupta o inaccesible](#4-base-de-datos-corrupta-o-inaccesible)
5. [Caída de frescura de datos](#5-caída-de-frescura-de-datos)
6. [Errores de autenticación en cascada](#6-errores-de-autenticación-en-cascada)
7. [Enlace firmado filtrado](#7-enlace-firmado-filtrado-calendario-ics-o-baja-de-correos)
8. [Cadena de auditoría rota](#8-cadena-de-auditoría-rota)

---

## 1. Frontend web inaccesible

**Síntomas:** 5xx o timeout en la web, o la pasada de `smoke.yml` en rojo.

**Diagnóstico**, en este orden:

1. ¿Es la web o la API? `GET /api/v1/health/ready` contra la API de Render. Si
   falla, el problema es la API: logs del servicio en Render.
2. Último despliegue de Vercel del proyecto `tenderflow`: estado y log de build,
   y después los errores de runtime.
3. ¿Coincide con un merge? Si la web nueva no aparece, mirá el estado «API lista para la
   web» en el commit: lo escribe la entrega y Vercel no publica sin él (*Force Promote*
   la publica igual). Si una pantalla falla al llamar a un endpoint nuevo, comprobá que ese
   estado sigue elegido en Vercel → *Deployment Checks*: sin él, la web se publica en
   cuanto se construye, a menudo **antes** que la API. Los push a `master` no construyen la
   web: la pide el job «Pedir la web a Vercel» de la entrega. Si salió en rojo con
   «Deployment rate limited», se agotó el cupo de 100 despliegues al día y la entrega
   siguiente la vuelve a pedir.

**Resolución:**

- Si lo trajo un merge: revertirlo con un PR. En Vercel, además, se puede volver al
  despliegue anterior (*Instant Rollback*) mientras el PR pasa CI.
- Si la API está caída sin despliegue de por medio: reiniciar el servicio en Render.

---

## 2. Scraper sin ejecutarse >36h

**Síntomas:** KPI "Antigüedad scrape" > 36h en el panel de Calidad de Datos.

**Diagnóstico:**

1. Últimas pasadas de `scrape-daily.yml`:
   `gh api "repos/{owner}/{repo}/actions/workflows/scrape-daily.yml/runs?per_page=10"`.
   GitHub descarta muchas ejecuciones programadas; si no hay ninguna reciente, no
   falló: no arrancó.
2. Si las hay en rojo, el error está en el job (subagente `ci-log`). Con una
   migración pendiente la ingesta corre con el código anterior
   ([ADR-041](../adr/ADR-041-plano-de-datos-corre-la-generacion-de-la-bd.md)).
3. Qué quedó registrado:

```bash
python - <<'EOF'
from db.database import connect_read
from db.dlq import list_unresolved

with connect_read() as c:
    for fila in c.execute(
        "SELECT run_id, started_at, status, errores_parseo FROM extraction_runs "
        "ORDER BY started_at DESC LIMIT 5"
    ).fetchall():
        print(fila)
for fallo in list_unresolved(10):
    print(fallo)
EOF
```

**Resolución:** relanzar `scrape-daily.yml` (`rescate-turnos.yml` lo hace solo
cuando su propio turno no se descarta). Es idempotente. Si falla tres veces
seguidas con el mismo error, no es pasajero: se corrige el código o la fuente.

---

## 3. DLQ con >50 entradas sin resolver

**Síntomas:** KPI "DLQ sin resolver" > 50 en Calidad de Datos, o alerta automática.

**Diagnóstico:**

```bash
python -c "
from db.dlq import unresolved_summary
for r in unresolved_summary():
    print(r)
"
```

**Resolución:**

```bash
# Reintentar lo que ya venció (el cierre de cada pasada lo hace solo)
python -c "from scheduler.dlq_retry import retry_failed_extractions; print(retry_failed_extractions())"

```

Cerrar una fuente entera sin reintentarla (`db.dlq.mark_matching_resolved`) da
por perdido su dato: antes, [dlq-replay.md](dlq-replay.md).

**Causa habitual:** PLACSP devuelve HTTP 503 durante mantenimiento; se resuelven
solos al reintentar.

---

## 4. Base de datos corrupta o inaccesible

Producción corre sobre Supabase Postgres (ADR-016); SQLite se retiró en
ADR-021. Diagnóstico y restauración (backups gestionados por Supabase) en
[disaster-recovery.md](disaster-recovery.md) §0 y §2.

---

## 5. Caída de frescura de datos

**Síntomas:** la ingesta corre, pero la web enseña datos viejos.

**Diagnóstico:**

```bash
python - <<'EOF'
import time

from db.cache_signal import get_signal_timestamp
from db.database import connect_read

print(f"Última invalidación: hace {time.time() - get_signal_timestamp():.0f} s")
with connect_read() as c:
    print(c.execute("SELECT MAX(fecha_extraccion) FROM licitaciones").fetchone())
EOF
```

- `fecha_extraccion` vieja: no entró nada. Es el caso [§2](#2-scraper-sin-ejecutarse-36h).
- Reciente, pero la invalidación es anterior: el cierre de la pasada no avisó a la API.

**Resolución**, en el segundo caso:

```bash
python -c "from db.cache_signal import signal_cache_invalidation as s; s()"
```

La API lee esa señal de la base, así que se puede lanzar desde cualquier sitio con
la misma `DATABASE_URL`.

---

## 6. Errores de autenticación en cascada

**Síntomas:** varias personas no pueden entrar. En los logs de la API,
`login_cuenta_en_pausa` (la cuenta acumula fallos, desde una IP o desde varias, y
alguien prueba desde una red en la que esa cuenta no había entrado), `login_failed` con su `reason`, o `is_login_lockout_db_error`.

**Diagnóstico:**

- `is_login_lockout_db_error`: la tabla de límites no responde y el login se cierra
  a propósito. El problema es la base, no las cuentas: [§4](#4-base-de-datos-corrupta-o-inaccesible).
- `login_failed` con `access_not_granted` o `email_not_verified`: la contraseña es
  buena y falta la concesión ([conceder-acceso.md](conceder-acceso.md)).
- Muchos 429 a la vez y ningún ataque: suele ser la IP del cliente mal leída tras un
  cambio de proxy, que mete a todos en el mismo cubo
  ([ip-del-cliente.md](ip-del-cliente.md)).

**Resolución:** los bloqueos por fallos caducan solos (5 min por IP y correo, 1 h por
cuenta). Si la pausa de una cuenta no se va, alguien sigue probando
contraseñas: su titular entra desde su red de siempre, con Google si lo usa, o tras
restablecer la contraseña. Para levantar uno antes, [rate-limit-reset.md](rate-limit-reset.md).

---

## 7. Enlace firmado filtrado (calendario ICS o baja de correos)

**Síntoma:** una persona reporta que su URL de suscripción al calendario, o el
enlace de baja del pie de un digest, ha llegado a alguien que no debía (chat
reenviado, calendario compartido, captura de pantalla).

**Qué expone:** el del calendario devuelve solo fechas de compromisos (plazos
de pursuits abiertos y de favoritos) de esa persona; el de baja pausa sus
reglas de watchlist, que se reactivan desde Mi Watchlist. Ninguno abre sesión
ni lee el corpus.

**Remedio:** los enlaces van firmados con `shared/signing`, así que se revocan
rotando la clave activa. La rotación es **global**: invalida todos los enlaces
emitidos con la clave retirada, de todos los usuarios, que volverán a pedir el
suyo desde Mi Pipeline.

1. Generar clave nueva: `python -c "import secrets; print(secrets.token_hex(32))"`.
2. En Render, añadir el `kid` nuevo a `SIGNING_KEYS_JSON` y apuntar
   `SIGNING_KEY_ACTIVE` a él, **sin borrar todavía** la clave anterior: así los
   tokens CSRF/OAuth en vuelo siguen verificando durante el despliegue.
   Poner lo mismo en GitHub (`secrets.SIGNING_KEYS_JSON` y
   `vars.SIGNING_KEY_ACTIVE`): los correos que salen de `scrape-daily.yml` y
   `scrape-bulk.yml` firman allí su enlace de baja, y con otra clave la API lo
   rechaza.
3. Redesplegar. Comprobar que `GET /exports/calendario/enlace` devuelve una firma
   con el `kid` nuevo.
4. Retirar el `kid` viejo de `SIGNING_KEYS_JSON` en los dos sitios y redesplegar:
   ese es el paso que invalida el enlace filtrado.

**Ojo:** `SIGNING_KEY` (variable única, legacy) sigue funcionando como fallback
si `SIGNING_KEYS_JSON` está vacía. Rotar solo esa variable invalida de golpe
CSRF, OAuth y estos enlaces sin periodo de gracia. También hay que cambiarla en
los dos sitios, Render y GitHub.

---

## 8. Cadena de auditoría rota

**Síntoma:** correo «Cadena de auditoría rota en la fila id=N», o
`auditoria_rota:N` en el healthcheck (`auditoria_rota:cabecera` si lo que falta o no
casa es la cabecera firmada, o si no casa el ancla de purga). Mientras la cabecera no
cuadre no se escribe ningún evento más. `auditoria_mcp_rota:N` es lo mismo en la
cadena del MCP, `mcp_audit_log`: se añade `--cadena mcp` a los comandos de abajo. Con
su cabecera rota el MCP de administración no entrega ninguna respuesta hasta que se
reconozca, porque no puede dejar rastro.

**Qué significa:** una fila de `audit_log` se cambió, se borró o se insertó por
fuera de la aplicación, o `AUDIT_HMAC_KEY` cambió. La retención no la provoca: firma
un ancla, y se detiene sola mientras la cadena no esté íntegra.

1. **¿Cambió la clave?** Si la rotura está en la primera fila o en la cabecera, mirar
   en Render el historial de `AUDIT_HMAC_KEY`. Si cambió, restaurar la anterior.
2. **Repetir la verificación** desde la API: `GET /api/v1/security/audit/verify`
   (administración).
3. **Si persiste, tratarlo como un incidente de seguridad.** No borrar ni corregir
   filas: son la prueba. Sacar una copia de la tabla, mirar las filas alrededor de
   N, comparar con un backup de Supabase anterior y con los logs de Postgres, y rotar
   las credenciales con escritura (`DATABASE_URL`, `DATABASE_ADMIN_URL`).
4. **Darla por investigada.** Una fila alterada no vuelve a casar nunca, así que el
   healthcheck sigue en crítico, sin latido y sin purga, hasta que se diga que ya se
   ha mirado. Con la copia hecha, en la shell de la API en Render, que es donde está
   la clave de verdad:

   ```bash
   python scripts/verify_audit_chain.py --reconocer-hasta N --motivo "qué pasó"
   ```

   - No toca ninguna fila. Firma hasta cuál se investigó, vuelve a firmar la cabecera
     y deja el motivo en la propia cadena (`audit_chain.acknowledged`).
   - **Las filas hasta N dejan de verificarse**; desde ahí sigue igual y una rotura
     posterior vuelve a avisar. Si hay varias, N es la última investigada.
   - Con `auditoria_rota:cabecera`, o si `AUDIT_HMAC_KEY` se perdió, N es el id de la
     última fila; `0` si la tabla quedó vacía.
   - Pide otra verificación a la API: el healthcheck vuelve a verde en minutos.

**Cuánto avisa:** la custodia, una vez por rotura y luego cada semana; el healthcheck,
una vez al día. Para callarlo sin reconocerla, `AUDITORIA_VERIFICACION_ENABLED=false`
en la API de Render apaga la verificación, **y con ella la retención** de `audit_log`:
el healthcheck lo refleja tras la siguiente custodia. Es provisional.
