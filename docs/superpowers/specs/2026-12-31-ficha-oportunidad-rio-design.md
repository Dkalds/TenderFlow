# La ficha de una oportunidad: un río en cinco vistas

- **Fecha:** 2026-12-31
- **Estado:** aprobado por el propietario el 2026-12-31.
- **Maqueta:** canvas de Claude Design
  [«Ficha de la oportunidad · propuesta»](https://claude.ai/artifact/9E9tdC557TLzfueCqbNra5)
  (privado, del propietario). Manda en lo visual; donde discrepe de este documento
  en comportamiento o en cifras, manda este
- **Relacionado:** CU-05, CU-06, CU-07, CU-27, CU-35, CU-37, CU-40 y CU-44; ADR-014 (el
  frontend no fabrica cifras), [DESIGN.md](../../../DESIGN.md) y el río de «En juego»

## 1. Qué se quiere y por qué

**Lo pedido.** La información de la ficha «está muy dispersa»: se han ido añadiendo
bloques y los datos no guardan coherencia entre sí. El propietario quiere unificarlos,
presentarlos «de una forma muy, muy visual» y que quien la usa sepa dónde está cada cosa.

**Qué pasa hoy.** Seis pestañas que no son una clasificación: «Resumen» lleva trece
bloques; el encaje se reparte entre Resumen, Pliego y Expediente; la oferta, entre
Resumen (kit, tareas, entrega), Pliego (guion), Precio y Adjuntos; y el precio previsto
sale en tres sitios.

**Metas**

1. Cinco preguntas, cinco sitios: ¿vamos?, ¿encajamos?, ¿a cuánto?, ¿está lista?, ¿qué es?
2. Cada vista se entiende sin leer el detalle: una frase, un dibujo y debajo lo que se toca.
3. Lo común (qué es, cuánto vale, cuándo cierra, quién la lleva, la conversación) está
   siempre en el mismo sitio.
4. Nada de lo que hoy se puede hacer se pierde, y ningún enlace guardado se rompe.

**No son metas:** cambiar el flujo de fases, las reglas de la API o cómo se puntúa.

**Sería un fracaso** un dibujo que esconda un plazo, que afirme una cifra que la API no
da, o que obligue a pasar por él a quien usa teclado o lector de pantalla.

## 2. Enfoques considerados

| | A. Ordenar las seis pestañas | B. Una sola página con índice | **C. El mismo río, cinco vistas** |
|---|---|---|---|
| A favor | Poco cambio | Todo a la vista | Un sitio por pregunta y continuidad con «En juego» |
| En contra | Sigue sin decir nada de un vistazo | Trece bloques en fila otra vez | Hay que mover bloques y sus enlaces |

**Elegido: C**, por el propietario, sobre la maqueta.

## 3. Cómo queda

### 3.1 Siempre a la vista (cabecera sobre el marco)

- **Barra pegada arriba:** volver, órgano y lote; las cinco vistas, cada una con su cifra;
  Conversación (con su recuento), Preguntar y ⋯ (Presentar al comité, Descargar PDF,
  Ver la licitación, Cambiar responsable, Editar todos los campos, Retirar).
- **La frase:** una línea en claro y otra en verde, o en amarillo si algo te espera.
  Debajo, el título del expediente (es el `h1`), y los botones de la vista.
- **A la derecha:** importe, plazo y responsable, que se edita ahí.
- **El dibujo**, que cambia de forma al cambiar de vista.

| Vista | Cifra | Dibujo | Debajo |
|---|---|---|---|
| Resumen | la fase | cinco fases, el dique del Go/No-Go y la boya donde está | «Para decidir» (los cinco criterios) y «Lo siguiente» |
| Encaje | cumple / contrastados | un puente por requisito: entero, roto o por comprobar | lo que piden frente a lo que tenéis, el requisito elegido, preguntas al órgano, socios |
| Precio | la oferta prevista | más ancho donde se adjudica más; la boya es vuestra oferta | de qué está hecho, cómo se gana, contra quién |
| Oferta | listos / total | los días que quedan, con cada documento en el suyo | sobres, control de entrega, guion, archivos |
| Expediente | la duración | del anuncio a los años de contrato | el contrato, si lo ganáis, documentos y cambios |

**Conversación e historial** es un panel lateral que se abre desde cualquier vista.

### 3.2 Enlaces

`?tab=` se conserva. Valores: `resumen` (por defecto), `encaje`, `precio`, `oferta`,
`expediente`. Los de antes siguen entrando: `pliego` → Encaje, `adjuntos` → Oferta,
`conversacion` → la conversación abierta. `#tareas-oferta` abre las tareas en Resumen.

### 3.3 De dónde sale cada cosa

Ninguna cifra se calcula en el navegador; del dibujo, solo la geometría.

- **Fase y botones:** `salidaDeFase` y las reglas de `_lib/flujo.ts`, como hoy. En
  «Decisión», Go y No-Go piden su motivo y mueven la oportunidad en un solo cambio.
- **Encaje:** el contraste (`ChecklistItem`): `requisito`, `veredicto`, `dato_organizacion`
  y sus citas. Un «cumple» sin cita sigue saliendo como «por comprobar».
- **Precio:** el ancho sale de los percentiles p10–p90 de la baja; el coste, de
  `resumen.baja_equilibrio`; los precios con su margen, de `margenes`.
- **Oferta:** el kit (`sobre`, `listo`, `tarea_vence`) y el control de entrega.
- **Expediente:** el anuncio, la adjudicación prevista y la ficha del pliego
  (`service_levels`, `penalties`, `guarantees`).

### 3.4 Lo que la maqueta simplificaba

- **La boya no va a cualquier precio.** El margen lo calcula la API, así que se para en los
  precios que ella da: la oferta prevista, los escenarios y los pasos del simulador. El
  importe exacto se escribe en su editor.
- **«Ir en UTE» no se guarda:** no hay dato que lo diga. Se ofrecen los socios sugeridos.
- **La frase no lleva el nombre del cliente:** los órganos reales no se acortan de forma
  fiable. Lo dicen la barra y el título, siempre en su sitio.
- **Los festivos no se dibujan:** la API no los da. El río se estrecha en fin de semana.
- **El importe por año no se escribe:** nadie lo publica.

### 3.5 Vacíos, errores y tamaños

- Sin dato, el río es un hilo y la frase dice qué falta y cómo se consigue («Aún no se ha
  leído el pliego»). Un error lo dice en la vista, con «Reintentar»; no tira la ficha.
- El dibujo no es la única vía: todo lo que enseña está también en el detalle. Sus botones
  tienen nombre accesible, y con movimiento reducido cambia de golpe.
- Desde `lg`, el río va tumbado; en móvil baja por la izquierda con sus rótulos al lado; en
  tableta quedan la frase y el detalle.
- Cerrada: la frase dice el resultado y el agua llega al mar; retirada, se corta en la última
  fase que pisó (con un No-Go, el dique) y la boya queda en seco sobre «Retirada».
