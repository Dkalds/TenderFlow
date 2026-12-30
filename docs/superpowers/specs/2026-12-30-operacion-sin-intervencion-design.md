# Operación sin intervención humana — diseño (2026-12-30)

- **Estado:** aprobado por el propietario el 2026-12-30. Lotes C y D: hechos.
  Lote H: hecho, salvo el techo de sentencia.
- **Continúa:** «Automatizar el mantenimiento manual» (2026-12-26, en el historial de git),
  que automatizó 19 procedimientos. Este cubre lo que quedó fuera de aquel.

## Intención

El propietario pidió un flujo en el que ningún procedimiento de TenderFlow espere a
una persona: etiquetado, empresas duplicadas, reparaciones de datos y todo lo que hoy
figura en «Acciones del propietario» del [backlog](../../IMPROVEMENT_BACKLOG.md).

**Objetivos**

1. Ningún dato, modelo ni reparación queda parado a la espera de una etiqueta, un
   visto bueno o un botón.
2. Todo lo que se aplica solo se puede deshacer solo, y se deshace si empeora.
3. Lo que no se puede confirmar se dice como «no confirmado». No se inventa.

**No objetivos**

- Escribir código sin personas. Un reproceso que falla por un error de programación
  se detiene y deshace; el arreglo es desarrollo, no operación.
- Decidir por el usuario un go/no-go, ni qué producto construir.
- Contratar servicios.

**Fracaso aunque funcione:** que el sistema apruebe su propio trabajo sin una fuente
independiente, o que esconda un error para no avisar.

## Restricciones

- **IA solo del proveedor que ya se usa: NVIDIA NIM.** Decisión del propietario del
  2026-12-30. Ningún flujo de este diseño pide ni usa la clave de otro. Los modelos
  de OpenAI y Anthropic que lista `llm/client.py` quedan fuera de estos flujos aunque
  un día haya clave.
- Presupuesto LLM vigente (`LLM_BUDGET_*`) y límites de peticiones de esa clave.
- Un solo plano de orquestación (ADR-012), SQL en `db/` (ADR-022), migraciones
  append-only.

## Lo medido (producción, solo lectura, 2026-12-30)

| Qué | Cifra |
|---|---|
| Consenso LLM contra etiquetas humanas, SAP | 15 de 23 «sí» recuperados; cota 0,45, exigida 0,80 |
| Consenso LLM contra etiquetas humanas, «es TI» | 0 «sí» y 9 «no» humanos: no se puede calibrar |
| Licitaciones con el texto del pliego guardado | 12.211 |
| De ellas, con CPV de equipos o redes (302, 324) / 48 y 72 / ajeno a la informática | 1.493 / 8.600 / 188 |
| Señal fuerte de SAP en el pliego | 393 de 7.883 pliegos puntuados; en 108 el anuncio no lo nombra |
| Fichas de pliego | 392 leídas, 1.171 «a revisar» (165 en plazo), 979 fallidas (47 en plazo) |
| Empresas a la espera | 93, detrás de una separación que nunca se ha lanzado |
| Paridad de `follows` | 22 mediciones seguidas a cero y la lectura sigue apagada |
| Auditoría de verdad del dato | 3 umbrales superados a diario, sin consecuencia |

Tres hallazgos fijan el diseño:

- **El CPV no es una prueba independiente.** `build_docs` se lo entrega a las dos
  lecturas y además es una variable del modelo. Un examen etiquetado con el CPV
  mediría si el modelo sabe leer el CPV.
- **El pliego sí lo es.** El clasificador solo ve el anuncio.
- **El modelo SAP actual no se puede arreglar con más etiquetas.** Aprende «lleva
  alguna palabra clave» (`etiquetar_dataset_sap`) y se examina como «es SAP»
  (`services/ml_eval.py`): son preguntas distintas. El
  [plan de tres niveles](../../plans/2026-09-27-clasificacion-tres-niveles.md) ya lo
  sustituye por el modelo «es TI» (`services/ml/nivel1.py`), que está escrito y espera
  un OK y etiquetas humanas para servirse.

## Enfoques para el nudo: quién avala una etiqueta

| Enfoque | A favor | En contra |
|---|---|---|
| **A. El pliego como prueba, leído por dos familias de modelos del mismo proveedor** | Fuente que el clasificador no ve; miles de casos; crece sola | Solo mide licitaciones con pliego |
| B. Varias lecturas del anuncio que votan (lo de hoy) | Ya existe | Mismo texto y misma familia: fallan juntas; medido, no pasa |
| C. Sin clasificador: la IA decide cada anuncio | Menos piezas | Gasto y dependencia por anuncio, y sigue sin saberse si acierta |

Se presentaron los tres y se recomendó A. El propietario respondió con la restricción
del proveedor, que A cumple. **A es la propuesta que este documento somete a
aprobación.**

## El ciclo común

```
detectar → decidir con pruebas → ensayar → aplicar por trozos → medir → conservar o deshacer
                  └ sin pruebas: «no confirmado» y reintento con información nueva
```

Sustituye la regla 6 del diseño anterior («la escritura la lanza el propietario una
vez»). Las otras cinco siguen: encendido por defecto y apagable, decisión registrada
`auto:<regla>` y reversible, lo humano no se pisa, ante la duda no inventa,
presupuesto por pasada, y aviso visible sin credencial.

Un correo de operación **informa**; ninguno pide una acción para que el sistema siga.

## Lotes

### A · Modelos de IA que se relevan solos

> **Hecho el 2026-12-30** ([ADR-044](../../adr/ADR-044-modelos-de-ia-que-se-relevan-solos.md)),
> con dos cambios: `minimaxai` queda fuera por su licencia, y el examen de etiquetado usa los
> casos de control de B (CPV oficial con el código borrado del pliego) sin esperar a ese lote.
> Mientras un relevo acierte menos, A solo lo marca; exigir los dos lectores es de E.

Va primero porque B y E necesitan dos lectores. NVIDIA ha retirado modelos seis veces
en cinco meses, y cada relevo fue una persona probando candidatos.

- Una pasada semanal, y cualquier retirada detectada, consulta el catálogo de NVIDIA,
  descarta lo que no es de chat y se queda con los espacios de nombres de una **lista
  cerrada en código** (`nvidia/nemotron`, `qwen`, `google/gemma`, `z-ai`, `minimaxai`,
  `moonshotai`, `stepfun-ai`, `poolside`, `thinkingmachines`). Entrar en la lista
  exige haber leído su licencia; eso es desarrollo.
- Cada candidato contesta una batería fija y queda `apto`, `lento` (solo lotes) o
  `descartado` **para cada tarea**, con fecha y medida, en una tabla nueva. La medida
  del etiquetado es el control de B; la de las fichas, los datos oficiales de E.
- **Alcance.** Las tareas por lotes (lectores, etiquetado diario, fichas, guion) usan
  el mejor apto de su tarea. El chat y los resúmenes conservan su cadena, y los aptos
  se añaden detrás como último recurso.
- **Dos clases de cambio.** Voluntario: solo si el nuevo mide igual o mejor. Forzado,
  porque el anterior ya no responde: el mejor disponible, aunque mida menos. En ese
  caso, y hasta que haya otro igual de bueno, un hecho solo se enseña si lo confirman
  los dos lectores. La extracción no se para.
- **Lector 1**: el mejor apto. **Lector 2**: el mejor apto de **otra familia**; puede
  ser `lento`. Punto de partida conocido: `qwen/qwen4-35b-a3b` acertó el 2026-12-21,
  en unos 30 s por respuesta.
- Lo ya etiquetado no se rehace por cambiar de modelo, solo por cambiar de pregunta.
  Hoy el modelo forma parte de `signal_version`: se separan.
- Un modelo sin precio declarado cuenta en el presupuesto con el más alto de los
  conocidos de NVIDIA, y su familia fija cómo se le pide que no razone. Hoy un modelo
  sin precio no cuenta.
- **Sin segunda familia disponible** no se crean etiquetas nuevas y lo demás sigue. Si
  cae NVIDIA entera, el trabajo de IA espera y reintenta. Es el precio aceptado de
  tener un solo proveedor.

Reutiliza `llm/disponibilidad.py` y `scheduler/jobs/llm_models_canary.py`.

### B · Etiquetado y activación del ML

> **Hecho el 2026-12-30, primera parte** ([ADR-045](../../adr/ADR-045-clasificador-ti-se-examina-y-activa-solo.md)):
> examen, activación y vuelta atrás. Cambia una cosa: la versión se publica y se registra
> inactiva **antes** de la sombra, porque el runner no guarda el modelo de un día para otro.
> ADR-042 no se revisa: no habla de quién activa un modelo.
>
> **Hecho el 2026-12-30, segunda parte**, en el mismo ADR: la muestra semanal, el apagado de
> palabras y el control de SAP. Se concreta lo que estaba abierto: los lectores pasan un
> control propio de esta pregunta; una palabra se juzga con 13 semanas de muestra, 16 órganos
> y la cota alta por debajo de 0,70; y puede apagarse solo en el texto de los pliegos.

**Qué modelo.** El de nivel 1, «es TI». El binario SAP se retira, como ya decide el
plan de tres niveles. Que un expediente sea SAP lo siguen diciendo las palabras clave,
el etiquetado diario y el pliego; su calidad se mide abajo, con las demás tecnologías.
`ml_proba` pasa a ser P(es TI); hoy el producto no la usa como señal (D55).

**El examen se construye solo.** Los dos lectores reciben páginas del pliego, con los
códigos CPV borrados y sin el anuncio, el órgano ni lo que dijo el clasificador. Es
«sí» o «no» cuando los dos coinciden y citan literalmente el objeto. Lo demás queda
fuera y se cuenta.

- **Control de los lectores.** Se comparan con pliegos de CPV inequívoco: equipos y
  redes (302, 324) y ajenos (45, 60, 15, 55, 33, 90, 03, 09, 34). El CPV vale aquí
  porque no se les enseña. Con la cota IC95 del acuerdo por debajo de 0,80 en alguna
  clase, el examen no cuenta. La calibración contra etiquetas humanas se sigue
  midiendo, pero deja de bloquear.
- **Reserva.** Un 10 % de las convocatorias, elegido por un hash estable, no entrena
  nunca. El examen sale solo de ahí, así que puede crecer cada noche sin contaminarse.
- **Composición.** Estratificada, con refuerzo de la zona difícil (CPV 48/72 sin
  palabra clave). La precisión se calcula ponderando cada estrato por su peso real, no
  sobre la muestra reforzada.
- **Etiquetas para entrenar.** Humana si la hay; si no, la del etiquetado diario,
  mientras su acuerdo con la mitad `tune` del examen pase la regla de
  `services/ml/acuerdo_llm.py`, que hoy se mide contra humanos.
- **Etiquetas humanas en el examen.** Entran como ejemplos. Si una contradice al
  pliego, el caso sale y se cuenta. En el producto, lo que corrigió una persona manda.
- **Activación.** Se conserva el gate escrito en `services/ml/nivel1_eval.py`: 60
  ejemplos en el holdout, 10 de cada clase en la zona difícil, y batir a «solo
  palabras clave» y a «solo CPV 48/72» con la cota inferior del IC95 sobre cero. Solo
  cambia de dónde salen las etiquetas.
- **Sombra y vuelta atrás.** Siete días puntuando en paralelo sin servir; después se
  registra, se publica y se activa. No hay reparto por usuario porque la puntuación se
  guarda por licitación. `ml_vigilancia` retira la versión que pase a ser peor que la
  alternativa, como ya hace con los modelos predictivos.
- **Tecnologías, SAP incluida.** La muestra de 100 a mano pasa a ser semanal y la leen
  los dos lectores sobre el pliego. Un término con precisión baja se apaga por la vía
  reversible que ya existe. Para SAP hay además un control sin IA: si no lo nombran ni
  el pliego ni el anuncio, la etiqueta es falsa.

### C · Reparaciones de datos protegidas

> **Hecho el 2026-12-30** ([ADR-043](../../adr/ADR-043-reparaciones-sin-ok-previo.md)), con
> estos cambios: los eventos de «prórroga» falsos se **borran** con diario, porque ninguno de
> los tipos que admite la tabla los describe; las filas `can-modif` salen del radar como las de
> PSCP, sin borrarse; TED se relee por su API, que no tiene ZIP; y el «no confirmado» del
> punto 6 no se enseña en pantalla, solo en el informe mensual. Los nombres de cada
> reparación, para citarlos desde F, están en `shared/reparaciones.py`.

Se amplía `scheduler/reprocesos.py`; no se crea otro motor. Un reproceso puede
declararse **protegido** y entonces:

1. **Cuenta** antes de escribir y guarda el recuento.
2. **Anota** en un diario cada fila que crea, cambia o borra, con su contenido previo.
3. **Ensaya** con el 1 % y comprueba sus invariantes: mismos contratos e importes
   totales, sin huérfanos, y los propios de la operación.
4. **Aplica** por trozos, con un **tope de filas por noche**. Si hay más de lo
   previsto, tarda más noches; no pide permiso.
5. **Comprueba** tras cada trozo. Si algo falla, deshace desde el diario lo que nadie
   haya cambiado después, y lo anota.
6. Deshecho dos veces, se da por **descartado**: el dato queda como estaba, marcado
   «no confirmado» donde se enseñe, y sale en el informe mensual.

El diario se vacía a los 30 días, **salvo las filas borradas sin datos personales, que
se conservan**: así ningún borrado es irreversible. Las borradas con datos personales
(alias y miembros de UTE) se pueden rehacer desde las adjudicaciones, que no se tocan.

| Orden | Reparación | Qué hace |
|---|---|---|
| 1 | Separar empresas mezcladas | La operación que existe, protegida |
| 2 | Dar empresa a adjudicaciones sin ella | Reproceso `empresas` v2, tras la 1 |
| 3 | Vaciar las 93 en cola | Regla actual; a los 30 días sin decidir, separar |
| 4 | Fechas y nombres normalizados | `backfill-*` y su verificación |
| 5 | Historial de importe falso (~15.500 filas) y sus eventos | Borrar con diario (`db/historial_ruido.py`) |
| 6 | Eventos de «prórroga» falsos (~900) y filas `can-modif` (471) | Reclasificar |
| 7 | Filas PSCP huérfanas (195) | Marcar fuera del universo |
| 8 | Relecturas de fuente: marcos, CODICE, modificaciones | Un mes por noche, por la vía del ZIP. El upsert ya es idempotente: sin diario, con `verificacion_reingesta` |
| 9 | Relectura completa de PSCP | Entera en una noche de fin de semana: cortada a mitad deja fases viejas |

### D · Cambios de lectura que se encienden solos

- `FOLLOWS_LECTURA`, `FECHAS_TS_LECTURA` y `NUCLEO_TIPADO_LECTURA` pasan a leer
  `feature_flags`, con caché corta. La variable de entorno queda como forzado manual.
- Regla: **14 días seguidos con cero diferencias** y el índice que necesiten, válido →
  encender. Una diferencia después → apagar y anotar. Las tres necesitan medición
  diaria; hoy solo la tiene `follows`, que ya cumple.
- `busqueda_semantica` sigue encendida, como hoy. Cada semana se mide con las consultas
  ya juzgadas de `tests/eval/`; si completa peor que el texto solo, se apaga, y vuelve
  cuando deja de hacerlo. Calcular los vectores más deprisa es código y sigue en su
  ítem del backlog.
- Un valor que puso una persona a mano no lo cambia el promotor.
- Retirar las tablas y endpoints antiguos es código y contrato: va por su RFC.

### E · Fichas de pliego sin «a revisar»

> **Hecho el 2026-12-30** ([ADR-046](../../adr/ADR-046-ficha-del-pliego-sin-a-revisar.md)),
> con estos límites: el contraste con el anuncio solo mira el peso del precio y el porcentaje
> de las garantías en expedientes sin lotes, no la solvencia; una ficha vencida se relee la
> noche en que alguien la abre, no al instante; la medida cuenta los pesos de los criterios,
> no toda la ficha; y la relectura espera a que haya un segundo lector examinado. En plazo
> había ese día 166 fichas «a revisar» y 48 fallidas, no 212.

- Un hecho sin cita verificable, o de una respuesta cortada, pasa al lector 2, que lee
  solo la página citada y sus vecinas. Si coincide, entra; si no, se descarta.
- Garantías, criterios y solvencia se contrastan con el dato oficial. Si discrepan se
  enseña el oficial con su fuente.
- Lo no confirmado no se enseña como hecho: su apartado dice «No localizado con
  certeza en el pliego» y enlaza al documento. La etiqueta «Revisar» desaparece.
- El valor `needs_review` se conserva en la API y deja de emitirse; quitarlo rompería
  el contrato.
- Se releen las 212 fichas en plazo, «a revisar» o fallidas, por fecha de cierre.
  Las vencidas solo si alguien las abre. Con unas 20 al día, algo menos de dos semanas.
- La calidad se mide cada semana contra los datos oficiales (1.149 fichas
  comparables hoy). Sustituye a los diez pliegos leídos a mano. Un modelo o prompt que
  baje esa medida no entra.

### F · Verdad del dato: cada fallo tiene consecuencia

> **Hecho el 2026-12-30** ([ADR-049](../../adr/ADR-049-cada-umbral-tiene-consecuencia.md)),
> con estos cambios: los límites bajan solos con cualquier semana mejor, pero solo suben si
> el corpus encogió sin que crecieran las filas malas; el aviso único vale para todos los
> umbrales, no solo para los que vigilan; y el error de la baja sí llegaba a pantalla
> (adjudicaciones parciales contra el presupuesto entero), así que se corrigió el cálculo y
> su umbral pasa a cero. Falta confirmar las cifras en producción.

- Cada umbral de `services/verdad_dominio.py` declara una de tres: **reparar** (una
  reparación de C), **excluir** esas filas de la métrica que se enseña, o **vigilar**,
  con el motivo escrito, si es un límite de la fuente. Un test falla si falta.
- Los que vigilan se recalibran solos con la última semana cuando cambia el corpus, y
  avisan una vez por cambio, no cada día.
- Los tres que saltan a diario: la calibración es anterior a la purga de PSCP; el de
  UTE cuenta como UTE lo que parecen acuerdos marco, y se separan antes de medir; los
  701 importes sin tipo son negativos sembrados para entrenar y salen de la cuenta. El
  de la baja se diagnostica primero: si el error llega a pantalla, se corrige el
  cálculo.

### G · Migraciones y dependencias

> **Hecho el 2026-12-30** ([ADR-047](../../adr/ADR-047-ampliar-contraer-y-ensayar.md)), con
> estas diferencias: el borrado a los 30 días no está construido y espera a que se apruebe
> su [RFC](../../rfc/2026-12-30-rfc-borrar-lo-retirado.md); la entrega sigue parándose ante
> una migración no aditiva, aunque esté preparada y ensayada; el ensayo copia filas solo si
> alguna no es aditiva, y nunca las que llevan NIF o nombres de personas; «puntuar igual» se mide con
> modelos entrenados con datos sintéticos, no con los que sirven hoy; y Renovate no fusiona
> nada mientras «Reglas del PR» le pida la sección `## Revisión`.

- **Ampliar y contraer, obligado en CI.** Una migración no aditiva solo entra si
  declara cuál la preparó y esa lleva 7 días en producción. Con eso, el código
  anterior siempre funciona y se puede volver atrás. Lo que cambia datos no va en una
  migración: va en C.
- **Comprobación previa.** Una restricción nueva declara la consulta que cuenta las
  filas que la incumplen. Se lanza en producción, solo lectura; si no da cero, espera a
  su reparación de C.
- **Ensayo por migración**, en un Postgres efímero: tablas de mercado con datos reales,
  como el simulacro mensual, y tablas de usuarios con **datos sintéticos**. No se copian
  datos personales al runner. Se cronometra y pasa el smoke del commit que sirve hoy.
  Después se aplica con `lock_timeout`.
- Una tabla o columna que se retira se **renombra** y se borra a los 30 días. Ese
  borrado sí es irreversible: necesita un RFC corto que lo autorice como clase.
- **Dependencias mayores:** se fusionan solas, de una en una, con todo en verde y 14
  días de antigüedad. Un cambio en lo que carga modelos exige puntuar igual que antes.
  Credenciales, cifrado y capa de BD, 30 días y además el E2E de acceso. Los vetos con
  motivo escrito en `renovate.json` siguen.

### H · Servicios

- **Turnos perdidos:** una GitHub App instalada una vez sustituye al token personal,
  que caduca.
- **Recuperar contraseña:** prueba semanal con una cuenta de servicio cuyo correo es el
  buzón que ya envía los avisos, leído con esa misma credencial. Si el proveedor no la
  admite para leer, se comprueba solo el envío y se dice.
- **Secretos de terceros:** se sigue avisando por antigüedad, sin bloquear nada.

> **Hecho el 2026-12-30**, sin migración ni ADR. Lo que cambió respecto a lo escrito:
>
> - La App sustituye al token personal solo cuando estén sus dos variables en Render; hasta
>   entonces el vigía sigue como estaba. Si la App falla no se cae al token en silencio.
> - La cuenta de servicio usa un **alias** del buzón (`…+tenderflow-recuperacion@…`), no la
>   dirección a secas: así no puede coincidir con la cuenta de una persona. No tiene
>   acceso, y que la API lo diga con la contraseña nueva es lo que prueba que cambió
>   ([correo-transaccional.md §6.1](../../runbooks/correo-transaccional.md#61-la-prueba-semanal)).
> - Los secretos ya avisaban sin bloquear: no hubo que tocar nada.
> - De la configuración sin secreto, las consultas preliminares quedan **encendidas** por
>   defecto y los topes de adjuntos ya lo estaban. El **techo de sentencia sigue en 0**: no
>   hay ningún valor medido y ponerlo a ojo convertiría consultas lentas en errores.

## Lo que seguirá siendo del propietario

| Cuándo | Qué | Si no se hace |
|---|---|---|
| Una vez | Aprobar este diseño y su ADR | No se construye |
| Una vez | NIF, domicilio y correo de contacto del aviso legal | El correo publicado es de un dominio ajeno |
| Una vez | Instalar la GitHub App | El rescate sigue dependiendo de un cron que también falla |
| Una vez | Alta del latido externo | Nadie avisa si se para todo |
| Una vez | Infraestructura con credenciales de dueño: roles y contraseñas de Supabase, Blueprint de Render, `SENTRY_DSN` del worker, receptor de Alertmanager | Todo sigue; con menos protección o menos señal |
| A veces | Pagos y rotación de claves de terceros | Aviso, sin bloqueo |
| Siempre | Producto, precios, textos comerciales, RFC de contrato y seguridad | Sigue lo vigente |

Las líneas de «Decisiones» del backlog que son producto o código pendiente no se
automatizan: salen de «Acciones del propietario» y quedan en su ítem. La de la segunda
clave de IA se borra: el propietario decidió que no. Lo que es configuración sin
secreto (la dirección de las consultas preliminares, el techo de sentencia, los topes
de adjuntos) pasa a ser valor por defecto en código.

## Orden y dependencias

`C → D` y `A → B → E` son independientes entre sí. F va después de C; G y H, al final.
Primer entregable: **C con la separación de empresas**, que no usa IA y desbloquea la
cola. Cada lote es un PR con sus tests, su runbook y su interruptor.

PR abiertos que tocan lo mismo: #980 (pliegos, búsqueda, `scheduler/worker.py`) y
#986 (`services/rag/fact_sheet.py`, `tender_fact_sheets`). E espera a que se fusionen.

## Permisos que implica aprobarlo

`AGENTS.md` §6 pide un OK explícito para esto, y este diseño lo necesita:

- Migraciones: modelos (A), examen y puntuación en sombra (B), diario (C) y las
  columnas de marca que pidan sus reparaciones.
- Workflows: `ci.yml`, `scrape-daily.yml`, `pliegos.yml`, `reprocesos.yml`,
  `operaciones-datos.yml`, `ml-entrenar.yml`, `ml-scoring.yml`,
  `etiquetas-tecnologia.yml`, `entrega.yml`, `migrate.yml`, `domain-truth.yml` y
  `mantenimiento-mensual.yml`.
- `renovate.json`.
- Un ADR nuevo que revisa ADR-042 y la regla 6 del diseño anterior; el RFC corto de G;
  y los runbooks
  `etiquetado-ti`, `empresas-dudosas`, `cutover-follows` y `reprocesos`.

El diario guarda hasta 30 días datos que pueden ser personales (NIF de
autónomos): se añade a la limpieza de retención y se señala en el registro de
tratamientos, cuyas casillas reservadas al propietario no se rellenan.

## Riesgos

| Riesgo | Qué lo limita |
|---|---|
| Los dos lectores se equivocan igual | Familias distintas, cita literal, control con CPV oculto. No lo elimina |
| El examen solo ve licitaciones con pliego | Se publica qué parte cubre por fuente; lo demás no se declara medido |
| No hay un segundo modelo estable en NVIDIA | B se detiene sin dañar lo servido; el resto avanza |
| El modelo no mejora a las reglas | No se activa, y es un resultado válido: no hace falta nadie |
| Una reparación mala pasa sus comprobaciones | Diario de 30 días y tope por noche |
| Nadie mira | El informe mensual resume lo aplicado, deshecho y descartado |

## Cómo se sabrá que está hecho

- «Acciones del propietario» solo contiene la tabla de arriba.
- Cero elementos con más de 30 días a la espera de una persona en empresas, órganos,
  duplicadas, etiquetas, fichas y reparaciones.
- Un simulacro por lote: se siembra un fallo en un Postgres de pruebas y el sistema lo
  deshace solo.

## A decidir por quien construya

Nombres de tablas y módulos, tamaño de los trozos y topes por noche (con el recuento
real delante), horarios, y el texto de los prompts de lectura del pliego.
