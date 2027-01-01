---
rfc: 2026-12-30-vincular-microsoft
title: "Entrar en la misma cuenta con Google y con Microsoft, vinculando el segundo desde Ajustes"
issue: "(sin issue: el propietario no podía entrar con Microsoft el 2026-12-30)"
author: agent:claude-code
date: 2026-12-30
status: approved
related:
  - "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
  - "[[ADR-030-identidad-user-id-y-oidc]]"
---

## Contexto

Entrar con Microsoft está programado y apagado: el 2026-12-30 la API de producción
responde 501 porque no tiene `OAUTH_MICROSOFT_CLIENT_ID`. Configurarlo no basta para
quien ya tiene cuenta. Las 8 cuentas de producción con proveedor son de Google, y
[ADR-037](../adr/ADR-037-correo-acreditado-y-vinculacion-por-proveedor.md) rechaza,
con razón, que el mismo correo abra la cuenta desde otro proveedor: un tenant de Entra
no responde de una cuenta de Google. El mismo ADR deja la salida escrita: unirlas será
«una acción explícita de quien ya está dentro, no un efecto del login». Este RFC la
define. Va por RFC porque es un mecanismo nuevo de autenticación (AGENTS.md §5).

## Decisión

### 1. Qué ve la persona

En `/ajustes`, vista Seguridad, un bloque «Cuentas para entrar»:

```text
Google      Principal
Microsoft   Sin vincular                                [Vincular Microsoft]

Google      Principal
Microsoft   nombre@empresa.com · desde el 30 dic 2026   [Desvincular]
```

«Vincular» lleva a Microsoft y vuelve a la misma vista, que pide abrir el enlace enviado
al correo de la cuenta. Al abrirlo, «Continuar con Microsoft» entra en la misma cuenta.
Sirve igual al revés, y para quien solo tiene contraseña. El correo de Microsoft no tiene
que ser el de la cuenta.

### 2. Dónde se guarda

La identidad **principal** sigue en `users.oauth_provider` y `users.oauth_sub`, con las
reglas de ADR-037 §2: ahí la leen el MCP, el panel de usuarios y el export. Una cuenta con
solo contraseña no tiene principal. Las **añadidas** van en una tabla nueva,
`user_identities`, aditiva y sin backfill:

| Columna | |
|---|---|
| `user_id` | FK a `users`, `ON DELETE CASCADE` |
| `provider` | `CHECK` con los proveedores de `OAUTH_PROVIDERS` |
| `oauth_sub` | el identificador que da el proveedor |
| `email` | solo para enseñar cuál es; ninguna decisión lo lee |
| `token_hash`, `expires_at` | el enlace de confirmación, de una hora |
| `confirmed_at` | nulo mientras no se confirme; sin él la identidad no abre nada |

`UNIQUE (provider, oauth_sub)` y `UNIQUE (user_id, provider)`. Esas restricciones no ven
`users`, así que vincular, confirmar y entrar por OAuth siguen el mismo orden:
`pg_advisory_xact_lock` por (proveedor, `sub`), después la fila de `users` con
`FOR UPDATE`, y mirar las dos tablas antes de escribir. El primer cerrojo impide que una
identidad acabe en dos cuentas; el segundo, que una cuenta acabe con dos identidades del
mismo proveedor. Un choque de unicidad se responde como rechazo, no como 500.

`sub` y no `oid`: es lo que ya se guarda, y Microsoft lo documenta como inmutable, no
reutilizable y único por aplicación. Consecuencia: **cambiar de aplicación de Entra
invalida todos los vínculos**. Rotar el secreto no.

### 3. Vincular

`POST /api/v1/auth/oauth/{provider}/link`, con `require_recent_session` (sesión de
navegador reciente, segundo factor reciente si la cuenta lo tiene, y CSRF). Devuelve la
URL del proveedor, como `authorize`. No vale una clave de API.

La vuelta llega al mismo callback, para no registrar otra URL en cada proveedor, y se
distingue por el `state`:

- El de vincular es otro formato, con el propósito, el proveedor y un HMAC propio de la
  sesión que lo pidió dentro de lo firmado. El login no lo acepta, ni la vinculación
  acepta el del login.
- El callback exige que la cookie de sesión sea **esa misma** sesión, viva y con el
  segundo factor pasado. Así nadie puede hacer que el navegador de otra persona añada a
  su cuenta la identidad del atacante, que sería regalarle una llave.
- `nonce`, PKCE, un solo uso y diez minutos de vida, como el login.
- El `id_token` pasa por el mismo verificador, `xms_edov` incluido. Relajarlo abriría un
  segundo camino de verificación.
- Si algo falla vuelve a Ajustes con el motivo. **Nunca acaba abriendo una sesión.**

**Se confirma desde el correo de la cuenta.** El callback deja la identidad pendiente y
manda un enlace que dice qué cuenta de Microsoft se añade y que podrá entrar con ella. Lo
confirma `POST /api/v1/auth/oauth/link/confirm` desde la página del enlace, no el GET, para
que un antivirus de correo no lo gaste. Es la regla que ya sigue `POST /auth/password/first`:
una sesión dejada abierta no basta para estrenar otra forma de entrar. Sin esto, quien
tocara un navegador ajeno un minuto se llevaría una llave permanente.

Se rechaza si esa identidad ya es de otra cuenta, principal o añadida, o si la cuenta ya
tiene una de ese proveedor. No se fusionan cuentas. Quien entró antes con Microsoft por su
lado y tiene una cuenta de más, la borra desde Privacidad y vuelve a vincular; el mensaje
de error lo dice.

### 4. Entrar con la identidad vinculada

`get_or_create_oauth_user` busca primero por (proveedor, `sub`) en `users` y después en
`user_identities`, solo las confirmadas y de cuentas activas. Tres pasos del callback usan hoy el correo del token, y con una
identidad vinculada tienen que usar **el de la cuenta**:

| Paso | Qué pasaría con el correo del token |
|---|---|
| Allowlist y `access_grants` | revocar el acceso de la cuenta no cortaría la entrada por Microsoft |
| `_sync_oauth_admin` | con `OAUTH_ADMIN_EMAILS` puesta, entrar con el otro correo daría o quitaría el rol de administrador |
| `_activar_invitaciones` | se aceptarían invitaciones dirigidas a otro correo |

Por eso la identidad se resuelve **antes** de la allowlist. Es un cambio sobre ADR-037
§1 («la allowlist solo mira un correo que el proveedor acredita»): para una identidad
vinculada mira el correo de la cuenta, que ya se acreditó. Lo recoge un ADR nuevo en el
PR que lo implemente. Sin vínculo, todo sigue como está.

Una cuenta con alguna identidad añadida deja de contar como «sin proveedor» en ADR-037 §2:
entrar con otra identidad cuyo correo coincida ya no se le une sola. Si no, una cuenta de
solo contraseña con un Microsoft vinculado podría acabar con dos.

El TOTP no cambia: la sesión nace pendiente y pide el código.

### 5. Desvincular y recuperar la cuenta

`DELETE /api/v1/auth/oauth/{provider}/link`, con sesión reciente. Borra la fila y revoca lo
mismo que un cambio de contraseña (`_revocar_credenciales`): las demás sesiones, las claves
de API personales y los accesos del MCP. Quien desvincula puede estar echando a alguien, y
esas credenciales sobrevivirían. La pantalla lo avisa antes. La principal no se quita, así
que nadie se queda fuera.

Restablecer la contraseña por el enlace del correo **borra también las identidades
añadidas**, porque es el camino de quien recupera una cuenta. Incluye crear la primera
contraseña, que usa el mismo enlace; hay que volver a vincular. Cambiarla desde Ajustes no
las toca.

Al confirmar y al desvincular llega un aviso al correo de la cuenta, como al cambiar la
contraseña.

### 6. Rastro y dato personal

- Auditoría: `auth.identity_linked` y `auth.identity_unlinked`, con el proveedor y sin el
  correo.
- `anonymize_user` borra las filas, porque la cuenta se anonimiza y no se elimina: el
  `CASCADE` no saltaría.
- El export de la cuenta las incluye, y la actividad 2.1 del registro de tratamientos
  añade el correo de la cuenta vinculada.
- En `mcp_server/catalogo.py`, visible sin `oauth_sub`, `email` ni `token_hash`.
- `_ALTA_ABANDONADA` (`db/email_verification.py`) no alcanza a una cuenta con identidades.

### 7. Cancelar en el proveedor

Fallo que existe hoy, también con Google, comprobado con un test el 2026-12-30: si la
persona cancela, el proveedor vuelve con `?error=access_denied` y sin `code`, y el
callback responde un 422 en JSON crudo. Con cuentas de trabajo será más frecuente, porque
muchos tenants exigen que un administrador apruebe la aplicación. El callback pasa a
aceptar `error`, con o sin `state` válido, y a volver a la pantalla de la que salió, sin
repetir en ella el texto del proveedor. No depende de este RFC: va en un
PR propio, antes.

## Alternativas consideradas

| Alternativa | Motivo de descarte |
|---|---|
| Unir por correo cuando los dos proveedores lo acreditan | Es lo que ADR-037 cerró: un proveedor débil sería la llave de las cuentas de los demás. |
| Cambiar la cuenta de Google a Microsoft | Deja fuera a quien pierda el nuevo, y corta el MCP, que entra con Google. |
| Llevar todas las identidades a la tabla y vaciar `users.oauth_*` | Más limpio, pero obliga a migrar datos y a cambiar el MCP, el panel y el export sin que la persona gane nada. |
| Vincular sin confirmar por correo, solo con un aviso | Más corto, pero contradice la regla de la primera contraseña: el aviso llega cuando la llave ya existe. |
| Columnas `microsoft_sub` y `microsoft_email` en `users` | Una pareja de columnas por proveedor, contra ADR-030 §B. |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto |
|---|---|
| §3.3 Migraciones append-only | Una revisión aditiva: tabla nueva. |
| §3.5 DTOs | `MyAccountOut` y el usuario del panel ganan las identidades añadidas; no cambia ni quita campos. |
| §3.6 Auth | Mecanismo nuevo. No relaja CSRF, PKCE, `state` ni TOTP. |
| §3.10 SQL en `db/` | Las consultas nuevas van en `db/`. |

## Riesgos aceptados

- **La cuenta vale lo que su proveedor más débil**, también la de un administrador. Quien
  entre en tu Microsoft entra en tu TenderFlow. Lo acota el TOTP, que se pide igual.
- Si la empresa da de baja una de las dos cuentas, la persona sigue entrando con la otra
  mientras el correo de su cuenta tenga el acceso concedido. Una contraseña ya permite hoy
  lo mismo: para cortar a alguien se revoca el acceso o se desactiva la cuenta.
- Revocar el acceso cierra las sesiones de la cuenta de ese correo (desde el 2027-01-01). Si
  entra con una dirección que cambió en el proveedor, hay que cortarla desde su ficha.
- Una cuenta de trabajo sin `email` en su tenant no puede vincularse, igual que hoy no
  puede entrar.
- El MCP sigue mirando solo la principal: una cuenta de Google que añade Microsoft no nota
  nada, y añadir Google a una nacida con Microsoft no se lo abre. Hoy no hay ninguna.

## Plan

0. **Antes de escribir código:** un token real de cada tipo de cuenta que se quiera admitir
   (trabajo y personal). El verificador exige que `xms_edov` sea el booleano `true` y nunca
   se ha probado contra un tenant real (ADR-037 §3). Si llega en otra forma, se decide en
   ADR-037, no aquí.
1. PR 1: cancelar en el proveedor (§7). No espera a nada.
2. PR 2: migración y permisos del MCP, consultas, `state` de vincular, las tres rutas (con
   su motivo en `scripts/check_api_surface.py`), el callback, los correos, el borrado y el
   export RGPD, el ADR nuevo con su marca en ADR-037, `docs/SECURITY.md` y los tests.
3. PR 3: el bloque de Seguridad y la página de confirmar; «Cómo entras», la primera
   contraseña, la tarjeta del asistente y el panel de usuarios, que hoy solo conocen un
   proveedor; CU-19 en `docs/casos-de-uso.md`; y el texto de `account_other_provider`, que
   pasa a decir que se puede vincular.
4. Propietario: los pasos de «Acciones del propietario» del
   [backlog](../IMPROVEMENT_BACKLOG.md). Registrar la aplicación y poner las credenciales es
   lo que permite el paso 0. **El botón de la web, después del PR 3**: antes, quien lo pulse
   con otro correo autorizado abre una segunda cuenta.

**Riesgo estimado**: medio. Toca el login de todos.

## Criterios de aceptación

- [ ] Con una cuenta de Google y Microsoft confirmado, las dos entradas abren el mismo
      `users.id`, y con TOTP las dos piden el código.
- [ ] Una identidad pendiente, caducada o desvinculada no abre la cuenta.
- [ ] Un `state` de vincular nunca abre sesión, y uno de login nunca escribe en
      `user_identities`.
- [ ] El callback de vincular se rechaza sin cookie de sesión, con otra sesión, con la
      sesión cerrada, con el segundo factor pendiente y con el `state` ya usado.
- [ ] Iniciar el vínculo se rechaza con clave de API, sin CSRF y con sesión no reciente.
- [ ] Contra Postgres y con peticiones a la vez: una identidad no acaba en dos cuentas, ni
      una cuenta con dos identidades del mismo proveedor.
- [ ] Una cuenta de solo contraseña vincula, desvincula y vuelve a vincular otra.
- [ ] Revocar el acceso del correo de la cuenta corta la siguiente entrada por Microsoft, y
      una cuenta desactivada vuelve con `account_deactivated`.
- [ ] Entrar por la identidad añadida deja el mismo `is_admin` que entrar por la principal,
      y no acepta invitaciones de otro correo.
- [ ] Sin vínculo, el mismo correo desde otro proveedor se sigue rechazando
      (`tests/test_oauth_vinculacion_entre_proveedores.py` pasa sin cambios).
- [ ] Desvincular cierra las demás sesiones y revoca claves personales y accesos del MCP;
      restablecer la contraseña borra las identidades añadidas.
- [ ] Confirmar y desvincular avisan por correo.
- [ ] Borrar la cuenta borra los vínculos, y el export los trae.
- [ ] Una cuenta de Microsoft real vincula y entra en producción.

## Notas de review

2026-12-30, subagente `revisor`, sobre el primer borrador: diez hallazgos, todos
incorporados. Cambiaron el diseño la confirmación por correo, el segundo cerrojo, lo que
revoca desvincular, el borrado al restablecer la contraseña y el paso 0.

2026-12-30, propietario: aprobado.
