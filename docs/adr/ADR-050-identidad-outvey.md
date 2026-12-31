---
id: ADR-050
title: "El producto se llama Outvey; lo que ya está conectado conserva el nombre anterior"
status: accepted
date: 2026-12-30
deciders: "Daniel Kalitovics"
supersedes: "[[ADR-015-identidad-tenderflow]]"
tags: [adr]
---

# ADR-050 — El producto se llama Outvey

- **Estado:** aceptado
- **Fecha:** 2026-12-30
- **Sustituye a:** [ADR-015](ADR-015-identidad-tenderflow.md), en el nombre. Que SAP
  es un vertical más, y no un caso especial del motor, sigue vigente.

---

## Contexto

`tenderflow.es` es de otra empresa con un producto del mismo nombre. El propietario
eligió Outvey, y la web, los correos y los PDF ya lo usan.

## Decisión

El producto se llama **Outvey** en todo lo que lee una persona (web, correos, PDF,
API, MCP, calendario, feed, avisos a Slack y Teams, segundo factor), en el código y
en la documentación.

Conserva «TenderFlow» lo que identifica algo ya conectado o guardado. Cambiar la
cadena no lo renombra: rompe la conexión.

| Qué | Por qué se queda |
|---|---|
| Nombre anterior del repositorio, `Dkalds/TenderFlow`, en documentos y enlaces ya publicados | El repositorio es `Dkalds/Outvey`. GitHub redirige la web y git, y nadie debe crear otro con el nombre anterior: cortaría esa redirección. La API responde 301 y nuestro cliente no la sigue, así que el código cita el nombre nuevo |
| Servicios de Render (`TenderFlow`, `tenderflow-mcp` y los de `render.yaml`) y sus direcciones | Render no cambia la dirección al renombrar, y los scrapes van por ese nombre |
| Proyecto de Vercel y organización de Sentry `tenderflow` | Son los de esas cuentas |
| Roles y bases de Postgres `tenderflow*`, y las migraciones | Los roles existen en producción, y una migración integrada no se edita |
| Scopes `tenderflow:leer` y `tenderflow:organizacion`, el recurso `tenderflow://glosario` y el nombre de protocolo del servidor MCP | Los tokens emitidos y los clientes conectados los llevan |
| Claves `tenderflow.*` de bloqueos y ajustes de sesión de Postgres | Dos versiones desplegadas a la vez tienen que pedir el mismo bloqueo, y el disparador del diario lee ese ajuste |
| UID `…@tenderflow` del calendario | Con otro UID, cada cita ya importada se duplica |
| Clave `tenderflow-active-organization` del navegador | Con otra, cada persona pierde la organización que tenía elegida |
| Alias `+tenderflow-recuperacion` | Es el correo de una cuenta de servicio ya creada |
| `User-Agent` `TenderflowBot/1.0` del scraper | Es como los portales oficiales conocen al bot; cambiarlo parecería esquivar su cortafuegos |
| Nombres locales y de herramientas: volumen de Docker, caché de WSL, entorno y rutina de Claude Code, conector de claude.ai | Renombrar el volumen o la caché los deja vacíos; el resto se cambia donde está creado |
| `licitaciones-sap`, el nombre anterior a TenderFlow, en el `type` de los errores de la API, el `User-Agent` de los webhooks y las métricas `licitaciones_sap_*` | Los clientes y los paneles comparan esa cadena |

Los ADR, RFC, planes y especificaciones anteriores no se reescriben.

## Alternativas consideradas

| Alternativa | Motivo de descarte |
|---|---|
| Renombrar también lo de la tabla | Rompe conexiones o datos ya guardados, y casi nada de ello lo ve un cliente |
| Cambiar solo lo que ve el cliente | Deja dos nombres vivos en el código, y cada texto nuevo tiene que adivinar cuál toca |

## Consecuencias

- El segundo factor de una cuenta ya configurada sigue apareciendo como TenderFlow en
  la app del móvil, y su código sigue valiendo.
- El repositorio pasó a `Dkalds/Outvey` el 2026-12-31. En local, `docker compose` nombra
  el volumen de Postgres por la carpeta: una copia clonada como `Outvey` empieza vacía.
