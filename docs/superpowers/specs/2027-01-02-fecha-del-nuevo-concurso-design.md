# Cuándo sale de verdad el nuevo concurso de un contrato que vence: diseño

- **Fecha:** 2027-01-02
- **Estado:** aprobado por el propietario el 2027-01-02, las dos entregas
- **Relacionado:** CU-08, CU-43; ADR-014 (cada cifra con su muestra), ADR-022 (SQL en
  `db/`), ADR-049 (cada umbral tiene consecuencia)

## 1. Qué se quiere y por qué

**Para qué.** Llegar al órgano antes que los demás. Para eso hay que saber cuándo
sale el concurso siguiente, no solo cuándo acaba el contrato.

**Qué pasa hoy.** Cartera y Agenda esperan el nuevo concurso entre 6 y 3 meses antes
del fin (`MESES_ANTES_RELICITACION`, en `services/cartera.py`). Es una regla escrita a
mano, y no cuenta las prórrogas.

**Lo medido en producción (2027-01-02).** 345 contratos de servicios informáticos
(CPV 72) de 187 órganos que volvieron a salir con un título casi igual. Meses entre el
fin y la publicación del concurso siguiente:

| Prórroga prevista | Casos | 1 de cada 4 antes de | Mitad | 3 de cada 4 antes de | La regla de hoy acierta |
|---|---|---|---|---|---|
| Ninguna | 156 | −1,1 | 0,2 | 2,8 | 8 % |
| Parcial | 35 | −2,0 | 0,6 | 6,4 | 6 % |
| Una igual al contrato | 91 | 5,0 | 10,6 | 14,1 | 2 % |
| Varias | 63 | 0,0 | 13,5 | 24,8 | 6 % |

- La prórroga sale de un dato publicado: el valor estimado la incluye y el presupuesto
  base no. El cociente entre los dos dice cuánto puede alargarse el contrato.
- El error medio baja de 12,2 a 7,7 meses, calculado siempre en órganos que no se
  usaron para aprender.
- No lo causan las parejas mal hechas: con títulos casi idénticos (209 casos) sale el
  mismo patrón.
- En los próximos 12 meses acaban unos 3.300 contratos de este CPV, y 1.548 tienen al
  menos una prórroga prevista.

**Metas**

1. Que la fecha esperada salga de lo que ha pasado, con su muestra a la vista.
2. Que un contrato en prórroga no desaparezca justo cuando se acerca su concurso.
3. Que no se diga «se espera en mayo» de un concurso que ya ha salido.

**No son metas:** predecir quién gana, si se volverá a licitar o por cuánto; cambiar los
avisos de 12, 6, 3 y 1 meses antes del fin.

**Sería un fracaso** aunque funcione: una fecha suelta que se lea como un compromiso.

## 2. Enfoques considerados

| | A. Sumar la prórroga al fin | **B. Tabla de lo observado, por tipo de prórroga** | C. Modelo entrenado |
|---|---|---|---|
| Error medio | 10,0 meses | **7,7 meses** | Sin medir |
| A favor | Una línea de código | Explicable, sin artefacto ni activación; se pone al día sola | Podría usar órgano, importe y mes |
| En contra | Supone que siempre se agotan las prórrogas | Mismo intervalo para todos los de un grupo | 345 casos son pocos para entrenarlo y validarlo |

**Elegido: B**, que el propietario aceptó como punto de partida. C se plantea cuando
haya 1.500 parejas con dato de prórroga, y solo sustituye a B si baja su error más que
la dispersión entre particiones, como ya se exige a los modelos de baja y retención.

## 3. Qué se ve

Un contrato que acaba el 30 de junio de 2027 con una prórroga prevista de un año:

```
Hoy       Nuevo concurso   dic 2026 – mar 2027

Con esto  Nuevo concurso   hacia may 2028
                           entre nov 2027 y sep 2028 · estimación
          Por qué: admite prórroga. La mitad de 91 contratos parecidos
          salió en ese margen, si volvió a salir.
```

- **Ya ha salido:** si el concurso siguiente está publicado, no hay estimación, hay un
  enlace: «Ya ha salido: ver el concurso».
- **Sin estimar:** acuerdos marco, sistemas dinámicos, contratos sin fecha de fin y
  cualquier caso sin muestra. La regla fija desaparece; no queda de respaldo.

### Entrega 1 — Cartera y Agenda

- «Nuevo concurso» enseña la estimación en la ficha y la lista de Contratos, en su barra
  de tiempo y en la Agenda.
- La Agenda lo pide **tres meses antes** de que empiece el margen, no al empezar: uno de
  cada cuatro sale antes, y preparar lleva tiempo.
- Un contrato con el margen todavía abierto **sigue vivo aunque su fecha de fin haya
  pasado**. Hoy se da por terminado ese día y deja de pedir la renovación, que es cuando
  más falta hace en los que tienen prórroga.

### Entrega 2 — Renovaciones

- Cada fila enseña cuándo se espera el concurso, o que ya ha salido.
- La lista incluye, marcados «en prórroga», los contratos cuya fecha de fin ha pasado
  pero cuya prórroga puede seguir viva. Hoy no se ven: son 1.221 de CPV 72 que acabaron
  en los últimos 12 meses, contando alguno cuyo concurso ya salió. Un filtro los quita.
- Se puede ordenar por la fecha esperada del concurso.
- Los avisos y las cifras de cabecera siguen contando por fecha de fin, como ahora.

## 4. Reglas

1. **Prórroga pendiente** = (inicio + duración × valor estimado / base sin IVA) − fin
   actual. Así, una prórroga ya aplicada o una fecha puesta a mano se descuentan solas.
   Sin inicio, se usa fin + duración × (cociente − 1), y solo si el fin no viene de una
   prórroga ni está puesto a mano.
2. **Grupos** por prórroga pendiente entre duración: ninguna (menos de 0,15), parcial
   (hasta 0,6), una (hasta 1,3) y varias. Sin base o sin valor estimado, grupo propio
   «sin dato»: es el caso de toda la PSCP catalana, que no los publica.
3. **Pareja** = mismo órgano, mismo CPV-4, título parecido y publicado al menos 180 días
   después del primero. Se reutilizan el parecido de títulos y los descartes que ya
   están auditados en `services/ml/retencion_labels.py` (marcos, contratos paralelos,
   centrales de compras). Cambia una cosa: aquí cuenta la **publicación** del siguiente,
   no su adjudicación, y sin tope de 18 meses.
4. **Se publican** la mitad (p50) y el margen p25–p75, con su número de casos. Es la misma
   forma que ya tiene la fecha prevista de adjudicación.
5. **Mínimo 30 parejas por grupo.** Con menos, «Sin estimar».
6. **Control en cada pasada:** se mide el error en órganos apartados, el de la tabla y el
   de la regla de 6 a 3 meses. Si la tabla no gana, no se publica y queda avisado en el
   log. Los dos errores y el número de casos se guardan junto a la tabla.

## 5. Por dónde va

- **SQL nuevo en `db/repositories/`:** una fila por expediente con órgano, CPV, título,
  publicación, inicio, fin, duración, base y valor estimado.
- **`services/relicitacion.py`, nuevo:** el grupo, el margen y el cálculo de la tabla.
  `ventana_relicitacion` y su constante salen de `services/cartera.py`.
- **Cálculo** como una pieza más de `services/precalculo.py`, en `_filas_de_servicios`.
  Sin tabla nueva ni migración. Guarda la tabla por grupos y los contratos vigentes cuyo
  concurso ya ha salido.
- **Lectura** solo de lo precalculado. Si falta o ha caducado, «Sin estimar»: una
  petición nunca recorre el histórico.
- **API:** `relicitacion_desde` y `relicitacion_hasta` siguen significando «entre qué
  fechas se espera», con mejor cálculo. Se añaden, opcionales, la fecha central, el
  número de casos, el grupo y el expediente ya publicado. No se quita nada, así que no
  pide RFC.
- **Qué es un contrato vivo** está escrito tres veces: el resumen de la cartera, la
  Agenda (`_agenda_contratos` y `_fecha_de_anticipada`) y `haTerminado` en la web. Las
  tres cambian a la vez.
- **Web:** el texto «de 6 a 3 meses antes del fin» aparece en la ficha del contrato y en
  un comentario; se sustituyen los dos.

## 6. Cómo se comprueba

- **Unitarios:** los cuatro grupos y sus bordes; prórroga ya aplicada; fecha a mano; sin
  inicio; menos de 30 casos; la tabla que pierde contra la regla no se publica.
- **Con Postgres:** de expedientes sembrados a la tabla; el concurso ya publicado gana a
  la estimación; un contrato acabado con el margen abierto sigue en la Agenda.
- **Casos de uso:** CU-08 (entrega 1) y CU-43 (entrega 2), en `docs/casos-de-uso.md`.
- **Antes de desplegar la 1:** el tiempo del precálculo con el volumen real. Si añade más
  de un minuto a la pasada, se busca antes otra manera de calcularlo.
- **Después:** comparar los números de §1 con los de la primera pasada en producción. No
  serán idénticos: los de §1 emparejan títulos por trigramas y el producto, por palabras.

## 7. Límites que se aceptan

- **Solo habla de los que vuelven a salir.** De 2.718 contratos vencidos antes de 2026 se
  reconoció el siguiente en 529 (19 %, con un parecido menos exigente). Por eso el texto
  dice «si volvió a salir».
- **Se queda corta con las prórrogas largas.** Los concursos que aún no han salido no
  cuentan, y son los que más tardan. El error va hacia avisar antes, no después, y se
  corrige solo según pasa el tiempo.
- **Medido solo en CPV 72.** Para software (CPV 48) la consulta superó el tiempo máximo.
  Al construirlo se mide por familia; la que no llegue a 30 casos usa la tabla general,
  y si su patrón es otro, no se estima.
- **El margen es ancho con prórrogas:** unos 9 meses con una y 25 con varias.

## 8. Decisiones tomadas al escribir esto

El propietario puede cambiarlas:

1. Enseñar p25–p75 y no el intervalo del 80 %: con prórroga, ese llega a 28 meses o más y
   no ayuda a decidir.
2. Que la Agenda avise tres meses antes del margen.
3. Que la regla fija no quede de respaldo cuando no hay muestra.
4. Dos entregas, en dos PR. La primera vale sola.

Precisadas al construirlo:

5. **Qué cuenta como el concurso siguiente:** uno publicado, como pronto, 12 meses antes
   del fin; no un anuncio previo, una consulta preliminar ni uno anulado. Con más de 50
   candidatos entre medias no se decide.
6. **Lo que queda sin dato:** la prórroga que la fuente ya sumó a la duración publicada, y
   la fecha puesta a mano en un contrato sin inicio.
7. **Cuando el concurso ya ha salido**, la Agenda guarda el contrato con el último día de
   presentación del nuevo, y «Preparar renovación» viene rellena con él.
8. La API envía también desde cuándo hay que prepararse (`relicitacion_preparar`), para
   que la web no repita la cuenta.
9. **En Renovaciones, «en prórroga» sale del valor estimado**, no de una prórroga
   publicada, que casi nunca consta. Esos contratos llevan también su riesgo de cambio y
   puntúan con la urgencia al máximo. Los enlaces de los avisos abren la lista sin ellos.
   Ni los acuerdos marco ni sus basados se marcan.
10. **El valor estimado cuenta también las modificaciones previstas** (ADR-032), que por ley
    no pasan del 20 %. Un contrato con poco margen puede tener solo eso: su texto dice que
    «deja margen para una prórroga corta», no que la admita.
11. **Pasado el margen se dice «no consta todavía»**, no que no haya salido: un concurso
    con otro título no se reconoce.
12. La tabla vale siete días, no las doce horas de los demás precálculos. Sin ella, los
    contratos en prórroga saldrían de la Agenda y de las cifras de Cartera. Eso cubre una
    ingesta parada; si falla solo este cálculo, no hay tabla hasta la pasada siguiente.
13. Si el concurso siguiente es un sistema dinámico y su plazo ya pasó, se enlaza sin
    fecha: se entra mientras dura.
