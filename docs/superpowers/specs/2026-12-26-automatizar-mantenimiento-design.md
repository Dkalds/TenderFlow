# Automatizar el mantenimiento manual — diseño (2026-12-26)

**Intención.** Ningún procedimiento recurrente de TenderFlow debe esperar a que
una persona lo lance o lo revise. El propietario pidió automatizar los 19 que
hoy dependen de mano humana. Quedan fuera las tareas de una sola vez (datos
legales, altas de servicios) y las decisiones de los usuarios (go/no-go).

## Reglas comunes

1. **Encendido por defecto, apagable** con un setting o variable de repo, sin
   desplegar código.
2. **Toda decisión automática queda registrada** con la regla que la tomó
   (`auto:<regla>`) y se puede deshacer. Una decisión humana previa nunca se pisa.
3. **Ante la duda, no inventa.** Lo que ninguna regla resuelve toma el camino
   que menos daño hace (separar, no fusionar; no activar; no conceder) o espera,
   y se dice.
4. **Presupuesto por pasada** (tiempo y filas): el cierre de `scrape-daily` tiene
   45 min para todo. Un paso nuevo del cierre es `advisory`.
5. **Sin credencial, degrada con aviso visible**, nunca en silencio ni en rojo
   permanente.
6. Reparaciones masivas de datos ya escritos: primero recuento, y la escritura
   la lanza el propietario una vez. Lo nuevo entra ya bien.

## Lotes y decisiones

### A · Empresas dudosas (1)
- Un NIF enmascarado o de relleno no es identidad: no une, no se cachea como
  clave y no se guarda como NIF canónico.
- Mismo nombre normalizado y NIF compatible (coinciden los dígitos visibles) →
  unir. Dos NIF completos y distintos → empresas separadas. Resto: nombre
  idéntico y sociedad → unir; si no, separar.
- La cola se resuelve sola en cada pasada. Separar las fichas ya mezcladas es
  una operación con recuento previo.

### B · Duplicadas, órganos y reportes (2, 3, 4)
- Duplicadas: la confirmación añade importe, adjudicatario y fechas a la clave
  existente; dos señales independientes a favor confirman, una contradicción
  dura descarta.
- Órganos: mismas ideas que A con las reglas del maestro de órganos (ADR-032).
- Reportes «dato mal»: se relee la fuente, se corrige si la fuente dice otra
  cosa, se cierra con el motivo y se responde a quien reportó.

### C · Etiquetas TI y diccionario (5, 6)
- Dos pasadas LLM independientes; si coinciden, etiqueta `llm_consenso`, con
  origen propio y nunca mezclada con `human`. Solo cuenta para evaluar mientras
  su acuerdo medido contra las etiquetas humanas supere un umbral.
- Diccionario: se proponen términos desde el corpus, se mide su impacto y solo
  se aplican solos los que pasan un umbral de precisión; reversibles.

### D · Activación de modelos (7)
- El candidato que pasa el gate y tiene su artefacto publicado se activa solo.
  Un vigilante compara el modelo activo con el anterior y revierte si empeora.

### E · Reproceso e ingestas fallidas (9, 10)
- Cada regla o lector declara una versión; subirla en el código hace que lo
  escrito con la anterior se reprocese en segundo plano, por trozos y con cursor.
- Una entrada agotada de la DLQ se cierra si el dato ya entró por otra vía; si
  no, se relee su mes o página; lo irrecuperable se descarta con motivo.

### F · Entrega y dependencias (11, 12, 13)
- CI verde en `master` → plan de migración → aplicar solo si es aditiva →
  permisos del MCP → deploy del commit exacto → verificación → vuelta atrás al
  commit anterior si falla. Una migración destructiva se para y avisa.
- Renovate fusiona solo parches y menores con CI en verde y antigüedad mínima;
  mayores y librerías que atan artefactos de modelo, a mano.
- Revisa ADR-041 y la cabecera de `migrate.yml` (migrar era manual a propósito).

### G · Secretos y auditoría (14, 16)
- La antigüedad se mide sola: cada proceso guarda una huella con sal de los
  secretos que ve; si no cambia en 90 días, avisa con los pasos exactos.
- Se rota sin manos lo que el propio sistema emite. Lo que emite un tercero sin
  API (Gmail, NVIDIA) se avisa.
- La cadena de auditoría se verifica en una pasada periódica, con alerta.

### H · Correo y acceso (15, 19)
- Webhook firmado de rebotes y quejas, lista de supresión y pausa de avisos.
- Acceso: se concede solo, al **correo** y nunca al dominio, si el dominio es
  corporativo y recibe correo, con tope diario. Correo público: sigue en cola.
  Lleva RFC (AGENTS.md §5).

### I · Turnos, simulacro e informe (8, 17, 18)
- El proceso de la API, siempre encendido, vigila los turnos de Actions y relanza
  los que GitHub descarta. Solo dispara workflows: el plano sigue siendo uno
  (ADR-012).
- Simulacro mensual: copia lógica de producción a un Postgres efímero, se
  restaura, se comprueba y se cronometra. No sustituye a las copias de Supabase.
- Informe mensual de costes y SLO desde la base y las API disponibles, por
  correo; lo que no se pueda medir se declara sin medir.

## Alternativas descartadas

- **Un motor genérico de reglas o de tareas** para los 19: cada caso ya tiene su
  módulo, y el cierre de la pasada, la cola y los workflows ya orquestan.
- **Pagar un worker o un cron externo** para los turnos: el propietario decidió el
  2026-11-10 no pagarlo, y la API ya está siempre encendida.
- **`pg_cron` + `pg_net`** para lanzar los turnos: exige guardar un token de
  GitHub dentro de la base y DDL fuera de Alembic.
