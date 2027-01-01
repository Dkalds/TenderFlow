---
rfc: 2026-12-31-acciones-de-acceso-del-administrador
title: "El administrador puede quitar la verificación en dos pasos, mandar un enlace de contraseña y dar acceso sin solicitud"
issue: "(sin issue: consola del administrador pedida por el propietario el 2026-12-31)"
author: agent:claude-code
date: 2026-12-31
status: implemented
evidence: "Quitar los dos pasos y mandar el enlace: api/routes/admin_users.py, services/password_reset.py, tests/test_ficha_de_persona.py. Dar acceso sin solicitud: api/routes/admin_solicitudes.py, tests/test_access_grants_integration.py."
related:
  - "[[ADR-030-identidad-user-id-y-oidc]]"
  - "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
  - "[[ADR-039-auditoria-como-condicion-del-control-de-acceso]]"
---

> **Aprobado por el propietario el 2027-01-01**, con un cambio: todas piden la sesión
> reciente del administrador, y ninguna se puede hacer con una clave de API. Alcanza también a
> quitar un bloqueo de inicio de sesión (`unlock_login`), a reactivar una cuenta y a
> hacer administrador a alguien, que este RFC no nombraba. Quitar ese rol y anonimizar una cuenta
> la piden desde el #1161.

## Contexto

Quien perdía el móvil y los códigos de recuperación no volvía a entrar: la única
salida era una sentencia en la base. Quien no conseguía el correo de contraseña, o
no había pedido acceso por el formulario, dependía de lo mismo. Las tres cosas
las resuelve soporte, y hoy se hacen a mano y sin rastro.

Las tres abren también el camino que busca un atacante: convencer a soporte, o
hacerse con la sesión de un administrador.

## Decisión

Las tres exigen ser administrador (`require_admin`) y haber entrado hace poco, con el
segundo factor si lo tiene (`require_recent_session`). Dar acceso atendiendo una solicitud
pide lo mismo. Las dos primeras, que van
sobre una cuenta, nadie se las aplica a la suya.

| Acción | Amenaza | Salvaguardas |
|---|---|---|
| **Quitar la verificación en dos pasos** | Alguien se hace pasar por el titular ante soporte. Una sesión de administrador olvidada abierta. | Se cierran las sesiones y las conexiones del MCP del titular. Se le avisa por correo, sin ningún enlace con token, aunque se quejara de otro correo; si no sale, la consola lo dice. La contraseña no cambia: quitar el segundo factor no basta para entrar. |
| **Mandar el enlace de contraseña** | Que el administrador, o quien lea sus logs, use el enlace. Que sirva para dar entrada a quien no la tiene. | El enlace solo va al correo de la cuenta. No sale en la respuesta, en los logs ni en la auditoría. Es el token de siempre: 30 minutos, de un uso, y pedir otro invalida el anterior. Solo se manda a una cuenta activa que sea de administrador o tenga acceso concedido, con la función que decide el login. El correo dice que lo manda el administrador. No quita el segundo factor. |
| **Dar acceso sin solicitud** | Una dirección mal escrita, o un dominio público, deja entrar a cualquiera. Que devuelva sin querer un acceso que se retiró. | Las reglas de una concesión normal: ningún dominio de correo público ni desechable, y entrar sigue exigiendo controlar ese buzón (ADR-037). Un acceso retirado solo se devuelve pidiéndolo a propósito, y con la cuenta desactivada no se da. La auditoría va en la misma transacción y es condición de la concesión (ADR-039). Se revoca como cualquier otra. |

Cada una deja su evento en `audit_log`, con el administrador como actor y la
cuenta como recurso: `user.totp_removed`, `user.password_link_sent` y
`access_grant.granted`. Nunca llevan la dirección. Las dos primeras dicen en el
detalle si el correo salió. La concesión no, porque se audita antes de escribir:
eso lo dice la respuesta y, si se reenvía el aviso, `access_grant.notified`.
También se audita **abrir la ficha** de una persona (`user.viewed`).

Comprobar que quien escribe a soporte es el titular lo hace la persona que
atiende. La consola lo recuerda antes de confirmar.

## Alternativas consideradas

| Alternativa | Motivo de descarte |
|---|---|
| Que el administrador vea o copie el enlace para mandarlo él | Dejaría una credencial ajena en un chat o en un portapapeles. |
| Que el administrador fije una contraseña provisional | La conocerían dos personas, y no acredita que el titular controle el buzón. |
| Quitar los dos pasos con un enlace al correo del titular, sin administrador | El segundo factor existe para cuando el buzón ya no es de fiar. |
| Exigir dos administradores | Hoy hay uno. |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto |
|---|---|
| §3.3 Migraciones | Ninguna. |
| §3.5 DTOs | La respuesta de la acción gana `correo_enviado`, opcional. |
| §3.6 Auth | CSRF, argon2 y sesiones no cambian. Una cuenta puede quedarse sin segundo factor sin que lo pida ella desde dentro. |

## Riesgos aceptados

- Quien se haga con la contraseña del titular y engañe a soporte entra. El aviso
  por correo es lo que lo delata, y llega después.
- El aviso de haber quitado los dos pasos puede no salir. La acción no se deshace
  por eso: la consola lo dice y queda en la auditoría.
- La auditoría de estas acciones es la normal, sin bloquear la operación si falla
  (salvo en la concesión): perder una fila deja `audit_log_persist_failed`.
