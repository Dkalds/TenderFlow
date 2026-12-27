---
rfc: 2026-12-26-conceder-acceso-automatico
title: "La solicitud de un correo corporativo se concede sola, solo a esa dirección"
issue: "(sin issue: automatización del mantenimiento pedida por el propietario el 2026-12-26)"
author: agent:claude-code
date: 2026-12-26
status: implemented
evidence: "services/concesion_automatica.py, db/access_grants.py (resolver_por_regla), v216_access_grants_regla, tests/test_concesion_automatica.py, tests/test_escenario_acceso_automatico.py"
related:
  - "[[ADR-037-correo-acreditado-y-vinculacion-por-proveedor]]"
  - "[[ADR-039-auditoria-como-condicion-del-control-de-acceso]]"
---

## Contexto

Quien pedía acceso esperaba a que el operador abriera la cola y pulsara
«Conceder» (RFC 242). En la práctica la decisión era siempre la misma: a un
correo de empresa se le concedía, solo a esa dirección.

Conceder una dirección no deja entrar a quien rellena el formulario, sino a
quien controla ese buzón: Google y Microsoft lo acreditan (ADR-037) y la
contraseña solo vale después de abrir un enlace que llega a él (RFC
2026-10-21). Esa propiedad es la que permite quitar a la persona del medio.

## Decisión

### 1. La regla `auto:correo_corporativo`

Se concede **la dirección, nunca el dominio**, cuando se cumple todo:

- la dirección está bien formada y su dominio no lleva caracteres de otro
  alfabeto (`xn--`);
- el dominio no es de correo público ni desechable, y su servidor de correo
  tampoco: uno que no esté en las listas se reconoce por su MX;
- el dominio publica MX. Un registro A sin MX no basta;
- nadie decidió antes lo contrario: ni concesión revocada (de la dirección o de
  su dominio), ni solicitud descartada, ni cuenta desactivada. Se compara sin la
  etiqueta `+…`, que lleva al mismo buzón;
- no se pasa de los topes de 24 horas: `ACCESO_AUTO_MAX_DIARIAS` (10) y
  `ACCESO_AUTO_MAX_POR_DOMINIO` (3).

Si la dirección ya entra (dominio concedido, lista estática), la solicitud se
atiende y se le escribe, sin crear otra concesión. Lo demás se queda en la cola
de Ops y el operador recibe el aviso con el motivo.

Si el DNS no contesta no se decide: el job se reintenta y, agotados los
intentos, avisa al operador.

### 2. La contraseña se elige desde el buzón

El alta cerrada acepta una contraseña en el formulario y la activa el enlace del
correo. Con la concesión humana alguien había mirado la solicitud. Con la regla,
un tercero puede pedir acceso con la dirección de otro, darse de alta con ella y
esperar a que el titular pulse «Activar mi cuenta»: la cuenta quedaría con una
contraseña que conoce el tercero.

Por eso la contraseña del formulario **no vale**: se elige al abrir el enlace que
llega al buzón.

**Revisión 2026-12-27.** Esto se hacía solo con lo concedido por una regla, con un
enlace de restablecer. El ataque también valía contra lo que concede una persona,
así que ahora lo hace el enlace de activación, para todos
([RFC 2026-10-21](2026-10-21-rfc-alta-con-contrasena-tras-concesion.md)), y el
camino aparte se retiró.

### 3. Fuera de la petición anónima

El formulario encola un job con el id de la solicitud y nada más. La respuesta y
su tiempo son los mismos se conceda o no, así que el formulario no sirve para
averiguar quién tiene acceso. Al log va el resultado, nunca la dirección ni el
dominio. A quien ya entra se le escribe como mucho una vez al día: repetir el
formulario con su dirección no le llena el buzón.

### 4. Rastro y vuelta atrás

La concesión pasa por la misma transacción que la humana, con su fila de
auditoría obligatoria (ADR-039). El actor es `auto:correo_corporativo` y
`access_grants.granted_by_rule` (v216) guarda la regla, porque `granted_by` es
FK a `users`. Ops muestra «Concedido por la regla automática» y la revoca como
cualquier otra; lo revocado no se vuelve a conceder solo.

`ACCESO_AUTO_CONCEDER=false` apaga la regla sin desplegar y toda solicitud vuelve
a esperar en la cola. No retira lo ya concedido.

## Alternativas consideradas

| Alternativa | Motivo de descarte |
|---|---|
| Conceder el dominio entero al primer correo corporativo | Abre la puerta a toda la empresa por una petición anónima. |
| Comprobar además la web o el NIF de la empresa | No añade seguridad —entra quien controla el buzón— y rechaza a gente real. |
| Un usuario «sistema» en `users` para `granted_by` | Una cuenta que no es de nadie aparece en listados, exportes y permisos. |
| Dejar la contraseña del formulario y endurecer el texto del correo | La defensa dependería de que el titular lo lea. |

## Impacto en invariantes (AGENTS.md §3)

| Invariante | Impacto |
|---|---|
| §3.3 Migraciones append-only | `v216` añade una columna anulable. |
| §3.5 DTOs | `AccessGrantOut` gana `granted_by_rule`, opcional. |
| §3.6 Auth | Más estricta en el alta de quien concedió una regla. |
| §3.9 Un plano de orquestación | Cola a demanda (ADR-028), no un cron nuevo. |

## Riesgos aceptados

- Quien registre un dominio propio con correo puede entrar. También podía antes,
  pidiéndolo bien; ahora lo acotan los topes y queda a la vista en Ops.
- Las listas de correo público y desechable son una copia con fecha: uno nacido
  después puede colarse. Una empresa con su correo en Proton o Zoho espera en la
  cola, porque comparten servidor con los buzones gratuitos.
- El correo que avisa de la concesión sale después de confirmarla. Si el proceso
  muere entre medias, el reintento vuelve a escribir: puede llegar dos veces.
- El dominio de una universidad o de un colegio profesional pasa por
  corporativo: da acceso a personas concretas, no a todo el dominio.
