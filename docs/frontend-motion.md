# Motion en `web/` (design engineering, principios de Emil Kowalski)

Fuente: las skills de `emilkowalski/skill` (`skills-lock.json`) — `emil-design-eng`,
`improve-animations` y `apple-design`. Este documento
es la referencia rápida de lo que ya está implementado en el repo; para el
catálogo completo de reglas, ver las skills directamente
(`.claude/skills/<nombre>/SKILL.md`).
`improve-animations` tiene seis usos: `review` (un diff), `audit`, `find` (dónde
falta), `remove` (qué sobra), `interrupt` y `performance`.

## Tokens

Declarados en `web/src/app/globals.css` dentro de un bloque `@theme` (no
`inline`, para que `@utility animate-in/out` pueda leerlos como custom
properties en CSS plano). Tailwind v4 los expone automáticamente como
utilities `ease-*`, sobrescribiendo las curvas débiles por defecto:

```css
@theme {
  --ease-out: cubic-bezier(0.23, 1, 0.32, 1);      /* clase: ease-out */
  --ease-in-out: cubic-bezier(0.77, 0, 0.175, 1);  /* clase: ease-in-out */
  --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);   /* animación: anim-ease-drawer (Sheet) */
  --default-transition-duration: 150ms;               /* cualquier transition-* sin duration-* */
  --default-transition-timing-function: var(--ease-out); /* ...y sin ease-* */
}
```

Las dos últimas líneas son el valor por defecto de cualquier `transition-*`
que no fije duración ni curva. Hasta el 2026-09-26 no existían, y la mitad de
los `transition-colors` del árbol (los que van sin `duration-*` ni `ease-*`)
usaban la curva estándar de Tailwind, justo la débil que este bloque sustituye.

`--ease-drawer` es la curva de los paneles de borde: la usa el `Sheet`
(`ui/sheet.tsx`) al entrar y al salir, con `data-[state=open]:anim-ease-drawer`
y `data-[state=closed]:anim-ease-drawer`. La utilidad `ease-drawer` de Tailwind
no vale para eso: escribe `transition-timing-function`, y `animate-in/out` fijan
`animation-timing-function`. Los modificadores de una animación
(`anim-duration-*`, `anim-ease-drawer`) llevan **la misma variante** que el
`animate-in/out` al que acompañan: sin ella pierden por especificidad. Así
estuvo el Sheet y el Dialog hasta el 2026-10-18, con un `anim-duration-300`
suelto que nunca se aplicaba: entraban en 150 ms y salían en 200.

**Nunca** `ease-in` en UI — arranca lento, retrasa el instante que el usuario
está mirando. `ease-in` solo existe como default débil de Tailwind; no se usa
en ningún componente del repo.

**`scale-*` y `translate-*` no son `transform` en Tailwind v4.** Escriben las
propiedades CSS `scale` y `translate`, así que una lista
`transition-[transform,…]` no las anima y la pulsación salta sin transición.
En `transition-[…]` se nombran (`transition-[scale,background-color]`,
`transition-[translate,color]`) o se usa `transition-transform`, que ya las
incluye. Había 23; hoy una lista con `transform` no pasa `npm run lint`
(`restriccionesDeAspecto` en `web/oxlint.config.ts`).

## Duración por tipo de elemento

| Elemento | Duración | Dónde |
| --- | --- | --- |
| Hover y cambio de estado (color, borde, fondo) | 150ms, curva de la casa (por defecto) | `@theme` de `globals.css` |
| Filas de tabla y de lista (hover) | 110ms, solo color | `ui/table.tsx` y filas propias |
| Fila activa del Radar al moverse con J/K | instantánea: la transición de color va solo en `hover:` | `radar-fila.tsx` |
| Pulsación de controles (`tf-pressable`, `Button` `active:`) | 150ms, `scale: 0.97` | `globals.css`, `ui/button.tsx` |
| Pulsación de superficies grandes (filas enlazadas, celdas de la tira de KPIs, tarjetas enlace) | tinte instantáneo: `active:bg-primary/10 active:duration-0`, sin escala; si es solo texto sobre el fondo, `active:opacity-60` | `PULSABLE_SOBRE_TARJETA` de `console/panel.tsx`, filas propias y las fases y contratos de Oportunidades en móvil |
| Tooltips | 150ms enter (skip en repetición) | `ui/tooltip.tsx` |
| Dropdown / Select / Popover | 150ms | `@utility animate-in/out` |
| Sheet / Dialog | 300ms enter / 200ms exit (asimétrico); el Sheet con `--ease-drawer` | `data-[state=…]:anim-duration-300`/`-200` |
| Desplegable (`<details>`): su alto | 150ms; donde no hay `interpolate-size` (Firefox y Safari), de golpe | `globals.css` |
| Las filas de debajo de una que se descarta con el ratón o el dedo | 150ms | `filaQueSeCierra` de `lib/movimiento.ts`, en el Radar, Mi Watchlist y la Agenda |
| Tarjeta del tablero que cambia de columna con su botón | 200ms con `ease-in-out`; arrastrada o con el teclado, aparece en su sitio | `tarjetaQueViaja` de `lib/movimiento.ts` |
| Puerta (login, restablecer, 404): una sola entrada del contenido, la del panel | 200ms | `(publico)/_components/puerta.tsx` |
| Mapa del Resumen, al filtrar y mientras llega otro ámbito | 200ms, solo `opacity`; puntos, marcas y fondo se pintan en su sitio, sin entrada | `resumen/_components/` (`resumen-view.tsx`, `mapa.tsx`, `marca.tsx`) |
| Esqueleto de carga (`Skeleton`, `.tf-shimmer`) | barrido de 1,2 s, `linear` | `globals.css` |

Regla: **animaciones de UI se quedan bajo 300ms** (bajo 200ms en la UI
operativa de la consola). El Sheet/Dialog es la única excepción reconocida
(200–500ms es el presupuesto correcto para modales/drawers) y aun así su
*salida* es más rápida que su *entrada* — el sistema responde rápido, el
usuario decide despacio.

`tf-pressable` es una clase sin capa, no una `@utility`: casi siempre va junto
a `transition-colors`, y como utilidades las dos escribían `transition-property`
y la de colores ganaba, así que la escala saltaba. Ahora declara ella misma los
colores y la escala, y toma la duración y la curva de `duration-*`/`ease-*` si
el elemento las trae. Las tarjetas enlace grandes de la portada usan 0,99 en
vez de 0,97: a ese tamaño, 0,97 se ve como un salto.

Un barrido continuo (el del esqueleto, una barra de progreso) va en `linear`:
la curva por defecto, `ease`, lo hace acelerar y frenar en cada pasada. Es el
único lenguaje de carga: nada de `animate-pulse` suelto ni un icono que late al
lado de las líneas de esqueleto.

## Primitivos de enter/exit (`globals.css`)

`animate-in`/`animate-out` + `fade-in-0`/`zoom-in-95`/`slide-in-from-*`/`slide-out-to-*`
replican `tailwindcss-animate` sobre `@utility` de Tailwind v4 (custom
properties `--tf-enter-*`/`--tf-exit-*` consumidas por los keyframes
`tf-enter`/`tf-exit`). Todos los overlays Radix del repo (`dropdown-menu`,
`select`, `sheet`, `dialog`, `popover`, `tooltip`) usan este mismo lenguaje,
así que un dropdown y un sheet *sienten* la misma familia de movimiento
aunque la duración/curva difiera.

Lo anclado a un disparador (`popover`, `dropdown-menu`, `select`) entra con
fundido y escala desde su `transform-origin`, sin desplazarse: el origen ya dice
de dónde sale. Las utilidades `slide-in-from-*` que quedan son las del Sheet y la
de las entradas desde abajo (`slide-in-from-bottom-2`).

Cuando el movimiento depende de dónde estaba algo antes y no hay clase que lo
diga (una fila que se va, una tarjeta que cambia de columna, las torres del alta),
se usa `Element.animate()` desde un `ref`, con las curvas leídas de los tokens
(`curva()` de `lib/movimiento.ts`). El bloque de movimiento reducido de
`globals.css` no alcanza a `animate()`: se comprueba con `puedeMoverse()`.

`tf-stagger` añade delays en cascada (60ms, tope 6 hijos) a los hijos
directos de un contenedor. Es CSS puro (no JS): un contenedor con la clase,
hijos con `animate-in fade-in-0 slide-in-from-bottom-2`. Solo para lo que se
ve una vez por visita: el hero de la portada
(`(publico)/_components/landing-hero.tsx`). **No se usa en el dashboard**, con una
excepción: en el alta de una empresa (`equipo/_components/primer-dia/calle.tsx`) sus
torres suben del suelo una vez, en 500 ms, al encontrar lo que ha ganado, y al crear
la empresa pasan, también en 500 ms, a la altura de los edificios de lo que hay
abierto. Se ve una vez por empresa y las cifras son texto. En lo demás,
escalonar KPIs, tarjetas o filas que se consultan a diario anima justo el dato
que se vino a leer. El componente `Stagger` (`components/motion.tsx`) se retiró
el 2026-09-26 con su único consumidor, la tira de KPIs de Competencia.

## Qué NO animar (y por qué ya no hay `motion`/Framer Motion en el bundle)

| Regla | Aplicación en el repo |
| --- | --- |
| Nunca animar acciones de teclado (100+/día) | `command-palette.tsx` — sin animación, deliberado. Y J/K en el Radar: la fila activa cambia de color al instante y sus acciones no vuelven a entrar deslizándose en cada tecla, como hacían hasta el 2026-09-26 |
| Nunca animar navegación (100+/día) | Sin fade de ruta entre páginas y sin barra de progreso: la navegación la señalan los `loading.tsx` de cada segmento, que pintan al instante. NProgress se retiró el 2026-09-26: solo se encendía con clics en `<a>`, así que las navegaciones por `router.push` (paleta ⌘K, atajos G+X, Agenda, Renovaciones) no daban ninguna señal, y su «peg» luminoso era la firma del ejemplo `with-nprogress` |
| Nunca animar datos que el usuario vino a leer | `StatCell` pinta el valor directo, sin count-up ni entrada escalonada. Las barras de puntuación y de plazo, igual: el ancho se pinta sin transición. Con los 420 ms que llevaban no llegaban a verse en cuatro sitios, y en la ficha de /detalle interpolaban la puntuación de una licitación hasta la de la siguiente. Una excepción desde el 2026-12-31, para los dibujos en los que lo que se mueve es la respuesta: el río de Oportunidades se ensancha cuando cambia el importe de una fase o el periodo de Resultados, el mar de Mi perfil sube o hunde cada licitación cuando cambia un peso o el rango, las dos semanas de Avisos cambian de altura al elegir qué se manda, el faro de Mi Watchlist abre su abanico al encender una regla (lo cierra al empezar a escribir otra y lo reabre si se cancela) y la montaña de Dirección crece al ganar un contrato o cambiar el objetivo (otro año es otra montaña: se pinta en su sitio). Todos usan `web/src/hooks/use-valores-animados.ts` (700 ms). El río de la ficha de una oportunidad usa el mismo gancho al cambiar de vista: es el mismo cauce con otro dato. Condiciones: no se mueve al cargar, las cifras son texto y cambian de golpe, y con `prefers-reduced-motion` salta. Es el único JavaScript que interpola un dibujo en la consola, y los gráficos de Recharts van con `isAnimationActive={false}`; no es precedente para barras ni gráficos |
| Cambio de pestaña | `PanelTabs` y `TabsContent` cambian el contenido al instante: se cambian con flechas (teclado) y muchas veces por sesión |
| Hover en la consola: solo color u opacidad | Filas, celdas, tarjetas y enlaces «ir a» (`EnlaceIr`) no se desplazan al pasar el ratón: lo que se ve decenas de veces al día no se mueve. Sin `translate` de hover ni `animate-ping`/pulsos infinitos decorativos (`animate-ping` y `animate-bounce` no pasan el lint). El único parpadeo que queda es el cursor mientras se emite una respuesta de IA —el del chat (`chat-thread.tsx`) y el del análisis de la licitación (`licitacion-ai.tsx`)—, los dos `motion-safe` y `aria-hidden` |
| Nada de fondos animados a pantalla completa, con una excepción: el marco de la puerta | apple-design §14 («avoid full-viewport moving backgrounds») y WCAG 2.2.2, criterio añadido por Outvey. La red de partículas del login, retirada el 2026-12-05, vuelve el 2026-12-30 por decisión del dueño en lugar del mapa (`(publico)/_components/fondo-particulas.tsx` y `red-particulas.ts`): ocupa solo el marco pino, nunca detrás del formulario, y una onda de radar enciende los puntos que alcanza. Condiciones: un botón que la pausa, un solo fotograma con `prefers-reduced-motion`, bucle parado con la pestaña oculta y paso medido en tiempo. El 404 raíz conserva el mapa: su JavaScript se carga en todas las rutas. No es precedente para la consola ni para la portada |
| CSS gana a JS bajo carga | `motion`/Framer Motion salió del bundle: `MotionProvider`, `FadeIn`, `PageTransition` y `AnimatedNumber` se eliminaron; `Stagger` se reescribió en CSS puro y después se retiró |

`motion` como dependencia solo se justifica para springs/gestos reales
(drag-to-dismiss, interacciones interrumpibles); no hay que reintroducirla para
timers o transiciones predeterminadas.

**Desviaciones conscientes de las skills.** Dos reglas de las skills de motion
no se aplican aquí, y no es un olvido:

- `emil-design-eng` («Everything entering at once → 30–80ms stagger») e
  `improve-animations`: en la consola las filas, los KPI y los paneles
  aparecen a la vez. El stagger solo vive en el hero de la portada y en el alta de
  una empresa.
- `apple-design` §14 pide suavizar el salto de brillo al cambiar entre claro y
  oscuro. Donde se puede elegir tema, `ThemeProvider` (`components/providers.tsx`)
  usa `disableTransitionOnChange`: el cambio es
  instantáneo, para que las transiciones de color de 150 ms de cada control no
  se disparen a destiempo y la página no pase por estados intermedios.

## Toasts

`components/toaster-sonner.tsx` envuelve Sonner **sin `richColors`** (lo carga
diferido `components/toaster.tsx`, y `toast()` se importa de `lib/toast.ts`): la caja es una
capa flotante de la consola (`--card`, borde, sombra md, la sans de la app) y
el tipo lo dicen la forma y el color del icono de contorno. Las variables de
Sonner (`--normal-bg`, `--normal-border`, `--normal-text`) se redefinen desde
los tokens en `globals.css`, con `html` delante del selector: la hoja de Sonner
se inyecta sin capa en tiempo de ejecución, así que ni sus valores por defecto
ni las clases de `toastOptions.classNames` (utilidades con capa) valen para
esto. El movimiento es el de Sonner, que ya respeta reduced-motion.

## Accesibilidad

- `prefers-reduced-motion: reduce` — **no es cero**: transiciones de
  `opacity`/`color`/`background-color`/`border-color` se conservan a 150ms;
  el movimiento (`--tf-enter-translate-*`, `--tf-enter-scale`) se neutraliza
  reescribiendo las mismas custom properties que consumen los keyframes, así
  que cada overlay degrada a un fade puro en vez de teleportar.
  - Los spinners (`animate-spin`) quedan exentos: siguen girando a 1 s por
    vuelta. El bloque global limita toda animación a una pasada de 150 ms, y
    un spinner así se paraba a un cuarto de vuelta y parecía colgado; un
    indicador de acción en curso no se rompe por pedir menos movimiento
    (apple-design §14).
  - `tf-pressable` no escala, igual que `Button`
    (`motion-reduce:active:scale-100`): sin la transición de la escala, que el
    bloque global quita, la pulsación sería un salto. El cambio de color se
    queda.
- `prefers-reduced-transparency: reduce` y `prefers-contrast: more` —
  `.tf-glass-strong` cae a fondo sólido (mismo fallback que el
  `@supports not (backdrop-filter)` existente). El vidrio solo se usa donde de
  verdad pasa contenido por debajo: las capas flotantes no modales. La cabecera
  pública es sólida y un modal va en `bg-popover` sólido.
- `hover:` está redefinido globalmente detrás de
  `@media (hover: hover) and (pointer: fine)` — el estado hover nunca se
  activa por un tap en táctil.

## Overlays: primitivos Radix, no hand-rolled

Los 5 overlays que antes reimplementaban Escape/outside-click a mano
(`SavedViewsMenu`, el `PresetMenu` de `GlobalFilterBar`, el menú de usuario y
el drawer móvil de `TopNav`, el modal de `Comparator`) ahora usan
`components/ui/dropdown-menu.tsx`, `popover.tsx`, `sheet.tsx` o el nuevo
`dialog.tsx`. Beneficio, no solo estético: focus trap, scroll lock y una
animación de *salida* real vienen gratis con el primitivo — antes esos
paneles desaparecían de golpe al cerrarse.

- **Popover vs DropdownMenu**: `DropdownMenu` es un `Menu` de Radix (roving
  focus + typeahead entre items) y pelea con un `<input>` de texto dentro.
  Si el contenido tiene un form control, usar `Popover`
  (`components/ui/popover.tsx`); si es una lista de opciones plana, usar
  `DropdownMenu`.
- **Dialog (modal centrado) vs Sheet (panel de borde)**: los modales
  centrados (`Comparator`) usan `components/ui/dialog.tsx`, que **no**
  sobrescribe `transform-origin` — a diferencia de Sheet/DropdownMenu/Popover
  (anclados al trigger), un modal centrado mantiene el origin por defecto
  (apple-design §7 ancla al disparador lo que tiene disparador; la exención
  de los modales viene de `emil-design-eng` y de
  `improve-animations/REVIEW.md`).

**Salida al desmontar.** Radix anima el cierre si su `Root` sigue montado con
`open={false}`. Muchas hojas y diálogos se abren con `{abierta && <Hoja />}`, y al
cerrarlos React se los lleva de golpe. Lo resuelve `salidaAlDesmontar`
(`components/ui/salida-al-desmontar.ts`), el `ref` del velo y del contenido de
`dialog`, `sheet` y `popover`: devuelve al documento el nodo retirado, `inert` y
cerrado, hasta que acaba su animación. No hace falta mantener montado el `Root`
para que se vea salir. El foco y el scroll se sueltan al cerrar, no al acabar la
animación.

## Tooltip

`components/ui/tooltip.tsx` es un tooltip propio (con la colocación, el grupo
y los listeners en `components/ui/tooltip-mecanica.ts`). Hasta el 2026-12-01
envolvía `@radix-ui/react-tooltip`, que con su popper y floating-ui eran ~49 KB
del First Load de cada pantalla del dashboard (medido con dos `next build` en
la misma base: /detalle 838.337 → 789.314 bytes). Diferir Radix se probó el
2026-11-19 y se revirtió por tres regresiones; sustituirlo no difiere nada, así
que ninguna de las tres tiene dónde aparecer, y cada una tiene su prueba en
`components/ui/__tests__/tooltip.test.tsx`.

`TooltipProvider` está montado una vez en `app/(dashboard)/layout.tsx` —no en
`components/providers.tsx`, que viaja también en `/login` y
`/restablecer-contrasena`, donde no hay tooltips— con
`delayDuration={300}` + `skipDelayDuration={300}` — la regla exacta de la
skill: el primer tooltip de un grupo espera el delay completo (evita
activación accidental al mover el puntero por una toolbar), pero los
siguientes abren instantáneos mientras el puntero se mantenga cerca
(`data-state="instant-open"`, sin `animate-in` aplicado — entra sin
transición, tal como pide la skill). Lo que garantiza, con la misma semántica
que la parte de Radix que se usaba (`side`, `className`, `open`/`onOpenChange`,
`asChild`):

- **Retardo compartido y uno solo abierto**: el grupo (`Grupo`) lleva el
  retardo; el tooltip que abre cierra al anterior.
- **Teclado**: abre al recibir el foco (sin animación) y cierra al perderlo o
  con Escape. Escape lo atiende en captura y lo marca (`preventDefault`), como la
  capa más alta de Radix: dentro de un Sheet o de la ficha flotante quita la
  pista sin cerrar lo que la contiene. El contenido es `role="tooltip"` y el disparador lo cita con
  `aria-describedby` mientras está abierto. El foco que trae un clic no lo abre.
- **Puntero**: abre al mover el ratón, no con el toque; el contenido se puede
  recorrer con el ratón sin que se cierre (WCAG 1.4.13: al salir del disparador
  hacia él hay 150 ms para cruzar el hueco). El «?» del glosario se abre y
  cierra pulsándolo, y un toque fuera lo cierra.
- **Colocación**: el lado pedido si cabe, el opuesto si no, y desplazado para no
  salirse de la ventana. El contenido va en la capa superior con
  `popover="manual"`, que escapa del `overflow` y de los `transform` de sus
  ancestros sin portal.
- **Listeners**: los de `document` y `window` (clic fuera, Escape, scroll)
  existen solo mientras está abierto, y todos los temporizadores se limpian al
  desmontar.

Verificado el 2026-12-01 en Chromium (el navegador integrado de Claude Code)
sobre una página de prueba con el rail, una fila de botones de icono, el «?»
del glosario y una `Pista`: con Tab cada control abre su pista y cierra la
anterior, Shift+Tab y Escape funcionan; con el ratón el primero espera y los
vecinos abren al instante; y con un tooltip abierto los listeners de
`document`/`window` pasan de 1 a 0 al cerrarlo o desmontar el árbol, sin
temporizadores vivos. **No se probó con ningún lector de pantalla**: lo que se
comprobó es el marcado que leen (`role="tooltip"` y `aria-describedby`).

Cualquier componente que use `<Tooltip>` necesita un ancestro
`TooltipProvider`, como con Radix: sin él lanza, y así un tooltip que se cuele
fuera del dashboard (en `/login`, por ejemplo) se ve en vez de engordar su
First Load en silencio. Un test que renderiza el componente aislado lo envuelve
(ver `web/src/app/(dashboard)/competencia/__tests__/maestro-list.test.tsx`).

**Migración de `title=` nativos**: cerrada el 2026-09-18
(`restriccionTitleNativo` en `web/oxlint.config.ts`). Dos herramientas:

- **Controles** (ya focusables): `<Tooltip>` con `TooltipTrigger asChild`.
  No añade paradas de tabulación y se abre también con foco.
- **Texto truncado, celdas y casillas de heatmap**: `<Pista>`
  (`components/ui/pista.tsx`). El disparador es el propio elemento y **no** es
  focusable, para que una tabla de 25 filas o un heatmap de 365 casillas no
  gane una parada de tabulación por celda. Lo que el teclado y el lector
  necesitan va en el texto: el recorte es CSS (el DOM guarda la cadena
  entera), y lo que solo estaba en el `title` pasa a `sr-only` o a
  `role="img"` + `aria-label` en las casillas sin texto.

## Virtualización

`components/ui/table.tsx` sigue siendo el primitivo para tablas cortas.
Para listas largas (renovaciones, hasta 1000 filas), usar `TableVirtuoso` de
`react-virtuoso` (ver
`app/(dashboard)/mi-pipeline/_components/renovaciones/renovaciones-lista.tsx`): compone con
los mismos `TableHead`/`TableBody`/`TableCell`/`TableRow` de
`ui/table.tsx` vía el prop `components`, pero **sin** el `<div
overflow-auto>` que envuelve `Table` normalmente — Virtuoso es dueño del
único contenedor con scroll. Los componentes `Virtuoso*` van a **module
scope** (no recreados en cada render); los datos por-render (el callback de
navegación) se pasan por `context`, no por closure.

## Cuándo NO animar (recordatorio rápido)

1. ¿Se ve 100+ veces/día? → no animar.
2. ¿Cuál es el propósito (feedback / consistencia espacial / indicar estado /
   evitar un cambio brusco / explicar / delight en primer uso)? Si la
   respuesta es "queda bien", no calif.
3. ¿Entra dentro del presupuesto de duración de la tabla de arriba?
4. ¿La animación ayuda a leer el dato, o compite con él? Sobre datos que el
   usuario vino a leer, ninguna animación gana a ninguna animación.
