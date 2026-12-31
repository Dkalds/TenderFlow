# Órganos, un solo apartado

Aprobado por el propietario el 2026-12-31 sobre el
[canvas](https://claude.ai/artifact/8z9DSaEZ8WvTRwmfFCBP9S), que manda en lo visual.

## Para qué

Los órganos se miran en dos sitios que no se nombran entre sí: Cuentas (los que sigue
el equipo) y Mercado › Órganos (el reparto). Quien entra en Cuentas espera verlos
todos, y quien está en Mercado no sabe cuáles sigue.

## Qué cambia

**Navegación**

- «Órganos» (`/organos`) ocupa el sitio de Cuentas. Mercado deja de tener la vista
  Órganos. Tres pestañas en `?vista=`: `seguidos` (por defecto), `todos` y `reparto`.
- La ficha es `/organos/ficha?organo=<nombre>` o `?cuenta=<id>`. El nombre viaja en la
  consulta porque es lo que ya tienen todos los enlaces del producto y porque 32
  nombres llevan una barra.
- Todas las direcciones viejas llevan a su sitio: `/cuentas`, `/cuentas/{id}`,
  `/mercado?vista=organos` y la misma con `organo_q`.
- La barra de ámbito sale en Todos y en Reparto, no en Seguidos ni en la ficha.

**Seguidos.** Un cliente por fila: nombre, etiquetas, abiertas, contratos que vencen en
12 meses, una franja con esos 12 meses (punto, cierra un plazo; raya, vence un
contrato), lo último que publicó y el botón.

**Todos.** Los 4.866 órganos con licitaciones en el producto, con búsqueda, orden por
columna y «Mostrar más». Escribir en la búsqueda lleva a esta pestaña.

**Reparto del mercado.** Titular, licitaciones o importe, mapa de los 50 mayores con
los seguidos destacados, panel del elegido y rejilla de concentración.

**Ficha, se siga o no.** Seis cifras por órgano, sin sumar entre órganos (ADR-014);
los próximos 12 meses en una línea y en una lista; «Tu equipo» y «Cómo contrata».

**Un solo verbo.** «Seguir» y «Siguiendo», el mismo botón en todas partes y siempre con
«Deshacer». Desaparece «Nueva cuenta»: juntar varios órganos en un cliente, ponerle
nombre, nota y etiquetas se hace en su ficha.

- En una fila de Todos o de Reparto, dejar de seguir quita **ese** órgano; en Seguidos y
  en la ficha, el cliente entero.
- Quien solo puede leer ve el estado y no el botón.

## De dónde salen los datos

- **Un órgano es su nombre plegado** (`organo_norm`), como en Cuentas y en los avisos.
  Es lo que hace que Todos, Seguidos, la ficha y el aviso cuenten lo mismo.
- **Qué licitaciones cuentan**: las que enseña el producto (`universo_producto_sql`),
  sin duplicados confirmados y sin las publicaciones agregadas de PSCP (`AGR`), que son
  listas de contratos ya celebrados: con ellas, nueve de los diez órganos que más
  publican serían catalanes, siete de ellos universidades.
- Esto **amplía lo que cuentan Cuentas y sus avisos**, que solo miraban
  `technology_observed`: dejaban fuera PSCP cuando guardaba el censo catalán entero, y
  ese censo ya se purgó. Quien sigue a un órgano catalán recibirá sus publicaciones,
  que es lo que promete la pantalla.
- **«Publicó» y «lo último que ha publicado»** salen de la fecha de publicación, no de
  cuándo entró en la base: una carga de histórico diría «hoy» de algo de hace un año.
- **La lista completa se calcula con la ingesta** (`Precalculo`): medido en producción,
  2,5 s las publicaciones y 2,2 s los vencimientos. Con ámbito puesto se calcula al
  pedirla y se guarda hasta la siguiente ingesta.

API, todo aditivo:

| Operación | Para qué |
|---|---|
| `GET /organos` | La lista, con ámbito, búsqueda, orden y página, y los totales y la concentración del Reparto. No depende de quién pregunta: lo que se sigue lo cruza la pantalla con sus cuentas |
| `GET /organos/ficha` | Cifras por órgano, fechas de los 12 meses, cuenta y oportunidades |
| `GET /cuentas/resumen` | Gana las fechas de la franja y la última publicación |

«Cómo contrata» usa `GET /analytics/organos/{organo}`, que ya existe, y conserva lo que
hoy enseña (peso del precio, solvencia, modificaciones, mejor puntuadas).

## Qué no cambia

- `/cuentas` de la API, sus tablas y sus permisos. No hay migración.
- `GET /analytics/organos`, que sigue en el contrato público.
- El resto de Mercado.

## Caminos considerados

1. **Un apartado que reúne los dos (elegido).** Una pregunta, un sitio.
2. **Dejar los dos y explicar la diferencia.** Más barato, pero el usuario seguiría
   teniendo que saber de antemano en cuál mirar.
3. **Identificar al órgano por el maestro (`organo_id`).** Uniría los 98 que publican
   con dos o tres nombres (RTVE entre ellos). Descartado aquí: el maestro tiene filas
   mal asignadas (en el de Renfe hay una del Port de Barcelona), y avisos y cuentas
   casan por nombre, así que la lista diría un número y el seguimiento otro. Esos
   nombres se juntan en un cliente desde la ficha, que los sugiere.
