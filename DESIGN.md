---
name: Outvey
description: Inteligencia de licitaciones TI del sector público español; un atlas del mercado, marco verde pino y la puntuación pintada como profundidad.
colors:
  primary: "hsl(164 84% 22%)"
  primary-foreground: "hsl(140 40% 97%)"
  accent: "hsl(150 28% 90%)"
  accent-foreground: "hsl(164 70% 16%)"
  ring: "hsl(164 84% 22%)"
  background: "hsl(132 14% 95%)"
  foreground: "hsl(168 30% 9%)"
  card: "hsl(0 0% 100%)"
  muted: "hsl(136 12% 89%)"
  muted-foreground: "hsl(166 8% 33%)"
  secondary: "hsl(136 12% 89%)"
  secondary-foreground: "hsl(168 30% 11%)"
  border: "hsl(166 14% 34% / 0.26)"
  input: "hsl(166 14% 48%)"
  shadow-ink: "hsl(166 40% 8%)"
  success: "hsl(150 72% 24%)"
  warning: "hsl(38 96% 25%)"
  info: "hsl(208 88% 35%)"
  destructive: "hsl(356 74% 42%)"
  rail: "hsl(166 58% 11%)"
  rail-foreground: "hsl(140 16% 90%)"
  rail-muted: "hsl(150 12% 70%)"
  sol: "hsl(47 96% 60%)"
  sol-foreground: "hsl(166 60% 9%)"
  orilla: "hsl(152 53% 77%)"
  cota-hot: "hsl(218 72% 26%)"
  cota-hot-foreground: "hsl(0 0% 100%)"
  cota-warm: "hsl(214 66% 44%)"
  cota-warm-foreground: "hsl(0 0% 100%)"
  cota-cold: "hsl(210 62% 84%)"
  cota-cold-foreground: "hsl(218 72% 22%)"
  cota-skip: "hsl(176 10% 85%)"
  cota-skip-foreground: "hsl(176 12% 28%)"
  dia-1: "hsl(166 58% 11%)"
  dia-7: "hsl(164 84% 22%)"
  dia-8: "hsl(155 55% 60%)"
  dia-15: "hsl(153 51% 85%)"
  dia-cerca-foreground: "hsl(140 38% 97%)"
  dia-lejos-foreground: "hsl(166 58% 11%)"
  dia-1-dark: "hsl(150 60% 74%)"
  dia-7-dark: "hsl(158 50% 46%)"
  dia-8-dark: "hsl(162 48% 27%)"
  dia-15-dark: "hsl(166 28% 15%)"
  primary-dark: "hsl(154 54% 56%)"
  background-dark: "hsl(168 26% 6%)"
  foreground-dark: "hsl(132 14% 93%)"
  card-dark: "hsl(168 20% 10%)"
  muted-foreground-dark: "hsl(150 8% 67%)"
typography:
  display:
    fontFamily: "Archivo, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 650
    lineHeight: 1.05
    letterSpacing: "-0.02em"
  page-title:
    fontFamily: "Archivo, system-ui, sans-serif"
    fontSize: "1.625rem"
    fontWeight: 650
    lineHeight: 1.15
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Archivo, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.015em"
  kpi:
    fontFamily: "Archivo, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.2
    fontFeature: "'tnum'"
  title:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.3
    letterSpacing: "-0.005em"
  body:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.875rem"
    lineHeight: 1.4
    fontFeature: "'tnum'"
  meta:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.8125rem"
    lineHeight: 1.35
  label:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 500
    lineHeight: 1.2
  label-column:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.04em"
  mono:
    fontFamily: "Geist Mono, ui-monospace, monospace"
    fontSize: "0.8125rem"
    lineHeight: 1.35
rounded:
  sm: "6px"
  md: "8px"
  lg: "10px"
  xl: "14px"
  full: "9999px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    rounded: "{rounded.md}"
    height: "36px"
    padding: "8px 16px"
  button-primary-console:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.primary-foreground}"
    typography: "{typography.meta}"
    rounded: "{rounded.md}"
    height: "28px"
    padding: "0 10px"
  button-outline:
    backgroundColor: "{colors.card}"
    textColor: "{colors.foreground}"
    rounded: "{rounded.md}"
    height: "36px"
    padding: "8px 16px"
  button-ghost-hover:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-foreground}"
    rounded: "{rounded.md}"
  input:
    textColor: "{colors.foreground}"
    rounded: "{rounded.md}"
    height: "36px"
    padding: "4px 12px"
  panel:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.xl}"
  badge-neutral:
    textColor: "{colors.muted-foreground}"
    typography: "{typography.label}"
    rounded: "{rounded.md}"
---

# Design System: Outvey

Lenguaje visual de `web/` (Next.js 16, React 19, Tailwind v4, primitivos Radix e
iconos lucide). **El código manda**: cada regla vive en el código o en el
documento que la decidió, y aquí se resume y se enlaza. El frontmatter de arriba
es la copia legible por máquina (la consumen Impeccable y su panel live) de los
tokens de `globals.css`; `tests/test_unit_design_md_tokens.py` falla si un valor
se desincroniza, así que un cambio de token se hace en los dos sitios en el
mismo commit. La verdad de producto (usuarios, voz, posicionamiento) está en
[PRODUCT.md](PRODUCT.md).

| Tema | Fuente de verdad |
|---|---|
| Tokens de color, sombras, radios, escala tipográfica, curvas | [web/src/app/globals.css](web/src/app/globals.css) |
| Familias tipográficas | [web/src/lib/tipografia.ts](web/src/lib/tipografia.ts) |
| Colores de marca fuera del navegador (OG, manifest, `global-error`) | [web/src/lib/marca.ts](web/src/lib/marca.ts) |
| Reglas de la casa y decisiones del dueño (D1-D8) | [docs/UX_AUDIT.md](docs/UX_AUDIT.md) |
| Movimiento | [docs/frontend-motion.md](docs/frontend-motion.md) |
| Invariantes de datos en el frontend | [docs/frontend-data-invariants.md](docs/frontend-data-invariants.md) |
| Trinquetes de aspecto (`restriccionesDeAspecto`) | [web/oxlint.config.ts](web/oxlint.config.ts) |

## Overview

**Creative North Star: "El atlas del mercado"**

La contratación pública es un territorio, y Outvey es su mapa físico: papel
claro con un punto de verde, láminas blancas, un marco verde pino que no se mueve
y la puntuación pintada como la profundidad del mar. Lo hondo es intenso y se ve
desde lejos; la orilla se aclara. El color hace un trabajo, que es enseñar dónde mirar, y por eso
puede ser intenso donde está y no estar donde no toca.

**Aire arriba, listas densas** (decisión del dueño, 2026-12-30): la cabecera, las
cifras y los paneles respiran; las tablas de trabajo conservan su densidad (unas
once filas en el Radar y diez en Licitaciones a 1440 × 900; nueve con los repartos de
lo que está en plazo a la vista, que se pliegan).

La portada pública habla el mismo idioma con más superficie de pino, más tamaño y
composición editorial. Las páginas públicas abren con una banda de pino
(`banda-pagina.tsx`) bajo una cabecera sólida, sin rótulo sobre el titular; el mapa
lleva la costa dibujada como curvas de nivel (`costa.tsx`).
Nada se mueve si no explica algo, salvo la red de partículas del marco de la
puerta (`fondo-particulas.tsx`), que se puede pausar; el movimiento completo está
en [docs/frontend-motion.md](docs/frontend-motion.md).

**Key Characteristics:**

- Un marco oscuro (rail, barra superior e inferior del móvil, las bandas de
  Oportunidades, Dirección, Mi perfil, Equipo y el Investigador, y el Resumen entero) y
  un contenido claro.
- Verde pino para actuar; sol para decir «estás aquí» y, en el Resumen, Oportunidades,
  Dirección, la Agenda, Mi perfil, Equipo y el Investigador, «esto te espera» y «es
  hoy»; azul de profundidad para puntuar.
- Archivo ancha en titulares y cifras protagonistas; Geist en todo lo demás.
- Láminas opacas con borde sobre papel; la sombra solo en lo que flota.
- Movimiento corto (150 ms) y únicamente cuando explica un cambio.

## Colors

Los tokens viven en `:root` (claro) y `.dark` como tripletes HSL, expuestos a
Tailwind como `bg-background`, `text-foreground`, `bg-rail`, `bg-cota-hot`, etc.

### Primary

- **Verde pino** (`primary`; en oscuro, el verde claro `primary-dark`): «lo que se
  puede hacer». Botón principal, enlaces de acción, anillo de foco (`ring`),
  pestaña activa y el tono de `accent` para hover y selección. No decora.

### Marco

- **Pino profundo** (`rail`): el fondo del rail, de la barra superior y de la
  inferior del móvil, y el de todo el Resumen, que es la entrada. No cambia con el
  tema claro u oscuro más que de matiz.
- **Rocío** y **musgo** (`rail-foreground`, `rail-muted`): texto e iconos sobre el
  marco, activo y en reposo.
- **Sol** (`sol`, con `sol-foreground`): la pastilla del espacio en el que estás, el
  anillo de foco dentro del marco y lo que espera por ti: en el Resumen, la línea de
  hoy y lo tuyo que cierra hoy; en Oportunidades, la decisión pendiente y lo que
  cierra hoy; en Dirección, la línea de hoy, las ofertas que llevan tiempo sin
  resultado, las que cierran en siete días o menos y el objetivo elegido; en la
  Agenda, la tira de Hoy y «Sin decidir»; en Mi perfil, las calientes del mar, la línea
  de hoy y lo que te avisa al momento; en Equipo, quien falta por entrar, la oferta
  quieta, el papel que caduca y lo que se está probando antes de guardarlo; en
  Competencia, el contorno de la empresa elegida; en el Investigador, lo dudoso, el filtro
  que deja cero contratos, la línea de hoy, la página que se cita y el contrato que has
  apartado de una cuenta. Fuera de ahí y de la portada no se usa.
- **Orilla** (`orilla`): el agua clara sobre el marco. En el Resumen, lo que flota en
  su mapa (los días y las licitaciones); en Oportunidades, el filo de luz del río; en
  las dos, la segunda línea del titular cuando nada espera por ti. En Mi perfil, la
  superficie del agua y las licitaciones que no son para ti; las que sí, y no son
  calientes, van en `rail-foreground`.

### Cumbre y estratos (Dirección)

- **La cumbre** (`cumbre-*`, siempre sobre `rail`): el año como una montaña. Cada
  contrato ganado es un estrato que se aclara al subir, de `honda` a `cima`; lo que
  aún no se sabe va en `oferta`, sin rellenar. La rampa se salta el tramo en el que
  ninguna tinta llega a 4,5:1.
- **Los estratos** (`estrato-1` … `estrato-5` y, el último, `rail`): las seis
  preguntas de Detalle, de la más clara a la más honda. El tono dice a qué altura
  estás, no puntúa nada.
- **Equipo** toma las dos rampas para sus dibujos (la isla de las personas, los
  edificios de la empresa, el camino del método y los cables): ahí tampoco puntúan.
- `cifra-cumbre` y el día abierto de la Agenda (`tf-dia`) son las cifras más grandes
  de la consola: una por pantalla. La del año encoge con sus caracteres para no
  salirse. Por encima de `tf-hero` solo van ellas y las de las puertas del Resumen
  (`tf-cifra`).

### Los territorios (Competencia)

- **Cada empresa es un país y su área, lo que gana**; las que no caben en tierra son
  islas a la misma escala. En el análisis de una empresa, cada provincia es un
  organismo que le compra.
- Se pinta con la cumbre y el río, más `territorio` (el país mediano) y
  `territorio-cae` (el que gana menos contratos que antes), siempre sobre `rail`. El
  color responde a la pregunta activa; no puntúa.
- El nombre y la cifra solo se escriben dentro si caben. Con teclado se recorren los que
  llevan nombre; los demás países y las islas se pulsan, y todos, también los que no caben
  en el mar, se eligen en la tabla de debajo o, en el análisis, en la lista de organismos.

### El río (Oportunidades)

- **De la orilla al fondo** (`rio-1` … `rio-5`): el dinero de cada fase, siempre
  sobre el marco. El ancho es el importe y el dique, el Go/No-Go. No puntúa ni avisa:
  para eso están la cota y el sol.
- Encima va texto claro. `sol` no llega a 4,5:1 sobre `rio-1`, así que sus rótulos
  caen en las capas hondas o fuera del agua (`contraste-tokens.test.ts`).
- El dibujo va `aria-hidden`: lo que enseña está dicho en los botones de las fases y
  en las tarjetas.

La ficha de la oportunidad es el mismo río visto de cerca. La mitad de arriba dice
qué pasa en una frase y lo dibuja; la de abajo son sus tarjetas. En cada una de las
cinco vistas el agua es otra cosa: en Resumen, las seis fases y hasta dónde ha
llegado; en Encaje, lo que separa lo que piden de lo que tienes, con un puente por
requisito; en Precio, las bajas parecidas, más ancho donde hay más; en Oferta, los
días hasta el cierre; en Expediente, la vida del contrato.

- La boya (`sol`) es dónde estás: tu fase, tu precio, hoy. Como mucho una por vista
  (Encaje y Oferta no la llevan), y siempre sobre su rótulo.
- Lo punteado y sin agua es lo que aún no ha pasado. Una estimación va como intervalo,
  nunca como una fecha.
- Lo que se elige en el río se elige también en la tabla o la lista de debajo; en
  móvil el río baja por la izquierda y cada fila lleva su dato escrito.

### El mar (Mi perfil)

- Usa las aguas del río. En **Qué busco**, cada licitación abierta es un punto: a la
  derecha, más importe; más hondo, más puntuación. Ahí la profundidad sí puntúa, y cada
  banda lleva su nombre escrito. Al cambiar un peso o el rango, los puntos se mueven.
- En **Avisos**, el eje son los días: sobre el agua, lo que te habría interrumpido;
  debajo, lo que habría esperado al resumen. A la derecha de hoy, los plazos y la calma
  de la pausa.
- Los dos dibujos van `aria-hidden`: lo que enseñan se lee en la frase de la banda, en
  el buscador y en las listas de debajo.

### La criba (Investigador)

- Usa las aguas del río. Un punto es un contrato, y cada filtro, un tamiz: lo que pasa
  cae. Cuando son demasiados, cada punto vale 5, 10 o más, y se dice al lado.
- Cada respuesta tiene su dibujo. Un listado, montones por sector y el eje de las bajas;
  lo que vence, los meses; un ranking y un recuento por años, columnas; una suma, un vaso
  por año con sus contratos dentro; una búsqueda por palabras, las páginas de los pliegos.
  Una baja media no lleva dibujo.
- En los vasos y en los meses, el área de cada círculo es el importe. Todos los de un
  dibujo van a la misma escala; los de dos preguntas, no.
- Lo que se pulsa en el dibujo se hace también debajo: los filtros, las listas y la
  tabla. Mover un límite cuenta los puntos, si hay uno por contrato; se pregunta al soltarlo.
- Una cifra sale siempre de la API o de puntos que están todos. Si no caben todos, se dice
  cuáles se dibujan. Mientras llega el dibujo nuevo, el de antes sigue, con sus números, más
  tenue, y el titular no dice nada de él.
- Los dibujos van `aria-hidden`. Lo que dicen está en el titular, en los botones y en las
  listas. De quién es cada punto que no llega al límite solo se ve con el ratón: para
  tenerlos en una lista se baja el límite o se quita. En estrecho, el ranking y los años se
  quedan en su tabla.

### Cota (la puntuación como profundidad)

- **Fosa** (`cota-hot`): Caliente. **Mar abierto** (`cota-warm`): Atractiva.
  **Orilla** (`cota-cold`): Tibia. **Arena** (`cota-skip`): Descarte.
- Un solo azul: más intenso es mejor. En oscuro la rampa se invierte y lo que más
  vale es lo que más brilla. Hasta el 2026-12-30 era cálida, y «Atractiva» se
  confundía con un aviso y «Tibia» con un acierto.
- Cada una lleva su `-foreground` y se pinta como relleno con la cifra encima
  (`CotaScore`, `ChipBanda`). El nombre o la cifra van siempre con el color.

### Días (el abanico de la Agenda)

- De `dia-1` a `dia-7`, pino a pleno con tinta clara; de `dia-8` a `dia-15`, verde
  claro con tinta de pino. Lo cercano pesa más. En oscuro se invierte: lo cercano
  es lo que más brilla.
- Cada día es una mezcla entre los extremos de su tramo (`dia-cerca-N`,
  `dia-lejos-N`). El salto entre el 7 y el 8 es a propósito: a media rampa no hay
  tinta que llegue a 4,5:1.
- Solo dicen cuánto falta. No puntúan ni indican qué se puede pulsar.

### Neutral

- **Papel** (`background`): el fondo de la aplicación, claro y apenas verde.
- **Lámina** (`card`): paneles, tablas de trabajo, popovers y campos.
- **Tinta** (`foreground`) y **tinta suave** (`muted-foreground`): texto principal
  y secundario.
- **Bruma** (`muted`, `secondary`): fondos de chips, pistas y botones secundarios.
- **Línea** (`border`): borde semitransparente del mismo tono.
- **Línea de campo** (`input`): el borde de campos y selectores y el fondo del
  interruptor apagado. Opaca: es lo único que dice dónde está el control, y pasa
  3:1 sobre `card`, `popover` y `background`.
- **Tinta de sombra** (`shadow-ink`): tiñe sombras y el velo de modales
  (`bg-scrim`, al 50 %).

### Semantic

`success`, `warning`, `info` y `destructive`, más la rampa de urgencia. Sus
luminosidades están fijadas por contraste WCAG, no por gusto:
[contraste-tokens.test.ts](web/src/lib/__tests__/contraste-tokens.test.ts)
recalcula los ratios leyendo `globals.css`, y un token que se aclare de más rompe
el test. La urgencia baja va en gris. El color de un plazo sale de `tonoPlazo`
(`pursuit-presenters.tsx`): rojo hasta 3 días, ámbar hasta 7 y neutro después.
Dos excepciones: la Agenda va en rojo en lo vencido o de hoy y en ámbar en lo de la
semana, y en el mapa del Resumen el plazo es la distancia a la orilla, sin rampa.

Las series de gráficos (`--chart-1` … `--chart-10`) están medidas a 3:1 como
objeto gráfico y entre vecinas para daltonismo. Un gráfico de una serie usa
`SERIE_PRINCIPAL`; de varias, `getSerieSobria`, y `SERIE_RESTO` para «el resto»
([lib/chart-colors.ts](web/src/lib/chart-colors.ts)). La rampa completa queda para
las series categóricas que de verdad necesitan distinguirse.

### Named Rules

**The Green Acts, Blue Scores Rule.** El verde es la única voz de acción y la
rampa de cota la única de puntuación. Ningún botón va en color de cota y ninguna
banda en verde de acción.

**The One Sun Rule.** El sol va en el marco y dice dónde estás. Hay ocho excepciones.
En el Resumen es hoy (la línea del mapa) y lo tuyo que cierra hoy. En Oportunidades
dice qué espera por ti (si no espera nada, no sale), por qué pierdes y dónde cae hoy
en el eje de los contratos. En Dirección dice cuándo: hoy, lo que no espera y hasta
dónde quieres llegar. En la Agenda, qué es hoy y qué está por decidir. En Mi Watchlist
es la luz del faro: lo que se vigila y lo que falta por mirar. En Mi perfil, qué
licitaciones son las calientes, dónde cae hoy y qué te avisa al momento. En Equipo, a
quién o a qué hay que atender y qué cambiaría si guardas lo que pruebas. En
Competencia, qué empresa estás mirando. En el Investigador, lo que tienes que mirar tú:
lo dudoso, el filtro que lo deja en cero, hoy, la página citada y el contrato apartado.
No decora.

**The One Grey Family Rule.** Un solo gris, con un punto de verde, en todo el
producto: nada de pizarra (tono ~200), ni negro puro, ni la paleta cruda de
Tailwind (`bg-black`, `text-slate-500`…).

**The Tint Ladder Rule.** Tintes del mismo color a `/5` en hover, `/10` en
seleccionado y `/15` en énfasis; nunca más de `/16` detrás de texto del mismo
color. Las cotas son la excepción: van a pleno, con su propio `-foreground`.

## Typography

**Display Font:** Archivo, instancia ancha (112), servida desde el repo (con system-ui)
**Body Font:** Geist (con system-ui)
**Label/Mono Font:** Geist Mono, solo para identificadores

**Character:** una grotesca ancha, de rótulo de mapa, para titulares y cifras
protagonistas, sobre una sans técnica y neutra que carga con el resto.

### Hierarchy

Escala de ocho pasos (`text-tf-*` en `globals.css`) y dos más, fluidos, solo del
Resumen; el lint bloquea `text-[Npx]`. La superficie pública trabaja con
`text-sm`/`text-base` y tamaños de titular propios.

- **Portada** (`text-tf-portada`, 36-78 px, Archivo): el titular del Resumen.
- **Cifra** (`text-tf-cifra`, 42-64 px, Archivo): la cifra de cada puerta del Resumen.
- **Titular** (`text-tf-titular`, 46 px, Archivo): la frase que abre la banda de
  Oportunidades, la de Mi Watchlist y la del Investigador, desde `md` y con alto de
  sobra; si no, `text-tf-hero`. Al escribir una regla, también cuántas hay abiertas.
- **Display** (`text-tf-hero`, 32 px, Archivo): titular de portada, cifra única y la
  cuenta de cada fase en Oportunidades.
- **Page title** (`text-tf-display`, 26 px, Archivo): el `h1` de cada espacio desde
  `md` (20 px en móvil) y la cifra de `StatCell`.
- **Headline** (`text-tf-title`, 20 px, Archivo): titulares de sección y el de cada
  vista, por debajo del `h1`.
- **KPI** (`text-tf-title`, 20 px, Archivo): la cifra de `StatCell` en una celda
  estrecha.
- **Title** (`text-tf-lede`, 16 px, 600): títulos de panel (`PanelTitle`), de ficha
  lateral y de diálogo.
- **Body** (`text-tf-body`, 14 px): cuerpo de la consola; el body activa `tnum`.
- **Meta** (`text-tf-meta`, 13 px): metadatos y botones `size="sm"`.
- **Label** (`text-tf-micro`, 12 px, 500): rótulos de dato (`ROTULO_DATO`), en
  frase.
- **Mono** (Geist Mono): expediente, CPV, ids, claves y `<kbd>`, nada más.
- **Día** (`text-tf-dia`, 208 px, y `text-tf-dia-corto`, 124 px, Archivo): el número
  de la tira abierta en la Agenda. En ningún otro sitio.
- **Pesos:** tres, `font-normal`, `font-medium` y `font-semibold`; el lint
  retira `font-bold` y lo que pesa más.

**La misma escala en todos los anchos** (decisión del dueño, 2026-12-30): los tres
pasos bajos eran 11, 12 y 13 px en escritorio y subían un punto en el teléfono;
ahora van a 12, 13 y 14 siempre. Las filas conservan su alto (Licitaciones, 68 px; antes, 67).

### Named Rules

**The Sixteen Pixel Rule.** Archivo solo a 16 px o más (D1); por debajo, Geist.

**The Sentence Case Rule.** Los rótulos de dato van en sans, en frase, a 12 px
(D2); la versal queda solo para cabeceras de columna (`CABECERA_COLUMNA`,
`label-column`).

## Layout

Consola para escritorio, organizada en espacios a los que se llega desde
el rail (D3). El móvil cubre consulta y triaje (Radar, ficha,
watchlist, agenda), no la edición de matrices; el resto de pantallas se lee sin
cortes ni scroll horizontal de página, y las tablas analíticas grandes
conservan su scroll interno.

- **Cabecera de espacio** (`SpaceShell`): título y descripción a la izquierda,
  acciones a la derecha y, debajo, las vistas como pestañas con subrayado. El
  esqueleto usa las mismas constantes (`CABECERA_ESPACIO`, `CUERPO_ESPACIO`). Con
  `marco` (Oportunidades, Mi Watchlist y Competencia, entre otras), la cabecera va sobre el pino, en una fila y sin
  descripción, y se lee como una sola pieza con la banda que abre la vista. Dentro
  mandan los tokens del tema oscuro (`MARCO`): ahí no van láminas claras.
- **Un foco por pantalla**: lo primero que se lee es más grande que lo demás. Una
  rejilla de paneles iguales no tiene foco.
- **El Resumen es un mapa** (`resumen/_components/resumen-view.tsx`): la orilla es
  hoy, cada curva un día más y cada punto una licitación en plazo. Encima, un
  titular con un botón, el filtro que hace de leyenda y la ficha de lo elegido;
  debajo, cuatro puertas (Agenda, Radar, Oportunidades y Licitaciones), y los
  primeros pasos de una cuenta que empieza, que ocupan el sitio de las puertas
  mientras no haya ninguno hecho. Sin tablas ni gráficos: el detalle vive en cada
  espacio. Desde `md` la barra de ámbito flota sobre él (`scope-marco.tsx`).
- **Licitaciones es una tabla que se filtra a sí misma**
  (`detalle/_components/en-plazo/`): una banda de pino con el campo, las vistas, las
  acciones y el selector de abiertas, cerradas o todas; el titular, que es la frase de
  los filtros; y la tabla, con el reparto de cada columna en su cabecera. En el reparto,
  el gris es todo lo que da el selector y el color, lo que pasa los filtros.
- **La tabla de trabajo es una lámina** (`bg-card`) sobre el papel.
- Alturas de pantalla completa en `dvh` (`h-dvh`, `min-h-dvh`), no `h-screen`:
  en iOS Safari `100vh` no descuenta la barra de direcciones.
- Los campos usan `text-campo`: 16 px en móvil (iOS no hace zoom al enfocar) y
  14 px desde `md`. Con puntero grueso, una regla sin capa de `globals.css`
  impide además que un tamaño del llamador los baje de 16 px.
- **Por debajo de `md`** (decisión del dueño, 2026-11-23): barra superior con
  la marca, Buscar, campana y cuenta; barra inferior en el flujo del marco con
  Resumen, Radar, Agenda, Watchlist y «Más» (hoja inferior con todos los
  espacios); `viewport-fit=cover` en el dashboard y los rellenos
  `safe-area-inset-*` en el marco y la barra. Las capas `fixed` de abajo suman
  `--alto-barra-inferior`.
- **El ámbito en móvil** es una sola fila que lo resume (filtros, cuántos, los
  que no aplican y el recuento) y abre una hoja inferior con los chips, el
  editor, deshacer y rehacer, Vistas, Exportar y «Ver N licitaciones»
  (`scope-movil.tsx`, `hoja-ambito.tsx`). En escritorio, la barra de siempre.
- **Desplegables** (`Select`, `Popover`, `DropdownMenu`, `MultiSelect`): nunca
  más altos que el hueco libre en pantalla (`--radix-*-content-available-height`)
  y con scroll propio; con el dedo, el buscador del multiselector no se enfoca
  solo (abriría el teclado encima de la lista) y sus opciones miden 40 px.
- Una fila que no cabe en móvil se parte (`max-md:flex-wrap`) en vez de
  estrujar el texto en una columna; la tabla de /detalle se pinta como tarjetas.
- Las filas que se desplazan en horizontal sin barra (ámbito, pestañas de un
  espacio) llevan `desvanecer-derecha` en móvil para decir que hay más.
- La portada no usa filas de tres tarjetas iguales. Tres notas cortas de texto,
  sin caja ni icono, sí pueden ir en columnas (`SeccionCorpus`).

## Elevation & Depth

Plano por defecto: la separación la hacen el borde y el cambio de superficie.
La sombra dice «esto flota», así que solo la llevan las capas que flotan, y
siempre teñida con `shadow-ink`.

### Shadow Vocabulary

- **Anclada** (`shadow-md`): lo que cuelga de un control (popover, menú,
  select, tooltip, toast, barra de selección).
- **Modal** (`shadow-lg`): diálogo, sheet, paleta de comandos.
- **Interior** (`shadow-sm`): piezas dentro de un control, como el pulgar del
  switch.

Son los tres únicos nombres: `shadow` a secas, `shadow-xl` y `shadow-2xl` los
retira el lint (`restriccionesDeAspecto`).

### Named Rules

**The Floating Only Rule.** Paneles, tarjetas, botones, campos y badges no
llevan sombra.

## Shapes

Esquinas suaves y contenidas: `rounded-md` (8 px) en controles, chips y badges;
`rounded-xl` (14 px) en paneles y en el filtro del mapa del Resumen;
`rounded-sm` (6 px) en lo que va dentro de un control (opción de menú, tecla,
código en línea); `rounded-xs` (4 px) solo en la casilla; `rounded-full` solo en
puntos y avatares. Sin píldoras ni radios grandes: `rounded-lg` y lo que está por
encima de `xl` los retira el lint. Bordes finos semitransparentes del mismo tono
que los neutros.

## Components

Antes de escribir una receta a mano, usa el primitivo. En la consola no se usan
`Card`, `EmptyState` ni `KpiCard` (los retira el lint).

### Buttons

- **Shape:** `rounded-md` (8 px).
- **Primary:** fondo `primary`, texto `primary-foreground`; 36 px de alto, y en
  la consola `size="sm"` (28 px desde `md`, `text-tf-meta`).
- **Hover / Focus:** el fondo baja a `/90`; foco con anillo de 2 px en `ring`
  separado del fondo; al pulsar escala a 0,97 (sin escala con reduced-motion).
- **Deshabilitado:** el botón sólido pasa a gris neutro; no es el verde aclarado.
- **Énfasis:** un botón sólido por zona. En una fila, solo lo vencido, lo de hoy o
  lo activo lleva tinte; el resto, `outline` o `ghost`.
- **Outline / Ghost / Link:** outline sobre `card` con borde `border`; ghost sin
  fondo hasta el hover en `accent`; link en `primary` subrayado al hover.
- **Chip pulsable:** `size="xs"` (24 px, `text-tf-micro`) con `variant="quiet"`
  en reposo (filete `divider`, texto gris) o `variant="tinted"` activo o
  aplicado (tinte `primary-selected`, borde `primary-line`): Comparar, Detalle,
  Anticipar, los recortes de /detalle y los atajos del editor del ámbito. Una
  constante de clases sale de `buttonVariants({ variant, size })`.
- **Alturas:** 24 (`xs`), 28 (`sm` en la consola), 36 (`default`, formularios),
  44 (CTA de la portada) y 48 px (el botón del Resumen); en móvil `sm` sube a 32.

### Chips

- **Style:** `Badge`, `rounded-md` con borde fino y tinte `/10` del color
  semántico (`neutral`, `success`, `warning`, `info`, `destructive`).
- **Plazo:** el chip de días de la Agenda y de Mi Watchlist comparte forma
  (`FORMA_CHIP_PLAZO`, 20 px, `rounded-md`); en la Agenda el color lo da `claseChip`.

- **Cota:** `CotaScore` (la cifra sobre su cota, `sm`, `md`, `lg`) donde manda
  el número, y `ChipBanda` donde manda el nombre. No van los dos juntos.

### Teclas

- `Kbd` ([ui/kbd.tsx](web/src/components/ui/kbd.tsx)): mono a 12 px,
  `rounded-sm`, filete `divider` sobre `muted`; el color lo
  hereda. Nada de `<kbd>` con clases a mano.

### Cards / Containers

- **Corner Style:** `rounded-xl` (14 px).
- **Background:** `card` opaco, borde `divider` (`SUPERFICIE_PANEL`).
- **Shadow Strategy:** ninguna (ver Elevation & Depth).
- **Primitivos:** [console/panel.tsx](web/src/components/console/panel.tsx):
  `Panel`, `PanelTitle`, `SectionTitle`, `Fact`, `PanelTabs`, `Segmented`,
  `EnlaceIr`. Lo que no puede ser un `Panel` (un `<section>`, un `<ul>`, un
  inspector fijo) usa `SUPERFICIE_PANEL`, más `TONO_PANEL.accent` si es la
  cabecera de un perfil; las rejillas de 1 px de `Fact` y `StatCell`, la
  constante `REJILLA_DATOS`.

### Inputs / Fields

- **Style:** borde `input`, fondo transparente, `rounded-md`, 36 px de alto.
- **Focus:** anillo de 1 px en `ring`.
- **Estructura:** [ui/field.tsx](web/src/components/ui/field.tsx): `Field` con
  la etiqueta encima, la ayuda debajo y el error debajo de la ayuda
  (`ETIQUETA_CAMPO`, `AYUDA_CAMPO`, `ERROR_CAMPO`).

### Navigation

- **Rail:** icono propio por espacio y, debajo, la palabra completa en
  castellano; 92 px de ancho sobre pino (D3). El activo es una pastilla de sol con
  el icono dentro; iconos a `h-5`.
- **Barra inferior (móvil):** el mismo pino y la misma pastilla de sol, con el
  rótulo corto debajo.
- **Pestañas:** las vistas de un espacio y las pestañas de una pantalla (`pestanas`
  de `SpaceShell`) llevan subrayado `primary` de 2 px
  (`claseVista`); las de dentro de un panel, caja en `accent` (`clasePestana`); las
  de una cabecera sobre el marco, un grupo cerrado con la activa en claro
  (`claseVistaMarco`).

### Dianas táctiles

Con puntero grueso, `diana-tactil` (`globals.css`) amplía a 44 × 44 px el área
que recibe el toque sin cambiar el dibujo: la llevan `Switch`, `EnlaceIr`, las
aspas de quitar, la casilla de la tarjeta de /detalle y la de «seleccionar
todas» de su barra de selección. No va en el primitivo
`Checkbox` (en una lista densa la diana de una fila tapa la de al lado), ni en
un control `absolute` o con `truncate`. Los botones `sm` miden 32 px en móvil.

### StatStrip

El KPI canónico: `StatCell`/`StatStrip`, cifra en Archivo a 26 px (20 en una celda
estrecha) con el rótulo en frase encima (D7). `destacado` marca la cifra que manda
en la tira, una como mucho; `sinMarco`, la tira que ya vive dentro de un panel. Un
importe largo baja de talla (hasta 16 px) antes que cortarse: nunca `truncate`.

### Abanico

Los días de la Agenda, en
[_components/abanico](web/src/app/(dashboard)/mi-pipeline/_components/abanico): una
tira por día y una siempre abierta. La cerrada lleva el día, y hasta tres marcas
con su rótulo en vertical; si la tira mide menos de 54 px, solo las marcas. Un día
sin nada es una lámina fina. La abierta lleva el número gigante y hasta tres fichas
enteras, con un solo botón sólido; el resto, en filas. Por debajo de 64 rem de
ancho, las mismas tiras van apiladas.

La forma de la marca dice qué es (círculo, oferta; anillo, sin decidir; cuadrado,
tarea o plazo; círculo con visto, presentada; flechas, contrato por renovar) y el
tamaño del círculo, su importe. Qué es va también en el nombre accesible; el
importe se lee en la ficha. Las tareas que cuelgan de una oferta salen en su ficha,
y como «+N» donde la ficha no se ve.

### Estados

- **Carga:** `Skeleton`/`PanelLoading` con la forma de lo que va a llegar
  (barrido `tf-shimmer`, quieto con reduced-motion). Los spinners quedan para
  acciones en curso dentro de un botón.
- **Vacío:** `PanelEmpty` con título y pista concretos («Ningún CPV con
  adjudicaciones en el ámbito actual. Amplía las fechas.»), no «Sin datos».
- **Error:** `PanelError` en línea con «Detalle técnico» plegado y Reintentar;
  un solo aviso por fallo (lo que se pinta en línea no lanza además un toast).
- **Avisos:** `Aviso` ([console/aviso.tsx](web/src/components/console/aviso.tsx))
  para las bandas info, warning, danger y success.

### Iconos

Solo lucide, a `h-3`, `h-3.5` o `h-4` (`h-5` solo en el rail y en la barra inferior
de móvil; el visto de un paso hecho, en el Resumen, mide lo que la cifra a la que
sustituye); un icono, un concepto ([lib/iconos.ts](web/src/lib/iconos.ts)). Sin
emojis ni Sparkles (D5).

## Do's and Don'ts

### Do:

- **Do** usa los tokens semánticos (`bg-card`, `text-muted-foreground`) y la
  escala `text-tf-*`.
- **Do** transiciona color, fondo y borde en los cambios de estado, a 150 ms por
  defecto y ≤ 200 ms en la UI operativa, con las curvas propias (`--ease-out`,
  `--ease-in-out`, `--ease-drawer`).
- **Do** mueve solo con `transform` y `opacity`, y respeta
  `prefers-reduced-motion` conservando los fundidos de opacidad y color. La
  excepción es lo que se despliega en su sitio (un acordeón, una tira del abanico).
- **Do** pinta las cifras, las barras de puntuación y las de progreso en su
  valor.

### Don't:

- **Don't** animes lo que se usa cien veces al día (teclado, navegación, cambio
  de pestaña) ni los datos que el usuario vino a leer. El ancho del río de
  Oportunidades es la excepción, escrita en
  [docs/frontend-motion.md](docs/frontend-motion.md); sus cifras cambian de golpe.
- **Don't** uses `translate` en hover, pulsos infinitos decorativos ni Framer
  Motion: los enter/exit son los primitivos CSS de `globals.css`.
- **Don't** pongas sombra a lo que vive en la página, ni cristal, grano, mallas
  de degradado o negro puro.
- **Don't** escribas `text-[Npx]` ni uses la paleta cruda de Tailwind.
- **Don't** pintes de aviso o de éxito una cifra a cero, ni un panel entero para
  decir que no hay nada: una línea basta.
- **Don't** uses medios pasos de espaciado por encima de 2 (`gap-2.5`,
  `space-y-3.5`): 2, 3, 4 o 6.
- **Don't** pongas rejilla discontinua, línea de eje ni marcas en un gráfico:
  el estilo de Recharts vive en `globals.css`.

## Skills de diseño: cuál usar y qué no aplica

Las skills viven en `.claude/skills/`; el inventario está en
[docs/skills-inventory.md](docs/skills-inventory.md). Son heurísticas
generales: donde chocan con una decisión registrada, manda la decisión. Hay una
por trabajo, y Claude puede cargarlas sin que se las nombren, salvo
`learn-taste`, que solo arranca si el dueño escribe `/learn-taste`.

`impeccable` es la principal: lee este fichero y [PRODUCT.md](PRODUCT.md) antes
de tocar nada. Cargarla sin comando deja fuera casi todo lo que sabe hacer; lo
que se pide decide el comando:

| Lo que se pide | Skill y comando |
|---|---|
| «Hay ruido», «sobra algo», una pantalla recargada | `impeccable distill` (quitar) o `quieter` (bajar el tono) |
| «No se ve bien y no sé por qué» | `impeccable critique`: nota por heurísticas y lista de arreglos |
| «Está sosa», «que llame más la atención» | `impeccable bolder`, `delight` o `overdrive`, en la superficie pública; en la consola, `layout`, `typeset` y `colorize` |
| «¿Cómo resuelven esto los mejores?», antes de diseñar una pieza | `ui-research`: referencias medidas y una sola recomendación |
| Varias versiones de una pieza para elegir | `impeccable generate` o `live` |
| Pantalla vacía o primer uso | `impeccable onboard` |
| Repaso antes de abrir el PR | `impeccable polish` |
| Rumbo visual nuevo para la portada | `frontend-design` para el rumbo, `impeccable shape` para el plan |
| Gráfico, KPI o mapa | `dataviz` (viene con Claude Code), con los colores de [lib/chart-colors.ts](web/src/lib/chart-colors.ts) |
| Añadir o cambiar una animación | `emil-design-eng`, `apple-design` y [docs/frontend-motion.md](docs/frontend-motion.md) |
| Revisar un diff con movimiento, o buscar dónde falta o sobra | `improve-animations` (`review`, `find`, `remove`) |
| Convertir las correcciones de diseño de la sesión en reglas | `/learn-taste`: propone y espera el visto bueno antes de escribir aquí |
| Accesibilidad | `accessibility` |
| Rendimiento de React/Next | `vercel-react-best-practices` (con TanStack Query, no SWR) |

**No se reinstalan**, porque contradicen este fichero, duplican una de arriba o su
autor las retiró: `design-taste-frontend` (en todas sus versiones), `gpt-taste`,
`minimalist-ui`, `redesign-existing-projects`, `high-end-visual-design`,
`stitch-design-taste`, `industrial-brutalist-ui`, `brandkit`, `image-to-code`,
`imagegen-frontend-web`, `imagegen-frontend-mobile`, `ui-ux-pro-max`,
`full-output-enforcement`, `pick-ui-library`, `animation-vocabulary`,
`review-animations` y `find-animation-opportunities` (estas dos son hoy usos de
`improve-animations`), `web-design-guidelines`, `vercel-composition-patterns` y
`seo` (los metadatos salen de la Metadata API de Next).

| Regla de la skill | En Outvey |
|---|---|
| Stagger en lo que entra a la vez (`emil-design-eng`) | **No aplica** en la consola: el stagger solo va en el hero de la portada |
| Desplegables hasta 250 ms, modales y cajones hasta 500 (`emil-design-eng`) | **No aplica**: 150 ms por defecto y ≤ 200 ms en la consola; `Sheet` y `Dialog`, 300 al entrar y 200 al salir |
| Muelles, Motion y gestos (`emil-design-eng`, `apple-design`) | **No aplica**: `docs/frontend-motion.md` los excluye |
| Desenfoque, máscaras y más allá de `transform`/`opacity` (`impeccable`) | **No aplica**: se mueve con `transform` y `opacity`; color, fondo y borde sí transicionan |
| Pasar a `/prototype` tras la investigación (`ui-research`) | **No está instalada**: las versiones para comparar salen de `impeccable generate` |
| Cristal y materiales translúcidos (`apple-design`) | **No aplica**: paneles opacos, D4 y los tokens de `globals.css` |
