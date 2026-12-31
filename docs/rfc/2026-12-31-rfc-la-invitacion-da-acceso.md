---
rfc: 2026-12-31-la-invitacion-da-acceso
title: "Invitar a un compañero le da acceso a Outvey, solo a esa dirección"
issue: "(sin issue: propuesta que sale de rediseñar la consola del administrador, 2026-12-31)"
author: agent:claude-code
date: 2026-12-31
status: implemented
evidence: "services/concesion_automatica.py (revisar_invitacion), db/access_grants.py (conceder_invitado_por_regla), services/organizations.py (create_invitation), tests/test_concesion_automatica.py, tests/test_escenario_acceso_automatico.py"
related:
  - "[[2026-12-26-rfc-conceder-acceso-automatico]]"
  - "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
  - "[[ADR-039-auditoria-como-condicion-del-control-de-acceso]]"
---

> **Aprobado por el propietario el 2026-12-31**, con la opción B y lo que se
> proponía para cada decisión (ver «Lo que se decidió»).

## Contexto

Antes de este RFC, quien llevaba un equipo invitaba a un compañero y le llegaba el
enlace; si su dirección no tenía acceso, el alta le respondía `access_not_granted` y la
invitación caducaba a los 7 días sin que nadie supiera por qué. Se salía de ahí de dos
maneras: el invitado pedía acceso en la portada, que con correo de empresa se le concede
solo, o la operadora lo veía en Ops › Accesos y claves, «Invitados que no pueden entrar
en su equipo», y se lo daba.

O sea: con correo de empresa el acceso ya no dependía de nadie, solo de que el invitado
adivinara que tenía que pedirlo. Ahora la invitación lo pide por él.

## Opciones

| | Qué hace | A favor | En contra |
|---|---|---|---|
| **A. Como estaba** | La operadora o el formulario | Nada que construir | El invitado choca con la puerta y espera |
| **B. La regla del correo corporativo, también al invitar** | Concede la dirección invitada si pasa la misma comprobación que una solicitud; si no, espera en Ops | No abre nada que el formulario no abra ya | El invitado con Gmail sigue esperando |
| **C. Cualquier dirección** | Concede siempre | Nadie espera | Una cuenta cualquiera pasa a decidir quién entra, sin mirar el correo |
| **D. Solo el dominio de quien invita** | Concede si coinciden | La más estricta | Deja fuera a socios de UTE y consultores, que es a quien más se invita de fuera |

## Decisión: B

- La misma función y las mismas condiciones que `services/concesion_automatica.py`: la
  dirección y nunca el dominio, dominio con MX, ni público ni desechable, y nada que una
  persona haya decidido antes en contra. Autor `auto:invitacion`, en la misma
  transacción que su auditoría (ADR-039), y se revoca desde Ops como las demás.
- Fuera de la petición, en un job (`acceso_invitado`), al invitar y al reenviar. **A quien
  invita no se le dice** si se concedió: la respuesta igual para todos evita sondear qué
  dominios tienen acceso. El job se encola siempre y sin su organización en la fila, para
  que tampoco se pueda leer en `GET /jobs/{id}`.
- Al invitado no se le manda otro correo: ya le llega la invitación. Lo que no pase la
  regla sale en «Invitados que no pueden entrar en su equipo», sin aviso al operador.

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
- **Retirar la invitación tampoco lo quita**, ni que caduque: la concesión ya está hecha,
  también si la dirección era una errata. Y no tiene plazo: la invitación se purga a los
  90 días de caducar, pero la dirección de quien nunca entró sigue en `access_grants`,
  como la de cualquier otra concesión. Qué plazo darles queda para el propietario.

## Lo que se decidió

1. Se hace B. C y D, no.
2. Topes de 24 horas: 10 por organización y 3 por dominio, aparte de los del formulario.
   Al implementarlo se cerraron dos huecos. Los 10 valen también para **la persona que
   invita**, sume los equipos que sume; se cuentan en la auditoría de cada concesión, que
   guarda los ids del equipo y de quien invitó y no se va al borrar la organización. Y hay
   un **total de 50**, para que una cadena de cuentas no crezca invitándose unas a otras.
   Queda aceptado que el de dominio es de todos: quien invite a tres direcciones de una
   empresa ajena deja ese día a sus invitados esperando en Ops, como antes de esto.
3. Expulsar a alguien no le retira el acceso en esta versión; Ops puede revocarlo.
4. Vale también para una organización recién creada. Se mira si el tope salta.

Las invitaciones enviadas antes de desplegarlo no se conceden solas: se reenvían o se
les da acceso en Ops.

## Cómo se comprueba

`tests/test_escenario_acceso_automatico.py` hace el recorrido entero sin pasar por Ops, y
`tests/test_concesion_automatica.py` cubre el correo público que sigue esperando, los
topes, y que la respuesta de invitar es idéntica se conceda o no. Vuelta atrás:
`ACCESO_AUTO_INVITACION=false` y revocar lo concedido por `auto:invitacion`.
