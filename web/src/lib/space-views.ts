/**
 * Vistas de cada espacio y las rutas heredadas que absorben.
 *
 * Vive separado de `lib/console-spaces.ts` porque `next.config.ts` necesita
 * esta tabla para generar los redirects, y `console-spaces` arrastra iconos de
 * `lucide-react` — un import de React en la configuración de Next.
 *
 * Regla del proyecto: consolidar no elimina nada. Una ruta absorbida se
 * convierte en `?vista=` del espacio y su URL antigua redirige, para que
 * ningún enlace guardado se rompa.
 */

export interface SpaceView {
  /** Valor de `?vista=` dentro del espacio. */
  key: string;
  label: string;
  /** Ruta heredada del repo que esta vista absorbe. */
  from?: string;
}

/** slug del espacio → sus vistas, en orden de aparición. */
export const SPACE_VIEWS: Record<string, SpaceView[]> = {
  // 2027-01: tres preguntas —cuánto se compra, de qué y dónde— en vez de cinco cortes
  // del mismo año. Tiempo, CPV y Calendario siguen entrando por `VISTAS_FUSIONADAS`.
  mercado: [
    { key: "panorama", label: "Panorama" },
    { key: "tecnologias", label: "Tecnologías", from: "tecnologias" },
    { key: "territorio", label: "Territorio" },
  ],
  // 2026-10: Empresas deja de ser espacio. Identidad (maestro canónico, alias)
  // y rendimiento (cuota, rivales) eran dos espacios para la misma empresa, y la
  // ficha de uno enlazaba a la del otro. `empresas` absorbe `/empresas`; la cola
  // de coincidencias dudosas conserva su vista propia —con su contador en la
  // pestaña— para seguir siendo direccionable. Su `/empresas?vista=revision` lo
  // traduce `ESPACIOS_ABSORBIDOS`.
  competencia: [
    { key: "competidores", label: "Competidores", from: "competidores" },
    { key: "utes", label: "UTEs", from: "utes" },
    { key: "empresas", label: "Empresas", from: "empresas" },
    { key: "revision", label: "Revisión" },
  ],
  // Reestructura 2026-09-20: Oportunidades es el espacio de ejecución y reúne
  // las tres preguntas sobre las oportunidades propias. `tablero` es la
  // entrada (por fases, con arrastre); `cartera` (F4.3) es la continuación del
  // contrato ganado —fecha de fin, prórrogas y ventana de relicitación— y
  // `rendimiento` es el embudo de `GET /pursuits/metrics` (win rate, valor
  // ponderado, pérdidas por motivo). Las dos últimas venían de Mi Pipeline;
  // sus `?vista=` viejos (`cartera`, `embudo`) los reenvía aquella página.
  // Ninguna absorbe ruta heredada: siempre fueron vistas de un espacio.
  // 2026-12-31: las etiquetas dicen qué hay dentro, no cómo está pintado. Los
  // `key` se quedan: son la URL, los enlaces guardados y la serie de analítica.
  oportunidades: [
    { key: "tablero", label: "En juego" },
    { key: "cartera", label: "Contratos" },
    { key: "rendimiento", label: "Resultados" },
  ],
  // Una sola Agenda (2026-12-31): lo pendiente y los contratos del mercado que
  // vencen responden los dos a «qué viene», y con uno aquí y el otro en Mercado
  // había que mirar dos sitios que parecían decir lo mismo. El slug `mi-pipeline`
  // y la clave `agenda` se conservan para no romper URLs ni telemetría. `embudo`
  // y `cartera` los reenvía la página del espacio a Oportunidades.
  "mi-pipeline": [
    { key: "agenda", label: "Pendiente", from: "pipeline-alertas" },
    { key: "renovaciones", label: "Renovaciones", from: "renovaciones" },
  ],
  // 2026-12-31: un solo sitio para los órganos. Los que seguía el equipo estaban en
  // Cuentas y el reparto en Mercado, y quien entraba en Cuentas esperaba verlos todos.
  organos: [
    { key: "seguidos", label: "Seguidos", from: "cuentas" },
    { key: "todos", label: "Todos" },
    { key: "reparto", label: "Reparto del mercado" },
  ],
  // F4.2: Dirección nació para añadir al embudo los cortes que un owner
  // necesita (win rate por tecnología y órgano, ciclo, motivos de pérdida).
  // Tuvo una vista `embudo` que era sólo un `EmptyState` devolviendo a Mi
  // Pipeline; la reestructura 2026-09-20 la retiró —no tenía funcionalidad—
  // y el embudo vive en `Oportunidades → Resultados`.
  // Resultado dice si llegas al objetivo; Equipo, quién va pasado de horas en las
  // próximas semanas (el `key` sigue siendo `carga`: es la URL y la serie de
  // `espacio_abierto`); Detalle, las preguntas que piden mirar los números con
  // calma. La actividad era el mismo feed de Equipo → Actividad y solo vive allí
  // (`SUBRUTAS_MOVIDAS`).
  direccion: [
    { key: "resultado", label: "Resultado" },
    { key: "carga", label: "Equipo" },
    { key: "detalle", label: "Detalle" },
  ],
  // Desde 2026-12-31 es el único sitio de la persona: qué busca, de qué se la
  // avisa y su cuenta. Ajustes, que tenía lo segundo y lo tercero repartido en
  // cinco pestañas, dejó de ser espacio (`ESPACIOS_ABSORBIDOS`).
  "mi-perfil": [
    { key: "que-busco", label: "Qué busco" },
    { key: "avisos", label: "Avisos" },
    { key: "cuenta", label: "Mi cuenta", from: "ajustes" },
  ],
  // Reagrupación 2026-10: el orden es el del turno de guardia —¿falla algo?,
  // ¿corrió?, ¿llegó bien el dato?— y al final lo que no es vigilancia sino
  // trabajo (etiquetar) y gobierno (quién entra, qué está encendido).
  //
  // Los `key` no cambian aunque cambie la etiqueta: son la URL, el redirect de
  // la ruta heredada y la serie de `espacio_abierto`. `clientes` (quién usa el
  // producto y quién se ha parado) y `ejecuciones` (los pasos del cierre y la
  // cola de trabajo) nacieron como vistas y por eso no absorben ruta. `flags` y
  // `webhooks` dejaron de ser vistas: en producción eran una fila y ninguna.
  // Viven dentro de `administracion` y siguen entrando — `VISTAS_FUSIONADAS`.
  ops: [
    { key: "observabilidad", label: "Hoy", from: "observabilidad" },
    { key: "clientes", label: "Clientes" },
    { key: "ejecuciones", label: "Ejecuciones" },
    { key: "calidad", label: "Datos", from: "calidad-datos" },
    { key: "etiquetado", label: "Etiquetado", from: "active-learning" },
    { key: "administracion", label: "Accesos y claves", from: "administracion" },
  ],
};

/** Una vista que existió y hoy es una sección de otra del mismo espacio. */
export interface VistaFusionada {
  /** El `?vista=` que tuvo: sigue entrando, y es el destino de su redirect. */
  key: string;
  /** Ruta heredada que absorbía, si absorbía alguna. */
  from?: string;
  /** Vista del mismo espacio donde vive ahora. */
  en: string;
  /** `id` de su sección dentro de esa vista, para aterrizar en ella. */
  ancla?: string;
}

/**
 * slug del espacio → vistas que se fundieron en otra.
 *
 * Es la misma regla de siempre —consolidar no elimina nada— aplicada a una
 * vista en vez de a una ruta. El redirect de la ruta heredada conserva su
 * destino (`/feature-flags` → `/ops?vista=flags`) y es la **página del
 * espacio** la que resuelve ese `vista`: monta la vista `en` y se desplaza a
 * `ancla`. Se hace así, y no reapuntando el redirect a `?vista=administracion`,
 * por dos motivos: un marcador o un enlace pegado con el `?vista=` viejo no
 * pasan por ningún redirect, así que la página tiene que entenderlo igualmente;
 * y el destino nuevo no podría decir a qué sección ir.
 */
export const VISTAS_FUSIONADAS: Record<string, VistaFusionada[]> = {
  // Cada una entra por la vista que responde hoy a lo mismo (`docs/UX_AUDIT.md`).
  // `cpv` abre Tecnologías ya agrupada por código CPV.
  mercado: [
    { key: "tiempo", from: "tendencias", en: "panorama" },
    { key: "calendario", from: "calendario", en: "panorama" },
    { key: "cpv", from: "tendencias-cpv", en: "tecnologias" },
    { key: "geografia", from: "geografia", en: "territorio" },
    { key: "clusters", from: "clusters", en: "tecnologias" },
    { key: "proyectos", from: "proyectos-modulos", en: "tecnologias" },
  ],
  ops: [
    { key: "flags", from: "feature-flags", en: "administracion", ancla: "feature-flags" },
    { key: "webhooks", from: "webhooks", en: "administracion", ancla: "webhooks" },
  ],
  // Descargar los datos y borrar la cuenta, que fueron `/mi-cuenta`.
  "mi-perfil": [{ key: "privacidad", from: "mi-cuenta", en: "cuenta", ancla: "tus-datos" }],
  // Los nombres que tuvieron las dos vistas de la Agenda en Mi Pipeline.
  "mi-pipeline": [
    { key: "pipeline", en: "agenda" },
    { key: "horizonte", en: "renovaciones" },
  ],
};

/** Un espacio entero que pasó a ser vistas de otro. */
export interface EspacioAbsorbido {
  /** Slug del espacio retirado: su ruta sigue entrando. */
  slug: string;
  /** Espacio que lo absorbe. */
  en: string;
  /** Su `?vista=` de entonces → la vista donde vive hoy. */
  vistas: Record<string, string>;
}

/**
 * Espacios retirados por entero, con el destino de cada una de sus vistas.
 *
 * La ruta sin `?vista=` la cubre el `from` de una vista del espacio que lo
 * absorbe, como cualquier ruta heredada. Lo que no cubre es el `?vista=` viejo:
 * Next fusiona la query de la petición con la del destino y **gana la del
 * destino**, así que `/empresas?vista=revision` acabaría en
 * `/competencia?vista=empresas`. Un redirect por vista, condicionado a esa query
 * (`has`) y emitido antes que el genérico, lo lleva a la suya.
 */
export const ESPACIOS_ABSORBIDOS: readonly EspacioAbsorbido[] = [
  { slug: "empresas", en: "competencia", vistas: { maestro: "empresas", revision: "revision" } },
  { slug: "cuentas", en: "organos", vistas: { mercado: "todos" } },
  // Las demás de Ajustes son hoy secciones de «Mi cuenta», donde ya lleva su ruta.
  { slug: "ajustes", en: "mi-perfil", vistas: { notificaciones: "avisos", privacidad: "privacidad" } },
];

/**
 * Espacios cuya ruta propia ya existe. Se migran por lotes: mientras un espacio
 * no esté construido, sus rutas heredadas siguen siendo las buenas y **no** se
 * redirige — mandar `/tendencias` a un `/mercado` inexistente cambiaría una
 * pantalla viva por un 404.
 */
export const BUILT_SPACE_ROUTES: readonly string[] = [
  "resumen",
  "radar",
  "detalle",
  "oportunidades",
  "mercado",
  "competencia",
  "investigador",
  "mi-pipeline",
  "mi-watchlist",
  "mi-perfil",
  "organos",
  "direccion",
  "equipo",
  "ops",
];

/** Condición de un redirect sobre la query de la petición (el `has` de Next). */
export interface CondicionQuery {
  type: "query";
  key: string;
  /** Ausente: con cualquier valor. */
  value?: string;
}

export interface LegacyRedirect {
  source: string;
  destination: string;
  /** Solo si la petición trae esta query. Ausente: siempre. */
  has?: CondicionQuery[];
}

/**
 * Vistas que cambiaron de espacio, con su `?vista=` de entonces.
 *
 * La ruta heredada la cubre el `from` de la vista en su sitio nuevo; esto cubre
 * los enlaces que ya apuntaban al espacio anterior (avisos y correos enviados,
 * marcadores). Next arrastra el resto de la query y, en `vista`, gana la del
 * destino.
 */
export const VISTAS_MUDADAS: readonly LegacyRedirect[] = [
  {
    source: "/mercado",
    has: [{ type: "query", key: "vista", value: "renovaciones" }],
    destination: "/mi-pipeline?vista=renovaciones",
  },
];

/**
 * Subrutas que cambiaron de sitio y conservan su parámetro.
 *
 * No son vistas de un espacio —no caben en `SPACE_VIEWS` ni en
 * `legacyRedirects()`—: son páginas con identidad propia que pasaron a colgar
 * de otro espacio. `next.config.ts` las emite junto a aquéllos, también como
 * 308, y Next arrastra la query entrante igual que en las vistas.
 *
 * - `/competidores/empresa/[empresaId]` → `/competencia/empresa/[empresaId]`
 *   (2026-09-24): la ficha de empresa pasa a vivir en el espacio que el rail
 *   marca; `/competidores` era un slug heredado que no era espacio de nadie.
 *   No choca con el redirect de `/competidores`, que es de path exacto.
 * - `/direccion?vista=actividad` → `/equipo?tab=actividad` (2026-12-31): era el
 *   mismo feed en dos sitios.
 * - `/cuentas/[id]` y `/mercado?vista=organos` → `/organos` (2026-12-31). Con
 *   `organo_q`, que Next arrastra, se abre la ficha: la página lo lee como el nombre.
 *   Esa regla va delante de la genérica porque gana la primera que casa.
 */
export const SUBRUTAS_MOVIDAS: readonly LegacyRedirect[] = [
  {
    source: "/competidores/empresa/:empresaId",
    destination: "/competencia/empresa/:empresaId",
  },
  {
    source: "/direccion",
    has: [{ type: "query", key: "vista", value: "actividad" }],
    destination: "/equipo?tab=actividad",
  },
  { source: "/cuentas/:id", destination: "/organos/ficha?cuenta=:id" },
  {
    source: "/mercado",
    has: [
      { type: "query", key: "vista", value: "organos" },
      { type: "query", key: "organo_q" },
    ],
    destination: "/organos/ficha",
  },
  {
    source: "/mercado",
    has: [{ type: "query", key: "vista", value: "organos" }],
    destination: "/organos?vista=todos",
  },
];

/**
 * Redirects de ruta heredada → vista del espacio, sólo para los espacios ya
 * construidos. Next.js arrastra la query entrante, así que un enlace con
 * filtros (`/tendencias?ccaa=Madrid`) llega al espacio con su ámbito intacto.
 */
export function legacyRedirects(): LegacyRedirect[] {
  return Object.entries(SPACE_VIEWS)
    .filter(([slug]) => BUILT_SPACE_ROUTES.includes(slug))
    .flatMap(([slug, views]) =>
      // Las fusionadas van con las vivas: para un redirect son lo mismo, una
      // ruta heredada que lleva a un `?vista=` que la página sabe resolver.
      [...views, ...(VISTAS_FUSIONADAS[slug] ?? [])]
        .filter((view) => Boolean(view.from))
        .map((view) => ({
          source: `/${view.from}`,
          destination: `/${slug}?vista=${view.key}`,
        })),
    );
}

/**
 * Redirects de los `?vista=` de un espacio absorbido (`ESPACIOS_ABSORBIDOS`).
 *
 * `next.config.ts` los emite **antes** que `legacyRedirects()`: Next aplica el
 * primero que casa, y el genérico de la misma ruta casaría también.
 */
export function redirectsDeEspaciosAbsorbidos(): LegacyRedirect[] {
  return ESPACIOS_ABSORBIDOS.filter((absorbido) => BUILT_SPACE_ROUTES.includes(absorbido.en)).flatMap((absorbido) =>
    Object.entries(absorbido.vistas).map(([vieja, nueva]) => ({
      source: `/${absorbido.slug}`,
      has: [{ type: "query" as const, key: "vista", value: vieja }],
      destination: `/${absorbido.en}?vista=${nueva}`,
    })),
  );
}
