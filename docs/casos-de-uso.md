# Casos de uso

Lo que una persona tiene que poder hacer con el producto, y qué test lo
demuestra. Es la respuesta a «¿esto sigue funcionando?» cuando la pregunta es
por un recorrido entero y no por un endpoint.

Los tests por ruta fijan cada contrato; ninguno ve si los pasos **encajan entre
sí**. Para eso cada caso de este catálogo necesita al menos un **recorrido**:

- un **test de escenario** (`tests/test_escenario_*.py`): el caso de punta a
  punta por la API, con alta, sesión de cookie y CSRF de verdad
  (`tests/escenarios.py`); o
- un **E2E de navegador** (`web/e2e/*.spec.ts`): el mismo caso en la consola,
  contra Postgres, la API y el build de producción.

`scripts/check_casos_uso.py` lo comprueba (`make check-casos-uso`, y dentro de
la suite en `tests/test_unit_ratchet_casos_uso.py`): un caso sin recorrido
falla, y un test que cita un caso que no existe también.

## Cómo se mantiene

- **Añadir un caso:** un encabezado `### CU-NN — título` con el siguiente número
  libre, y su recorrido en el mismo cambio. Los números no se reutilizan.
- **Citar un caso desde un test:** escribir su identificador en el docstring o
  en un comentario **dentro** del test (`"""CU-07 — …"""`, `// CU-07`). Antes
  del primer test del fichero, la cita vale para el fichero entero.
- **Regenerar la tabla:** `make casos-uso`. No se edita a mano.
- **Un caso que hoy no se puede recorrer** va en `SIN_RECORRIDO`, dentro del
  script, con el motivo. Esa lista solo encoge.

Un caso describe lo que el usuario consigue, no la pantalla de hoy: si la
consola se reorganiza, el caso se queda y su recorrido se actualiza.

## Catálogo

### CU-01 — Entrar y salir de la consola

- **Quién:** cualquier usuario. **Dónde:** `/login`.
- Entra con sus credenciales y queda con sesión; una contraseña incorrecta lo
  dice y no navega.
- La pestaña «Crear cuenta» se ofrece siempre; el alta solo la completa quien
  tiene el acceso concedido (CU-31).

### CU-02 — Buscar un expediente y abrir su ficha

- **Quién:** comercial o preventa. **Dónde:** `/detalle`, la barra de ámbito, las
  listas de la consola.
- Abre Licitaciones con todo lo que está en plazo. Cada columna enseña cómo se
  reparte, y la filtra pulsando un valor, arrastrando sobre el reparto o
  escribiéndolo («SAP en Madrid de más de 100 mil»); mientras escribe ve los nombres
  que casan y cuántas quedarían, y lo que no entiende se lo dice y lo deja escrito, sin
  filtrar por ello. Lo que pone entre comillas lo busca tal cual. El titular dice qué está
  viendo y quita cada filtro.
- La que cierra a una hora deja la lista a esa hora. Al elegir una provincia, le dice
  cuántas de su comunidad no publican la suya y se las deja incluir.
- Elige entre más de treinta columnas —qué se compra, el dinero, quién compra, cómo se
  contrata, el anuncio, los plazos y el encaje—, que busca por su nombre, y filtra por
  cualquiera, esté o no a la vista. Donde falta el dato se lo dice, y al acotar una cifra
  puede dejar dentro las que no la publican, o ver solo esas. Al volver, las columnas son
  las que dejó.
- Pulsa una fila y su ficha se abre al lado, con lo que ya sabía la lista mientras llega;
  con Ctrl/⌘, o con el botón central en su título, en otra pestaña. Si no llega, lo dice
  ahí y la reintenta.
- Ordena por varias columnas, agrupa, deshace —también con «Atrás»— y guarda la vista con
  un nombre; la dirección la lleva entera y se comparte.
- Marca varias, o un grupo entero, y las exporta con las columnas que ve o las sigue
  (hasta 50 de una vez); si alguna no se guarda, se lo dice.
- Pasa de las abiertas a las cerradas, o a todas, en la misma tabla y con los filtros que
  lleva. «Todas» suma además los anuncios previos y las que no dicen su plazo, y el pie lo
  dice. Si entre las que mira no hay ninguna, busca en todas de un toque. De las cerradas ve quién ganó, por cuánto, con qué baja y contra cuántas ofertas, y
  las filtra, ordena y agrupa por ello. Un filtro que ellas no traen, como el Score, se lo
  dice en vez de dejarle la lista vacía.
- Abre la ficha de uno por su enlace permanente; uno que no existe no rompe la
  página, y en el sitio de la ficha se lo dice.
- Desde cualquier lista de la consola (Watchlist, Competencia, Órganos,
  Mercado…) abre la ficha en un panel lateral sin salir de la
  pantalla, y sigue pulsando otras; Ctrl/⌘-clic la abre en `/detalle`.
- En la ficha ve quién lo ganó —por lote, con NIF, importe adjudicado y número
  de ofertas—, el contrato anterior del mismo órgano con su incumbente y los
  expedientes parecidos.

### CU-03 — Seguir un expediente y anotarlo

- **Quién:** comercial. **Dónde:** `/mi-watchlist`.
- Marca un expediente, le deja una nota y lo recupera en su lista con los datos
  del expediente, ordenada por el plazo que queda. La lista tiene su propio
  enlace (`?tab=favoritos`) y se baja en CSV.
- Al entrar en la lista ve qué ha cambiado en lo que sigue (otro plazo, otro importe,
  una adjudicación, un documento nuevo) y qué oportunidades ha movido su equipo, desde
  la última vez que lo dio por visto y como mucho desde hace 14 días. La fecha se dice,
  y al marcarlo visto el Resumen también vuelve a contar desde ahí.
- Cada fila dice quién convoca y, si sigue a tiempo, se abre como oportunidad desde
  ahí; lo que ya lo es lleva a ella.
- Su lista es suya: otra persona no la ve. Dejar de seguir lo quita, con «Deshacer»;
  volver a seguirlo sin recargar la página recupera también su nota.

### CU-04 — Vigilar el mercado con una alerta

- **Quién:** comercial. **Dónde:** `/mi-watchlist`, Vigilancia.
- Escribe qué vigilar con sus palabras («SAP en Cataluña de más de 100.000 €») y,
  mientras escribe, ve qué se ha entendido, qué entraría hoy y cuántas salen por
  semana. Si lo prefiere la rellena por campos (palabra clave, tecnología, CPV,
  importe mínimo, comunidad y frecuencia), con lo entendido ya puesto. El resto de
  criterios se añade al editarla.
- Si no se entiende nada o la frase se contradice, se lo dice y no crea la regla; y
  si pide algo que una regla no guarda, también.
- Enciende con un botón lo que el ámbito de su organización (tecnologías, CPV) pide
  vigilar y ninguna regla cubre: hasta cuatro el primer día, y una más mientras tenga
  menos de cinco reglas.
- «Probar regla» contrasta la propuesta con la guardada en una muestra de
  adjudicaciones recientes. Las exclusiones y recuperaciones son una simulación
  con señales actuales, no una reconstrucción de los envíos históricos.
- Ve sus reglas y las que el equipo comparte en la organización activa.
  Compartir no suscribe a nadie: cada persona elige todas las coincidencias o
  solo cierres próximos y puede darse de baja. Puede asumir la revisión y
  confirmar hasta el último aviso que ha visto. Cada suscriptor puede activar
  un recordatorio en la campana tras 24 horas sin revisión, una vez por ciclo.
  Revisar, desactivarlo o darse de baja cancela el recordatorio pendiente.
  Volver a privado cancela las suscripciones y los recordatorios. Las reglas
  privadas no se envían al webhook del equipo.
- Prueba una regla antes de guardarla, y lo que después casa es lo que la vista
  previa contó.
- Una regla necesita un criterio, el que sea: vale solo la tecnología.
- Caben 50 por persona entre todas sus organizaciones, en pausa incluidas; al llegar se le
  dice que borre alguna.
- La afina con importe mínimo y máximo, comunidad, provincia y ventana de cierre,
  entre otros. Un rango al revés no se guarda, y una ventana de cierre que ya
  pasó se dice en la regla: no volverá a avisar.
- Una regla trae lo que sigue a tiempo: ni expedientes cerrados o vencidos ni
  el mismo expediente repetido por otra fuente. Lo que no publica fecha límite
  entra durante un año desde su publicación.
- Le avisa de todo lo que entra y cumple, sin tope por pasada, también de lo que
  la fuente publicó hace semanas y llega hoy si sigue en plazo.
- Lo publicado o llegado esta semana que no ha guardado, descartado ni abierto como
  oportunidad le espera de una en una, lo que antes cierra primero; al resolver
  una sale la siguiente. Debajo están todos los resultados, por el plazo que
  queda, con la regla que trajo cada uno.
- Desde los dos sitios los guarda en favoritos, los descarta (también del Radar,
  con «Deshacer») o los abre como oportunidad; lo que ya lo es lleva a ella. La que
  espera también se pospone siete días, si no cierra antes, y vuelve a esperarle; lo
  que recupera tras un día descartado o pospuesto, también.
- Ve además los contratos adjudicados que encajan en sus reglas y vencen en doce
  meses, con quién los tiene. Una fecha de fin calculada se dice que lo es.
- La afina, y un expediente nuevo que cumple aparece sin tocar la regla.
- Lo que escribe se busca como texto: `%`, `_` y `\` no son comodines.
- Sin crear ninguna regla, a quien tiene un perfil le llega lo nuevo que es para él:
  lo caliente al momento y el resto en el resumen, o como lo haya elegido (CU-19).
- Lo sigue también desde un lector de feeds, con la URL que le da Mi perfil › Mi
  cuenta al crear una clave con permiso para leer sus alertas.
- No empieza de cero: al guardar las tecnologías de su organización, si nadie
  en ella tiene aún una regla, recibe una alerta diaria por cada tecnología
  (hasta cinco), a su nombre y con su correo. La ve, la edita y la borra como
  cualquier otra; volver a guardar el ámbito no la duplica ni la resucita.
- Borrar una regla pide confirmación en su propia ficha, porque no se
  deshace. Si es su única regla activa, le avisa de que sin ella deja de
  recibir el resumen diario y le ofrece desactivarla en su lugar.
- Si no le queda ninguna regla activa (las pausó, o dio de baja el correo), la
  pantalla se lo dice en el titular mientras dure.
- Quién crea, edita, pausa o borra una regla, y la baja desde el enlace del
  correo, queda en el rastro de auditoría; las de la organización salen en su
  rastro (CU-32).
- El resumen diario le dice, por licitación, la fecha límite, el importe base
  sin IVA (o «base desconocida»), hasta tres requisitos de solvencia del pliego
  y, si su organización declaró su capacidad, el veredicto del checklist, con
  el enlace a la ficha. El pliego se lee al casar la licitación, antes de que
  salga el correo; si no da tiempo, el resumen sale sin esos requisitos.
- Decide desde el propio resumen: «Abrir oportunidad» y «Descartar» abren la ficha
  con esa decisión propuesta, y un botón la confirma —abre la oportunidad o
  descarta la señal del Radar y de la agenda, con «Deshacer»—. Pulsar el enlace
  no escribe nada por sí solo.

### CU-05 — Llevar una oportunidad del expediente al cierre

- **Quién:** responsable de la oportunidad. **Dónde:** `/oportunidades`.
- La ficha abre diciendo en una frase dónde está y qué la frena, con el importe,
  el plazo y el responsable a la vista en todas sus vistas, y las seis fases en
  un río: por dónde ha pasado, cuándo, y hasta dónde le queda. En pantallas
  pequeñas el río baja por la izquierda con lo mismo escrito al lado.
- Todo lo demás está en una de cinco vistas, y cada pestaña dice cómo va sin
  abrirla: Resumen (en qué fase está, qué toca y con qué se decide), Encaje (lo
  que piden y lo que tiene), Precio, Oferta (los documentos) y Expediente (el
  contrato, el pliego y su historia). La conversación se abre encima de cualquiera.
- El plazo del lote tiene preferencia sobre el general. Si se conoce la hora,
  no se trata una convocatoria vencida esta mañana como abierta hasta medianoche.
- Convierte un expediente en oportunidad (dos veces no la duplica) y la mueve
  por el embudo hasta ganarla, perderla o retirarla.
- El embudo solo avanza, un cierre no se reabre, perder exige un motivo
  codificado y ganar, importe o justificación.
- Marcarla como presentada, desde la ficha o el tablero, pide confirmar la fecha,
  enseña lo que falta de la entrega sin impedirlo y deja anotar el precio ofertado
  si no lo tiene.
- Las cifras del embudo reflejan lo que pasó.
- Cuando se publica la adjudicación, la ficha propone el cierre por el NIF de la
  organización. Si se persigue un lote, solo cuenta la de ese lote, y el importe
  propuesto es el que ganó la organización, no el de los lotes de otros.
- Si la mesa publicó acta con puntuaciones, ve su nota frente a la del ganador
  criterio a criterio y el cierre como perdida llega con el motivo propuesto.

### CU-06 — Decidir GO o NO-GO frente a lo que pide el pliego

- **Quién:** responsable y dirección. **Dónde:** ficha de la oportunidad,
  Encaje y Resumen.
- En Encaje ve cada requisito del pliego como un puente entre lo que piden y lo que
  tiene su organización, entero, roto o sin comprobar, y la misma lista escrita: «cumple», «no cumple» o «desconocido», con la cita del
  pliego. Nunca «cumple» sin cita; cuando lo que falta es el dato de su
  organización, el requisito lo dice y lleva a completarlo en Equipo ›
  Empresa.
- Una certificación vigente hoy que caduca antes de la fecha límite de
  presentación sale «no cumple», con las dos fechas: la solvencia se acredita a
  esa fecha, y así hay tiempo de renovarla.
- La decisión la toma a mano, en el Resumen, y exige motivo. El GO la lleva a
  preparar la oferta; sin él no la hay, y un NO-GO solo puede retirarse.
- Retirar pide siempre la causa, con un clic y sin ninguna premarcada (no
  encaja, sin capacidad, se nos pasó…): en el NO-GO, al cerrarla, desde la
  Agenda —una para todas si son varias— y cuando se publica que la ganó otro.
  Resultados la cuenta aparte de las pérdidas.
- Si quiere, en «Para decidir» puntúa del 1 al 5 los criterios, cada uno junto a lo
  que ya se sabe de él, y recibe una recomendación, que es provisional mientras
  falten criterios. Quien dirige la organización pondera los criterios y fija el
  corte en Equipo › Método, y la misma ficha cambia de recomendación sin tocar las
  puntuaciones; quien solo lee los ve y no los cambia. Antes de guardar se ve qué
  ofertas por decidir pasarían el corte.

### CU-07 — Preparar la oferta con tareas

- **Quién:** equipo de preventa. **Dónde:** ficha de la oportunidad, Agenda.
- Estima horas y enlaza dependencias. En Dirección compara la carga con la
  capacidad y ausencias del equipo y simula trabajo adicional sin asignarlo.
  La planificación usa días laborables de lunes a viernes, no fichajes.
- Crea tareas con fecha, las reparte y las cierra; el estado de cada una
  persiste.
- La próxima acción de la oportunidad es su primera tarea abierta: se edita en la
  ficha, y al completarla se puede deshacer y pasa a serlo la siguiente.
- En Agenda › Pendiente todo eso va por días. Arriba, una frase dice qué urge y
  una tira enseña cuánto tiene cada uno de los próximos catorce; debajo, la lista
  dice qué hay que hacer cada día, empezando por lo atrasado. Una tarea se completa
  desde su casilla. «Ver en lista» enseña lo mismo con el detalle al lado.
- Pulsar un día de la tira lleva a él en la lista; los filtros («Por decidir 2»)
  dejan solo lo que cuentan.

### CU-08 — Vigilar la cartera y preparar la renovación

- **Quién:** responsable de cuenta. **Dónde:** Oportunidades › Contratos y Agenda ›
  Pendiente.
- La oportunidad ganada pasa sola a la cartera con su importe, y se ve cuándo
  acaba y cuándo se espera su nuevo concurso: una estimación con su margen y con
  los contratos parecidos en los que se apoya. Con prórrogas cae después del fin,
  y el contrato sigue vivo hasta entonces.
- Si el nuevo concurso ya ha salido, se dice, con su último día y el enlace.
- Pone a mano la fecha de fin que la fuente no publicó, y queda dicho que es
  manual.
- Prepara la oportunidad de la relicitación, una sola vez y sobre otro
  expediente: el del nuevo concurso ya viene puesto si se ha encontrado.
- En la Agenda solo sale el contrato que ya pide algo: con su nuevo concurso en
  plazo, a tres meses de que se espere o a 30 días de llegar a ese punto, a 30
  días de acabar si la renovación está preparada, o sin fecha de fin. Los demás
  se cuentan al pie, con un enlace a la cartera entera.
- Esos contratos van al lado de los días, en «Contratos por renovar», con
  «Preparar renovación» a mano: primero los que ya tienen el concurso publicado y
  después los que antes toca preparar. Los que no tienen fecha de fin van los
  últimos, y ahí se les pone.

### CU-09 — Guardar una vista del ámbito

- **Quién:** cualquier usuario. **Dónde:** barra de ámbito.
- Guarda los filtros con nombre, los recupera tal cual tras recargar y los
  borra, con un aviso para deshacerlo. Una vista privada no la ve nadie más.

### CU-10 — Priorizar con el Radar

- **Quién:** comercial. **Dónde:** `/radar`.
- Al descartar, distingue la decisión personal en la organización activa de
  la del equipo, que requiere justificación. Puede solicitar revisión ante
  cambios; el Radar no restaura el expediente por su cuenta.
- Ve los expedientes puntuados, descarta el que no interesa y deja de verlo.
- Lo que ya es una oportunidad de su organización no vuelve a la Bandeja. En
  «Todas» y en «Siguiendo» sale con su fase y con «Ver oportunidad».
- Revisa en un solo sitio lo que encuentran sus alertas y las que comparte su
  organización, como en la Agenda: «De mis alertas» deja las que están
  abiertas, en plazo y sin decidir, encajen o no con su perfil.
  Llegan ahí la campana, el correo, la Agenda y Mi Watchlist, y lo que descarta
  o abre como oportunidad sale de esa lista. Las que no publican fecha límite
  siguen en Mi Watchlist.
- Lee la ficha y el pliego antes de comprometer a nadie: Intro sobre una fila
  abre su ficha al lado de la lista, y desde ahí se extrae el pliego. El de las
  primeras de su lista se lee por adelantado, sin que lo pida. La oportunidad, que ve todo el equipo, solo la crean sus botones.
- Al volver de la ficha completa o de una oportunidad encuentra la bandeja, el
  orden y la fila que dejó.
- Si su equipo acota el Radar, lee a qué; si eso lo deja vacío, no le dice que
  esté al día, sino dónde cambiarlo. El cambio se ve en el momento.
- Mientras su puntuación no mida el encaje, porque no consta qué vende ni en su perfil
  ni en el de la empresa, el Radar y el Resumen lo dicen y se lo preguntan. Quien
  administra el equipo lo elige ahí mismo, sin nada marcado de antemano, y la lista
  cambia sin recargar. Los demás leen a quién pedirle que lo elija en Equipo; un miembro
  puede además completar su propio perfil, que cuenta solo para esa persona.
- La siguiente acción explica el plazo, la banda o el riesgo que la motiva.
  Puede contrastar los requisitos, los cierres que coinciden en la agenda y
  posibles socios. La puntuación no acredita solvencia ni disponibilidad.
- Lo recupera cuando quiere; descartar dos veces no duplica.

### CU-11 — Seguir a un órgano

- **Quién:** responsable de cuenta. **Dónde:** `/organos`.
- Busca entre todos los órganos que publican, los ordena, ve cuánto se
  concentra el mercado y sigue a uno sin salir de la lista. Puede juntar varios
  órganos en un mismo cliente, y ponerle nombre, nota y etiquetas.
- Lee la ficha de cualquiera, lo siga o no: lo que cierra y lo que vence en doce
  meses, quién le gana y cuándo publica. También la cobertura de solvencia, las
  modificaciones vinculadas y, con cinco pesos conocidos, el peso mediano del
  precio. Una fecha de fin no anuncia una renovación.
- Al dejar de seguirlo puede deshacerlo, y vuelve con su nota, sus órganos y sus
  etiquetas.

### CU-12 — Trabajar en equipo con roles

- **Quién:** dueña de la organización y sus miembros. **Dónde:** `/equipo`.
- Invita a una persona con un rol, o a varias a la vez pegando sus correos; quien
  solo lee ve y no modifica.
- Si la persona no tiene cuenta y su correo es de empresa, la invitación le da
  también el acceso a Outvey: abre el enlace, elige su contraseña y ya está en el
  equipo. Con un correo público espera a que se lo dé la operadora.
- Asciende, y entonces sí puede mover y comentar; retira el acceso, y deja de
  ver la organización.
- Antes de retirarlo ve qué ofertas y tareas abiertas lleva esa persona y a quién
  pasan. Puede deshacerlo: vuelve con lo suyo, salvo lo que alguien ya haya
  cambiado de manos entre tanto.
- Ve cada oferta abierta con lo que se ha movido en dos semanas y cuáles llevan
  siete días quietas; ahí mismo pregunta o la pasa a otra persona.
- La invitación vale mientras quien la envió siga gestionando el equipo; si no,
  la reenvía otro propietario o administrador.

### CU-13 — Mantener separados los datos de cada organización

- **Quién:** todo cliente del producto.
- Lo que una organización abre, sigue o vigila no aparece en otra, ni listando
  ni pidiendo el recurso por su identificador.
- El mismo expediente lo puede trabajar cada una por su cuenta.

### CU-14 — Integrar por API con una clave propia

- **Quién:** integrador. **Dónde:** Mi perfil › Mi cuenta, Conexiones.
- Crea una clave, que se enseña una sola vez y nace con el mínimo privilegio.
- La usa sin sesión, y al rotarla recibe una nueva que funciona mientras la
  vieja aguanta la gracia.
- Revoca la que ya no usa, y deja de abrir la API al momento.
- Es personal: deja de valer si cambia la contraseña. Para una integración del
  equipo, CU-41.

### CU-15 — Exportar mis datos y borrar mi cuenta

- **Quién:** cualquier usuario (RGPD). **Dónde:** Mi perfil › Mi cuenta, Tus datos.
- Descarga lo que el producto guarda de él, con el motivo y la puntuación de los
  descartes que firmó y la lista de decisiones de equipo que restauró.
- Borra la cuenta con confirmación explícita; después no valen ni su sesión, ni
  sus claves, ni sus credenciales, ni las invitaciones que dejó pendientes.

### CU-16 — Exportar el ámbito a CSV

- **Quién:** cualquier usuario. **Dónde:** barra de ámbito.
- Descarga los expedientes del ámbito en un CSV servido por la API.

### CU-17 — Ajustar mi perfil de puntuación

- **Quién:** comercial. **Dónde:** Mi perfil › Qué busco.
- La primera vez busca su empresa y recibe una propuesta de palabras, códigos y zona
  sacada de los contratos que ganó. La recorta y la usa, o empieza en blanco. Nada se
  guarda sin pedirlo.
- Dice qué busca: palabras y códigos CPV, zona, rango de importe y lo que no quiere
  ver. Es para él lo que tiene una palabra o un código suyos, cae en su zona y en su
  rango y no lleva nada de lo que apartó.
- Antes de guardar ve cuántas de las abiertas serían para él, cuántas trae cada palabra
  y cuántas caen por zona, por importe o por lo que apartó.
- Si echa en falta una licitación, la busca y le dice por qué no sale.
- El chequeo le señala lo que conviene afinar, como una palabra que lo trae casi todo u
  otra que no trae nada, y cada cosa se arregla con un clic.
- Cambia los pesos y el resto se reparte solo para seguir sumando cien; la API no
  guarda unos que no lo sumen.
- Guarda, y al recargar sigue ahí. Lo que apartó desaparece también del Radar, que con
  «Para ti» enseña solo lo suyo. Si borra el perfil, vuelve a los valores por defecto.
- Si trabaja en varias organizaciones, tiene un perfil en cada una: guardar o
  borrar uno no toca los demás.
- Ve los pesos que sugieren las decisiones de su organización: lo ganado frente
  a lo perdido cuando hay veinte cierres o, mientras tanto, lo que su equipo
  abrió frente a lo que descartó (diez de cada) en el Radar o desde el resumen
  diario. Lo que abrió y luego retiró por no encajar, sin rentabilidad o con un
  rival instalado cuenta como descartado. Dice sobre qué base habla y cuánto
  falta; aplicarla es un clic confirmado y nunca ocurre sola.

### CU-18 — Estudiar a la competencia

- **Quién:** preventa y dirección. **Dónde:** `/competencia`.
- Al entrar ve en un mapa quién gana en lo que vende su organización, y con un
  clic cuánto se concentra, quién baja más y menos y quién crece o cae frente a un
  año antes. Elige tecnología, periodo y si mira el importe o los contratos.
- Pulsa una empresa, en el mapa o en las listas, y lee su resumen; desde ahí la
  vigila, la compara con otra o abre su análisis completo, con el mismo periodo.
- En la tabla ve señalada la suya con su puesto, aunque no esté entre las primeras;
  si la organización no ha declarado su NIF, ve dónde se hace. Lo ve cualquiera del
  equipo, aunque no pueda leer los NIF.
- En el análisis ve qué organismos le compran y pulsa uno para ver sus contratos,
  qué se le acaba en doce meses y cómo ha ido cada año. Puede mirar todo su
  histórico, sin los filtros de su ámbito.
- Ve quién domina en cada comunidad, familia CPV, órgano o tecnología, cuánto se
  concentra y a qué baja se gana; y qué empresas bajan más y menos, con la base de
  importe contra la que se mide la baja.
- En el análisis de una empresa ve cómo puntúa en las actas de la mesa ya
  leídas: qué parte de los puntos de precio y de los técnicos saca de media,
  en cuántas actas figura y en cuántas quedó excluida. Con menos de tres actas
  no hay media, y lo dice. Debajo, las últimas que perdió (CU-63).
- Vigila una empresa y le llega un correo cuando gana algo o cuando uno de sus
  contratos entra en los 90 días antes de vencer: como mucho una vez al día por
  empresa, y cada vencimiento una sola vez. El correo trae un enlace que lo
  apaga, con un botón que lo confirma y sin iniciar sesión; la empresa sigue
  vigilada.

### CU-19 — Gobernar mi cuenta: preferencias, sesiones y contraseña

- **Quién:** cualquier usuario. **Dónde:** Mi perfil › Avisos y Mi cuenta. Los enlaces
  a `/ajustes` siguen llevando a su sitio.
- En Mi cuenta ve con qué correo y proveedor entra, y cambia su nombre y su cargo.
- En Avisos elige dónde ve cada uno: al momento, en el resumen, solo en la app o en
  ningún sitio. Están todos los que le pueden llegar, y solo las opciones que cada uno
  admite. De lo nuevo que es para ella elige qué llega al momento; el resto espera al
  resumen, o en la app si no quiere resumen. Lo cambiado sigue ahí tras recargar.
- Elige qué días y a qué hora le llega el resumen. Ve qué le habría llegado en las dos
  últimas semanas con esos ajustes y qué plazos vienen en las dos siguientes, y se manda
  un correo de prueba con datos suyos.
- Se va de vacaciones: pausa los avisos hasta un día y deja los plazos a una persona de
  su equipo. Al volver le llega todo en un solo resumen. Si no deja a nadie, o a ese
  relevo no le pueden llegar (ya no está en la organización, también está en pausa o
  tiene apagado ese correo), los plazos le siguen llegando.
- Cada aviso que llega por correo, suelto o dentro del resumen diario, trae un
  enlace que apaga ese aviso y ningún otro, tras confirmarlo y sin iniciar sesión.
- Ve sus sesiones abiertas, con la actual marcada, y cierra una o todas las
  demás sin salir de la suya.
- Ve las aplicaciones que consultan Outvey en su nombre y desconecta la que
  quiera.
- Cambia su contraseña dando la actual (Mi cuenta): sigue dentro,
  sus otras sesiones y sus claves de API personales dejan de valer, y le llega
  un aviso al correo. Con una actual equivocada no cambia nada.
- Si la olvidó, la recupera con el enlace que le llega al correo, con el mismo
  efecto sobre sesiones y claves y el mismo aviso.

### CU-20 — Gestionar la plataforma como administrador

- **Quién:** administrador. **Dónde:** `/ops`.
- Ve usuarios, banderas y ejecuciones; quien no es administrador recibe un
  aviso, no los datos.
- Ve las claves de API de toda la instancia —de quién es cada una, también las
  que no tienen dueño, cuándo caducan y cuándo se usaron— y revoca una, con
  confirmación.
- Busca a una persona, le da o le quita el rol y el acceso, y anonimiza una
  cuenta ya desactivada, con aviso de que no se deshace. Cambiar el rol,
  reactivar y anonimizar piden haber entrado hace poco. Si la persona es la única
  propietaria de una organización, le dice de cuál y no la anonimiza.
- Lee qué han hecho los administradores —quién cambió qué y cuándo— y comprueba
  que el registro no se ha alterado.
- Ve los reportes de dato que mandan los usuarios con su comentario y en qué
  acabó cada uno al contrastarlo con la fuente, cierra los que no se pudieron
  contrastar, y ve los votos sobre las respuestas del asistente, con el expediente de cada
  ficha o resumen mal valorado.
- Ve qué duplicados y qué órganos dudosos se han decidido solos, con el motivo, y
  cambia el que esté mal.
- Añade o retira palabras del diccionario de tecnologías, viendo antes en
  cuántos expedientes ya guardados aparece cada una.
- En Competencia › Revisión ve qué empresas dudosas unió o separó una regla, con
  su motivo, y cambia la que esté mal. Las que esperan las une una a una o todas
  las que se parecen lo bastante, de una vez.
- Abre la ficha de una persona: si puede entrar y por qué, qué tiene configurado,
  qué se le ha mandado y por qué no se le avisó de un expediente. Desde ahí le
  manda un enlace de contraseña, cierra sus sesiones, le quita un bloqueo o la
  verificación en dos pasos.
- En Hoy ve qué falla en este momento, desde cuándo y qué hacer, qué se avisó por
  correo esta semana, qué espera una decisión suya y cuánto ocupa y crece la base.
- También en Hoy ve si han entrado las licitaciones de hoy, fuente a fuente y frente a
  lo normal, y qué correos salieron, cuáles fallaron y cuáles siguen en espera.
- Ve cuándo corrió cada tarea automática y cómo acabó, cuál lleva demasiado sin
  correr, y lanza una con confirmación. Ve si la API, la web y el MCP sirven el
  último cambio integrado, y qué falla en la API y en el navegador.
- Ve cuántos expedientes en plazo tienen ya su ficha y por qué fallan los demás, y
  adelanta la lectura de uno.
- Pega el identificador o el enlace de un expediente y ve qué ha pasado con él, con
  el enlace a donde se decide cada cosa.
- Ve cuánto gasta la IA contra sus topes, quién la usa más hoy y qué modelo hace
  cada tarea, y la apaga o la vuelve a encender para todos, con confirmación.
- En Clientes ve qué organizaciones usan el producto, en qué paso se quedó cada
  una, cuáles se han parado y si el piloto cumple su criterio de salida.
- Da acceso a un correo o a un dominio sin que lo haya pedido, ve a qué invitados
  de un equipo les falta y se lo da, y reenvía el aviso; siempre se le dice si el
  correo salió.

### CU-21 — Descubrir el producto en la web pública

- **Quién:** visitante sin cuenta. **Dónde:** portada, hubs y fichas públicas.
- Navega por comunidad, órgano y CPV hasta una ficha, sin datos que la
  superficie anónima no debe enseñar.
- Los buscadores encuentran lo mismo: metadatos, sitemap y enlaces canónicos.

### CU-22 — Leer el pliego con la cita delante

- **Quién:** preventa. **Dónde:** ficha del pliego.
- Las afirmaciones críticas requieren respaldo literal. Si la cifra o la
  obligación contradice la evidencia se evita dar la respuesta por válida,
  también al recuperar una respuesta guardada.
- El asistente indica qué documentos pudo leer y qué parte usó. Si no puede
  respaldar una respuesta documental con citas válidas, lo dice en vez de
  presentar la respuesta como verificada.
- Desde un dato extraído llega a la página del documento con la cita
  resaltada.
- Lo que no se pudo confirmar no se enseña como dato: su apartado dice «No
  localizado con certeza en el pliego» y enlaza al documento. Un dato que su
  propia cita contradice tampoco: queda la cita, sin él.
- Lo que lee es la versión vigente: una que la plataforma de origen retiró o
  sustituyó deja de alimentar la ficha y el asistente, y se enseña aparte,
  plegada y con su fecha de retirada.

### CU-23 — Preguntar al Investigador en lenguaje natural

- **Quién:** preventa. **Dónde:** `/investigador`.
- Escribe una frase, el producto la interpreta y responde con expedientes y
  pliegos citados.
- Ve qué filtros se leyeron de la frase, además del ámbito, y quita el que
  sobre. Los anuncios que tienen todas sus palabras van aparte de los que solo
  tienen una parte. De cada uno ve en qué páginas de sus pliegos está lo que
  busca, y abre cualquiera de ellas.
- Convierte la búsqueda en alerta: casa los mismos anuncios mientras estén a
  tiempo, con los filtros de la frase. Una regla guarda un valor por filtro: si
  la frase trae dos (Sevilla o Cádiz), se lo dice antes. La comunidad de una
  regla es la columna: el anuncio que no la trae y solo la nombra en el texto
  sale en la lista y no en la alerta.
- Si pregunta cuántos o cuánto suman, la cifra se cuenta en la base, no sobre
  los expedientes citados.
- Con las preguntas encendidas para su cuenta (flag `investigador_preguntas`), la
  IA convierte la frase en filtros y responde con contratos, un ranking o una
  cifra. Quita un filtro sin volver a pasar por la IA, afina con otra frase y
  llega de cada cifra a sus contratos. Una pregunta que ya dice qué contratos
  busca no hereda los filtros de la anterior. Lo dudoso va aparte y con su
  motivo. Si no quiere que la IA lea la frase, la busca como palabras.
- Si la frase pide algo que los filtros no miran (una certificación, si son
  pymes), lo lee encima de la respuesta: lo que ve no lo tiene en cuenta.
- Crea una alerta con los filtros de la respuesta, también si hoy no hay ningún
  contrato. Antes de crearla ve cuáles no guarda la regla.
- Pregunta al asistente por esos mismos contratos, sin marcarlos: sus cifras son
  las de la pantalla y lee los primeros de la lista. Si quita un filtro con el
  asistente abierto, la siguiente pregunta ya no lo lleva.
- La respuesta llega dibujada. Ve cuántos contratos deja cada filtro y, si no
  queda ninguno, cuál soltar. Elige un sector o un mes en el dibujo, mueve la baja
  mínima o la fecha de vencimiento y ve al momento cuántos entran. De una suma ve
  qué contratos la forman y aparta los que quiera para rehacer la cuenta. Si el
  dibujo falla, la respuesta se lee igual.

### CU-24 — Ver el trabajo del equipo desde Dirección

- **Quién:** dirección. **Dónde:** `/direccion`.
- **Resultado** empieza por el año: cuánto lleva ganado, contrato a contrato,
  frente a su objetivo y al año pasado a estas fechas, y en cuánto acabaría con
  lo previsto. Marca una oferta presentada y ve cuánto le faltaría si la gana. Si
  ganando como hasta ahora no llega, ve cuánto más tiene que presentar.
- Pasa al año anterior y lo ve cerrado: lo ganado, y si cumplió el objetivo que
  tenía entonces. Lo corrige, o lo pone si nunca lo fijó. Cambiar el objetivo de
  un año no toca el de los demás.
- Al final ve cuántos contratos se le acaban antes de seis meses, por cuánto, y
  cuántos no tienen la renovación preparada, y pasa a ellos.
- Debajo, cuánto, dónde y por qué no gana en el periodo, sin contar como pérdida
  lo que no ganó nadie. Cada fila abre su pregunta en **Detalle**.
- El primer día elige el objetivo a partir de lo que su NIF ganó el año pasado,
  según lo publicado, y abre su primera oportunidad del Radar. Con menos de cinco
  cierres ve cuántos le faltan y apunta cómo acabaron las presentadas; no ve
  ninguna tasa.
- **Detalle** responde seis preguntas, una abierta cada vez y con su enlace: si
  el previsto es fiable, dónde gana, por qué no salen, si acierta el Radar, cuánto
  cuesta ofertar y qué pasó con cada cierre. Decide si el previsto usa las
  probabilidades de su histórico, y puede deshacerlo. Ve también lo que decía el
  previsto cada mes, frente a cómo acabó el año. De un motivo de pérdida pasa a
  los cierres que lo sostienen, y de cada cierre a su oportunidad.
- El gasto en preventa se reparte según cómo acabó cada oferta y dice a cuántas
  les falta el coste. El margen solo cuenta los contratos con importe y coste de
  ejecución conocidos.
- Las retiradas del periodo y los descartes permanentes del Radar pueden sugerir
  ajustes con el recuento que los respalda. No cambian pesos ni alertas.
- **Equipo** enseña las horas de cada persona en las próximas cuatro semanas,
  oferta a oferta, y las que no lleva nadie. Pasa una oferta a otra persona, que
  queda de responsable y con sus tareas, y puede deshacerlo; si la lleva alguien
  distinto de quien tiene las tareas, solo pasan las tareas. Cada aviso por
  persona abre en el tablero las oportunidades que cuenta, y se ven de entrada si
  nadie ha puesto sus horas.
- Se lleva el cuadro en CSV, con el margen y el saldo ponderados y los cierres uno
  a uno. Distingue datos ausentes de ceros registrados.
- Si programa el informe semanal en Equipo, el correo dice también cómo va el año
  frente al objetivo y cuántas presentadas siguen sin resultado.
- La actividad reciente está en Equipo › Actividad.

### CU-25 — Proteger mi cuenta con la verificación en dos pasos

- **Quién:** cualquier usuario. **Dónde:** Mi perfil › Mi cuenta, Cómo entras.
- La activa escaneando un código QR con su app de autenticación, o escribiendo
  la clave, y confirmando con el primer código. Ve
  sus códigos de recuperación una sola vez. Un alta a medias se reempieza.
- Desde entonces, entrar pide el código además de la contraseña. Cada código
  sirve una vez, el de la app y el de recuperación: tras usar uno hay que
  esperar al siguiente.
- Si perdió o gastó sus códigos de recuperación, genera diez nuevos con un
  código vigente de la app, sin desactivarla; los anteriores dejan de valer.
- La desactiva con un código vigente, y sin él no.

### CU-26 — Salir, traspasar o borrar una organización

- **Quién:** miembros y propietaria del equipo. **Dónde:** Equipo ›
  Personas.
- Un miembro sale y deja de verla; la propietaria no puede salir sin
  traspasarla antes, y el motivo se lo dice.
- La propietaria traspasa la propiedad a otro miembro activo y queda como
  administradora.
- Antes de borrarla ve cuánto trabajo se lleva el borrado, y lo confirma
  escribiendo el nombre; la organización personal no se borra por aquí.
- Borrada, no queda nada suyo: tampoco sus cuentas con las notas, sus etiquetas,
  su cartera, sus plantillas ni sus webhooks.

### CU-27 — Guardar la propuesta del equipo en la oportunidad

- **Quién:** equipo de preventa. **Dónde:** ficha de la oportunidad, Oferta ›
  «Adjuntos del equipo».
- Sube los documentos de la oferta, los descarga con un enlace que caduca y
  retira los que ya no sirven; el mismo fichero no se sube dos veces.
- El tamaño y los tipos admitidos los dicta el servidor, y la pantalla los dice
  antes de elegir el fichero.
- Quien solo lee los ve y los descarga, pero no sube ni retira; otra
  organización no los alcanza ni por su identificador.
- Un entorno sin almacén de documentos lo dice y no acepta ningún fichero.
- Lo que el equipo permite citar de esos documentos es CU-37.

### CU-28 — Acotar Licitaciones y el tablero por etiqueta, responsable y plazo

- **Quién:** comercial y responsable de oportunidades. **Dónde:** `/detalle`,
  `/oportunidades`.
- Filtra los expedientes por una etiqueta de su organización y obtiene todos
  los etiquetados, con su total: los abiertos, los cerrados o todos.
- En el tablero filtra por texto, etiqueta, responsable —o sin él—, próxima
  acción —sin ella o vencida—, plazo de presentación —vencido, 7, 14 o 30
  días— e importe —las que no tienen uno comparable— sobre todas las
  oportunidades. Salvo el texto, los filtros van en la URL y se comparten con ella.
- El responsable y los próximos 14 días están a un clic en la cabecera; el resto,
  tras el botón «Filtros», que en móvil los lleva todos. Allí el tablero enseña las
  tarjetas de una fase cada vez, la que abre.
- El plazo y la próxima acción cuentan solo en las oportunidades abiertas y sin presentar, igual
  que en Dirección.

### CU-29 — Enterarme de lo que me concierne desde la campana

- **Quién:** cualquier miembro de una organización. **Dónde:** la campana de la
  barra de ámbito, y «Ver todas».
- Ve solo lo suyo en la organización activa: alertas propias o suscritas, cambios en
  lo que sigue, menciones, tareas y plazos de sus oportunidades y avisos de la
  organización. Las novedades del mercado no están: cuántas hay lo dice el
  Resumen, y cuáles son, Licitaciones.
- Lo que una regla encuentra de una vez es un solo aviso, con cuántas son; si es
  más de una, abrirlo lleva al Radar con «De mis alertas».
- Mirar la campana no marca nada; cada aviso se marca al abrirlo, y «Marcar
  todo como leído» es una acción aparte.
- Recorre la lista completa, paginada, filtrando leídos y sin leer, y pone en
  pausa la regla que disparó una alerta sin salir de la campana.

### CU-30 — Tener al día la documentación acreditativa

- **Quién:** propietario o administrador de la organización. **Dónde:**
  Equipo › Empresa.
- Declara cada documento con su tipo —certificación técnica, o documentación
  administrativa: corriente con la AEAT y con la Seguridad Social, ROLECE,
  clasificación— y hasta cuándo vale.
- Con los NIF declarados, ve los contratos que la organización ganó en los
  últimos tres años y aún no figuran entre sus referencias, con órgano, año,
  importe adjudicado y enlace a la licitación; los añade uno a uno o todos y
  los guarda con el resto del perfil. Nada se guarda solo: lo adjudicado no
  es lo ejecutado.
- Ve el estado de cada uno (vigente, caduca en N días, caducado, sin caducidad
  declarada), ordenado por la próxima caducidad.
- Recibe en la campana y por correo un aviso a 60, 30 y 7 días y al caducar,
  una sola vez por umbral y documento; renovarlo con otra fecha vuelve a
  avisar en sus umbrales. Lo puede apagar en Mi perfil › Avisos.

### CU-31 — Pedir acceso, recibirlo y crearme la cuenta

- **Quién:** una persona sin cuenta, y quien administra los accesos. **Dónde:**
  la portada, el panel de solicitudes y `/login`.
- Pide acceso desde la portada. Con un correo de empresa se le concede solo a
  esa dirección, sin esperar a nadie; con uno público (Gmail…) lo concede la
  operadora desde el panel. En los dos casos le llega un correo con el enlace
  para crearse la cuenta, y la operadora ve quién concedió —ella o la regla— y
  lo puede revocar.
- Se da de alta con ese correo y le llega un enlace de activación. Al abrirlo
  elige la contraseña con la que va a entrar; la que escribió en el alta no
  sirve por sí sola, porque otro pudo darse de alta con su correo. Si la habían
  invitado a un equipo, entra ya dentro de él.
- Sin el acceso concedido, el alta lo dice y no crea nada. Si se revoca y no
  entraba por otra vía, se le cierra la sesión en el momento, deja de poder entrar con su contraseña (también con Google) y sus claves de API
  personales dejan de funcionar.

### CU-32 — Revisar y exportar lo que cambió en la organización

- **Quién:** propietario o administrador de la organización. **Dónde:**
  Equipo › Actividad, «Lo que ha cambiado en el equipo».
- Ve, del más reciente al más antiguo, quién entró y salió del equipo, los
  cambios de rol, de configuración, de capacidad y de pesos del go/no-go,
  quién exportó el tablero de oportunidades, quién importó ofertas pasadas (CU-59) y
  qué adjuntos se permitió citar o se dejó de permitir (CU-37), con quién lo hizo (por su identidad, nunca por
  su correo).
- Acota por fechas, recorre el rastro página a página sin repetir ni saltarse
  nada y se lo lleva en CSV.
- Un miembro que no administra no lo ve.

### CU-33 — Mantener la integración del equipo por webhook

- **Quién:** propietario o administrador de la organización. **Dónde:**
  Equipo › Conexiones.
- Da de alta un webhook (el secreto se enseña una vez) y lo prueba con una
  entrega de prueba en su formato.
- Rota el secreto tras confirmarlo: recibe uno nuevo, una sola vez, y el
  anterior deja de firmar en el acto.
- Ve en el historial qué entregas fallaron y reenvía una; queda en cola para
  el siguiente ciclo de reintentos.
- Otra organización no ve el webhook ni puede rotarlo ni reenviar sus entregas.
- Un miembro o un lector de la misma organización tampoco lo ve (la URL es un
  secreto portador). Si quien puso su URL sale, se le retira o cierra su cuenta,
  el webhook queda inactivo hasta que un propietario o administrador lo reactive;
  mientras tanto no se puede reenviar nada.

### CU-34 — Arrancar por lo que da valor

- **Quién:** quien entra en una organización recién creada. **Dónde:**
  `/resumen`, «Primeros pasos», debajo del mapa de cierres; la búsqueda por
  empresa o por criterios, en `/equipo?tab=organizacion`.
- A quien solo tiene su espacio personal, sin oportunidades ni alertas, el Resumen le
  pregunta antes el NIF de su empresa, y «Buscar» sigue en CU-53 con la búsqueda
  hecha. Con «Ahora no» ve los primeros pasos, y no se le vuelve a preguntar en ese
  navegador.
- Los tres pasos enlazan con encontrar la primera oportunidad, crear o revisar la
  alerta y completar la capacidad (NIF, certificaciones y facturación). La
  organización personal no declara nada de eso: su paso es crear una de equipo.
- Cada paso se marca hecho solo, con lo que ya dice la API; lo que no se puede
  comprobar dice «sin comprobar», nunca «pendiente». Quien no gestiona la
  organización no puede leer sus NIFs, así que para esa persona el paso de
  capacidad sale pendiente o sin comprobar, nunca hecho.
- Con los tres hechos, los pasos desaparecen; también se pueden ocultar.
- Mientras la organización, también la personal, no tiene ninguna oportunidad,
  «Encuentra licitaciones para tu empresa» le deja explorar antes de completar el
  perfil: por criterios manuales o con sugerencias del histórico de una empresa
  buscada por nombre o NIF. Buscar no declara el NIF de la organización y
  preparar una alerta no la guarda.

### CU-35 — Decidir desde la ficha si se presenta

- **Quién:** quien evalúa un expediente para su organización. **Dónde:**
  `/detalle`, ficha completa.
- La ficha completa y el panel lateral tienen los mismos apartados, con el mismo
  nombre y en el mismo orden: Resumen, Requisitos, Guion, Competencia y
  Documentos. Cada dato está en uno solo.
- Arriba, si la abrió antes, lee qué cambió desde entonces (plazo, importe,
  estado, documentos nuevos); la primera vez no hay franja.
- En Resumen ve de qué sale la puntuación y una sola cronología: las fechas
  publicadas y lo que le ha pasado al expediente, con «hoy» en su sitio.
- En Requisitos ve si su organización cumple lo que pide el expediente:
  cuántos requisitos cumple y cuáles no, con su motivo, sin abrir la
  oportunidad. Lo que queda sin contrastar nunca cuenta como cumplido, y cada
  requisito dice por qué: falta un dato de su organización, o el pliego no lo
  cifra. Si algo no se cumple, ve con qué empresas del segmento podría ir en UTE.
- En Requisitos está todo lo que piden, y en ningún otro apartado: con qué se
  gana (criterios), qué hace falta para presentarse (solvencia, garantías,
  certificaciones, equipo, documentación) y qué obliga durante el contrato
  (niveles de servicio, penalizaciones). Lotes, criterios, solvencia y garantías salen siempre, venga
  el expediente de la fuente que venga. Lo del anuncio y lo del pliego van en
  listas distintas, cada una con su nombre, y lo del pliego con la página que lo
  dice; si no está en ninguno de los dos, o el pliego aún no se ha extraído, el
  apartado lo dice en vez de desaparecer.
- En Requisitos ve también las condiciones publicadas que conviene revisar,
  cada una con lo publicado y su artículo: un volumen de negocios por encima
  de 1,5 veces el valor estimado, más de la mitad de los puntos por juicio de
  valor, o una ISO 9001 o 14001 sin mención de equivalentes. Son indicios, no
  infracciones, y la ficha lo dice. Si el contrato está sujeto a recurso
  especial y se conoce la fecha del anuncio de licitación (sin anuncio previo),
  junto a ellos ve hasta qué día puede recurrir el pliego (orientativo, 15 días
  hábiles desde el anuncio), y si sigue el expediente o es responsable de su
  oportunidad, la campana se lo recuerda a 5 días y a 1, aunque la presentación
  ya haya cerrado.
- En Competencia ve lo que su organización ya ganó con ese órgano y en ese
  CPV, y cómo acabaron sus oportunidades con el órgano; sin NIF declarado se
  le pide declararlo en vez de enseñar ceros. El órgano enlaza a su perfil en
  Mercado.
- Para el precio ve primero lo que consta: a cuánto bajaron los contratos parecidos
  ya adjudicados, cuántos son y cuáles, y los puntos que da cada baja con la fórmula
  del pliego, diciendo cuánto baja la mejor oferta que supone y, si hay varias
  fórmulas, de qué lote es la que usa. La estimación propia va al final, como intervalo; si es tan ancho que no
  orienta, lo dice. La cifra única de «baja esperada» solo sale cuando el modelo mejora
  con claridad a la mediana de su segmento. Lo ya adjudicado enseña su baja real.
- Desde la cabecera abre la oportunidad (o va a la que ya existe, sin
  duplicarla) y descarga el dossier de decisión en PDF.

### CU-36 — Saber en qué acuerdos marco y sistemas dinámicos entrar

- **Quién:** quien evalúa un expediente para su organización. **Dónde:**
  `/detalle`, con la vista «Marcos y SDA» de Licitaciones, la pestaña Competencia
  del panel lateral y la sección Competencia de la ficha completa; y Agenda ›
  Renovaciones.
- Con la vista «Marcos y SDA» ve los que admiten empresas hoy, el que más genera
  arriba. Un sistema dinámico sigue ahí mientras dura, aunque haya pasado la
  fecha límite de su primera fase o ya conste adjudicado, y su ficha dice que
  sigue admitiendo empresas; un acuerdo marco, solo mientras se licita. De TED solo
  están los que siguen en plazo: su anuncio no distingue el sistema de un contrato
  dentro de él.
- De cada uno ve lo adjudicado en los últimos 12 meses y en cuántos contratos,
  en dos cifras que no se suman: los contratos basados que la fuente enlaza con
  él y, aparte, los que su órgano ha adjudicado en sistemas del mismo tipo sin
  que la fuente diga de cuál salen. Los de otros órganos adheridos no se pueden
  atribuir y no se cuentan. En la ficha ve los últimos ejemplos. Sin ninguno
  sale «sin dato», no cero.
- Si abre una oportunidad en un sistema dinámico, la agenda y la ficha no la dan por
  vencida ni por adjudicada mientras el sistema dure, tampoco con la solicitud
  presentada: lo que se publica son las empresas que ya han entrado, y el aviso lo dice
  así. El resultado de la suya lo anota la organización.
- Puede seguirlo como cualquier licitación, y cuando aparece un contrato basado
  que la fuente enlaza con él recibe «Contrato basado nuevo» en la campana y en
  su resumen por correo, una vez por contrato.
- En un acuerdo marco o un sistema dinámico de adquisición ve cuántas empresas
  están admitidas y cuáles —una por empresa, con sus lotes, no una por fila de
  adjudicación—, y hasta cuándo está vivo, con la fecha rotulada «estimada»
  cuando sale de la duración. De un marco que aún se licita ve la duración
  publicada, sin fecha. De un sistema dinámico casi nunca hay admitidos: las
  fuentes no los publican, y sale «sin dato».
- Ve si su organización está entre los admitidos, por sus NIF declarados; sin
  NIF declarado se le pide declararlo, y si algún admitido se publicó sin NIF
  no se le dice que no está.
- En un contrato basado ve que lo es y que solo compiten los admitidos del
  marco. Si la fuente publica cuál es su marco (TED y la PSCP lo hacen) y ese marco está
  en el producto, ve cuántos admitidos tiene ese marco —en todos sus lotes: la
  fuente no dice de cuál cuelga el contrato—, si su organización es uno de
  ellos y hasta cuándo vive el marco, con enlace a su ficha. Si el marco se
  conoce pero no está en el producto, ve su referencia; si está pero se recogió
  antes de leerse como marco, ve el enlace y los admitidos «sin dato». Si la fuente no lo
  publica (PLACSP solo lo nombra en el título), todo eso sale como «sin dato»:
  no se deduce.
- En el marco ve los contratos basados que lo citan, con enlace a cada uno;
  si ninguno lo cita sale «sin dato», no cero.
- En Renovaciones, el marco que vence va rotulado como tal: lo que se relicita
  es el marco entero, y cada fila es uno de sus admitidos. Un marco sin
  admitidos publicados —casi todos los sistemas dinámicos— no aparece ahí: el
  listado es de contratos adjudicados. La cabecera dice que las fechas se calculan
  con la duración; solo se marca la que está publicada.

### CU-37 — Citar los documentos propios de la organización

- **Quién:** equipo de preventa. **Dónde:** ficha de la oportunidad, Oferta ›
  «Adjuntos del equipo»; el Investigador y el guion de la oferta.
- Permite, fichero a fichero, que un adjunto se cite. Antes de activarlo, la
  pantalla dice quién verá los extractos y qué se guarda; después ve si el
  fichero se está leyendo, si ya se puede citar o por qué no se pudo leer.
- El Investigador y el guion de la oferta enseñan, junto a las citas del
  pliego, extractos literales de esos documentos, rotulados como de su
  organización, con el fichero, la página y la oportunidad de la que salen. El
  fichero se descarga con el enlace que caduca.
- Quitar el permiso o retirar el adjunto borra el texto guardado. Quien solo
  lee ve las citas, pero no cambia el permiso.
- Otra organización no recibe esos extractos ni preguntando lo mismo ni
  pidiendo el adjunto por su identificador.
- Cuántos documentos pueden citarse, y de qué tamaño y tipo, lo dicta el
  servidor; cada cambio de permiso queda en el rastro de la organización.

### CU-38 — Ver lo que un contrato ha acabado costando y si su órgano suele ampliarlos

- **Quién:** quien evalúa un expediente o sigue un contrato vigente. **Dónde:**
  `/detalle`, Resumen, en el panel lateral y en la ficha completa.
- Ve las modificaciones que el órgano publicó del contrato (art. 207.3 LCSP),
  de la más antigua a la más reciente: fecha, motivo, lo que añade cada una en
  importe y en plazo, el importe tras ella y de qué fuente sale (PLACSP o el
  aviso de modificación de TED, con enlace al aviso). Lo que la fuente no
  publica —la fecha cuando un anuncio cubre varias modificaciones, el motivo
  cuando no lo escribe— sale como «sin dato», no deducido.
- Por contrato (lote), ve lo adjudicado frente al importe tras la última
  modificación y la variación, solo cuando las dos cifras están publicadas y
  sin IVA.
- Ve cuánto suele ampliar ese órgano sus contratos: la mediana de esa
  variación entre sus contratos modificados, con su N. Por debajo de la muestra
  mínima (10 contratos) ve «sin datos suficientes» y el N, no una cifra.
- Un aviso de modificación de TED aparece en la ficha del expediente que
  modifica cuando se sabe cuál es (el aviso original, el `idEvl`, o el
  expediente dentro del mismo órgano); si no, no se cuelga de ninguno por
  parecido de título. Y ya no aparece como una licitación más.

### CU-39 — Empezar la memoria técnica en Word desde el guion

- **Quién:** equipo de preventa. **Dónde:** ficha de la licitación, Guion; se
  llega también con «Guion de la oferta», en la cabecera.
- Antes de generarlo ve los criterios que va a cubrir y cuánto pesa cada uno; si
  el pliego no se ha extraído, lo extrae desde ahí. Llegar al apartado no genera
  ni gasta IA: solo lo hace «Generar guion».
- Con el guion generado, descarga un documento de Word con un apartado por
  criterio, sus puntos, qué cubrir en cada uno con la página del pliego que lo
  pide, los extractos literales de los documentos de su organización y un hueco
  para redactar.
- El documento no trae texto redactado: lo que no escribe el equipo va en un
  solo estilo («Guía») para borrarlo de una vez antes de presentar.
- Descargar no genera ni gasta IA. Sin guion, o si el pliego cambió desde que
  se generó, lo dice y pide generarlo de nuevo.

### CU-40 — Presentar una oportunidad en el comité

- **Quién:** quien lleva la oportunidad, ante dirección. **Dónde:** ficha de la
  oportunidad, «Presentar al comité».
- A pantalla completa responde, en el orden en que se pregunta: qué importe y
  plazo hay en juego, si se cumple lo que pide el pliego, contra quién y a qué
  precio. Cada bloque empieza por su conclusión.
- La decisión y su motivo se guardan ahí mismo, sin volver a la ficha.
- No tiene datos propios: son los de la ficha. Lo que falta dice por qué falta,
  y lo que no se pudo cargar no se presenta como ausente.
- «Compartir dossier» crea un enlace temporal que se abre sin cuenta. Antes de
  crearlo dice qué verá quien lo tenga, incluidos la oferta prevista y el motivo
  de la decisión.

### CU-41 — Integrar los sistemas del equipo con una clave que no es de nadie

- **Quién:** propietario o administrador de la organización. **Dónde:** Equipo ›
  Conexiones.
- Crea una clave eligiendo qué puede hacer y cuándo caduca. Se enseña una sola
  vez.
- La clave sigue valiendo si quien la creó cambia de contraseña, pierde el rol o
  se va. La lista avisa de que esa persona ya no gestiona el equipo, para
  rotarla.
- Solo alcanza el trabajo de esa organización, y nada de la cuenta de nadie.
- Cualquier propietario o administrador la rota o la revoca. Si no queda nadie
  que la gestione, se apaga.

### CU-42 — No perder los demás plazos que fija el pliego

- Un cambio de hora puede renovar el recordatorio aunque se mantenga el día.
  Rige el vencimiento efectivo y no se apilan umbrales ya pasados.
- **Quién:** equipo de preventa. **Dónde:** Agenda › Pendiente, campana y
  calendario suscrito.
- Consultas, visita, muestras, subsanación, documentación del adjudicatario,
  garantía y firma salen en la agenda junto a su oportunidad, y cada uno abre la
  página del pliego de la que se leyó.
- Se distingue la fecha que el pliego escribe de la que se calcula («6 días
  naturales antes del fin del plazo»). La calculada dice de qué sale; en días
  hábiles, que es orientativa. Desde la publicación solo se cuenta si consta la
  del anuncio de licitación.
- Si el pliego no da para una fecha —«10 días desde el requerimiento»— se enseña
  lo que dice, sin fecha, sin aviso y fuera del calendario.
- Avisa siete días y un día antes a quien lleva la oportunidad, una vez por
  plazo.
- Lo de antes de presentar deja de salir al presentar la oferta; lo del
  adjudicatario sale desde entonces y hasta 45 días después de ganar.

### CU-43 — Enterarse con meses de lo que vence en tu segmento y de quién lo tiene

- **Quién:** cualquiera con una regla de seguimiento. **Dónde:** Agenda ›
  Renovaciones, la campana y el correo diario.
- Las reglas de Mi Watchlist avisan también de los contratos ya adjudicados de
  su segmento que acaban en 12, 6 y 3 meses. Los criterios de la presentación
  de ofertas (plazo, cierre, puntuación) no cuentan, y una regla que solo tenga
  esos no avisa de vencimientos.
- Llega un aviso por regla, como mucho uno por semana, con cuántos son y los
  primeros: título, órgano, quién lo tiene, su importe sin IVA y cuándo acaba,
  diciendo si la fecha se publicó o se calculó.
- El aviso abre Renovaciones con ese segmento ya filtrado y solo con los contratos
  que van a acabar.
- Renovaciones dice de cada contrato entre qué meses se espera el nuevo concurso, con
  cuántos casos parecidos lo respaldan, o que ya ha salido y cuándo cierra. Lo que no
  tiene muestra sale «Sin estimar».
- Enseña también, marcados «en prórroga», los que ya acabaron y pueden seguir
  prorrogados según su valor estimado. Una casilla los quita. Las cifras de
  arriba y los avisos no los cuentan.
- La lista se ordena por oportunidad o por cuándo sale el nuevo concurso: primero los
  que siguen en plazo y luego los que se esperan antes.
- Al revés: desde Renovaciones, con filtros puestos, «Avisarme de este segmento»
  abre la regla rellena y dice lo que no cabe en ella.
- Al anticipar uno, su oportunidad sale en Agenda › Pendiente con la fecha en que
  se espera la relicitación y quién lo tiene, también si ya estaba en prórroga.
  Que el contrato vigente esté adjudicado no la da por perdida: ni va a «Vencidas» o «Por cerrar» ni se
  retira en bloque. Si el contrato termina sin relicitarse, sigue en «Contratos
  por renovar», detrás de los que aún no han acabado; en la lista, en «Sin fecha».
  La ficha dice quién lo tiene y no propone retirarla.
- Un contrato no se repite, salvo que entre en una ventana más urgente o una
  prórroga larga le ponga otro final. Guardarlo en favoritos o preparar su
  oportunidad no lo calla.
- No llega otra vez a seis meses lo que ya te contó el aviso de una cuenta que
  sigues. Tampoco lo que tu organización tiene en cartera con un responsable
  activo y fecha de fin: de eso avisa la cartera, solo a esa persona, a 6, 3 y
  1 meses.
- Se apaga en Mi perfil › Avisos, o pausando la regla.

### CU-44 — Saber si a ese precio se gana dinero

- En el control se pueden guardar bajas y puntos técnicos supuestos del rival
  para comparar escenarios por revisión. La simulación no cambia la oferta.
  Sin base comparable del lote o expediente no infiere IVA ni calcula precio
  desde la baja. Sin fórmula única no atribuye puntos al escenario.
- **Quién:** quien prepara la oferta. **Dónde:** la oportunidad, Precio ›
  «De qué está hecho».
- Escribe lo que cuesta ejecutar el contrato: líneas de cantidad por coste
  unitario y los indirectos como porcentaje sobre las directas. Los perfiles que
  pide el pliego se añaden con sus horas y su cita, siempre sin coste: la tarifa
  máxima es un precio.
- Ve el coste directo, los indirectos, el total, la baja máxima sin perder
  (redondeada hacia abajo) y el margen en euros y en porcentaje de la oferta
  prevista, de los tres escenarios del mercado y de las bajas del simulador. Sin
  líneas, o con el coste directo a cero, no hay margen: se dice qué falta.
- Todo va sin IVA, también la oferta prevista. Se usa la base publicada para el
  lote elegido, sin heredar el tratamiento fiscal del expediente. Si el importe
  incluye IVA, no consta su base o falta, lo dice y no lo compara ni permite
  trasladar el escenario a la oferta como si fuera una base conocida.
- Si alguien guarda a la vez, no se pisa nada sin avisar. Quien solo lee lo ve y
  no lo edita, y no sale en la ficha en PDF, las exportaciones, los enlaces
  compartidos ni los webhooks. Tampoco lo abre una clave de API.

### CU-45 — Guardar una vez los documentos que se repiten en cada oferta

- **Quién:** equipo de preventa. **Dónde:** Equipo › Empresa, «Biblioteca de
  documentos», y la ficha de la oportunidad.
- Sube certificados, currículos y memorias con su tipo y su vigencia, los filtra,
  los corrige y los descarga. Lo caducado y lo que caduca pronto se avisa.
- Al soltar el PDF de un certificado, la pantalla propone qué es y hasta cuándo
  vale, con la frase de la que lo saca. Lo confirma una persona: leerlo no guarda
  nada, y lo que no se encuentra queda en blanco.
- Un certificado que se llama como una certificación declarada en el perfil de
  capacidad aparece como su documento.
- En una oportunidad, «Añadir de la biblioteca» copia el documento como adjunto.
  Si el kit de presentación pide algo que está en la biblioteca, lo ofrece y avisa
  si ha caducado; marcarlo como listo sigue siendo cosa de una persona.
- Borrar un documento borra también su fichero. Las copias ya añadidas a una
  oferta se quedan. Al borrar la organización se borra todo.
- Quien trabaja solo la tiene en su organización personal. Borrar la cuenta borra
  esos documentos y sus copias en oportunidades de esa organización, y no toca los
  demás adjuntos ni los de una organización compartida. Si algo no se puede
  borrar, se lo dice antes de salir.
- Quien solo lee los ve y los descarga, pero no sube, corrige ni borra; otra
  organización no los alcanza ni por su identificador.

### CU-46 — Preparar el DEUC y los anexos sin volver a teclear la empresa

- El control permite vincular adjuntos a los requisitos, contrastar la cita y
  descargar la matriz por sobres. La vigencia procede de la copia coincidente
  en la biblioteca. Activada la doble revisión, una segunda persona debe
  validar la misma versión; una excepción no sustituye esa validación.
- **Quién:** quien administra la organización, una vez; después, quien prepara la
  oferta. **Dónde:** Equipo › Empresa, y el kit de presentación, en la
  vista Oferta de la oportunidad.
- Guarda una vez el domicilio, el contacto, si es pyme y quién firma. El DNI de
  quien firma no se guarda.
- En el DEUC, la declaración responsable y la oferta económica del kit ve antes de
  descargar qué va a faltar y dónde se arregla. Si el pliego trae su propio modelo,
  lo dice y abre su página: ese modelo manda.
- Descarga un Word editable con los datos de la empresa, su perfil de capacidad y
  el precio guardado, con el IVA aparte. Lo que falta sale marcado; los motivos de
  exclusión y las declaraciones salen sin contestar.
- Quien no administra la organización no ve el NIF ni la razón social: le salen
  marcados.
- En Oferta ve los días que quedan hasta el cierre con los documentos por
  preparar, y revisa el GO, la solvencia, los sobres y sus responsables, el
  margen y el plazo. El control separa los bloqueos de los avisos. Puede guardar
  un borrador con horas y coste acumulados, vincular la versión del adjunto,
  comprobar la firma y, tras registrar la entrega, vincular su justificante.
  Para confirmar con bloqueos o sin esas comprobaciones debe justificar la
  excepción. El historial conserva las revisiones: confirmar no presenta la oferta.

### CU-47 — Ver qué cambió cuando rectifican el pliego

- Documentos distingue la última comprobación del listado en origen de la
  de cada archivo. Una nueva extracción local no acredita una visita al portal.
- **Quién:** cualquier usuario. **Dónde:** «Qué cambió», junto a los documentos
  de la ficha y del expediente de una oportunidad; el aviso de documento nuevo
  lleva ahí.
- Ve las cláusulas añadidas, quitadas y modificadas, con el antes, el después y
  la página de cada versión, y primero las que mueven plazos, presupuesto,
  solvencia, criterios, garantías o penalidades. También los cambios de fecha
  límite e importe del anuncio.
- Repaginar el mismo texto no cuenta como cambio. Una versión escaneada o sin
  leer se declara no comparable, y si hay duda sobre qué documento sustituye a
  cuál, lo dice en vez de compararlos.
- Un documento que complementa a otro sale como documento nuevo.
- Los cambios sugieren qué revisar antes de mantener el GO. Si cambia el
  contenido de un requisito del kit, se vuelve a pedir confirmación sin borrar
  la tarea asociada. No se sobreescribe una revisión de otra persona.

### CU-48 — Preguntar al órgano lo que no cuadra

- **Quién:** miembro con permiso de escritura; con lectura, solo se consulta.
  **Dónde:** «Preguntas al órgano», en la vista Encaje de la oportunidad.
- Ve hasta cuándo se puede preguntar, si el pliego escribe la fecha; si no, el
  texto del pliego o «sin dato».
- Ve las contradicciones detectadas entre documentos o con el anuncio (fecha
  límite, presupuesto, ponderaciones, fórmula del precio, cuantía de las
  penalidades, anexos sin publicar), cada una con sus dos partes y su página. La
  añade a las preguntas o la descarta.
- Anota sus propias dudas, las copia o las descarga, y las envía él en la
  plataforma del órgano: Outvey no envía nada. Después anota qué día las
  envió y qué contestaron, y puede enlazar el documento de la respuesta.
- Corregir no borra lo anterior: cada cambio queda en el historial de la
  oportunidad.

### CU-49 — Cumplir las obligaciones del contrato ganado

- **Quién:** quien ejecuta el contrato. **Dónde:** Oportunidades › Contratos, en la
  ficha del contrato.
- La ficha del pliego propone los niveles de servicio, las penalidades y las
  garantías, cada una con su página. Ninguna entra en seguimiento sin aceptarla;
  se descarta y se recupera, y se añade a mano la que falte.
- Cada revisión dice si cumple, cuándo, una nota y la penalización si la hubo.
  No se edita ni se borra: corregirla deja otra en su lugar y conserva la
  primera en el historial.
- La próxima revisión tiene fecha y, si se quiere, responsable. Sale en la
  agenda, y desde ahí se registra. Si solo se completa su tarea en la
  oportunidad, la obligación dice que falta registrar la revisión.
- Lo aceptado no cambia si el pliego se vuelve a leer.
- Otra organización no ve ni toca nada; quien solo lee, lo ve sin poder
  cambiarlo.

### CU-50 — Preguntar por tu trabajo desde tu propio asistente

- **Quién:** cualquier miembro de una organización, con su Claude u otro asistente
  que admita MCP. **Dónde:** Mi perfil › Mi cuenta › Conexiones, «Claude u otro
  asistente». Solo aparece si el servicio lo tiene encendido.
- Pega la URL en el asistente, entra con Google con el mismo correo y elige **una**
  organización. Antes de aprobar ve qué datos salen y hacia dónde.
- Después pregunta con sus palabras: qué vence esta semana, en qué fase están sus
  oportunidades, qué contratos se acaban, qué pide un pliego. También por el mercado:
  quién tiene hoy un contrato, qué gana un competidor, a quién le compra un órgano y
  qué contratos de otros vencen. Todo es consulta.
- No salen los precios de las ofertas, los motivos de las decisiones, los
  comentarios, los documentos ni quién lleva cada cosa.
- La conexión se ve en Mi cuenta, con su fecha, y se desconecta ahí. También se corta
  al salir de la organización. Conectar y desconectar quedan en Equipo › Actividad.

### CU-51 — Ver al entrar qué cierra y qué es mío

- **Quién:** cualquier usuario. **Dónde:** Resumen.
- El titular dice qué le espera, y el mapa coloca lo que está en plazo por los días
  que le quedan: lo suyo y lo mejor del Radar, con nombre; las demás calientes, sin él.
- Elige una licitación o un día, lee lo justo para situarla y sale desde ahí a donde
  se trabaja: Oportunidades, el Radar o Licitaciones. De un día lee qué se compra,
  quién y por cuánto en las de más importe.
- Los filtros del ámbito acotan el mapa. Lo suyo sigue siendo suyo con ellos puestos.
- Debajo, cuatro puertas con su cifra: Agenda, Radar, Oportunidades y Licitaciones. A
  una cuenta nueva, en su lugar, los primeros pasos; y si aún no tiene empresa, la
  pregunta por su NIF en el sitio del titular (CU-34).
- La de Licitaciones dice cuántas hay nuevas y desde qué día, y abre la lista desde ese
  día, ya sin las que hayan cerrado hoy; si no hay ninguna, todas las que están en plazo.

### CU-52 — Saber a cuántos concursos llega tu empresa

- **Quién:** cualquier miembro de la organización; declarar, quien la administra.
  **Dónde:** Equipo › Empresa.
- Ve los concursos abiertos de sus tecnologías, uno a uno, y cuáles cumple con lo
  declarado, cuáles no y qué les falta. Un pliego sin leer se dice, no cuenta como
  cumplido.
- «¿Y si tuvieras…?» ordena las acreditaciones que le faltan por cuántos concursos
  abrirían, y enseña cuáles antes de declarar nada.
- Una certificación escrita de otra forma (ISO/IEC 27001 o UNE-EN ISO 27001) es la
  misma norma, y una categoría superior del ENS cubre la inferior. Un ENS sin
  categoría queda por comprobar cuando el pliego pide una.
- Ve qué papel habrá caducado cuando cierre una oferta que está preparando.
- Sin tecnologías en su ámbito no se cuenta nada: se le pide elegirlas.

### CU-53 — Dar de alta tu empresa con su NIF

- **Quién:** quien solo tiene su espacio personal, o quiere otra organización.
  **Dónde:** Equipo › Empresa.
- Escribe el NIF y ve el nombre de la empresa y lo que ha ganado en tecnología.
  Hasta que la confirma no se crea nada; el nombre se puede cambiar antes, no después.
- Ve qué vende, qué puede limitar, qué acredita y sus datos, cada cosa con su
  casilla y de dónde sale. Se guarda solo lo marcado. Las comunidades y el importe
  llegan sin marcar: dejarían fuera licitaciones que podría ganar.
- Si tiene el ENS en vigor, ve su categoría, su caducidad y su domicilio, con un
  enlace al registro del CCN, de donde salen. Con eso basta para reconocerla aunque
  no haya ganado nada.
- Antes de confirmar lee qué correos le van a llegar.
- Si con ese NIF no hay contratos ganados ni ENS, o no quiere darlo, basta el nombre.
  Lo que vende lo elige de una lista.
- Se le pide al menos una tecnología. Con «Lo elijo luego» crea el equipo sin ninguna y
  al acabar se le ofrece elegirlas. Si tampoco guarda ninguna referencia, se lo vuelven
  a preguntar el Radar y el Resumen (CU-10). Si la lista no carga, lo dice y no le impide
  seguir.
- Invita ahí mismo a su equipo pegando los correos, o lo deja para luego. Si uno
  falla, dice por qué y se queda para corregirlo.
- Si algo de lo suyo no se puede guardar, lo dice y se reintenta sin crear la
  organización otra vez.
- Al acabar, lo primero que se le ofrece es ver las licitaciones que encajan; si no
  eligió ninguna tecnología, elegirla.

### CU-54 — Ver cómo está el mercado de tu tecnología

- **Quién:** comercial, preventa o dirección. **Dónde:** Mercado.
- Elige una tecnología, o todas, y lee cuántas licitaciones salieron en los últimos
  doce meses enteros y cuántas en los doce de antes, de qué tamaño son, qué órganos
  compran, con cuántas empresas se compite y cuánto baja el precio.
- En Tecnologías las compara por volumen, cambio y presupuesto. En Territorio ve qué
  comunidades licitan, en qué destaca cada una y dónde falta una plataforma.
- El cambio solo cuenta las plataformas que están completas en los dos años. Lo demás
  se da aparte, y con pocos casos lo dice en vez de sacar una media.
- De cada cifra de lo que está en plazo sale a Licitaciones con esos mismos filtros, y
  de un órgano, a su ficha.

### CU-55 — Saber a cuántos lotes ir, si hay fondos europeos y a quién preguntar

- **Quién:** comercial o preventa. **Dónde:** Licitaciones, la ficha del expediente y
  Oportunidades.
- En Licitaciones se queda con lo que lleva fondos europeos, o con lo que dice que no
  los lleva. Lo que no publica el dato no entra en ninguno de los dos.
- En la ficha lee a cuántos lotes puede presentarse y cuántos puede ganar, si el
  anuncio lo limita; qué fondos lo pagan; y el correo y el teléfono del órgano, con su
  enlace. Lo que falta se dice: «No consta».
- El contacto solo se ve con la sesión iniciada: no sale en la web pública, ni en las
  descargas, ni por una clave de API.
- Si su organización tiene abiertas más oportunidades por lote de las que deja el
  anuncio, cada una lo avisa hasta que cierra las que sobran.

### CU-56 — Encontrar las licitaciones con poca competencia y que te avise

- **Quién:** comercial o preventa. **Dónde:** Licitaciones y Mi Watchlist.
- En Licitaciones filtra y ordena por las ofertas que se esperan, escribiendo «con
  poca competencia» o con el filtro. Es el mismo número que enseña la ficha, que
  además dice de cuántos contratos parecidos sale.
- Guarda esa condición en una regla, con la frase o en el formulario, y el aviso le
  llega por donde los demás: la campana y el correo.
- Sin contratos parecidos suficientes no hay estimación, y el expediente no casa. Un
  negociado sin publicidad tampoco: ahí el órgano invita a quien elige.

### CU-57 — Saber qué hacer al perder

- **Quién:** quien lleva la oportunidad; con lectura, solo se consulta. **Dónde:**
  «Recurrir la adjudicación», en el Resumen de la oportunidad.
- Sale al cerrarla como perdida ante otra empresa, o en cuanto la adjudicación
  publicada es de otra. Si quedó desierta o no se presentó, no.
- Dice qué recurso cabe contra la adjudicación, por qué, hasta qué día y con qué
  artículos. Si con lo publicado no se sabe, lo dice y cuenta el plazo más corto.
- El plazo cuenta desde la notificación, y esa fecha la pone la empresa. Hasta
  entonces es una estimación desde la primera adjudicación publicada, y así se ve. Si
  el expediente solo está en TED no se estima: su fecha es posterior a la notificación.
- Con fondos europeos cuenta 10 días naturales en vez de 15 hábiles. Si no consta si
  los lleva, avisa de que el plazo podría ser ese.
- Descarga en Word la solicitud de acceso al expediente, rellena con los datos de la
  empresa, del órgano y del expediente. Outvey no la envía.
- El plazo sale en la agenda, avisa como los del pliego (CU-42) y entra en el
  calendario. Con «No vamos a recurrir» deja de salir, y se puede volver atrás.

### CU-58 — Saber hasta cuándo te pueden imponer una prórroga

- **Quién:** quien ejecuta el contrato. **Dónde:** Oportunidades › Contratos, en la
  ficha del contrato, y Agenda.
- Ve el último día en que el órgano puede avisar de la prórroga para que obligue, y
  qué pasa si avisa antes y si no: dos meses antes del fin, o lo que pida el pliego si
  es más. Si no se ha encontrado ese plazo en el pliego, lo dice para que lo compruebe.
- Ve de dónde sale la prórroga, con su página del pliego, y cuándo no vale la regla.
- Esa fecha sale en la agenda, avisa y entra en el calendario, hasta que pasa.
- Si no consta que haya prórroga o cuándo acaba el contrato, no se dice nada.

### CU-59 — Importar las ofertas pasadas desde su Excel

- **Quién:** quien puede crear oportunidades. **Dónde:** Oportunidades, «Importar
  histórico»; Dirección lo ofrece cuando todavía no hay cierres.
- Sube un .xlsx o un .csv, o baja la plantilla. Las columnas se reconocen por su nombre
  y las que no, las elige; también dice qué significa una palabra del resultado que
  Outvey no entiende. Con una pestaña por año se leen juntas las que tienen las mismas
  cabeceras, y la pantalla nombra las que no se han leído.
- Antes de guardar nada ve fila por fila cuáles se crearán, cuáles ya están, cuáles no
  están en Outvey, a cuáles les falta un dato y qué datos de la hoja no se guardan. Si un
  número de expediente es de varios órganos, o el órgano no es claramente el mismo, elige
  él; nunca se casa a ciegas.
- Al confirmar entran con la fecha en que se presentaron y se resolvieron, y Dirección las
  cuenta ahí; para la probabilidad de cada etapa, solo en la de presentada. No sale ningún
  aviso, correo ni webhook, y queda en el registro de cambios (CU-32). Las ganadas con el
  contrato en vigor quedan a su nombre, y el aviso de que se acaba (CU-08) le llega a él.
  Lo que no entró se baja en un CSV para corregirlo.
- Repetir la misma hoja no duplica ni cambia lo que el equipo ya tenga escrito, tampoco si
  la abrió desde el anuncio duplicado de otra fuente.
- Los pesos propuestos del Radar no se mueven: no se sabe qué puntuaba aquel día.

### CU-60 — Saber cuánto tarda en pagar la administración

- **Quién:** comercial o dirección, antes de decidir si ir. **Dónde:** la ficha del
  expediente y la del órgano.
- Lee su periodo medio de pago, de qué administración es el dato y de qué mes, con el
  enlace a Hacienda, el máximo legal de 30 días y desde cuándo se cuentan: por lo general,
  desde que aprueba lo entregado, no desde la factura.
- El dato es de la entidad entera (el ayuntamiento, la comunidad), no de ese órgano ni
  de ese contrato, y lo dice.
- Un órgano que no se puede atribuir con seguridad a una administración no lleva dato:
  ni un cero ni el de otra que se le parezca.

### CU-61 — Encontrar a quién ofrecerte como subcontrata

- **Quién:** comercial o desarrollo de negocio. **Dónde:** Radar › Subcontratas.
- Ve los contratos grandes de su perfil que acaba de ganar otra empresa: quién, por
  cuánto, para qué órgano, cuándo y por cuánto tiempo.
- Lee qué dicen el anuncio y el pliego de subcontratar o, si no dicen nada, «No consta».
- No salen los suyos, los de una UTE en la que va, ni los acuerdos marco. Sin el NIF de
  su empresa declarado, avisa de que no puede apartar lo propio.
- Del ganador pasa a su ficha.

### CU-62 — Recibir los avisos en el móvil y el ordenador

- **Quién:** cualquier usuario. **Dónde:** Mi perfil › Avisos › «En este dispositivo».
- Lo activa en cada móvil u ordenador donde lo quiere. El navegador solo pide permiso al
  pulsar. Si lo tiene bloqueado, o en un iPhone sin la web en la pantalla de inicio, lee
  ahí mismo cómo arreglarlo.
- Se manda uno de prueba y ve cómo llega.
- Le suena lo que entra en su campana y pide hacer algo: un plazo suyo que se acerca,
  licitaciones nuevas de sus alertas, una mención, una oportunidad que le asignan y la
  adjudicación de una suya. Lo que apaga en la campana no suena, y en pausa solo los
  plazos que nadie releva.
- Cada cosa suena una vez. Lo que coincide llega en un solo aviso y de noche espera a la
  mañana.
- El aviso no dice de qué expediente ni de qué organización es. Al pulsarlo se abre.
- Lo desactiva ahí, o cerrando la sesión de ese dispositivo, desde él o desde Mi cuenta. Si
  la sesión caduca, sigue recibiendo hasta 30 días, y Mi cuenta lo dice.

### CU-63 — Ver quién se presentó y quién perdió

- **Quién:** comercial, preventa o dirección. **Dónde:** ficha de cualquier licitación
  adjudicada, la siga alguien o no, y el análisis de una empresa en Competencia.
- En la ficha, debajo de a quién se adjudicó, ve por lote todas las empresas que se
  presentaron, cuál ganó y cuál quedó excluida, con sus puntos y lo que ofertaron sin
  IVA si el acta lo dice.
- Debajo de cada lote, un enlace abre la página del acta de la que sale.
- Si el acta todavía no se ha leído, no se ha encontrado o la plataforma no deja
  descargarla, lo dice: nunca sale una lista a medias como si estuviera entera.
- En Competencia ve las últimas que esa empresa perdió: con quién, por cuánto se
  adjudicó y qué ofertó ella. Si alguna ganadora no figura en el acta con el mismo
  nombre, no se da por perdida.

### CU-64 — Revisar un documento de la oferta antes de presentarlo

- **Quién:** quien prepara la oferta; el rol de lectura ve el resultado. **Dónde:**
  «Revisar documento», en la vista Oferta de la oportunidad.
- Elige un adjunto y dice en qué sobre va. Le sale lo que puede dejarle fuera, lo que
  puede costarle puntos y lo que tiene que comprobar, en ese orden, cada cosa con la
  página de su documento y la del pliego.
- En el sobre de juicio de valor busca el precio de la oferta, otros importes y tarifas
  que no salen del pliego, porcentajes de baja y compromisos que el pliego puntúa con
  fórmula. Compara las páginas con el máximo que fija el pliego, mira si cada criterio
  tiene respuesta y avisa de otro expediente, otro organismo o una vigencia vencida.
- Lo que no se pudo mirar se dice: un documento escaneado, un pliego sin leer, un límite
  que no se encontró, el fichero de un ZIP que no se abre o las cabeceras de un Word. La
  letra y el interlineado se citan, pero no se miden. Sin hallazgos no dice que la oferta
  esté bien.
- Una cifra redonda igual al precio, sin el símbolo del euro, sale para comprobarla.
- Si cambian el precio, el lote, el pliego o sus criterios, pide revisarlo otra vez. Otra
  versión del fichero es otro adjunto y empieza sin revisar.
- Si la revisión se queda a medias, sale como fallida y se puede volver a pedir.
- Donde está permitido, puede marcar que la IA busque los criterios que no aparecen;
  solo vale una respuesta cuya cita esté, literal, en el documento.

### CU-65 — Llegar a la segunda vuelta de un concurso que nadie ganó

- **Quién:** comercial o preventa. **Dónde:** Licitaciones, la ficha, Mi Watchlist y
  la campana.
- En la ficha de un concurso cerrado sin adjudicar lee cómo acabó: desierto, el órgano
  desistió o renunció, lote a lote cuando la fuente lo dice así.
- Cuando vuelve a salir, la ficha de la nueva dice que parece la segunda convocatoria,
  cuándo salió la anterior, qué presupuesto y qué plazo tenía y cuáles tiene ahora, y
  lleva a ella. Ninguna fuente publica ese enlace: se dice «parece» y en qué se basa.
- En Licitaciones las filtra por cómo acabó la anterior, y una regla de seguimiento
  puede avisar solo de ellas.
- Quien seguía la anterior, o llevaba una oportunidad que cerró porque quedó desierta,
  recibe un aviso con el plazo de la nueva. Uno por concurso, y solo mientras admite
  ofertas.

## Trazabilidad

<!-- trazabilidad: generado por scripts/check_casos_uso.py — no editar a mano -->

| Caso | Recorrido por la API | E2E en el navegador | Otros tests que lo citan |
|---|---|---|---|
| **CU-01** Entrar y salir de la consola | — | [login.spec.ts](../web/e2e/login.spec.ts) | — |
| **CU-02** Buscar un expediente y abrir su ficha | [test_escenario_ficha_y_filtros.py](../tests/test_escenario_ficha_y_filtros.py)<br>[test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) | [detail-permalink.spec.ts](../web/e2e/detail-permalink.spec.ts)<br>[recorrido-licitaciones.spec.ts](../web/e2e/recorrido-licitaciones.spec.ts) | [detalle-inspector-panel.test.tsx](../web/src/app/(dashboard)/detalle/__tests__/detalle-inspector-panel.test.tsx)<br>[en-plazo-view.test.tsx](../web/src/app/(dashboard)/detalle/__tests__/en-plazo-view.test.tsx)<br>[enlace-ficha.test.tsx](../web/src/components/ficha/__tests__/enlace-ficha.test.tsx)<br>[ficha-flotante.test.tsx](../web/src/components/ficha/__tests__/ficha-flotante.test.tsx) |
| **CU-03** Seguir un expediente y anotarlo | [test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) | [critical-workflows.spec.ts](../web/e2e/critical-workflows.spec.ts)<br>[recorrido-alerta.spec.ts](../web/e2e/recorrido-alerta.spec.ts) | [test_user_id_cambio_email_integration.py](../tests/test_user_id_cambio_email_integration.py)<br>[favoritos-nota.test.tsx](../web/src/app/(dashboard)/mi-watchlist/__tests__/favoritos-nota.test.tsx)<br>[use-watchlist-items.test.ts](../web/src/hooks/__tests__/use-watchlist-items.test.ts) |
| **CU-04** Vigilar el mercado con una alerta | [test_escenario_campana.py](../tests/test_escenario_campana.py)<br>[test_escenario_feed_alertas.py](../tests/test_escenario_feed_alertas.py)<br>[test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) (x4) | [recorrido-alerta.spec.ts](../web/e2e/recorrido-alerta.spec.ts) | [test_avisos_perfil_integracion.py](../tests/test_avisos_perfil_integracion.py)<br>[test_resumen_diario_integracion.py](../tests/test_resumen_diario_integracion.py)<br>[test_user_id_cambio_email_integration.py](../tests/test_user_id_cambio_email_integration.py)<br>[test_watchlist_rules_api.py](../tests/test_watchlist_rules_api.py)<br>[test_watchlist_rules_maquina_property.py](../tests/test_watchlist_rules_maquina_property.py)<br>[triaje-resumen.test.tsx](../web/src/app/(dashboard)/detalle/__tests__/triaje-resumen.test.tsx) |
| **CU-05** Llevar una oportunidad del expediente al cierre | [test_escenario_coste_oferta.py](../tests/test_escenario_coste_oferta.py)<br>[test_escenario_oportunidad.py](../tests/test_escenario_oportunidad.py) (x4) | [recorrido-oportunidad.spec.ts](../web/e2e/recorrido-oportunidad.spec.ts) | [test_pursuit_maquina_property.py](../tests/test_pursuit_maquina_property.py)<br>[test_pursuits_filtros_tablero.py](../tests/test_pursuits_filtros_tablero.py)<br>[resumen.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/resumen.test.tsx) |
| **CU-06** Decidir GO o NO-GO frente a lo que pide el pliego | [test_escenario_gobierno_organizacion.py](../tests/test_escenario_gobierno_organizacion.py) (x3)<br>[test_escenario_oportunidad.py](../tests/test_escenario_oportunidad.py) (x2) | [recorrido-oportunidad.spec.ts](../web/e2e/recorrido-oportunidad.spec.ts) | [test_pursuit_maquina_property.py](../tests/test_pursuit_maquina_property.py)<br>[test_s2_go_no_go.py](../tests/test_s2_go_no_go.py)<br>[metodo-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/metodo/__tests__/metodo-view.test.tsx)<br>[agenda-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/__tests__/agenda-view.test.tsx)<br>[encaje.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/encaje.test.tsx)<br>[resumen.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/resumen.test.tsx)<br>[dialogo-cierre.test.tsx](../web/src/app/(dashboard)/oportunidades/__tests__/dialogo-cierre.test.tsx)<br>[adjudicacion-detectada.test.tsx](../web/src/components/pursuits/__tests__/adjudicacion-detectada.test.tsx) |
| **CU-07** Preparar la oferta con tareas | [test_escenario_capacidad.py](../tests/test_escenario_capacidad.py)<br>[test_escenario_oportunidad.py](../tests/test_escenario_oportunidad.py) | [recorrido-oportunidad.spec.ts](../web/e2e/recorrido-oportunidad.spec.ts) | [precio-lib.test.ts](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/precio-lib.test.ts)<br>[precio.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/precio.test.tsx)<br>[resumen.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/resumen.test.tsx) |
| **CU-08** Vigilar la cartera y preparar la renovación | [test_escenario_oportunidad.py](../tests/test_escenario_oportunidad.py) | — | [agenda-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/__tests__/agenda-view.test.tsx) |
| **CU-09** Guardar una vista del ámbito | [test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) | [critical-workflows.spec.ts](../web/e2e/critical-workflows.spec.ts) | — |
| **CU-10** Priorizar con el Radar | [test_escenario_alcance_empresa.py](../tests/test_escenario_alcance_empresa.py)<br>[test_escenario_campana.py](../tests/test_escenario_campana.py)<br>[test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) (x2) | [recorrido-primer-dia.spec.ts](../web/e2e/recorrido-primer-dia.spec.ts)<br>[recorrido-radar.spec.ts](../web/e2e/recorrido-radar.spec.ts) (x3) | [test_fichas_del_radar_integracion.py](../tests/test_fichas_del_radar_integracion.py)<br>[test_pursuits_rules.py](../tests/test_pursuits_rules.py)<br>[pedir-tecnologias.test.tsx](../web/src/app/(dashboard)/equipo/_components/__tests__/pedir-tecnologias.test.tsx)<br>[page.test.tsx](../web/src/app/(dashboard)/radar/__tests__/page.test.tsx) (x4)<br>[radar-inspector-acciones.test.tsx](../web/src/app/(dashboard)/radar/__tests__/radar-inspector-acciones.test.tsx)<br>[use-radar-consola.test.tsx](../web/src/app/(dashboard)/radar/_hooks/__tests__/use-radar-consola.test.tsx) (x2)<br>[use-radar.test.tsx](../web/src/hooks/__tests__/use-radar.test.tsx) |
| **CU-11** Seguir a un órgano | [test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py) | [recorrido-organos.spec.ts](../web/e2e/recorrido-organos.spec.ts) | — |
| **CU-12** Trabajar en equipo con roles | [test_escenario_acceso_automatico.py](../tests/test_escenario_acceso_automatico.py)<br>[test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py) (x3) | [recorrido-equipo.spec.ts](../web/e2e/recorrido-equipo.spec.ts)<br>[recorrido-solo-lectura.spec.ts](../web/e2e/recorrido-solo-lectura.spec.ts) | [personas-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/personas/__tests__/personas-view.test.tsx) |
| **CU-13** Mantener separados los datos de cada organización | [test_escenario_adjuntos.py](../tests/test_escenario_adjuntos.py)<br>[test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py)<br>[test_escenario_revision_documento.py](../tests/test_escenario_revision_documento.py) | — | — |
| **CU-14** Integrar por API con una clave propia | [test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py) | — | [conexiones.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/conexiones.test.tsx) |
| **CU-15** Exportar mis datos y borrar mi cuenta | [test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py) | [critical-workflows.spec.ts](../web/e2e/critical-workflows.spec.ts) | — |
| **CU-16** Exportar el ámbito a CSV | — | [critical-workflows.spec.ts](../web/e2e/critical-workflows.spec.ts) | — |
| **CU-17** Ajustar mi perfil de puntuación | [test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) | [recorrido-perfil.spec.ts](../web/e2e/recorrido-perfil.spec.ts) | [test_me_profile_routes.py](../tests/test_me_profile_routes.py)<br>[test_para_ti.py](../tests/test_para_ti.py)<br>[test_s3_lotes_api.py](../tests/test_s3_lotes_api.py)<br>[test_s3_pesos_propuestos.py](../tests/test_s3_pesos_propuestos.py)<br>[test_scoring_preview.py](../tests/test_scoring_preview.py)<br>[test_v203_perfil_por_organizacion.py](../tests/test_v203_perfil_por_organizacion.py)<br>[test_v243_perfil_y_entrega.py](../tests/test_v243_perfil_y_entrega.py)<br>[pagina-perfil.test.tsx](../web/src/app/(dashboard)/mi-perfil/__tests__/pagina-perfil.test.tsx)<br>[pesos-propuestos-card.test.tsx](../web/src/app/(dashboard)/mi-perfil/__tests__/pesos-propuestos-card.test.tsx)<br>[tus-datos.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/tus-datos.test.tsx)<br>[page.test.tsx](../web/src/app/(dashboard)/radar/__tests__/page.test.tsx)<br>[use-radar-consola.test.tsx](../web/src/app/(dashboard)/radar/_hooks/__tests__/use-radar-consola.test.tsx)<br>[use-radar.test.tsx](../web/src/hooks/__tests__/use-radar.test.tsx) |
| **CU-18** Estudiar a la competencia | [test_escenario_competencia.py](../tests/test_escenario_competencia.py) (x4) | [recorrido-competencia.spec.ts](../web/e2e/recorrido-competencia.spec.ts) | — |
| **CU-19** Gobernar mi cuenta: preferencias, sesiones y contraseña | [test_escenario_cuenta_y_acceso.py](../tests/test_escenario_cuenta_y_acceso.py) | [avisos-y-cuenta.spec.ts](../web/e2e/avisos-y-cuenta.spec.ts) | [test_repaso_avisos_integracion.py](../tests/test_repaso_avisos_integracion.py)<br>[avisos-view.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/avisos/__tests__/avisos-view.test.tsx)<br>[cambio-contrasena.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/cambio-contrasena.test.tsx)<br>[cuenta-view.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/cuenta-view.test.tsx) |
| **CU-20** Gestionar la plataforma como administrador | [test_escenario_alta_tras_concesion.py](../tests/test_escenario_alta_tras_concesion.py)<br>[test_escenario_revision_datos.py](../tests/test_escenario_revision_datos.py) (x5) | [admin-guard.spec.ts](../web/e2e/admin-guard.spec.ts) | [test_admin_api_keys_route.py](../tests/test_admin_api_keys_route.py)<br>[test_admin_ia.py](../tests/test_admin_ia.py)<br>[test_ficha_de_persona.py](../tests/test_ficha_de_persona.py)<br>[test_unit_admin_revision.py](../tests/test_unit_admin_revision.py)<br>[claves-instancia-card.test.tsx](../web/src/app/(dashboard)/ops/_components/__tests__/claves-instancia-card.test.tsx) |
| **CU-21** Descubrir el producto en la web pública | — | [seo.spec.ts](../web/e2e/seo.spec.ts) | — |
| **CU-22** Leer el pliego con la cita delante | [test_escenario_pliego_rectificado.py](../tests/test_escenario_pliego_rectificado.py) | [pagina-cita.spec.ts](../web/e2e/pagina-cita.spec.ts) | — |
| **CU-23** Preguntar al Investigador en lenguaje natural | [test_escenario_seguimiento.py](../tests/test_escenario_seguimiento.py) (x2) | [recorrido-investigador.spec.ts](../web/e2e/recorrido-investigador.spec.ts) (x3) | [dibujos.test.tsx](../web/src/app/(dashboard)/investigador/__tests__/dibujos.test.tsx)<br>[pasos.test.ts](../web/src/app/(dashboard)/investigador/__tests__/pasos.test.ts)<br>[preguntas-componentes.test.tsx](../web/src/app/(dashboard)/investigador/__tests__/preguntas-componentes.test.tsx)<br>[use-preguntas.test.tsx](../web/src/app/(dashboard)/investigador/__tests__/use-preguntas.test.tsx) |
| **CU-24** Ver el trabajo del equipo desde Dirección | [test_escenario_capacidad.py](../tests/test_escenario_capacidad.py)<br>[test_escenario_documentos_oferta.py](../tests/test_escenario_documentos_oferta.py)<br>[test_escenario_equipo_y_cuentas.py](../tests/test_escenario_equipo_y_cuentas.py) (x3) | [recorrido-direccion.spec.ts](../web/e2e/recorrido-direccion.spec.ts) | [test_informes_programados.py](../tests/test_informes_programados.py)<br>[test_pursuits_filtros_tablero.py](../tests/test_pursuits_filtros_tablero.py) (x2)<br>[test_pursuits_rules.py](../tests/test_pursuits_rules.py)<br>[use-cuadro-direccion.test.tsx](../web/src/app/(dashboard)/direccion/_hooks/__tests__/use-cuadro-direccion.test.tsx) |
| **CU-25** Proteger mi cuenta con la verificación en dos pasos | [test_escenario_cuenta_y_acceso.py](../tests/test_escenario_cuenta_y_acceso.py) | [recorrido-segundo-paso.spec.ts](../web/e2e/recorrido-segundo-paso.spec.ts) | [segundo-paso.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/segundo-paso.test.tsx) |
| **CU-26** Salir, traspasar o borrar una organización | [test_escenario_cuenta_y_acceso.py](../tests/test_escenario_cuenta_y_acceso.py) | [recorrido-organizacion.spec.ts](../web/e2e/recorrido-organizacion.spec.ts) | [ciclo-organizacion.test.tsx](../web/src/app/(dashboard)/equipo/_components/__tests__/ciclo-organizacion.test.tsx) |
| **CU-27** Guardar la propuesta del equipo en la oportunidad | [test_escenario_adjuntos.py](../tests/test_escenario_adjuntos.py) (x2) | [recorrido-adjuntos.spec.ts](../web/e2e/recorrido-adjuntos.spec.ts) | [adjuntos-panel.test.tsx](../web/src/components/pursuits/__tests__/adjuntos-panel.test.tsx) |
| **CU-28** Acotar Licitaciones y el tablero por etiqueta, responsable y plazo | [test_escenario_coste_oferta.py](../tests/test_escenario_coste_oferta.py)<br>[test_escenario_ficha_y_filtros.py](../tests/test_escenario_ficha_y_filtros.py) | [recorrido-etiquetas-y-plazos.spec.ts](../web/e2e/recorrido-etiquetas-y-plazos.spec.ts) | [tablero-view.test.tsx](../web/src/app/(dashboard)/oportunidades/__tests__/tablero-view.test.tsx) |
| **CU-29** Enterarme de lo que me concierne desde la campana | [test_escenario_campana.py](../tests/test_escenario_campana.py) (x3) | [recorrido-campana.spec.ts](../web/e2e/recorrido-campana.spec.ts) | [use-mi-watchlist.test.tsx](../web/src/app/(dashboard)/mi-watchlist/_hooks/__tests__/use-mi-watchlist.test.tsx)<br>[notification-bell.test.tsx](../web/src/components/__tests__/notification-bell.test.tsx)<br>[ver-todas-sheet.test.tsx](../web/src/components/campana/__tests__/ver-todas-sheet.test.tsx) |
| **CU-30** Tener al día la documentación acreditativa | [test_escenario_documentacion.py](../tests/test_escenario_documentacion.py) | — | [test_unit_referencias_sugeridas.py](../tests/test_unit_referencias_sugeridas.py)<br>[page.test.tsx](../web/src/app/(dashboard)/equipo/__tests__/page.test.tsx)<br>[capacidad-documento.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/capacidad-documento.test.tsx)<br>[editor-capacidad.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/editor-capacidad.test.tsx)<br>[empresa-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/empresa-view.test.tsx)<br>[hojas.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/hojas.test.tsx)<br>[referencias-sugeridas.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/referencias-sugeridas.test.tsx)<br>[papeles.test.ts](../web/src/app/(dashboard)/equipo/_lib/__tests__/papeles.test.ts)<br>[vigencia.test.ts](../web/src/lib/__tests__/vigencia.test.ts) |
| **CU-31** Pedir acceso, recibirlo y crearme la cuenta | [test_escenario_acceso_automatico.py](../tests/test_escenario_acceso_automatico.py) (x2)<br>[test_escenario_alta_tras_concesion.py](../tests/test_escenario_alta_tras_concesion.py) | [recorrido-alta.spec.ts](../web/e2e/recorrido-alta.spec.ts) | — |
| **CU-32** Revisar y exportar lo que cambió en la organización | [test_escenario_adjuntos.py](../tests/test_escenario_adjuntos.py)<br>[test_escenario_gobierno_organizacion.py](../tests/test_escenario_gobierno_organizacion.py) | — | [cambios.test.tsx](../web/src/app/(dashboard)/equipo/_components/actividad/__tests__/cambios.test.tsx) |
| **CU-33** Mantener la integración del equipo por webhook | [test_escenario_webhooks.py](../tests/test_escenario_webhooks.py) (x2) | — | [test_routes_webhooks.py](../tests/test_routes_webhooks.py)<br>[conexiones-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/conexiones/__tests__/conexiones-view.test.tsx)<br>[webhook-row.test.tsx](../web/src/app/(dashboard)/ops/_components/webhooks/__tests__/webhook-row.test.tsx) |
| **CU-34** Arrancar por lo que da valor | — | [recorrido-primeros-pasos.spec.ts](../web/e2e/recorrido-primeros-pasos.spec.ts) | [descubrir.test.tsx](../web/src/app/(dashboard)/equipo/_components/__tests__/descubrir.test.tsx)<br>[empresa-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/empresa-view.test.tsx)<br>[primeros-pasos.test.tsx](../web/src/app/(dashboard)/resumen/_components/__tests__/primeros-pasos.test.tsx) |
| **CU-35** Decidir desde la ficha si se presenta | [test_escenario_ficha_decidir.py](../tests/test_escenario_ficha_decidir.py) | [recorrido-ficha-decidir.spec.ts](../web/e2e/recorrido-ficha-decidir.spec.ts) | [test_unit_dossier_licitacion.py](../tests/test_unit_dossier_licitacion.py)<br>[requisitos-indicios.test.tsx](../web/src/components/ficha/__tests__/requisitos-indicios.test.tsx) |
| **CU-36** Saber en qué acuerdos marco y sistemas dinámicos entrar | [test_escenario_marcos.py](../tests/test_escenario_marcos.py)<br>[test_escenario_plazos_del_pliego.py](../tests/test_escenario_plazos_del_pliego.py) | — | [test_unit_marcos.py](../tests/test_unit_marcos.py)<br>[en-plazo-view.test.tsx](../web/src/app/(dashboard)/detalle/__tests__/en-plazo-view.test.tsx) (x4)<br>[ficha-marco.test.tsx](../web/src/components/ficha/__tests__/ficha-marco.test.tsx) |
| **CU-37** Citar los documentos propios de la organización | [test_escenario_adjuntos.py](../tests/test_escenario_adjuntos.py) | — | [test_unit_memoria_organizacion.py](../tests/test_unit_memoria_organizacion.py)<br>[adjuntos-panel.test.tsx](../web/src/components/pursuits/__tests__/adjuntos-panel.test.tsx)<br>[citas-organizacion.test.tsx](../web/src/components/pursuits/__tests__/citas-organizacion.test.tsx) |
| **CU-38** Ver lo que un contrato ha acabado costando y si su órgano suele ampliarlos | [test_escenario_modificaciones.py](../tests/test_escenario_modificaciones.py) | — | [test_connectors_modificaciones_ted.py](../tests/test_connectors_modificaciones_ted.py)<br>[test_unit_modificaciones_contrato.py](../tests/test_unit_modificaciones_contrato.py)<br>[test_v180_contrato_modificaciones_migration.py](../tests/test_v180_contrato_modificaciones_migration.py)<br>[ficha-modificaciones.test.tsx](../web/src/components/ficha/__tests__/ficha-modificaciones.test.tsx) |
| **CU-39** Empezar la memoria técnica en Word desde el guion | [test_escenario_memoria_tecnica.py](../tests/test_escenario_memoria_tecnica.py) | — | [test_unit_memoria_docx.py](../tests/test_unit_memoria_docx.py)<br>[guion-oferta.test.tsx](../web/src/components/pliego/__tests__/guion-oferta.test.tsx) |
| **CU-40** Presentar una oportunidad en el comité | — | [recorrido-oportunidad.spec.ts](../web/e2e/recorrido-oportunidad.spec.ts) | [test_unit_pursuit_share_links.py](../tests/test_unit_pursuit_share_links.py)<br>[compartir-comite.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/compartir-comite.test.tsx)<br>[presentacion-comite.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/presentacion-comite.test.tsx) |
| **CU-41** Integrar los sistemas del equipo con una clave que no es de nadie | [test_escenario_claves_de_organizacion.py](../tests/test_escenario_claves_de_organizacion.py) | — | [llaves.test.tsx](../web/src/app/(dashboard)/equipo/_components/conexiones/__tests__/llaves.test.tsx) |
| **CU-42** No perder los demás plazos que fija el pliego | [test_escenario_plazos_del_pliego.py](../tests/test_escenario_plazos_del_pliego.py) | — | — |
| **CU-43** Enterarse con meses de lo que vence en tu segmento y de quién lo tiene | [test_escenario_renovaciones_segmento.py](../tests/test_escenario_renovaciones_segmento.py) | [navigation.spec.ts](../web/e2e/navigation.spec.ts) | [agenda-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/__tests__/agenda-view.test.tsx)<br>[renovaciones-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/_components/__tests__/renovaciones-view.test.tsx) (x2)<br>[page.test.tsx](../web/src/app/(dashboard)/mi-watchlist/__tests__/page.test.tsx)<br>[adjudicacion-detectada.test.tsx](../web/src/components/pursuits/__tests__/adjudicacion-detectada.test.tsx) |
| **CU-44** Saber si a ese precio se gana dinero | [test_escenario_coste_oferta.py](../tests/test_escenario_coste_oferta.py) | — | [test_unit_coste_oferta.py](../tests/test_unit_coste_oferta.py)<br>[test_unit_pursuit_share_links.py](../tests/test_unit_pursuit_share_links.py)<br>[precio-lib.test.ts](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/precio-lib.test.ts) |
| **CU-45** Guardar una vez los documentos que se repiten en cada oferta | [test_escenario_alcance_empresa.py](../tests/test_escenario_alcance_empresa.py)<br>[test_escenario_biblioteca.py](../tests/test_escenario_biblioteca.py) (x7) | — | [biblioteca.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/biblioteca.test.tsx)<br>[oferta.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/oferta.test.tsx)<br>[adjuntos-panel.test.tsx](../web/src/components/pursuits/__tests__/adjuntos-panel.test.tsx)<br>[kit-presentacion.test.tsx](../web/src/components/pursuits/__tests__/kit-presentacion.test.tsx) |
| **CU-46** Preparar el DEUC y los anexos sin volver a teclear la empresa | [test_escenario_documentos_oferta.py](../tests/test_escenario_documentos_oferta.py) | — | [test_unit_documentos_kit.py](../tests/test_unit_documentos_kit.py)<br>[editor-datos.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/editor-datos.test.tsx)<br>[oferta.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/oferta.test.tsx) |
| **CU-47** Ver qué cambió cuando rectifican el pliego | [test_escenario_pliego_rectificado.py](../tests/test_escenario_pliego_rectificado.py) | — | [test_unit_cambios_pliego.py](../tests/test_unit_cambios_pliego.py)<br>[cambios-pliego.test.tsx](../web/src/components/pliego/__tests__/cambios-pliego.test.tsx)<br>[use-avisos.test.ts](../web/src/hooks/__tests__/use-avisos.test.ts) |
| **CU-48** Preguntar al órgano lo que no cuadra | [test_escenario_preguntas_organo.py](../tests/test_escenario_preguntas_organo.py) | — | [test_unit_dudas_pliego.py](../tests/test_unit_dudas_pliego.py)<br>[test_unit_preguntas_organo.py](../tests/test_unit_preguntas_organo.py)<br>[preguntas-organo.test.tsx](../web/src/components/pursuits/__tests__/preguntas-organo.test.tsx) |
| **CU-49** Cumplir las obligaciones del contrato ganado | [test_escenario_obligaciones.py](../tests/test_escenario_obligaciones.py) | — | [agenda-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/__tests__/agenda-view.test.tsx)<br>[obligaciones-contrato.test.tsx](../web/src/app/(dashboard)/oportunidades/__tests__/obligaciones-contrato.test.tsx) |
| **CU-50** Preguntar por tu trabajo desde tu propio asistente | [test_escenario_asistente_propio.py](../tests/test_escenario_asistente_propio.py) | — | [test_mcp_perfil_cliente.py](../tests/test_mcp_perfil_cliente.py)<br>[test_mcp_perfil_cliente_integration.py](../tests/test_mcp_perfil_cliente_integration.py)<br>[conexiones.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/cuenta/__tests__/conexiones.test.tsx) |
| **CU-51** Ver al entrar qué cierra y qué es mío | — | [recorrido-primeros-pasos.spec.ts](../web/e2e/recorrido-primeros-pasos.spec.ts) | [pregunta-nif.test.tsx](../web/src/app/(dashboard)/resumen/_components/__tests__/pregunta-nif.test.tsx) |
| **CU-52** Saber a cuántos concursos llega tu empresa | [test_escenario_alcance_empresa.py](../tests/test_escenario_alcance_empresa.py) | — | [empresa-view.test.tsx](../web/src/app/(dashboard)/equipo/_components/empresa/__tests__/empresa-view.test.tsx)<br>[alcance.test.ts](../web/src/app/(dashboard)/equipo/_lib/__tests__/alcance.test.ts) |
| **CU-53** Dar de alta tu empresa con su NIF | [test_escenario_alcance_empresa.py](../tests/test_escenario_alcance_empresa.py) | [recorrido-primer-dia.spec.ts](../web/e2e/recorrido-primer-dia.spec.ts) (x2) | [test_propuesta_de_perfil.py](../tests/test_propuesta_de_perfil.py)<br>[primer-dia.test.tsx](../web/src/app/(dashboard)/equipo/_components/primer-dia/__tests__/primer-dia.test.tsx) |
| **CU-54** Ver cómo está el mercado de tu tecnología | [test_escenario_mercado.py](../tests/test_escenario_mercado.py) | — | — |
| **CU-55** Saber a cuántos lotes ir, si hay fondos europeos y a quién preguntar | [test_escenario_lotes_y_fondos.py](../tests/test_escenario_lotes_y_fondos.py) | — | — |
| **CU-56** Encontrar las licitaciones con poca competencia y que te avise | [test_escenario_poca_competencia.py](../tests/test_escenario_poca_competencia.py) | — | — |
| **CU-57** Saber qué hacer al perder | [test_escenario_recurso_y_prorroga.py](../tests/test_escenario_recurso_y_prorroga.py) (x3) | — | [test_unit_documentos_kit.py](../tests/test_unit_documentos_kit.py)<br>[test_unit_recurso_adjudicacion.py](../tests/test_unit_recurso_adjudicacion.py)<br>[agenda-view.test.tsx](../web/src/app/(dashboard)/mi-pipeline/__tests__/agenda-view.test.tsx)<br>[recurso-adjudicacion.test.tsx](../web/src/components/pursuits/__tests__/recurso-adjudicacion.test.tsx) |
| **CU-58** Saber hasta cuándo te pueden imponer una prórroga | [test_escenario_recurso_y_prorroga.py](../tests/test_escenario_recurso_y_prorroga.py) | — | [test_unit_preaviso_prorroga.py](../tests/test_unit_preaviso_prorroga.py)<br>[cartera-view.test.tsx](../web/src/app/(dashboard)/oportunidades/__tests__/cartera-view.test.tsx) |
| **CU-59** Importar las ofertas pasadas desde su Excel | [test_escenario_importar_historico.py](../tests/test_escenario_importar_historico.py) | — | [test_unit_historico_reglas.py](../tests/test_unit_historico_reglas.py)<br>[importar-historico.test.tsx](../web/src/components/pursuits/__tests__/importar-historico.test.tsx) |
| **CU-60** Saber cuánto tarda en pagar la administración | [test_escenario_pago_administracion.py](../tests/test_escenario_pago_administracion.py) | — | — |
| **CU-61** Encontrar a quién ofrecerte como subcontrata | [test_escenario_subcontratas.py](../tests/test_escenario_subcontratas.py) | — | [page.test.tsx](../web/src/app/(dashboard)/radar/__tests__/page.test.tsx)<br>[radar-subcontratas.test.tsx](../web/src/app/(dashboard)/radar/__tests__/radar-subcontratas.test.tsx) |
| **CU-62** Recibir los avisos en el móvil y el ordenador | [test_escenario_avisos_push.py](../tests/test_escenario_avisos_push.py) | — | [sw.test.ts](../web/src/__tests__/sw.test.ts)<br>[este-dispositivo.test.tsx](../web/src/app/(dashboard)/mi-perfil/_components/avisos/__tests__/este-dispositivo.test.tsx) |
| **CU-63** Ver quién se presentó y quién perdió | [test_escenario_licitadores.py](../tests/test_escenario_licitadores.py) (x2) | — | [ficha-licitadores.test.tsx](../web/src/components/ficha/__tests__/ficha-licitadores.test.tsx) |
| **CU-64** Revisar un documento de la oferta antes de presentarlo | [test_escenario_revision_documento.py](../tests/test_escenario_revision_documento.py) | — | [test_unit_revision_oferta.py](../tests/test_unit_revision_oferta.py)<br>[oferta.test.tsx](../web/src/app/(dashboard)/oportunidades/[id]/__tests__/oferta.test.tsx) |
| **CU-65** Llegar a la segunda vuelta de un concurso que nadie ganó | [test_escenario_relanzamientos.py](../tests/test_escenario_relanzamientos.py) | — | [test_resultados_sin_adjudicar.py](../tests/test_resultados_sin_adjudicar.py)<br>[ficha-relanzamiento.test.tsx](../web/src/components/ficha/__tests__/ficha-relanzamiento.test.tsx) |

**65 casos**, 65 con recorrido y 0 sin él (ver `SIN_RECORRIDO` en `scripts/check_casos_uso.py`).

<!-- fin trazabilidad -->
