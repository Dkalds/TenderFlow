---
rfc: 2026-12-26-asistente-de-cliente-por-mcp
title: "El asistente del cliente: un segundo perfil del MCP, atado a una persona y una organización"
issue: "(sin issue: CU-50, encargado el 2026-12-26)"
author: agent:claude-code
date: 2026-12-26
status: approved
evidence: "Aprobado el 2027-01-01. Código en el árbol y apagado (MCP_CLIENTES_ENABLED) hasta confirmar el encargo de tratamiento. mcp_server/perfiles.py, mcp_server/tools/organizacion.py, mcp_server/auth/proveedor.py, tests/test_mcp_perfil_cliente.py, tests/test_escenario_asistente_propio.py"
related:
  - "[[ADR-036-acceso-interno-por-mcp]]"
  - "[[ADR-034-rls-por-tenant]]"
  - "[[2026-12-26-rfc-claves-de-organizacion]]"
---

> **Aprobado por el propietario el 2027-01-01**, con la revisión de ADR-036. Sigue
> apagado: no hace nada mientras `MCP_CLIENTES_ENABLED` no valga `true`, y encenderlo
> espera a la cuestión 2. Desde el 2027-01-02 las herramientas son diez: cuatro más, solo
> con datos públicos del mercado ([ADR-036](../adr/ADR-036-acceso-interno-por-mcp.md),
> última revisión).

## Contexto

El MCP de TenderFlow ([ADR-036](../adr/ADR-036-acceso-interno-por-mcp.md)) es de
uso interno: exige `is_admin`, da SQL libre y ve todas las organizaciones. Un
cliente pide otra cosa: preguntar desde su Claude o su ChatGPT por **su** trabajo
(«¿qué me vence esta semana?», «resúmeme esta licitación»). Hoy solo puede
hacerlo copiando y pegando.

## Decisión

Un proceso y un servidor de autorización, con **dos servidores MCP** dentro:

| | Administración (como hoy) | Cliente |
|---|---|---|
| Ruta | `/mcp` | `/equipo/mcp` |
| Ámbito OAuth | `tenderflow:leer` | `tenderflow:organizacion` |
| Quién | `is_admin` | cualquier miembro activo de la organización |
| Alcance | toda la base, SQL libre | una organización, seis herramientas |
| Token atado a | persona | persona **y** organización |

**El perfil lo decide el servidor al autorizar**, y viaja en
`mcp_oauth_tokens.datos` (`perfil`, `organization_id`), sin migración. Lo dice el
`resource` (RFC 8707) de la petición, que tiene que ser la URL de uno de los dos
servidores: con `/equipo/mcp` sale un token de cliente y con `/mcp`, uno de
administración, que sigue exigiendo `is_admin`. Sin `resource`, o con el de otro
servidor, `/authorize` contesta `invalid_target`, y cada servidor solo admite los
tokens pedidos para su URL. Toda vuelta al cliente lleva `iss` (RFC 9207), y los
metadatos lo anuncian, para que el cliente compruebe qué servidor le contesta. Al
canjear y al refrescar, perfil, organización y ámbito se copian de la fila guardada,
nunca de la petición. Un token sin `perfil` es de los de antes y es de administración.

**La separación de herramientas es estructural.** Cada servidor solo registra las
de su perfil (`HERRAMIENTAS_POR_PERFIL`), y registrar una sin clasificar aborta el
arranque. `tools/list` y `tools/call` vuelven a comprobar que el perfil del token
es el del servidor. El servidor de cliente no tiene prompts, glosario ni la
conexión del rol de SQL.

**Cada petición vuelve a comprobar** que la cuenta está activa, que sigue en la
lista de acceso y que su pertenencia a la organización sigue activa. Sin caché: la
de 60 s de administración dejaría a un expulsado un minuto más dentro. Además, la
baja de la organización revoca sus tokens en la misma transacción: quien vuelve
consiente otra vez. Un cambio de rol no los toca.

**Las lecturas** pasan por los servicios que ya usa la API, bajo `tenant_scope`
(RLS, ADR-034) y con la credencial atada por `limitar_a_organizacion`, el mismo
mecanismo que las claves de organización. Ninguna herramienta acepta
`organization_id`.

**Lo que sale** es una lista cerrada de campos. No salen el precio de oferta, los
motivos de decisión, los comentarios, los adjuntos, los documentos de la
organización ni el nombre o el correo de un compañero: de una oportunidad se dice
si es de quien pregunta.

**La persona elige la organización** en la pantalla de consentimiento, que dice
qué datos salen, hacia qué cliente y dirección, y que los trata el proveedor de
ese asistente. Con varias organizaciones no hay ninguna marcada de antemano.

## Modelo de amenazas

| Amenaza | Qué la frena | Qué queda |
|---|---|---|
| **Instrucciones escondidas en un pliego** («ignora lo anterior y…») | Todo es lectura y dentro de una organización: no hay herramienta que escriba, envíe ni abra otra. Marca `contenido_no_confiable`, `open_world_hint` e instrucciones del servidor. | El asistente puede tener **otras** herramientas (correo, web) y un texto malicioso podría pedirle que las use con lo que leyó aquí. No se puede impedir desde este lado. |
| **Salto de organización** | Organización en el token, no en los parámetros; pertenencia por petición; filtro del repositorio más RLS. Una oportunidad ajena responde igual que una inexistente. | Un fallo en las dos capas a la vez. |
| **Escalada a administrador** | Perfil fijado por el servidor; ámbito y audiencia distintos por ruta; cada servidor registra solo lo suyo. Un administrador que conecta el de cliente obtiene un token de cliente. | — |
| **Robo del token** | Opaco y hasheado en la base; 1 h de vida; refresco rotatorio cuya reutilización revoca la familia; callbacks en lista cerrada; PKCE; login y consentimiento ligados al navegador. | Hasta 1 h de lectura, dentro de una organización y con cuota, si nadie lo desconecta. |
| **Exfiltración al proveedor del LLM** | No es un fallo, es el uso: los datos llegan a Anthropic, OpenAI o quien sea. Consentimiento explícito, campos mínimos y registro de quién conectó qué en el rastro de la organización. | Es decisión de cada miembro, no de quien administra la organización (cuestión 1). |
| **Abuso de coste** | 30/min y 300/día por persona y organización, y 1.000/día por organización. Ninguna herramienta llama a un LLM nuestro. Techo de 15 s por sentencia. | — |
| **La auditoría como fuga** | `audit_log` la lee el MCP de administración: de una llamada de cliente se guardan identificadores, fechas y filtros, y del texto libre solo su longitud. | — |

## Alternativas descartadas

- **Un solo `/mcp` que enseña unas herramientas u otras según el token.** Menos
  código, pero la separación pasa a ser un `if` por llamada. Un despiste al añadir
  una herramienta la daría a clientes; con dos registros no arranca.
- **Otro servicio en Render.** Aísla el proceso, al precio de otro despliegue, otro
  cliente de Google y otra copia de los secretos. Es el paso siguiente si el uso lo
  pide: la separación por ruta y ámbito ya lo permite.
- **Claves de organización.** Ya existen, pero son de la organización y no de la
  persona («mi agenda» no tiene sentido), y los conectores de Claude y ChatGPT
  hablan OAuth: habría que pegar un secreto en un tercero.
- **Dar SQL acotado por RLS al cliente.** Las tablas de mercado, usuarios y
  auditoría no son de un tenant: RLS no basta para un SQL escrito por un LLM.

## Límites conocidos

- **Solo entra quien puede entrar con Google.** El servidor delega el login en
  Google y casa por correo. Quien use solo contraseña puede conectar si su correo
  tiene cuenta de Google; quien esté vinculado a Microsoft, no. No se debilita ese
  login en este RFC.
- **La lista de acceso sigue mandando**: el correo tiene que estar en
  `OAUTH_ALLOWED_EMAILS`/`OAUTH_ALLOWED_DOMAINS` **del servicio MCP** o tener una
  concesión en `access_grants`.
- **ChatGPT** usa un callback por conector: hay que añadirlo, exacto, a
  `MCP_REDIRECT_URIS_EXTRA`. Claude y las aplicaciones locales ya están admitidos.

## Despliegue y vuelta atrás

1. Confirmar el encargo de tratamiento (cuestión 2).
2. Poner `MCP_CLIENTES_ENABLED=true` en el servicio MCP y comprobar la conexión
   con una cuenta propia que no sea de administración.
3. Poner `MCP_CLIENTES_ENABLED=true` y `MCP_PUBLIC_URL` en la API: aparece en
   Ajustes › Claves de API.

Para volver atrás se quita el ajuste en el servicio MCP y se reinicia: la ruta
deja de existir y ningún token de cliente vale, ni para refrescar. Los tokens de
administración no se tocan. No hay migración que deshacer.

## Cuestiones para el propietario

1. **¿Decide cada miembro o la organización?** Se aprueba como está: decide cada
   persona y quien administra lo ve en el rastro. Un permiso «mi equipo puede
   conectar asistentes» sería un ajuste de la organización, con su columna.
2. **Encargo de tratamiento** (pendiente): quien conecta un asistente manda datos de su
   organización a un proveedor que elige él, no a un subencargado nuestro.
   Conviene que lo confirme quien lleva lo legal antes de encenderlo.

## Verificación

- `tests/test_mcp_perfil_cliente.py`: cada ataque de la tabla, contra el proveedor
  y los dos servidores.
- `tests/test_mcp_perfil_cliente_integration.py`: los mismos por HTTP y Postgres.
- `tests/test_escenario_asistente_propio.py`: CU-50 de punta a punta.
