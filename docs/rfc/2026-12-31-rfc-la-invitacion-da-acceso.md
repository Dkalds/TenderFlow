---
rfc: 2026-12-31-la-invitacion-da-acceso
title: "Invitar a un compañero le da acceso a Outvey, solo a esa dirección"
issue: "(sin issue: propuesta que sale de rediseñar la consola del administrador, 2026-12-31)"
author: agent:claude-code
date: 2026-12-31
status: draft
related:
  - "[[2026-12-26-rfc-conceder-acceso-automatico]]"
  - "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
  - "[[ADR-039-auditoria-como-condicion-del-control-de-acceso]]"
---

> **Borrador, sin implementar.** Cambia quién decide un acceso (AGENTS.md §5):
> lo aprueba el propietario o no se hace.

## Contexto

Quien lleva un equipo invita a un compañero y le llega el enlace. Si su dirección no
tiene acceso, el alta le responde `access_not_granted` y la invitación caduca a los 7
días sin que nadie sepa por qué. Hoy se sale de ahí de dos maneras: el invitado pide
acceso en la portada, que con correo de empresa se le concede solo, o la operadora lo
ve en Ops › Accesos y claves, «Invitados que no pueden entrar en su equipo», y se lo da.

O sea: con correo de empresa el acceso ya no depende de nadie, solo de que el invitado
adivine que tiene que pedirlo. La invitación podría pedirlo por él.

## Opciones

| | Qué hace | A favor | En contra |
|---|---|---|---|
| **A. Como hoy** | La operadora o el formulario | Nada que construir | El invitado choca con la puerta y espera |
| **B. La regla del correo corporativo, también al invitar** | Concede la dirección invitada si pasa la misma comprobación que una solicitud; si no, espera en Ops | No abre nada que el formulario no abra ya | El invitado con Gmail sigue esperando |
| **C. Cualquier dirección** | Concede siempre | Nadie espera | Una cuenta cualquiera pasa a decidir quién entra, sin mirar el correo |
| **D. Solo el dominio de quien invita** | Concede si coinciden | La más estricta | Deja fuera a socios de UTE y consultores, que es a quien más se invita de fuera |

## Recomendación: B

- La misma función y las mismas condiciones que `services/concesion_automatica.py`: la
  dirección y nunca el dominio, dominio con MX, ni público ni desechable, y nada que una
  persona haya decidido antes en contra. Autor `auto:invitacion`, en la misma
  transacción que su auditoría (ADR-039), y se revoca desde Ops como las demás.
- Fuera de la petición, en un job. **A quien invita no se le dice** si se concedió: la
  respuesta igual para todos evita sondear qué dominios tienen acceso.
- Lo que no pase la regla sale en «Invitados que no pueden entrar en su equipo», como ahora.

## Riesgos

- **Una organización comprometida metiendo cuentas.** Una persona puede enviar 100
  invitaciones al día. Entra quien controla el buzón invitado (ADR-037), no quien
  invita, pero alguien con dominio propio podría darse muchas cuentas. Lo acotan los
  topes, que tienen que ser aparte de los del formulario para que una organización no
  deje a los demás sin los suyos.
- **El correo de la invitación pasa a abrir cuentas.** Ya lleva texto fijo y solo el
  nombre de la organización; no cambia.
- **Expulsar no quita el acceso.** Hoy tampoco: quien sale de un equipo conserva su
  cuenta y su organización personal. Con B pesa más, porque el acceso se lo dio ese
  equipo. Retirarlo pide guardar qué invitación lo dio (una columna anulable en
  `access_grants`) y no tocar a quien esté en otro equipo o ya tuviera acceso. Además
  una concesión revocada cuenta como decisión en contra: si otro equipo le invita
  después, esperaría en Ops.

## Lo que tiene que decidir el propietario

1. Si se hace B, o se queda A. C y D no se recomiendan.
2. Los topes de 24 horas. Propuesta: 10 por organización y 3 por dominio.
3. Si expulsar a alguien le retira el acceso que le dio la invitación. Propuesta: no en
   la primera versión; Ops ya puede revocarlo.
4. Si vale para quien invita desde una organización recién creada, o solo desde una con
   cierta antigüedad. Propuesta: sin antigüedad, y mirarlo si el tope salta.

## Cómo se comprobaría

El recorrido de `tests/test_escenario_alta_tras_concesion.py` que hoy pasa por Ops, sin
ese paso; un correo público que sigue esperando; el tope por organización; y que la
respuesta de invitar es idéntica se conceda o no. Vuelta atrás: un ajuste que la apaga,
como `ACCESO_AUTO_CONCEDER`, y revocar lo concedido por `auto:invitacion`.
