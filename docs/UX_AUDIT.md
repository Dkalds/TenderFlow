# Auditoría UX/UI del frontend

Las reglas de la casa, las decisiones del dueño sobre la interfaz, lo que se sabe
del uso y lo que queda abierto. El diagnóstico original (2026-08) y el detalle de
cada arreglo (los números F que cita el código) están en
[la versión larga](https://github.com/Dkalds/Outvey/blob/3691ae7/docs/UX_AUDIT.md).

Outvey vende **confianza en el dato**: cada incoherencia de formato o de
etiquetado se cobra en credibilidad, no solo en estética. Lo que no repite este
documento está en [DESIGN.md](../DESIGN.md) (lenguaje visual),
[frontend-data-invariants.md](frontend-data-invariants.md) (ADR-014) y
[frontend-motion.md](frontend-motion.md).

## Decisiones de producto

- **Solo español.** La capa de i18n se borró: no se añaden `t()` ni ficheros de
  locale. Un segundo idioma sería una decisión nueva y empieza por extraer las
  cadenas.
- **Un solo registro de navegación**: `lib/console-spaces.ts` (espacios) y
  `lib/space-views.ts` (vistas). `lib/navigation.ts` es el catálogo de páginas y
  de qué filtros aplica de verdad cada una.
- **Consolidar no elimina funcionalidad**: lo que se mueve sigue entrando por su
  enlace viejo. `/licitadores` es una redirección deliberada, no una ruta
  huérfana.
- **El Radar ordena por el score del backend** (`GET /analytics/scoring`) y el
  descarte se guarda en el servidor. No se reordena en el cliente una ventana
  cronológica.
- **Entre los controles del Radar y la lista cabe una sola banda** (2026-12-30),
  la que matiza la puntuación. Lo que habla de una señal va en su inspector; el
  historial de descartes, en «Descartadas», encima de la suya; el acierto del
  Radar, en el pie.
- **Móvil es consulta y triaje** (2026-09-01): Radar, ficha, watchlist y agenda.
  Las matrices analíticas no se editan ahí y pueden conservar scroll interno.
- **Una página no pasa de 300 líneas** (`max-lines` en `web/oxlint.config.ts`,
  sin excepciones): la lógica se extrae a `_hooks/`.
- **Scroll fantasma.** Toda caja con scroll en flujo lleva `relative`: sin él, un
  `absolute` de dentro (un `sr-only`, el `<select>` oculto de Radix) alarga el
  documento. El marco mide la pantalla, `#main-content` es la caja con scroll y
  las pantallas miden `h-full`. Lo mide `web/e2e/responsive.spec.ts`.
- **Accesibilidad**: los recuentos que cambian al filtrar se anuncian
  (`components/live-region.tsx`), los gráficos cartesianos llevan
  `accessibilityLayer` y no hay `title=` nativos (`restriccionTitleNativo` en `web/oxlint.config.ts`).
- **Un solo dato de frescura**: `useDataFreshness`.

## Superficie pública

- `lib/rutas-publicas.ts` es la única lista de rutas públicas; un test enumera los
  `page.tsx` del grupo para que ninguna quede detrás del login.
- El aviso legal no publica valores de relleno: `lib/legal-placeholder.ts` los
  rechaza en el build y al pintar, y valida el NIF por su letra de control.
- El hero enseña el mapa de los concursos en plazo y, debajo, expedientes reales
  (`_components/ultimos-publicados.tsx`), no una captura con datos inventados. El
  total del corpus va siempre dicho como «contando los ya cerrados».
- El orden es decidir, trabajar y comprobar: las tres decisiones con su pantalla, del
  pliego a la oferta y de dónde sale el dato. La jerga vive en las páginas de evidencia.
- En móvil la cabecera no lleva botón: el acceso se repite en el hero, tras las
  decisiones, junto al origen del dato y en el cierre.
- Composición editorial: filetes en vez de tarjetas, sin ornamento de fondo.
- Las capturas se regeneran con `npm run capturas:landing` contra
  `npm run build && npm run start` y el seed que dice la cabecera de su spec;
  `next dev` pinta su insignia encima.
- Una licitación abierta dice los días que quedan junto a la fecha límite
  (`_components/plazo.ts`), en la lista y en la ficha.

### Lo que queda

Son acciones del propietario: la identidad publicada (razón social, NIF, domicilio
y buzón, en variables de entorno) y el dominio propio. Están en el
[backlog](IMPROVEMENT_BACKLOG.md).

## Aspecto de plantilla en la consola (2026-09-26)

La consola se leía como interfaz generada por plantilla, y no por sus valores de
base: nadie hacía cumplir las decisiones ya tomadas, y la misma pieza se dibujaba
de 2 a 6 maneras. Se migró entera y lo conseguido lo sostienen los trinquetes de
abajo.

### Decisiones del dueño (2026-09-26)

| # | Tema | Decisión |
|---|---|---|
| D1 | Titulares | Una familia de titular (`--font-display`) para toda la aplicación, declarada una vez en `lib/tipografia.ts`, y **solo a 16 px o más** (15 hasta el 2026-12-30); por debajo, sans. Desde el 2026-12-30 es Archivo ancha; antes, Fraunces |
| D2 | Rótulos de dato | Sans, en frase, a 12 px (`ROTULO_DATO`; 11 hasta el 2026-12-30), sin mono, sin versal y sin tracking. La versal queda solo en las cabeceras de columna (`CABECERA_COLUMNA`) |
| D3 | Rail | Palabra completa en castellano bajo cada icono y un icono distinto por espacio. Mide 92 px: con la letra a 12, «Oportunidades» se cortaba a 84 |
| D4 | Puerta | Login, restablecer contraseña y 404 en el lenguaje de la portada: composición editorial y el formulario en un panel sólido; sin retícula, cristal ni sombra. **Revisada el 2026-12-30:** la red de partículas vuelve al marco pino, en lugar del mapa y con botón de pausa (`docs/frontend-motion.md`) |
| D5 | IA | Sparkles, fuera de todo el código: la IA se nombra, no se adorna |
| D6 | Errores | Mensaje humano, «Detalle técnico» plegado y Reintentar. **Un solo aviso por fallo**: lo que se pinta en línea no lanza además un toast |
| D7 | Cifra KPI | `StatStrip`/`StatCell` es el KPI canónico. Desde el 2026-12-30, 26 px en la familia de titular (20 en una celda estrecha, 16 si el importe no cabe); la cifra nunca se corta. Antes, 20 px en sans |
| D8 | Vocabulario | Se quedan «Score», «Pipeline», «Watchlist» y «Go/No-Go»; se traducen sync, win rate, dashboard, owner/admin, lead time, secret y API keys |

Y cuatro menores: la cabecera de cada espacio lleva una descripción que dice el
trabajo que resuelve (F15); «ir a» es `EnlaceIr`, con hover solo de color (F35); la
superficie pública no lleva rótulo encima de los titulares (F46, revisada el
2026-12-30: antes llevaba uno solo); y no hay barra NProgress (F52). La portada del
día (F27), que entonces se descartó, es el Resumen desde el 2026-12-31: un titular y
un botón sobre el mapa de lo que cierra.

### Las reglas de la casa

Lo que una pantalla nueva tiene que cumplir. Los trinquetes y los comentarios del
código citan estos números.

1. **Tamaños**: la escala de `globals.css` y nada de `text-[Npx]`. Hasta 12 px
   → `text-tf-micro`; 13 → `text-tf-meta`; 14 → `text-tf-body`; 15-17
   → `text-tf-lede`; 18-22 → `text-tf-title`; 24-28
   → `text-tf-display`; más → `text-tf-hero`. `text-tf-titular` (46) es solo de la
   frase que abre la banda de Oportunidades y de Mi Watchlist, y de la cifra de una
   regla nueva; `text-tf-portada` y `text-tf-cifra`, del Resumen.
2. **Mono** solo para identificadores y código: expediente, CPV, id externo,
   claves, hashes, `<code>`, `<kbd>` y atajos. Cifras, importes, fechas y
   palabras, en sans (las cifras tabulares ya son globales).
3. **Rótulos** con `ROTULO_DATO`, `SectionTitle`, `Fact` o `StatCell` de
   `console/panel`, y `CABECERA_COLUMNA` de `ui/table`; nada de recetas a mano.
4. **Titulares**: `font-display` solo a 16 px o más; títulos de panel
   `text-tf-lede font-semibold`; en frase, sin Title Case inglés, y el título
   dice lo que se ve, no el tipo de gráfico.
5. **Superficies**: paneles en `bg-card` opaco sobre `bg-background` (el Resumen,
   sobre `bg-rail`); sin degradados decorativos;
   sombra solo en lo que flota (`shadow-md` en popover y menú, `shadow-lg` en
   modal, `shadow-sm` en piezas dentro de un control), sin `shadow` a secas ni
   `shadow-xl`; `tf-glass-strong` solo donde de verdad pasa contenido por debajo.
6. **Tintes**: `primary` con nombre (globals.css, F10): `primary-hover` (5 %),
   `primary-selected` (10 %: seleccionado, chip, fila activa) y `primary-soft`
   (15 %, énfasis; nunca más de 16 % detrás de texto del mismo color, lo mide
   `contraste-tokens.test.ts` leyendo esas alfas); bordes tintados en
   `primary-line` (30 %) o `primary-line-strong` (50 %); hover del botón sólido
   `primary-solid-hover`; intensidad de dato `primary-ramp-1…4`. Bordes neutros:
   `border-border` en controles, `border-divider` y `border-divider-subtle` en
   lo demás. Ninguna opacidad suelta de `primary` ni de borde. Los tonos
   semánticos siguen en /5, /10 y /15. Nada de la paleta cruda de Tailwind.
   Los mapas de calor de escala continua y los `fillOpacity` de SVG quedan fuera:
   son escala de dato, no tinte.
7. **Radios**: `rounded-md` en controles, chips y badges; `rounded-xl` en
   paneles y en el filtro del mapa del Resumen; `rounded-sm` en lo que va dentro
   de un control (opción de menú, tecla, código en línea); `rounded-full` en
   puntos y avatares. Nada de `rounded-lg`, `rounded-2xl`, `rounded-[Npx]` ni
   `rounded` a secas.
8. **Iconos**: solo lucide, a `h-3`, `h-3.5` o `h-4` (`h-5` en el rail y la barra
   inferior; `size-10` en el visto que ocupa el sitio de una cifra del Resumen);
   sin icono decorativo delante de un título; nunca Sparkles, emojis ni un dólar
   para euros; un icono, un concepto (`lib/iconos.ts`).
9. **«Ir a»**: `EnlaceIr`; `ArrowUpRight`/`ExternalLink` solo para salir de
   Outvey; filas enlazadas enteras, sin flecha; «→» solo para rangos y
   cambios, y «›» para rutas («Mercado › Tecnologías»).
10. **Vacíos**: `PanelEmpty` con título y pista concretos; sin baldosa de icono
    ni caja de borde discontinuo. Donde lo normal es que no haya nada,
    `size="linea"`: una frase, sin reservar alto.
11. **Errores**: `PanelError` con `error`; nunca rutas de API, códigos HTTP ni
    `error.message` crudos a la vista; y la consulta cuyo error se pinta en
    línea no lanza además un toast (`META_ERROR_EN_LINEA`). Una mutación no llama
    a `toast.error`: lleva su título en `meta.errorTitle` y avisa la caché global.
12. **Avisos**: `Aviso` para las bandas info, warning, danger y success.
13. **Botones y conmutadores**: `Button` (`size="sm"` en la consola;
    `size="xs"` con `variant="quiet"` o `"tinted"` para el chip pulsable), `Kbd`
    para las teclas y `Badge`;
    `PanelTabs` si hay panel, `Segmented` si es un filtro o un modo.
14. **Movimiento**: nada de stagger ni fundidos de entrada en lo que se
    consulta a diario; hover de filas y celdas solo de color; barras de
    puntuación sin transición; ≤ 200 ms en la UI operativa; sin pulsos
    infinitos decorativos.
15. **Voz**: castellano peninsular con tuteo, y la interfaz no narra su
    implementación. La honestidad de ADR-014 se dice en lenguaje de usuario
    («estimación», «parcial: solo las N primeras», «sin datos suficientes»),
    mejor en el pie o en una pista que en cada título.
16. **Espaciado**: `gap` y `space` en pasos enteros por encima de 2 (8 px). Los
    medios pasos, solo por debajo.
17. **Una vez cada cosa**: como mucho una banda entre los controles y el
    contenido; una tira de cifras no repite el titular ni la de encima; una lista
    no pinta lo que es igual en todas sus filas; el detalle no repite lo que ya
    dice el verbo; un panel de detalle no ocupa sitio sin selección; y el método
    va plegado en «Cómo se calcula».
18. **Títulos de licitación** en listas con `TituloLicitacion`: la fórmula de
    arranque («El objeto del contrato es…») va atenuada, y en una sola línea se
    salta con «…». El texto completo sigue en el DOM.
19. **Plazos**: una fecha publicada sin hora se dice por su día («hoy»,
    «mañana»), nunca en horas (`tieneHora`); el color sale de `tonoPlazo`. Hay dos
    excepciones. En la Agenda, cuyas tareas las fija el equipo, va en rojo lo
    vencido o de hoy y en ámbar lo de la semana. En el mapa del Resumen el plazo lo
    dice la distancia a la orilla, y el sol marca lo tuyo que cierra hoy.
20. **Adónde lleva un clic**: si el perfil que abre queda fuera de la vista, la
    página va hasta él y al cerrarlo el foco vuelve (`useSaltoAlPerfil`). Un enlace
    a un ajuste de Equipo abre su hoja con su fragmento (`equipo/_lib/editores.ts`:
    `/equipo?tab=organizacion#nif`), no la portada del espacio.
21. **Marcar presentada** pide siempre confirmación, desde la ficha, el arrastre y
    «Mover a», porque la fase no tiene vuelta atrás.

### Trinquetes

Corren en el job `frontend` de CI y en local con `npm run lint` y `npm run test`.

| Trinquete | Dónde | Qué impide |
|---|---|---|
| Primitivos e iconos retirados | `web/oxlint.config.ts`, `importacionesRetiradas` | Importar `ui/card`, `ui/empty-state` o `charts/kpi-card`; Sparkles y las varitas; los iconos de dólar; `AlertTriangle` (es `TriangleAlert`) |
| Aspecto | `web/oxlint.config.ts`, `restriccionesDeAspecto` | Lo que las reglas 1, 3, 5, 6, 7, 8, 14 y 16 prohíben en clases y texto |
| Voz | `web/src/__tests__/voz-de-la-interfaz.test.ts` | Voseo y vosotros en todo `src`; en la consola, narrar la implementación («backend», «endpoint», «payload», «se pinta»…) |
| Ortografía | `scripts/check_ortografia_ui.py` | Palabras sin tilde en texto visible |

- **Ninguno tiene lista de excepciones que rellenar.** Un caso legítimo se justifica
  en su línea (`eslint-disable-next-line no-restricted-syntax -- motivo`), como el
  aviso de reconexión.
- **En la configuración de oxlint, el último bloque que declara una regla la gana
  entera**: una restricción nueva se añade a la constante, no a un bloque.
- El test de voz deja fuera a propósito `lib/` y `(publico)`, donde «servidor» es a
  veces el dato exacto que hay que dar.

## Un acento, una tinta (2026-12-05)

El color avisa; lo que no avisa de nada no lo lleva. En diciembre el dueño pidió
una aplicación más visual: creció el dato dibujado, no la paleta.

- **Lo que no es urgente no lleva color.** Las bandas de score sí, desde el
  2026-12-30 (ver «Atlas»).
- **Gráficos**: una serie, en `SERIE_PRINCIPAL`; varias, en `SERIES_SOBRIAS`; «el
  resto», en `SERIE_RESTO` (`lib/chart-colors.ts`). Rejilla continua y sin línea de
  eje, desde `globals.css` y no prop a prop.
- **Un cero no lleva tono**, ni la variación interanual: que se licite más no es
  bueno ni malo.
- **Un panel sin nada que decir es una frase**, no una rejilla de ceros.
- **Una barra o un dibujo nuevo** sale de `components/console/dibujos.tsx`, sin
  atributo `style`, que la CSP no permite. El mapa es propio
  (`components/charts/mapa-espana.tsx`).
- **Cada vista de Mercado empieza por su conclusión**, con cifras que ya da la API. Su
  forma vigente, en «Mercado (2027-01-01)».
- **Una fuente que deja de publicar se dice**, en vez de enseñar una lista que
  parece al día.

## Mercado (2027-01-01)

El dueño pidió una página directa, sin métricas que solo metieran ruido, y revisar si
las pestañas debían unirse. Aprobó esta forma:

- **Tres pestañas**: Panorama, Tecnologías y Territorio. Calendario, Tendencias, CPV,
  Geografía y el desglose por tecnología se unen en ellas; los enlaces viejos siguen
  llegando (`lib/space-views.ts`).
- **La tecnología se elige en el titular**, no en la barra de ámbito, que aquí no sale:
  la pantalla lee una sola respuesta (`GET /analytics/mercado`) con todos los ámbitos.
  Abre en todas y recuerda la última elegida en ese navegador.
- **Doce meses enteros contra los doce de antes**, solo con las plataformas completas en
  ambos. Las otras se cuentan aparte, y la comunidad a la que le falta una lo dice.
- **Con pocos casos no hay media ni porcentaje**: se dicen las cifras, o que son pocas.
- **Retirado**: dispersión de importes, cascada, mapa de calor de cierres, previsión de
  volumen, módulos SAP y las series semanal y diaria. El importe total no es titular ni
  se compara entre años: unas pocas licitaciones enormes lo mueven sin que cambie el
  mercado. Va bajo los tramos de presupuesto, con lo que pesan esas.

## Atlas (2026-12-30)

El dueño encontró la aplicación aburrida y pidió rehacerla de forma más atractiva,
con la identidad abierta (paleta, tipografía y superficies) y el nombre, el símbolo
y las funciones intactos. La dirección, un atlas físico del mercado, está en
[DESIGN.md](../DESIGN.md). Lo que cambia de lo anterior:

- **El naranja deja de ser el acento**: el verde pino actúa y el marco es oscuro.
- **La puntuación tiene color propio**, una rampa de profundidad (`--cota-*`, un solo azul: más intenso es mejor) que solo
  se usa para puntuar. Sustituye a «un acento, una tinta» en las bandas.
- **Aire arriba, listas densas**: cabecera de espacio en dos filas, cifras y títulos
  de panel más grandes, y las tablas de trabajo con las mismas filas a la vista.
- **Un botón sólido por zona**: el tinte en las filas queda para lo vencido, lo de
  hoy o lo activo.
- **Un solo dibujo para las pestañas de una pantalla**: las pinta `SpaceShell` con
  subrayado, también en Mi Watchlist y Equipo, que las tenían como cajas.
- **Las páginas públicas abren en pino** (`banda-pagina.tsx`), con la cabecera sólida
  y sin rótulo sobre el titular; la portada enseña el mapa y las cifras del producto.

Siguen vigentes D2 a D6, D8 y las reglas de la casa.

## Oportunidades, un río (2026-12-31)

El dueño encontró la pantalla incoherente, con pestañas que no decían qué había dentro
y demasiado texto, y pidió algo mucho más visual. Las tres vistas abren ahora con la
misma banda de pino: una frase que dice cómo está todo, dos o tres cifras y un dibujo.

- **Las pestañas dicen qué hay dentro**: En juego, Contratos y Resultados (antes
  Tablero, Cartera y Rendimiento). Las claves de `?vista=` no cambian: son los enlaces
  guardados y la serie de `espacio_abierto`.
- **En juego**: un río cuyo ancho es el importe de cada fase, con el Go/No-Go como
  dique. Cada fase es un botón que la deja sola en filas. La tarjeta lleva a la vista
  lo que toca (decidir, presentar, pasar de fase); arrastrar es un atajo.
- **Contratos**: un eje de dos años con cada contrato, su fin y la ventana en la que se
  espera el nuevo concurso. Las obligaciones y la renovación, debajo del eje; en móvil,
  dentro de su contrato.
- **Resultados**: de lo identificado a lo ganado, por qué se pierde y si acierta el Radar.
- **El río sale de `/pursuits/metrics`, que es de toda la organización**, y los filtros
  no lo tocan: filtran las tarjetas, y la banda de aviso lo dice (ADR-014).
- **Un paso no se deshace desde aquí**: el embudo solo avanza, y ofrecerlo sería
  prometer algo que la API rechaza.
- Por debajo de `xl` el río baja y cada fase se abre y se cierra.

## Mi Watchlist, un faro (2026-12-31)

El dueño pidió que al entrar quede claro para qué sirve la pantalla, qué toca hacer y
lo que puede dar de sí, con la facilidad de uso por delante. Abre con la banda de pino
de Oportunidades y un dibujo: cada regla es un haz de luz, y cada licitación, un punto
más cerca del faro cuanto antes cierra. Lo que nadie vigila se queda a oscuras, con su
botón de encender.

- **Las pestañas dicen qué hacen**: Vigilancia (antes Reglas) y Favoritos. Las claves de
  `?tab=` no cambian: son los enlaces guardados.
- **Una regla se escribe con una frase**, y mientras se ve qué se ha entendido y qué
  entraría hoy. Lo lee el mismo intérprete que el Investigador. El formulario por campos
  sigue ahí para quien lo prefiera o necesite un CPV, y es donde llegan los `?prefill=`.
- **Lo que toca va de una en una**: lo publicado o llegado esta semana, y lo que ha vuelto
  (cumplió su plazo de pospuesto, o se recuperó tras un día apartado), si no se ha
  guardado, descartado ni abierto como oportunidad. Se deduce
  de lo que ya sabe el servidor, así que es lo mismo en cualquier equipo y no hay otra
  marca de leído que mantener. Cuenta la llegada porque el 16 % de lo que entra de tecnología
  lo hace una semana o más después de publicarse (producción, 2027-01-02): el aviso salía y
  aquí no aparecía como nueva.
- **Pulsar una regla deja la pantalla en lo suyo**, con su ficha: todos sus criterios,
  cada cuánto avisa, editar y eliminar.
- **Favoritos abre con lo que ha cambiado** en lo que sigues y en las oportunidades del
  equipo, siempre con su fecha («desde el 28 dic»). Vigilancia avisa en una línea si hay
  algo. Es la banda que vino del Resumen, sin su reparto por clases de cambio.
- **En el horizonte**: los contratos de tus reglas que vencen en doce meses.
- El dibujo es solo de `xl`; más estrecho quedan la frase, los botones y las reglas, que
  dicen lo mismo. Con el teclado se llega a todo por ellas y por las listas: los puntos
  no son paradas de foco.

## Competencia, un mapa (2027-01-01)

El dueño pidió que al entrar se vea de un vistazo quién es la competencia, qué está
haciendo, las cuotas, la concentración, quién baja más y quién menos, y que de ahí se
llegue al resumen de una empresa y a su análisis completo.

- **Cuatro preguntas sobre el mismo mapa** (quién manda, cuánto se concentra, quién baja
  más y menos, quién crece y quién cae): cambian el titular y el color, no el tamaño ni
  la empresa elegida. Cada botón ya lleva su respuesta corta.
- **Abre con lo que vende la organización** y los últimos 12 meses. La tecnología y el
  periodo son de la pantalla, no del ámbito; con fechas en el ámbito mandan esas, y sin
  nada que acote se ve todo y no se ofrece periodo.
- **Un clic, el resumen; otro, el análisis.** El resumen está al lado del mapa (debajo,
  por debajo de `xl`) y ahí llega cualquier empresa de la pantalla. Comparar usa el
  mismo sitio. El análisis se abre con la tecnología y el periodo que se miraban.
- **Con menos de cinco contratos comparables no hay baja media de una empresa**, y se
  dice «Pocos datos».
- **El análisis tiene la misma forma**: los organismos que le compran, en el mapa; al
  lado, sus cifras o las del organismo pulsado. Identidad y Contra mí siguen en sus
  pestañas, y «Todo su histórico» es una opción más del periodo.
- UTE, Empresas y Revisión no cambian.

## Un sitio por dato (2026-10-12 a 2026-12-31)

- **Empresas es una vista de Competencia**, con Revisión al lado. `/empresas` y sus
  `?vista=` viejos redirigen por `ESPACIOS_ABSORBIDOS`, que va delante del genérico
  porque en Next gana la query del destino. La pestaña Revisión la ven todos; la API
  impone quién la usa.
- **Los filtros de la barra de ámbito son de la vista**, no de la unión del espacio.
  Buscar, Exportar y la campana quedan fuera de la caja que se desplaza, y la barra se
  compacta por su propio ancho, no por el de la ventana: la ficha anclada la estrecha.
- **La previsión por trimestre vive en Oportunidades › Resultados**, que ve
  cualquier miembro; Dirección enlaza allí. `prevision_trimestral` sigue viajando en
  `CuadroDireccion`: retirarlo es un cambio de contrato.
- **Clusters y Proyectos y módulos, retiradas** el 2026-12-28. Los enlaces viejos
  llegan a Mercado › Tecnologías.
- **«Detalle» se llama «Licitaciones»**, pero la ruta `/detalle`, la clave del
  espacio y el código conservan el nombre: cambiarlos rompería enlaces y la serie de
  `espacio_abierto`.
- **Radar y Licitaciones no se unen**: una ordena por encaje y se recorre
  descartando; la otra filtra, compara y exporta sobre el conjunto entero.
- **Licitaciones abre con lo que está en plazo, y se filtra desde la tabla**, desde el
  2026-12-31. Un selector pasa a las cerradas o a todas en la misma tabla, desde el
  2027-01-01: el histórico, que era otra tabla paginada con la barra de ámbito, se retira.
  - Cada plazo tiene sus columnas y su orden de entrada, y lo que se hubiera tocado se
    conserva al cambiar. Lo que solo tiene sentido en uno (el Score en las abiertas, la
    adjudicación en las cerradas) no se ofrece en el otro. Un filtro que se queda sin efecto
    no se aplica ni se pierde: un aviso lo dice y lo quita.
  - Las cerradas son decenas de miles, así que se piden al elegirlas y no llevan los avisos
    agregados de Cataluña, que el pie nombra. Agrupadas, los grupos salen de 50 en 50.
  - «Todas» es más que las abiertas y las cerradas: lleva también los anuncios previos y las
    que no dicen su plazo. Por eso una lista vacía ofrece buscar en todas, no en las otras.
  - Cada columna lleva su reparto en la cabecera, y el reparto es el filtro: se pulsa
    un valor o se arrastra un tramo. El titular dice con palabras qué se ve, y cada
    trozo se cambia o se quita. No hay fila de chips que lo repita.
  - **Toda columna es un filtro, un orden y un dato del CSV**, desde el 2027-01-01: se
    declara una vez en `_lib/en-plazo/catalogo-*.ts` y sale en los menús, la hoja del móvil,
    la dirección y el titular. Como son más de treinta, los menús van por familias y con
    buscador. Las cifras no agrupan, salvo importe, cierre y Score. Las tarjetas del móvil
    enseñan lo de siempre: allí las demás solo filtran y agrupan.
  - Lo que deduce Outvey (la tecnología estimada, la baja estimada) lo dice su menú, y lo que
    falta se llama por su nombre: «Sin pliego leído» no es «Ninguna», y excluir «Ninguna» deja
    también las que no lo dicen, así que el titular las nombra.
  - Los filtros son de la pantalla, no del ámbito: por eso no lleva su barra. Van en
    la URL con los nombres del ámbito, así que los enlaces de otras pantallas y las
    vistas guardadas de antes siguen valiendo.
  - Un enlace que cuenta todo lo publicado (las barras de Tendencias, las provincias,
    la ficha de un órgano, buscar en ⌘K) abre todas, con `hrefTodas`. Uno con un estado
    cerrado o un cierre pasado las abre sin pedirlo (`plazoDe`), y los `historico=1` de antes,
    también.
  - Las vistas fijas se suman: llevan un «+», cuántas quedarían, y son botones sueltos, no
    un selector. La del Score pide lo más exigente que cumple alguna. Una vista guardada
    se borra al momento y se puede deshacer.
  - **Comunidad y provincia son un solo filtro de lugar**: una provincia acota su
    comunidad si también está puesta, y se suma a las demás. La que no publica la suya no
    desaparece en silencio: un aviso dice cuántas son y las incluye.
  - **«Atrás» deshace los filtros**: ni el orden ni las columnas dejan paso en el
    historial, y varios filtros seguidos cuentan como uno. Vuelve a la dirección anterior
    entera, así que se lleva el orden o las columnas que se pusieran después. Ctrl+Z va
    cambio a cambio. En móvil, «Atrás» cierra antes la hoja de filtros.
  - El texto buscado se sustituye, no se acumula: pulsarlo en el titular lo devuelve al
    campo. Con un texto puesto, el gris de los repartos sigue siendo todo lo que da el
    selector.
  - La fila del cursor y la del foco son la misma, y otro orden u otro filtro empiezan por
    la primera.
  - Los repartos de la cabecera se pueden quitar: es una preferencia de lectura, como la
    densidad, y vive en el navegador.
  - La estrella se llama «Seguir» en toda la pantalla, y dice que lo que sigues está en
    Mi Watchlist.
  - Se exporta en CSV lo que se ve, con sus columnas y en su orden, desde el navegador. El
    Excel se baja desde la barra de ámbito de las demás pantallas.
- **Mi perfil es el único sitio de la persona**, desde el 2026-12-31: Qué busco, Avisos
  y Mi cuenta. Ajustes desaparece del menú y sus direcciones, también las de los correos
  ya enviados, redirigen por `ESPACIOS_ABSORBIDOS`.
  - Qué busco se guarda con un botón, porque se prueba antes de decidir y el mar enseña
    el efecto. Avisos se guarda al tocar, y Mi cuenta, cada cosa en su sitio.
  - Cada aviso tiene una sola elección, dónde lo ves (al momento, en el resumen, solo en
    la app o nada), y no un interruptor por canal. Los del perfil van juntos y solo
    eligen qué llega al momento: el resto espera al resumen, o en la app si no lo hay.
  - «Para ti» es lo que tiene una palabra o un CPV del perfil, cae en su zona y en su
    rango y no lleva nada de lo que apartaste. Es un filtro, no una puntuación: la misma
    regla decide los avisos y el botón «Para ti» del Radar (`services/analytics/para_ti.py`).
- **Menú**: el trabajo diario arriba; perfil y organización, al pie (`GRUPOS_AL_PIE`).
- **La ficha de una licitación tiene cinco apartados, los mismos en el panel y en la
  completa**: Resumen (puntuación, cronología y lo esencial), Requisitos,
  Guion, Competencia y Documentos. Una función nueva entra en el que le toca, no al
  final de la página.
  - Todo lo que piden está en Requisitos, salga del anuncio o del pliego; Documentos
    solo tiene ficheros. Las dos fuentes no se mezclan en una lista (ADR-014): cada una
    va con su nombre.
  - Las fechas publicadas y los eventos son una sola línea de tiempo.
  - El guion tiene apartado propio y un botón en la cabecera, que lleva hasta él y no
    genera nada: generar gasta IA y se pide allí.

### Un solo asistente

Un componente (`components/asistente/asistente-panel.tsx`), montado una vez en el
layout, y un almacén (`lib/asistente-store.ts`) con si está abierto, el contexto
(hasta tres expedientes) y lo que se pidió al abrirlo. La conversación es la del
`useChat` de ese componente y no se duplica en el almacén. Cada pantalla lo abre con
su contexto; ninguna incrusta otro chat.

- **El contexto es de cada pregunta**: abrirlo desde otra ficha cambia la siguiente
  y no borra las anteriores.
- **No es modal**: se sigue usando la pantalla de detrás, y Escape lo cierra.
- **El resumen del expediente es un turno más** de la conversación.
- Se llama «Asistente» en todas partes; ⌘K lo encuentra también por «copiloto».

## Móvil (2026-11-23)

Barra inferior en vez de hamburguesa. La escala tipográfica subía un escalón por
debajo de `md`; desde el 2026-12-30 es la misma en todos los anchos. Cómo se hizo está en [DESIGN.md](../DESIGN.md) («Layout»,
«Typography», «Navigation», «Dianas táctiles»).

- Fuera a propósito: donde la pantalla no aplica el ámbito, su barra no se pinta (ni
  con ella «Exportar»); en Licitaciones, el orden se elige en un desplegable y no hay
  cabecera de columnas: lo que está en plazo se filtra desde la hoja «Filtros». Dejarla oculta solo a la vista se descartó: sus botones
  serían paradas de foco invisibles.
- La tabla del Radar empieza en `lg`; entre `md` y `lg` se usa la ficha. Los umbrales
  de `use-media-query.ts` van en rem, como los de Tailwind: en px dejaban acciones
  visibles con `inert` cuando el navegador agranda la letra.
- Tocar una fila lleva a lo que trata: en el Radar por debajo de `md`, a la ficha; en
  la Agenda por debajo de `xl`, a su destino. En el móvil el botón del Radar dice
  «Abrir oportunidad», porque «Abrir» se leía como abrir la ficha. Desde `xl` la
  fila lleva «Ver ficha» y la oportunidad se crea con el botón sólido del inspector.

**Lo que queda**: el móvil apaisado ya mide `md` y recibe el diseño de escritorio con
375 px de alto, así que el Radar enseña pocas filas. Todo se probó con Chromium
emulando un teléfono; nada en dispositivo real, Safari, VoiceOver ni TalkBack.

## Uso por espacio y por vista (2026-10-25)

El ítem de backlog
[«La telemetría de producto»](IMPROVEMENT_BACKLOG.md#p2-la-telemetría-de-producto-medir-el-uso-por-espacio-antes-de-la-siguiente-ola)
pide una tabla con el uso de cada espacio y vista en 30 días, y una decisión escrita
(se queda, se fusiona o se retira) por cada uno que quede **por debajo del 2 %**.

**Todavía sin cifras** (2026-12-30): los eventos se guardan en totales por día en la tabla
`uso_diario` desde esa fecha. Con 30 días guardados, por SQL o por el MCP:

- **Espacios** (con `propiedad = 'vista'` salen las vistas, sin su espacio):

  ```sql
  SELECT valor AS espacio, sum(n) AS eventos FROM uso_diario
  WHERE evento = 'espacio_abierto' AND propiedad = 'espacio' AND valor <> 'correo'
    AND dia > current_date - 30
  GROUP BY valor ORDER BY eventos DESC
  ```

  El resultado de los espacios, en CSV, entra en
  `make inventario-uso ARGS="espacios --csv ruta.csv"`, que añade los que no tienen
  ninguna apertura. El de las vistas necesita antes una columna `espacio`: ninguna vista
  se llama igual en dos espacios.

- **Correos con algún clic**, del resumen y de los avisos sueltos (`resumen_enlace` y
  `aviso_enlace` dan los clics por enlace):

  ```sql
  SELECT dia,
         sum(n) FILTER (WHERE evento = 'resumen_enviado') AS resumenes_enviados,
         sum(n) FILTER (WHERE propiedad = 'correo_nuevo' AND valor = 'resumen') AS resumenes_abiertos,
         sum(n) FILTER (WHERE evento = 'aviso_enviado') AS avisos_enviados,
         sum(n) FILTER (WHERE propiedad = 'correo_nuevo' AND valor = 'aviso') AS avisos_abiertos
  FROM uso_diario GROUP BY dia ORDER BY dia
  ```

- **Operaciones de la API sin llamadas**: nadie las guarda, porque en Render no existe el
  Prometheus que declara `render.yaml`. Cuando esté desplegado y lleve 30 días, en Render →
  `tenderflow-prometheus` → Shell:

  ```sh
  wget -qO- 'http://localhost:9090/api/v1/query?query=sum+by+%28method%2C+handler%29+%28increase%28http_requests_total%7Bjob%3D%22tenderflow-api%22%7D%5B30d%5D%29%29'
  ```

  Con la respuesta en un fichero,
  `make inventario-uso ARGS="api --prom-json ruta/respuesta.json"`. Con menos de 30
  días de serie, «sin llamadas» no dice nada.

Cómo leerlas:

- `espacio_abierto` cuenta **navegaciones desde el menú**, no visitas: entrar por
  URL, por la paleta o por un enlace no emite. La vista por defecto de cada espacio
  sale infravalorada, así que el % de una vista va sobre las de su espacio.
- Suma además lo que lleva `origen` de `pantalla`, `conmutador`, `glosario` o `cita`. A
  `mi-watchlist` se le resta la fila de `banda`, que se emite cada vez que se abre
  Favoritos (hasta el 2026-12-31, en cada carga de `resumen`), y a cada espacio, las de
  sus vistas. El glosario y las citas no se pueden repartir por espacio: la tabla guarda
  cada propiedad por separado.
- Un correo «abierto» es uno en el que se pulsó algún enlace: quien lo lee sin pulsar no
  cuenta, y quien lo pulsa en dos navegadores cuenta dos veces. El clic va al día en que
  se pulsa, no al del envío: la proporción se saca sobre varios días.
- Quien llega del correo con la sesión caducada y entra con Google o Microsoft acaba en
  Resumen y no cuenta; con contraseña, sí.
- El 2026-11-23 los cuatro espacios fijos del móvil pasaron de `rail_movil` a
  `barra_inferior`: las dos series se suman.
- `ops` solo lo ven administradores, y sin llamadas en 30 días no es lo mismo que
  sin consumidor: hay operaciones de uso mensual.

## Uso real por ruta (pageviews de Vercel, 2026-09-25 a 2026-10-25)

Línea base: 61 visitantes únicos y 934 pageviews en 30 días.

| Rutas | Visitantes · pageviews |
|---|---|
| Las más usadas | `/resumen` 61 · 235, `/detalle` 47 · 146, `/login` 40 · 80, `/oportunidades` 27 · 48, `/mercado` 24 · 56, `/radar` 21 · 38, `/oportunidades/[id]` 21 · 35 |
| Resto de la consola | `/investigador` 18 · 30, `/cuentas` 17 · 26, `/ops` 16 · 22, `/direccion` 15 · 26, `/competencia` 14 · 31, `/mi-pipeline` 13 · 22, `/equipo` 12 · 15, `/mi-perfil` 10 · 18, `/mi-watchlist` 10 · 14, `/ajustes` 9 · 14, `/cuentas/[id]` 8 · 10, `/competencia/empresa/[empresaId]` 7 · 10 |
| Pública | `/` 13 · 17, `/licitaciones/[ccaa]/[slug]/[ref]` 3 · 5, `/cpv/[codigo]` 2 · 3, `/licitaciones` 2 · 2, `/cpv` 1 · 2, `/licitaciones/[ccaa]` 1 · 2, `/metodologia` 1 · 1 |

Ningún espacio de la consola está muerto. La superficie pública indexable, que
existe por SEO, casi no recibía tráfico. Con 61 visitantes no se puede decidir fila
a fila.

## Operaciones de la API sin consumidor en el repo (2026-12-01)

Quién llama, **en el repo**, a cada operación del catálogo:

```bash
make inventario-uso ARGS=consumidores
```

Las candidatas a retirar están al final de `api/superficie_congelada.txt` (se
regeneran con `ARGS="consumidores --bloque"`). Son candidatas, no decisiones: decide
el propietario, con las llamadas de 30 días delante, y las del contrato público piden
RFC ([api-design.md](api-design.md)). Cómo cuenta el script y qué no ve está en su
docstring.

`audit_log` no sirve para confirmarlas: solo lo escriben unas 50 operaciones, todas
de escritura. De las candidatas que quedan solo respalda una, `POST /auth/logout-all`:
audita su éxito y no tenía ninguna fila en los 30 días hasta el 2026-12-01.
