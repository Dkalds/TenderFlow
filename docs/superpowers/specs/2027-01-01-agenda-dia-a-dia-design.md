# La Agenda, día a día: diseño

- **Fecha:** 2027-01-01
- **Estado:** aprobado por el propietario el 2027-01-01 (eligió la opción A)
- **Maqueta:** canvas [«Agenda · propuesta»](https://claude.ai/artifact/VAhpWuvjA1WhnDeqohX6r1)
  (privado, del propietario). Manda en lo visual; en comportamiento y en cifras
  manda este documento
- **Sustituye a:** la vista Pendiente de
  [2026-12-31-agenda-abanico-design.md](2026-12-31-agenda-abanico-design.md)
- **Relacionado:** CU-08, CU-42, CU-43 y CU-49; ADR-014 (el frontend no fabrica
  cifras ni clasifica), [DESIGN.md](../../../DESIGN.md)

## 1. Qué se quiere y por qué

El abanico es visual, pero no dice qué se está viendo ni qué viene los próximos
días: diecisiete tiras, una sola abierta y las marcas explicadas al pie. Quien
entra tiene que saber, sin pulsar nada, **qué toca hoy, qué cierra esta semana y
qué hacer con cada cosa**.

**No son metas:** Renovaciones, la lista (`?lista=1`) ni la API. **Sería un
fracaso** que un plazo dejara de verse o que hubiera que aprender un código de
colores para leer la pantalla.

## 2. Enfoques considerados

1. **Día a día** (elegido): titular, tira de 14 días y la lista por días. Se lee
   de arriba abajo y cada fila dice qué hacer. Ocupa más alto.
2. **Calendario:** dos semanas en rejilla y un detalle al lado. Enseña la forma
   del mes, pero las casillas no caben con texto y la acción queda a un clic.
3. **Arreglar el abanico** con rótulos y una leyenda: no cambia que solo se vea
   un día cada vez.

## 3. Cómo es

**Banda de marco.** Un titular de dos líneas dice qué hay hoy y cuántas
licitaciones cierran en siete días; una frase, cuántas son ofertas por presentar
y por decidir, el dinero en juego y la primera en cerrar. A la derecha, si algo
de la semana está sin decidir, un botón lleva a la primera.

**Tira de 14 días**, en dos filas de siete rotuladas por fechas («Del 1 al 7 de
enero»), desde hoy. Cada día cuenta lo que tiene: «1 decidir» en amarillo, «1
oferta» en menta, tareas y plazos en texto. Pulsar uno lleva a su bloque y lo
marca. En móvil, la primera semana con solo las cifras, una leyenda y un botón
para la segunda.

**Filtros:** Todo, Por decidir, Por presentar, Tareas y plazos, y Solo míos. Los
contadores que llegan por enlace (`plazo_semana`, `accion_vencida`, `sin_paso`,
`plazo_pasado`) salen como un filtro más, ya puesto.

**La lista por días**, en un panel: Atrasado, Hoy (siempre), «Pasó el plazo»,
mañana, los demás días con algo y los huecos dichos («Nada del viernes 15 al
domingo 17»); pasados los 14 días, un bloque por fecha; al final, lo que no tiene
fecha. Cada fila: icono o casilla, qué hacer, de quién es, importe, hora y **un**
botón.

**Al lado** (debajo si no cabe), lo que no es de un día: «Presentadas, a la
espera» y «Contratos por renovar».

**Al pie:** los contratos que aún no piden nada, lo que falta por triar y «Ver en
lista».

## 4. Reglas

- El tramo, los días, el orden entre días y los contadores vienen de la API. Aquí
  solo se reparte y se cuentan filas de un conjunto que llega entero; si llega
  recortado, se avisa.
- Una sola función dice qué clase es cada fila; de ella salen la tira, el
  titular, los filtros y los iconos.
- Las tareas se completan desde su casilla, con deshacer. Retirar pregunta la
  causa. «Sí, presentada» lleva a la ficha, que pide fecha y precio.
- Un día muestra ocho filas, y «Pasó el plazo», tres; el resto, tras un botón que
  dice cuántas son.
- La tira es una sola parada de tabulador y se recorre con las flechas. Al
  resolver una fila, el foco pasa a la siguiente.
- Los atajos J/K/S/X/C siguen solo en la lista, que es donde hay una fila
  seleccionada.

**Lo que cambia respecto a la maqueta:** los rótulos «Esta semana / La que viene»
son fechas, porque la tira empieza hoy y no el lunes; y los nombres de los órganos
van sin artículo («Presentar la oferta · Ministerio de Hacienda»), que no se puede
acertar siempre.
