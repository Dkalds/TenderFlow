/**
 * Registro de claves de React Query: los invariantes que hacen que la caché
 * sirva el dato correcto.
 *
 * `lib/query-keys.ts` nació de dos incidentes reales que su propia cabecera
 * documenta, y los dos son invisibles para el compilador —una `queryKey` es un
 * array de literales, así que TypeScript no compara nada entre ficheros:
 *
 *  1. **Dos `queryFn` bajo la misma clave.** `["ask-models"]` estaba declarada
 *     en `hooks/use-ask.ts` y otra vez en `investigador/page.tsx` con un
 *     `fetch` crudo. React Query cachea por clave, no por función: ganaba la
 *     que montara primero y el selector de modelos mostraba una cosa u otra
 *     según el orden de navegación.
 *  2. **Dos claves para el mismo dato.** `/analytics/quality` se pedía con
 *     cuatro claves distintas: cuatro entradas de caché y cuatro peticiones
 *     para una respuesta idéntica.
 *
 * Estos tests no comprueban strings: montan un `QueryClient` de verdad y
 * preguntan a su caché, porque lo que importa no es cómo se escribe la clave
 * sino a qué alcanza `invalidateQueries` — que es *prefix matching* sobre el
 * array, no comparación de textos.
 */
import { describe, expect, it } from "vitest";
import { QueryClient } from "@tanstack/react-query";
import * as registro from "@/lib/query-keys";
import {
  adminKeys,
  analyticsKeys,
  askKeys,
  authKeys,
  avisosKeys,
  bibliotecaKeys,
  calendarioKeys,
  comparacionKeys,
  competitiveKeys,
  cuentaKeys,
  documentosKeys,
  empresasKeys,
  gobiernoOrgKeys,
  etiquetaKeys,
  featureFlagKeys,
  eventosKeys,
  feedbackKeys,
  fichaKeys,
  followKeys,
  guionKeys,
  investigadorKeys,
  licitacionKeys,
  licitacionesKeys,
  metaKeys,
  organizationKeys,
  paginaKeys,
  perfilKeys,
  prediccionKeys,
  pursuitCommentKeys,
  pursuitKeys,
  radarKeys,
  renovacionesKeys,
  reportScheduleKeys,
  resolucionesKeys,
  simuladorKeys,
  searchKeys,
  tecnologiasKeys,
  watchlistKeys,
  webhookKeys,
} from "@/lib/query-keys";

type Clave = readonly unknown[];

interface Miembro {
  /** Nombre cualificado, tal y como se escribe en el sitio de uso. */
  readonly nombre: string;
  readonly clave: Clave;
}

interface Fabrica {
  readonly nombre: string;
  /** La raíz `all`, cuando la fábrica la declara. */
  readonly raiz?: Clave;
  readonly miembros: readonly Miembro[];
}

/**
 * El registro entero, materializado.
 *
 * Las fábricas parametrizadas se invocan con un argumento de muestra: una
 * clave sin materializar no se puede comparar con nada, y además así cada
 * fábrica se ejecuta al menos una vez (una que reventara con su propio
 * argumento no llegaría a producción sin que esto se entere).
 */
const FABRICAS: readonly Fabrica[] = [
  {
    nombre: "authKeys",
    raiz: authKeys.all,
    miembros: [{ nombre: "authKeys.me", clave: authKeys.me }],
  },
  {
    nombre: "metaKeys",
    raiz: metaKeys.all,
    miembros: [
      { nombre: "metaKeys.filters", clave: metaKeys.filters },
      { nombre: "metaKeys.lastExtraction", clave: metaKeys.lastExtraction },
    ],
  },
  {
    nombre: "licitacionKeys",
    raiz: licitacionKeys.all,
    miembros: [
      { nombre: "licitacionKeys.detail", clave: licitacionKeys.detail("ES-1") },
      { nombre: "licitacionKeys.similares", clave: licitacionKeys.similares("ES-1", 5) },
      { nombre: "licitacionKeys.checklist", clave: licitacionKeys.checklist("ES-1") },
      { nombre: "licitacionKeys.historialPropio", clave: licitacionKeys.historialPropio("ES-1") },
      { nombre: "licitacionKeys.marco", clave: licitacionKeys.marco("ES-1") },
    ],
  },
  {
    nombre: "licitacionesKeys",
    raiz: licitacionesKeys.all,
    miembros: [
      { nombre: "licitacionesKeys.list", clave: licitacionesKeys.list({ q: "obras" }) },
      { nombre: "licitacionesKeys.colaCierre", clave: licitacionesKeys.colaCierre({ solo_abiertas: "true" }) },
    ],
  },
  {
    nombre: "bibliotecaKeys",
    raiz: bibliotecaKeys.all,
    miembros: [{ nombre: "bibliotecaKeys.lista", clave: bibliotecaKeys.lista(1) }],
  },
  {
    nombre: "documentosKeys",
    raiz: documentosKeys.all,
    miembros: [
      { nombre: "documentosKeys.byLicitacion", clave: documentosKeys.byLicitacion("ES-1") },
      { nombre: "documentosKeys.cambios", clave: documentosKeys.cambios("ES-1") },
    ],
  },
  {
    nombre: "eventosKeys",
    raiz: eventosKeys.all,
    miembros: [{ nombre: "eventosKeys.byLicitacion", clave: eventosKeys.byLicitacion("ES-1") }],
  },
  {
    nombre: "resolucionesKeys",
    raiz: resolucionesKeys.all,
    miembros: [{ nombre: "resolucionesKeys.byLicitacion", clave: resolucionesKeys.byLicitacion("ES-1") }],
  },
  {
    nombre: "tecnologiasKeys",
    raiz: tecnologiasKeys.all,
    miembros: [{ nombre: "tecnologiasKeys.byLicitacion", clave: tecnologiasKeys.byLicitacion("ES-1") }],
  },
  {
    nombre: "prediccionKeys",
    miembros: [
      { nombre: "prediccionKeys.baja", clave: prediccionKeys.baja("ES-1") },
      { nombre: "prediccionKeys.calibracion", clave: prediccionKeys.calibracion },
      { nombre: "prediccionKeys.escenarios", clave: prediccionKeys.escenarios("ES-1") },
    ],
  },
  {
    nombre: "fichaKeys",
    raiz: fichaKeys.all,
    miembros: [
      { nombre: "fichaKeys.detail", clave: fichaKeys.detail("ES-1") },
      { nombre: "fichaKeys.estado", clave: fichaKeys.estado("ES-1") },
    ],
  },
  {
    nombre: "analyticsKeys",
    raiz: analyticsKeys.all,
    miembros: [
      { nombre: "analyticsKeys.quality", clave: analyticsKeys.quality },
      { nombre: "analyticsKeys.sourceFreshness", clave: analyticsKeys.sourceFreshness },
      { nombre: "analyticsKeys.overview", clave: analyticsKeys.overview({ desde: "2026-01-01" }) },
      { nombre: "analyticsKeys.scoringBatch", clave: analyticsKeys.scoringBatch(1, ["ES-1"]) },
      { nombre: "analyticsKeys.desdeUltimaVisita", clave: analyticsKeys.desdeUltimaVisita(21) },
      { nombre: "analyticsKeys.desdeUltimaVisitaTodas", clave: analyticsKeys.desdeUltimaVisitaTodas },
      { nombre: "analyticsKeys.novedades", clave: analyticsKeys.novedades },
    ],
  },
  {
    nombre: "radarKeys",
    raiz: radarKeys.all,
    miembros: [
      { nombre: "radarKeys.scoring", clave: radarKeys.scoring },
      { nombre: "radarKeys.scopedScoring", clave: radarKeys.scopedScoring(1, "SAP") },
      { nombre: "radarKeys.porIds", clave: radarKeys.porIds("dismissed-tenders", 1, ["ES-1"]) },
      { nombre: "radarKeys.dismissals", clave: radarKeys.dismissals },
      { nombre: "radarKeys.descartes", clave: radarKeys.descartes(1) },
      { nombre: "radarKeys.proximas", clave: radarKeys.proximas(5) },
    ],
  },
  {
    nombre: "askKeys",
    miembros: [{ nombre: "askKeys.models", clave: askKeys.models }],
  },
  {
    nombre: "investigadorKeys",
    raiz: investigadorKeys.all,
    miembros: [
      { nombre: "investigadorKeys.busqueda", clave: investigadorKeys.busqueda({ q: "sap", top_k: 10 }) },
      { nombre: "investigadorKeys.preguntasActivas", clave: investigadorKeys.preguntasActivas },
      { nombre: "investigadorKeys.pregunta", clave: investigadorKeys.pregunta({ frase: "SAP en defensa" }) },
      { nombre: "investigadorKeys.historial", clave: investigadorKeys.historial },
    ],
  },
  {
    nombre: "watchlistKeys",
    miembros: [
      { nombre: "watchlistKeys.items", clave: watchlistKeys.items },
      { nombre: "watchlistKeys.rules", clave: watchlistKeys.rules },
      { nombre: "watchlistKeys.reglasDe", clave: watchlistKeys.reglasDe(1) },
      { nombre: "watchlistKeys.combinados", clave: watchlistKeys.combinados },
      { nombre: "watchlistKeys.combined", clave: watchlistKeys.combined(1, "1,2") },
      { nombre: "watchlistKeys.empresas", clave: watchlistKeys.empresas },
    ],
  },
  {
    nombre: "followKeys",
    raiz: followKeys.all,
    miembros: [{ nombre: "followKeys.lista", clave: followKeys.lista("cpv", "seguir") }],
  },
  {
    nombre: "avisosKeys",
    raiz: avisosKeys.all,
    miembros: [
      { nombre: "avisosKeys.alertas", clave: avisosKeys.alertas },
      { nombre: "avisosKeys.pagina", clave: avisosKeys.pagina(7, "todas", 8, 0) },
    ],
  },
  {
    nombre: "empresasKeys",
    raiz: empresasKeys.all,
    miembros: [
      { nombre: "empresasKeys.list", clave: empresasKeys.list("acme") },
      { nombre: "empresasKeys.stats", clave: empresasKeys.stats },
      { nombre: "empresasKeys.reviews", clave: empresasKeys.reviews },
      { nombre: "empresasKeys.detail", clave: empresasKeys.detail(7) },
      { nombre: "empresasKeys.perfil", clave: empresasKeys.perfil(7) },
    ],
  },
  {
    nombre: "competitiveKeys",
    raiz: competitiveKeys.all,
    miembros: [
      {
        nombre: "competitiveKeys.companyProfile",
        clave: competitiveKeys.companyProfile(7, "organization_id=1"),
      },
      {
        nombre: "competitiveKeys.companyAwards",
        clave: competitiveKeys.companyAwards(7, "limit=20"),
      },
      { nombre: "competitiveKeys.contraMi", clave: competitiveKeys.contraMi("42", 21, 24) },
      { nombre: "competitiveKeys.partners", clave: competitiveKeys.partners("72", "Madrid", 5) },
      {
        nombre: "competitiveKeys.competenciaEsperada",
        clave: competitiveKeys.competenciaEsperada("ES-1", 21),
      },
      {
        nombre: "competitiveKeys.watchlistMovimientos",
        clave: competitiveKeys.watchlistMovimientos(30),
      },
      { nombre: "competitiveKeys.hhi", clave: competitiveKeys.hhi("cpv", 5) },
      { nombre: "competitiveKeys.cuota", clave: competitiveKeys.cuota({ cpv: "72" }) },
      { nombre: "competitiveKeys.bajas", clave: competitiveKeys.bajas({ group_by: "organo" }) },
      {
        nombre: "competitiveKeys.bajaReferencia",
        clave: competitiveKeys.bajaReferencia({ cpv: "72" }),
      },
    ],
  },
  {
    nombre: "searchKeys",
    raiz: searchKeys.all,
    miembros: [{ nombre: "searchKeys.global", clave: searchKeys.global("indra", 21) }],
  },
  {
    nombre: "pursuitKeys",
    raiz: pursuitKeys.all,
    miembros: [
      { nombre: "pursuitKeys.lists", clave: pursuitKeys.lists },
      { nombre: "pursuitKeys.list", clave: pursuitKeys.list({ estado: "abierto" }) },
      { nombre: "pursuitKeys.detail", clave: pursuitKeys.detail("7") },
      { nombre: "pursuitKeys.metrics", clave: pursuitKeys.metrics },
      { nombre: "pursuitKeys.metricsPeriodo", clave: pursuitKeys.metricsPeriodo(21, "2026-01-01", null) },
      { nombre: "pursuitKeys.agenda", clave: pursuitKeys.agenda },
      { nombre: "pursuitKeys.checklistTodos", clave: pursuitKeys.checklistTodos },
      { nombre: "pursuitKeys.checklist", clave: pursuitKeys.checklist(7) },
      { nombre: "pursuitKeys.tasks", clave: pursuitKeys.tasks(7) },
      { nombre: "pursuitKeys.enlacesCompartidos", clave: pursuitKeys.enlacesCompartidos(7) },
      { nombre: "pursuitKeys.adjuntos", clave: pursuitKeys.adjuntos(7) },
      { nombre: "pursuitKeys.adjuntosPolitica", clave: pursuitKeys.adjuntosPolitica },
      { nombre: "pursuitKeys.costes", clave: pursuitKeys.costes(7) },
      { nombre: "pursuitKeys.documentosKit", clave: pursuitKeys.documentosKit(7) },
      { nombre: "pursuitKeys.weightsProposal", clave: pursuitKeys.weightsProposal },
      { nombre: "pursuitKeys.controlOferta", clave: pursuitKeys.controlOferta(7, 21) },
      { nombre: "pursuitKeys.direccionTodos", clave: pursuitKeys.direccionTodos },
      { nombre: "pursuitKeys.direccion", clave: pursuitKeys.direccion(21) },
      { nombre: "pursuitKeys.direccionCargaTodas", clave: pursuitKeys.direccionCargaTodas },
      { nombre: "pursuitKeys.direccionCarga", clave: pursuitKeys.direccionCarga(21) },
      { nombre: "pursuitKeys.licitacionesTodas", clave: pursuitKeys.licitacionesTodas },
      { nombre: "pursuitKeys.licitaciones", clave: pursuitKeys.licitaciones(21) },
      { nombre: "pursuitKeys.actividadTodas", clave: pursuitKeys.actividadTodas },
      { nombre: "pursuitKeys.actividad", clave: pursuitKeys.actividad(21, null) },
      { nombre: "pursuitKeys.miBajaTodas", clave: pursuitKeys.miBajaTodas },
      { nombre: "pursuitKeys.miBaja", clave: pursuitKeys.miBaja(21) },
      { nombre: "pursuitKeys.kitTodos", clave: pursuitKeys.kitTodos },
      { nombre: "pursuitKeys.kits", clave: pursuitKeys.kits(7) },
      { nombre: "pursuitKeys.kit", clave: pursuitKeys.kit(7, 21) },
      { nombre: "pursuitKeys.preguntasTodas", clave: pursuitKeys.preguntasTodas },
      { nombre: "pursuitKeys.preguntas", clave: pursuitKeys.preguntas(7, 21) },
      { nombre: "pursuitKeys.goNoGoTodas", clave: pursuitKeys.goNoGoTodas },
      { nombre: "pursuitKeys.goNoGo", clave: pursuitKeys.goNoGo(7) },
      { nombre: "pursuitKeys.carteraTodas", clave: pursuitKeys.carteraTodas },
      { nombre: "pursuitKeys.cartera", clave: pursuitKeys.cartera(21) },
      { nombre: "pursuitKeys.carteraResumen", clave: pursuitKeys.carteraResumen(21) },
      { nombre: "pursuitKeys.carteraEventos", clave: pursuitKeys.carteraEventos(7, 21) },
      { nombre: "pursuitKeys.carteraObligaciones", clave: pursuitKeys.carteraObligaciones(7, 21) },
    ],
  },
  {
    nombre: "cuentaKeys",
    raiz: cuentaKeys.all,
    miembros: [
      { nombre: "cuentaKeys.lista", clave: cuentaKeys.lista(21) },
      { nombre: "cuentaKeys.resumen", clave: cuentaKeys.resumen(21) },
      { nombre: "cuentaKeys.ficha", clave: cuentaKeys.ficha(21, 7) },
      { nombre: "cuentaKeys.deOrgano", clave: cuentaKeys.deOrgano(21, "Ayuntamiento de Soria") },
      { nombre: "cuentaKeys.buscarOrganos", clave: cuentaKeys.buscarOrganos(21, "soria") },
    ],
  },
  {
    nombre: "etiquetaKeys",
    raiz: etiquetaKeys.all,
    miembros: [
      { nombre: "etiquetaKeys.lista", clave: etiquetaKeys.lista(21) },
      {
        nombre: "etiquetaKeys.porObjeto",
        clave: etiquetaKeys.porObjeto(21, "oportunidad", ["7"]),
      },
    ],
  },
  {
    nombre: "pursuitCommentKeys",
    raiz: pursuitCommentKeys.all,
    miembros: [{ nombre: "pursuitCommentKeys.thread", clave: pursuitCommentKeys.thread(7) }],
  },
  {
    nombre: "organizationKeys",
    raiz: organizationKeys.all,
    miembros: [
      { nombre: "organizationKeys.members", clave: organizationKeys.members(1) },
      { nombre: "organizationKeys.settings", clave: organizationKeys.settings(1) },
      { nombre: "organizationKeys.plantillaTareas", clave: organizationKeys.plantillaTareas(1) },
      { nombre: "organizationKeys.nifs", clave: organizationKeys.nifs(1) },
      { nombre: "organizationKeys.capabilities", clave: organizationKeys.capabilities(1) },
    ],
  },
  {
    nombre: "perfilKeys",
    miembros: [
      { nombre: "perfilKeys.me", clave: perfilKeys.me },
      { nombre: "perfilKeys.preview", clave: perfilKeys.preview(21, "{}") },
    ],
  },
  {
    nombre: "calendarioKeys",
    miembros: [{ nombre: "calendarioKeys.enlace", clave: calendarioKeys.enlace }],
  },
  {
    nombre: "feedbackKeys",
    raiz: feedbackKeys.all,
    miembros: [
      { nombre: "feedbackKeys.stats", clave: feedbackKeys.stats },
      { nombre: "feedbackKeys.modelInfo", clave: feedbackKeys.modelInfo },
      { nombre: "feedbackKeys.queue", clave: feedbackKeys.queue("uncertainty") },
      { nombre: "feedbackKeys.taxonomia", clave: feedbackKeys.taxonomia },
    ],
  },
  {
    nombre: "webhookKeys",
    raiz: webhookKeys.all,
    miembros: [
      { nombre: "webhookKeys.eventTypes", clave: webhookKeys.eventTypes },
      { nombre: "webhookKeys.deliveries", clave: webhookKeys.deliveries(3) },
    ],
  },
  {
    nombre: "adminKeys",
    miembros: [
      { nombre: "adminKeys.users", clave: adminKeys.users },
      { nombre: "adminKeys.health", clave: adminKeys.health },
      { nombre: "adminKeys.accessGrants", clave: adminKeys.accessGrants },
      { nombre: "adminKeys.apiKeys", clave: adminKeys.apiKeys },
      { nombre: "adminKeys.clientErrors", clave: adminKeys.clientErrors },
      { nombre: "adminKeys.cspViolations", clave: adminKeys.cspViolations },
      { nombre: "adminKeys.ejecuciones", clave: adminKeys.ejecuciones },
      { nombre: "adminKeys.auditoria", clave: adminKeys.auditoria },
      { nombre: "adminKeys.votosAsistente", clave: adminKeys.votosAsistente(30) },
      { nombre: "adminKeys.diccionario", clave: adminKeys.diccionario },
    ],
  },
  {
    nombre: "featureFlagKeys",
    raiz: featureFlagKeys.all,
    miembros: [{ nombre: "featureFlagKeys.list", clave: featureFlagKeys.list }],
  },
  {
    nombre: "adminKeys.dlq",
    raiz: adminKeys.dlq.all,
    miembros: [{ nombre: "adminKeys.dlq.estado", clave: adminKeys.dlq.estado("abiertas") }],
  },
  {
    nombre: "adminKeys.revision",
    raiz: adminKeys.revision.all,
    miembros: [
      { nombre: "adminKeys.revision.duplicados", clave: adminKeys.revision.duplicados },
      { nombre: "adminKeys.revision.organos", clave: adminKeys.revision.organos },
      { nombre: "adminKeys.revision.verdad", clave: adminKeys.revision.verdad },
      { nombre: "adminKeys.revision.reportes", clave: adminKeys.revision.reportes },
    ],
  },
  {
    // Sub-fábrica anidada: `adminKeys.solicitudes` tiene su propio `all`, y es
    // el que usa `solicitudes-acceso-card.tsx` al aprobar una solicitud.
    nombre: "adminKeys.solicitudes",
    raiz: adminKeys.solicitudes.all,
    miembros: [
      {
        nombre: "adminKeys.solicitudes.vista",
        clave: adminKeys.solicitudes.vista("pendiente"),
      },
    ],
  },
  {
    nombre: "simuladorKeys",
    raiz: simuladorKeys.all,
    miembros: [{ nombre: "simuladorKeys.detail", clave: simuladorKeys.detail("LIC-1", [0.12], 0.18) }],
  },
  {
    nombre: "paginaKeys",
    raiz: paginaKeys.all,
    miembros: [{ nombre: "paginaKeys.detail", clave: paginaKeys.detail("LIC-1", 7, 3, 10, 20) }],
  },
  {
    nombre: "guionKeys",
    raiz: guionKeys.all,
    miembros: [{ nombre: "guionKeys.detail", clave: guionKeys.detail("LIC-1") }],
  },
  {
    nombre: "comparacionKeys",
    raiz: comparacionKeys.all,
    miembros: [{ nombre: "comparacionKeys.fichas", clave: comparacionKeys.fichas(["A", "B"]) }],
  },
  {
    nombre: "renovacionesKeys",
    miembros: [
      { nombre: "renovacionesKeys.lista", clave: renovacionesKeys.lista(6, { tecnologia: "SAP" }) },
      { nombre: "renovacionesKeys.resumen", clave: renovacionesKeys.resumen(6, { tecnologia: "SAP" }) },
    ],
  },
  {
    nombre: "gobiernoOrgKeys",
    raiz: gobiernoOrgKeys.all,
    miembros: [
      { nombre: "gobiernoOrgKeys.pesosGoNoGo", clave: gobiernoOrgKeys.pesosGoNoGo(21) },
      {
        nombre: "gobiernoOrgKeys.auditoria",
        clave: gobiernoOrgKeys.auditoria(21, "2026-10-01", null),
      },
    ],
  },
  {
    nombre: "reportScheduleKeys",
    raiz: reportScheduleKeys.all,
    miembros: [{ nombre: "reportScheduleKeys.detail", clave: reportScheduleKeys.detail(21) }],
  },
];

/** Todas las claves del registro, con su nombre cualificado. */
const TODAS: readonly Miembro[] = FABRICAS.flatMap((fabrica) => [
  ...(fabrica.raiz ? [{ nombre: `${fabrica.nombre}.all`, clave: fabrica.raiz }] : []),
  ...fabrica.miembros,
]);

/** ¿Es `posiblePrefijo` un prefijo de `clave`? Es lo que hace React Query. */
function esPrefijo(posiblePrefijo: Clave, clave: Clave): boolean {
  if (posiblePrefijo.length > clave.length) return false;
  return posiblePrefijo.every((segmento, indice) => JSON.stringify(segmento) === JSON.stringify(clave[indice]));
}

/** Una caché real con una entrada por clave, para preguntarle a React Query. */
function cacheCon(claves: readonly Clave[]): QueryClient {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  for (const clave of claves) client.setQueryData(clave, null);
  return client;
}

/** Lo que declara el módulo, con su nombre cualificado y bajando a las sub-fábricas (`adminKeys.dlq`). */
function miembrosDe(fabrica: object, prefijo = ""): [nombre: string, valor: unknown][] {
  return Object.entries(fabrica).flatMap(([nombre, valor]) =>
    typeof valor === "object" && !Array.isArray(valor)
      ? miembrosDe(valor, `${prefijo}${nombre}.`)
      : [[`${prefijo}${nombre}`, valor]],
  );
}

describe("el registro está completo", () => {
  it("cubre todas las claves del módulo", () => {
    // Sin esto, una clave nueva se escaparía de todos los tests de abajo
    // simplemente por no aparecer en la tabla. La comparación es contra lo que
    // exporta el módulo, así que añadir una obliga a declararla aquí.
    const exportadas = miembrosDe(registro).map(([nombre]) => nombre);

    expect(TODAS.map((miembro) => miembro.nombre).sort()).toEqual(exportadas.sort());
  });
});

describe("una clave, un recurso", () => {
  it("no hay dos entradas del registro que produzcan la misma clave", () => {
    // El incidente de `["ask-models"]`: dos declaraciones de la misma clave con
    // dos `queryFn` distintas. React Query cachea por clave, así que la segunda
    // no crea una entrada nueva — se cuela en la de la primera.
    const porClave = new Map<string, string[]>();
    for (const { nombre, clave } of TODAS) {
      const hash = JSON.stringify(clave);
      porClave.set(hash, [...(porClave.get(hash) ?? []), nombre]);
    }

    const duplicadas = [...porClave.entries()]
      .filter(([, nombres]) => nombres.length > 1)
      .map(([hash, nombres]) => `${hash} ← ${nombres.join(" y ")}`);

    expect(duplicadas).toEqual([]);
  });

  it("ninguna clave es prefijo de la de otro recurso", () => {
    // Un prefijo compartido entre recursos distintos es la colisión silenciosa:
    // `invalidateQueries` del recurso A tiraría la caché del recurso B, y
    // `findAll` del A devolvería entradas del B. Dentro de una misma fábrica el
    // prefijo sí es deliberado (es lo que hace útil a `all`), así que sólo se
    // comprueba entre fábricas.
    const cruces: string[] = [];
    for (const fabricaA of FABRICAS) {
      for (const fabricaB of FABRICAS) {
        if (fabricaA.nombre === fabricaB.nombre) continue;
        // `adminKeys.solicitudes` vive *dentro* de `adminKeys`: no son dos
        // recursos, es el mismo con una sub-fábrica.
        if (fabricaA.nombre.startsWith(`${fabricaB.nombre}.`) || fabricaB.nombre.startsWith(`${fabricaA.nombre}.`)) {
          continue;
        }
        const clavesA = [...(fabricaA.raiz ? [fabricaA.raiz] : []), ...fabricaA.miembros.map((m) => m.clave)];
        const clavesB = [...(fabricaB.raiz ? [fabricaB.raiz] : []), ...fabricaB.miembros.map((m) => m.clave)];
        for (const claveA of clavesA) {
          for (const claveB of clavesB) {
            if (esPrefijo(claveA, claveB)) {
              cruces.push(
                `${fabricaA.nombre}:${JSON.stringify(claveA)} ⊑ ${fabricaB.nombre}:${JSON.stringify(claveB)}`,
              );
            }
          }
        }
      }
    }

    expect(cruces).toEqual([]);
  });

  it("cada fábrica ocupa un primer segmento propio", () => {
    // El prefijo sólo puede cruzarse si dos fábricas comparten primer segmento.
    // Comprobarlo aparte hace que el fallo sea legible: el test de arriba diría
    // «hay una colisión», este dice cuál es el segmento en disputa.
    const dueño = new Map<string, string>();
    const conflictos: string[] = [];
    for (const fabrica of FABRICAS) {
      // La sub-fábrica anidada comparte espacio de nombres con su contenedora.
      const contenedora = fabrica.nombre.split(".")[0];
      const claves = [...(fabrica.raiz ? [fabrica.raiz] : []), ...fabrica.miembros.map((m) => m.clave)];
      for (const clave of claves) {
        const segmento = String(clave[0]);
        const previo = dueño.get(segmento);
        if (previo && previo !== contenedora) {
          conflictos.push(`"${segmento}" lo usan ${previo} y ${contenedora}`);
        }
        dueño.set(segmento, contenedora);
      }
    }

    expect(conflictos).toEqual([]);
  });
});

describe("las fábricas parametrizadas", () => {
  /**
   * Cada entrada invoca la fábrica dos veces con el mismo argumento y una
   * tercera con otro distinto. Comprueba las dos mitades del contrato:
   * estabilidad (misma entrada ⇒ misma clave, o cada render sería un fallo de
   * caché) y discriminación (entradas distintas ⇒ claves distintas, o un
   * recurso serviría los datos de otro).
   */
  const PARAMETRIZADAS: ReadonlyArray<{
    readonly nombre: string;
    readonly conA: () => Clave;
    readonly conB: () => Clave;
  }> = [
    {
      nombre: "licitacionKeys.detail",
      conA: () => licitacionKeys.detail("ES-1"),
      conB: () => licitacionKeys.detail("ES-2"),
    },
    {
      nombre: "licitacionesKeys.list",
      conA: () => licitacionesKeys.list({ q: "obras" }),
      conB: () => licitacionesKeys.list({ q: "software" }),
    },
    // La organización y la página discriminan: el distintivo de un equipo no es el de otro.
    {
      nombre: "avisosKeys.pagina",
      conA: () => avisosKeys.pagina(7, "todas", 8, 0),
      conB: () => avisosKeys.pagina(8, "todas", 8, 0),
    },
    {
      nombre: "licitacionesKeys.colaCierre",
      conA: () => licitacionesKeys.colaCierre({ ccaa: "Madrid" }),
      conB: () => licitacionesKeys.colaCierre({ ccaa: "Galicia" }),
    },
    {
      nombre: "documentosKeys.byLicitacion",
      conA: () => documentosKeys.byLicitacion("ES-1"),
      conB: () => documentosKeys.byLicitacion("ES-2"),
    },
    {
      nombre: "eventosKeys.byLicitacion",
      conA: () => eventosKeys.byLicitacion("ES-1"),
      conB: () => eventosKeys.byLicitacion("ES-2"),
    },
    {
      nombre: "resolucionesKeys.byLicitacion",
      conA: () => resolucionesKeys.byLicitacion("ES-1"),
      conB: () => resolucionesKeys.byLicitacion("ES-2"),
    },
    {
      nombre: "tecnologiasKeys.byLicitacion",
      conA: () => tecnologiasKeys.byLicitacion("ES-1"),
      conB: () => tecnologiasKeys.byLicitacion("ES-2"),
    },
    { nombre: "prediccionKeys.baja", conA: () => prediccionKeys.baja("ES-1"), conB: () => prediccionKeys.baja("ES-2") },
    {
      nombre: "prediccionKeys.escenarios",
      conA: () => prediccionKeys.escenarios("ES-1"),
      conB: () => prediccionKeys.escenarios(null),
    },
    { nombre: "fichaKeys.detail", conA: () => fichaKeys.detail("ES-1"), conB: () => fichaKeys.detail("ES-2") },
    { nombre: "fichaKeys.estado", conA: () => fichaKeys.estado("ES-1"), conB: () => fichaKeys.estado("ES-2") },
    {
      nombre: "analyticsKeys.overview",
      conA: () => analyticsKeys.overview({ desde: "2026-01-01" }),
      conB: () => analyticsKeys.overview({ desde: "2026-02-01" }),
    },
    {
      nombre: "analyticsKeys.scoringBatch",
      conA: () => analyticsKeys.scoringBatch(1, ["ES-1"]),
      conB: () => analyticsKeys.scoringBatch(2, ["ES-1"]),
    },
    {
      nombre: "radarKeys.scopedScoring",
      conA: () => radarKeys.scopedScoring(1, "SAP"),
      conB: () => radarKeys.scopedScoring(2, "SAP"),
    },
    {
      nombre: "radarKeys.porIds",
      conA: () => radarKeys.porIds("dismissed-tenders", 1, ["ES-1"]),
      conB: () => radarKeys.porIds("followed-tenders", 1, ["ES-1"]),
    },
    {
      nombre: "watchlistKeys.combined",
      conA: () => watchlistKeys.combined(1, "1,2"),
      conB: () => watchlistKeys.combined(1, "1,3"),
    },
    // La misma regla vista desde otra organización es otra consulta.
    { nombre: "watchlistKeys.reglasDe", conA: () => watchlistKeys.reglasDe(1), conB: () => watchlistKeys.reglasDe(2) },
    {
      nombre: "followKeys.lista",
      conA: () => followKeys.lista("cpv", "seguir"),
      conB: () => followKeys.lista("empresa", "seguir"),
    },
    { nombre: "empresasKeys.list", conA: () => empresasKeys.list("acme"), conB: () => empresasKeys.list("globex") },
    { nombre: "empresasKeys.detail", conA: () => empresasKeys.detail(7), conB: () => empresasKeys.detail(8) },
    { nombre: "empresasKeys.perfil", conA: () => empresasKeys.perfil(7), conB: () => empresasKeys.perfil(8) },
    {
      nombre: "competitiveKeys.companyProfile",
      conA: () => competitiveKeys.companyProfile(7, "organization_id=1"),
      conB: () => competitiveKeys.companyProfile(7, "organization_id=2"),
    },
    {
      nombre: "analyticsKeys.desdeUltimaVisita",
      conA: () => analyticsKeys.desdeUltimaVisita(21),
      conB: () => analyticsKeys.desdeUltimaVisita(null),
    },
    {
      nombre: "competitiveKeys.contraMi",
      conA: () => competitiveKeys.contraMi("42", 21, 24),
      conB: () => competitiveKeys.contraMi("42", 21, 12),
    },
    {
      nombre: "competitiveKeys.partners",
      conA: () => competitiveKeys.partners("72", "Madrid", 5),
      conB: () => competitiveKeys.partners("72", null, 5),
    },
    // La organización entra en la clave: la respuesta saca de los rivales a la que mira.
    {
      nombre: "competitiveKeys.competenciaEsperada",
      conA: () => competitiveKeys.competenciaEsperada("ES-1", 21),
      conB: () => competitiveKeys.competenciaEsperada("ES-1", null),
    },
    {
      nombre: "searchKeys.global",
      conA: () => searchKeys.global("indra", 21),
      conB: () => searchKeys.global("indra", null),
    },
    {
      nombre: "competitiveKeys.watchlistMovimientos",
      conA: () => competitiveKeys.watchlistMovimientos(30),
      conB: () => competitiveKeys.watchlistMovimientos(7),
    },
    {
      nombre: "competitiveKeys.companyAwards",
      conA: () => competitiveKeys.companyAwards(7, "limit=20"),
      conB: () => competitiveKeys.companyAwards(7, { limit: "20" }),
    },
    {
      nombre: "pursuitKeys.list",
      conA: () => pursuitKeys.list({ estado: "abierto" }),
      conB: () => pursuitKeys.list({ estado: "ganado" }),
    },
    { nombre: "pursuitKeys.detail", conA: () => pursuitKeys.detail("7"), conB: () => pursuitKeys.detail("8") },
    { nombre: "pursuitKeys.direccion", conA: () => pursuitKeys.direccion(21), conB: () => pursuitKeys.direccion(null) },
    {
      nombre: "pursuitKeys.direccionCarga",
      conA: () => pursuitKeys.direccionCarga(21),
      conB: () => pursuitKeys.direccionCarga(null),
    },
    {
      nombre: "pursuitKeys.licitaciones",
      conA: () => pursuitKeys.licitaciones(21),
      conB: () => pursuitKeys.licitaciones(null),
    },
    {
      nombre: "pursuitKeys.actividad",
      conA: () => pursuitKeys.actividad(21, null),
      conB: () => pursuitKeys.actividad(21, 7),
    },
    { nombre: "pursuitKeys.kits", conA: () => pursuitKeys.kits(7), conB: () => pursuitKeys.kits(8) },
    {
      nombre: "pursuitCommentKeys.thread",
      conA: () => pursuitCommentKeys.thread(7),
      conB: () => pursuitCommentKeys.thread(8),
    },
    { nombre: "cuentaKeys.lista", conA: () => cuentaKeys.lista(21), conB: () => cuentaKeys.lista(null) },
    { nombre: "cuentaKeys.resumen", conA: () => cuentaKeys.resumen(21), conB: () => cuentaKeys.resumen(22) },
    { nombre: "cuentaKeys.ficha", conA: () => cuentaKeys.ficha(21, 7), conB: () => cuentaKeys.ficha(21, 8) },
    // La organización discrimina tanto como el órgano: el mismo órgano puede
    // ser cuenta de un equipo y no de otro, y el botón no puede heredar el estado.
    {
      nombre: "cuentaKeys.deOrgano",
      conA: () => cuentaKeys.deOrgano(21, "Ayuntamiento de Soria"),
      conB: () => cuentaKeys.deOrgano(22, "Ayuntamiento de Soria"),
    },
    {
      nombre: "cuentaKeys.buscarOrganos",
      conA: () => cuentaKeys.buscarOrganos(21, "soria"),
      conB: () => cuentaKeys.buscarOrganos(21, "segovia"),
    },
    {
      nombre: "organizationKeys.members",
      conA: () => organizationKeys.members(1),
      conB: () => organizationKeys.members(2),
    },
    {
      nombre: "organizationKeys.settings",
      conA: () => organizationKeys.settings(1),
      conB: () => organizationKeys.settings(null),
    },
    { nombre: "organizationKeys.nifs", conA: () => organizationKeys.nifs(1), conB: () => organizationKeys.nifs(2) },
    {
      nombre: "organizationKeys.capabilities",
      conA: () => organizationKeys.capabilities(1),
      conB: () => organizationKeys.capabilities(2),
    },
    {
      nombre: "feedbackKeys.queue",
      conA: () => feedbackKeys.queue("uncertainty"),
      conB: () => feedbackKeys.queue("random"),
    },
    {
      nombre: "webhookKeys.deliveries",
      conA: () => webhookKeys.deliveries(3),
      conB: () => webhookKeys.deliveries(null),
    },
    {
      nombre: "adminKeys.solicitudes.vista",
      conA: () => adminKeys.solicitudes.vista("pendiente"),
      conB: () => adminKeys.solicitudes.vista("historico"),
    },
    {
      nombre: "renovacionesKeys.lista",
      conA: () => renovacionesKeys.lista(6, { cpv: "72" }),
      conB: () => renovacionesKeys.lista(12, { cpv: "72" }),
    },
    {
      nombre: "renovacionesKeys.resumen",
      conA: () => renovacionesKeys.resumen(6, { cpv: "72" }),
      conB: () => renovacionesKeys.resumen(6, {}),
    },
    {
      nombre: "reportScheduleKeys.detail",
      conA: () => reportScheduleKeys.detail(21),
      conB: () => reportScheduleKeys.detail(22),
    },
    {
      nombre: "licitacionKeys.similares",
      conA: () => licitacionKeys.similares("ES-1", 5),
      conB: () => licitacionKeys.similares("ES-2", 5),
    },
    {
      nombre: "licitacionKeys.checklist",
      conA: () => licitacionKeys.checklist("ES-1"),
      conB: () => licitacionKeys.checklist("ES-2"),
    },
    {
      nombre: "licitacionKeys.historialPropio",
      conA: () => licitacionKeys.historialPropio("ES-1"),
      conB: () => licitacionKeys.historialPropio("ES-2"),
    },
    {
      nombre: "licitacionKeys.marco",
      conA: () => licitacionKeys.marco("ES-1"),
      conB: () => licitacionKeys.marco("ES-2"),
    },
    {
      nombre: "documentosKeys.cambios",
      conA: () => documentosKeys.cambios("ES-1"),
      conB: () => documentosKeys.cambios("ES-2"),
    },
    {
      nombre: "simuladorKeys.detail",
      conA: () => simuladorKeys.detail("LIC-1", [0.12], 0.18),
      conB: () => simuladorKeys.detail("LIC-1", [0.15], 0.18),
    },
    {
      nombre: "paginaKeys.detail",
      conA: () => paginaKeys.detail("LIC-1", 7, 3, 10, 20),
      conB: () => paginaKeys.detail("LIC-1", 7, 4, 10, 20),
    },
    { nombre: "guionKeys.detail", conA: () => guionKeys.detail("LIC-1"), conB: () => guionKeys.detail("LIC-2") },
    // El orden de las columnas que eligió el usuario también es la petición.
    {
      nombre: "comparacionKeys.fichas",
      conA: () => comparacionKeys.fichas(["A", "B"]),
      conB: () => comparacionKeys.fichas(["B", "A"]),
    },
    { nombre: "radarKeys.proximas", conA: () => radarKeys.proximas(5), conB: () => radarKeys.proximas(10) },
    {
      nombre: "investigadorKeys.busqueda",
      conA: () => investigadorKeys.busqueda({ q: "sap", top_k: 10 }),
      conB: () => investigadorKeys.busqueda({ q: "sap", top_k: 20 }),
    },
    {
      nombre: "investigadorKeys.pregunta",
      conA: () => investigadorKeys.pregunta({ frase: "SAP en defensa" }),
      conB: () => investigadorKeys.pregunta({ frase: "SAP en defensa", anteriores: ["Oracle"] }),
    },
    {
      nombre: "competitiveKeys.hhi",
      conA: () => competitiveKeys.hhi("cpv", 5),
      conB: () => competitiveKeys.hhi("ccaa", 5),
    },
    {
      nombre: "competitiveKeys.cuota",
      conA: () => competitiveKeys.cuota({ cpv: "72" }),
      conB: () => competitiveKeys.cuota({ cpv: "48" }),
    },
    {
      nombre: "competitiveKeys.bajas",
      conA: () => competitiveKeys.bajas({ group_by: "organo" }),
      conB: () => competitiveKeys.bajas({ group_by: "cpv" }),
    },
    {
      nombre: "competitiveKeys.bajaReferencia",
      conA: () => competitiveKeys.bajaReferencia({ cpv: "72" }),
      conB: () => competitiveKeys.bajaReferencia({ cpv: "48" }),
    },
    { nombre: "pursuitKeys.checklist", conA: () => pursuitKeys.checklist(7), conB: () => pursuitKeys.checklist(8) },
    { nombre: "pursuitKeys.goNoGo", conA: () => pursuitKeys.goNoGo(7), conB: () => pursuitKeys.goNoGo(8) },
    { nombre: "pursuitKeys.tasks", conA: () => pursuitKeys.tasks(7), conB: () => pursuitKeys.tasks(8) },
    {
      nombre: "pursuitKeys.enlacesCompartidos",
      conA: () => pursuitKeys.enlacesCompartidos(7),
      conB: () => pursuitKeys.enlacesCompartidos(8),
    },
    { nombre: "pursuitKeys.adjuntos", conA: () => pursuitKeys.adjuntos(7), conB: () => pursuitKeys.adjuntos(8) },
    { nombre: "pursuitKeys.costes", conA: () => pursuitKeys.costes(7), conB: () => pursuitKeys.costes(8) },
    {
      nombre: "pursuitKeys.documentosKit",
      conA: () => pursuitKeys.documentosKit(7),
      conB: () => pursuitKeys.documentosKit(8),
    },
    {
      nombre: "adminKeys.dlq.estado",
      conA: () => adminKeys.dlq.estado("abiertas"),
      conB: () => adminKeys.dlq.estado("agotadas"),
    },
    {
      nombre: "adminKeys.votosAsistente",
      conA: () => adminKeys.votosAsistente(30),
      conB: () => adminKeys.votosAsistente(7),
    },
    // De aquí al final cambia la organización: sin ella en la clave, cambiar de
    // equipo serviría desde la caché los datos del anterior.
    { nombre: "bibliotecaKeys.lista", conA: () => bibliotecaKeys.lista(1), conB: () => bibliotecaKeys.lista(2) },
    { nombre: "radarKeys.descartes", conA: () => radarKeys.descartes(1), conB: () => radarKeys.descartes(2) },
    {
      nombre: "pursuitKeys.metricsPeriodo",
      conA: () => pursuitKeys.metricsPeriodo(21, "2026-01-01", null),
      conB: () => pursuitKeys.metricsPeriodo(22, "2026-01-01", null),
    },
    { nombre: "pursuitKeys.miBaja", conA: () => pursuitKeys.miBaja(21), conB: () => pursuitKeys.miBaja(22) },
    { nombre: "pursuitKeys.kit", conA: () => pursuitKeys.kit(7, 21), conB: () => pursuitKeys.kit(7, 22) },
    {
      nombre: "pursuitKeys.controlOferta",
      conA: () => pursuitKeys.controlOferta(7, 21),
      conB: () => pursuitKeys.controlOferta(7, 22),
    },
    {
      nombre: "pursuitKeys.preguntas",
      conA: () => pursuitKeys.preguntas(7, 21),
      conB: () => pursuitKeys.preguntas(7, 22),
    },
    { nombre: "pursuitKeys.cartera", conA: () => pursuitKeys.cartera(21), conB: () => pursuitKeys.cartera(22) },
    {
      nombre: "pursuitKeys.carteraResumen",
      conA: () => pursuitKeys.carteraResumen(21),
      conB: () => pursuitKeys.carteraResumen(22),
    },
    {
      nombre: "pursuitKeys.carteraEventos",
      conA: () => pursuitKeys.carteraEventos(7, 21),
      conB: () => pursuitKeys.carteraEventos(7, 22),
    },
    {
      nombre: "pursuitKeys.carteraObligaciones",
      conA: () => pursuitKeys.carteraObligaciones(7, 21),
      conB: () => pursuitKeys.carteraObligaciones(7, 22),
    },
    { nombre: "etiquetaKeys.lista", conA: () => etiquetaKeys.lista(21), conB: () => etiquetaKeys.lista(22) },
    {
      nombre: "etiquetaKeys.porObjeto",
      conA: () => etiquetaKeys.porObjeto(21, "oportunidad", ["7"]),
      conB: () => etiquetaKeys.porObjeto(22, "oportunidad", ["7"]),
    },
    {
      nombre: "organizationKeys.plantillaTareas",
      conA: () => organizationKeys.plantillaTareas(1),
      conB: () => organizationKeys.plantillaTareas(2),
    },
    {
      nombre: "perfilKeys.preview",
      conA: () => perfilKeys.preview(21, "{}"),
      conB: () => perfilKeys.preview(22, "{}"),
    },
    {
      nombre: "gobiernoOrgKeys.pesosGoNoGo",
      conA: () => gobiernoOrgKeys.pesosGoNoGo(21),
      conB: () => gobiernoOrgKeys.pesosGoNoGo(22),
    },
    {
      nombre: "gobiernoOrgKeys.auditoria",
      conA: () => gobiernoOrgKeys.auditoria(21, "2026-10-01", null),
      conB: () => gobiernoOrgKeys.auditoria(22, "2026-10-01", null),
    },
  ];

  it("cubre todas las fábricas que reciben argumentos", () => {
    // Igual que el test de completitud del registro, pero para la tabla de esta
    // sección: una fábrica parametrizada nueva que no se liste aquí no vería
    // comprobadas ni su estabilidad ni su discriminación, y la ausencia pasaría
    // desapercibida porque no hay nada rojo.
    const conArgumentos = miembrosDe(registro)
      .filter(([, valor]) => typeof valor === "function")
      .map(([nombre]) => nombre);

    expect(PARAMETRIZADAS.map((entrada) => entrada.nombre).sort()).toEqual(conArgumentos.sort());
  });

  it.each(PARAMETRIZADAS)("$nombre es estable y distingue argumentos", ({ conA, conB }) => {
    // React Query hashea la clave estructuralmente: si la fábrica metiera algo
    // volátil (un `Date.now()`, un objeto con identidad nueva y campos
    // distintos), cada render pediría de nuevo y la caché no serviría de nada.
    expect(conA()).toEqual(conA());
    // Una fábrica que ignore su parámetro devuelve la misma entrada de caché
    // para dos recursos: la licitación B mostraría los documentos de la A.
    expect(conA()).not.toEqual(conB());
  });

  it("«Contra mí» distingue la ficha agrupada de la de una sola identidad", () => {
    // La tabla de arriba prueba la ventana; esto, el grupo. Con la misma clave,
    // la ficha agrupada serviría los cruces de una sola identidad.
    expect(competitiveKeys.contraMi("42", 21, 24, "42,43")).not.toEqual(competitiveKeys.contraMi("42", 21, 24));
  });

  it("el hilo de comentarios normaliza el id a texto", () => {
    // `pursuitCommentKeys.thread` hace `String(pursuitId)` a propósito: la
    // página pasa el número y el hilo la cadena. Sin normalizar serían dos
    // entradas de caché para el mismo hilo, y publicar un comentario sólo
    // refrescaría una de las dos.
    expect(pursuitCommentKeys.thread(7)).toEqual(pursuitCommentKeys.thread("7"));
  });
});

describe("`all` invalida de verdad a sus hijas", () => {
  it("alcanza por prefijo a todas las claves que comparten su raíz", () => {
    // No se compara texto: se llena un `QueryCache` real y se le pregunta con
    // los mismos filtros que usa `invalidateQueries`. Si React Query cambiara
    // su semántica de prefijo, este test lo vería; uno que comparase strings,
    // no.
    for (const fabrica of FABRICAS) {
      if (!fabrica.raiz) continue;
      const raiz = fabrica.raiz;
      const esperadas = fabrica.miembros
        .filter((miembro) => esPrefijo(raiz, miembro.clave))
        .map((miembro) => JSON.stringify(miembro.clave))
        .sort();

      const client = cacheCon(fabrica.miembros.map((miembro) => miembro.clave));
      const alcanzadas = client
        .getQueryCache()
        .findAll({ queryKey: raiz })
        .map((query) => JSON.stringify(query.queryKey))
        .sort();

      expect({ fabrica: fabrica.nombre, alcanzadas }).toEqual({
        fabrica: fabrica.nombre,
        alcanzadas: esperadas,
      });
    }
  });

  it("invalidar la raíz de `pursuits` marca lista, detalle, métricas y agenda", () => {
    // El caso que sí se ejerce en producción: `use-pursuits.ts` y
    // `use-pursuit-comments.ts` invalidan `pursuitKeys.all` tras cada mutación
    // y esperan que las cuatro vistas del pipeline se refresquen a la vez.
    const claves = [
      pursuitKeys.list({ estado: "abierto" }),
      pursuitKeys.detail("7"),
      pursuitKeys.metrics,
      pursuitKeys.agenda,
    ];
    const client = cacheCon(claves);

    void client.invalidateQueries({ queryKey: pursuitKeys.all });

    const invalidadas = client
      .getQueryCache()
      .getAll()
      .filter((query) => query.state.isInvalidated)
      .map((query) => JSON.stringify(query.queryKey))
      .sort();
    expect(invalidadas).toEqual(claves.map((clave) => JSON.stringify(clave)).sort());
  });

  it("invalidar `pursuits` no toca el hilo de comentarios, que tiene su propia raíz", () => {
    // `["pursuits"]` y `["pursuit-comments"]` se parecen al leerlos, pero son
    // segmentos distintos: el prefijo no los relaciona. Es deliberado —
    // `use-pursuit-comments.ts` invalida las dos raíces por separado.
    const client = cacheCon([pursuitKeys.agenda, pursuitCommentKeys.thread(7)]);

    void client.invalidateQueries({ queryKey: pursuitKeys.all });

    const hilo = client.getQueryCache().find({ queryKey: pursuitCommentKeys.thread(7), exact: true });
    expect(hilo?.state.isInvalidated).toBe(false);
  });

  /**
   * Claves que su propia `all` **no** alcanza.
   *
   * No es cobertura de relleno ni una excusa: es el inventario de la deuda que
   * quedó al unificar el registro. Estas claves conservaron su literal
   * histórico (`["feedback-stats"]`, `["organization-members", id]`…) en vez de
   * pasar a `["feedback", "stats"]`, porque renombrarlas invalida de golpe
   * todas las entradas vivas de los clientes ya desplegados. Mientras sigan
   * así, `invalidateQueries({ queryKey: X.all })` NO las refresca y cada sitio
   * de uso tiene que invalidarlas a mano — que es justo lo que hacen hoy
   * `empresas/page.tsx` (invalida `reviews`, `stats` y `all` por separado) y
   * `use-organization.ts` (invalida `members(id)`, no `all`).
   *
   * La lista se fija aquí para que crezca sólo a conciencia: añadir una clave
   * nueva fuera de la raíz de su fábrica rompe este test, y quien la añada
   * tiene que decidir si es deuda deliberada o un descuido.
   */
  it("el inventario de claves huérfanas de su `all` no crece por descuido", () => {
    const huerfanas = FABRICAS.flatMap((fabrica) =>
      fabrica.raiz
        ? fabrica.miembros
            .filter((miembro) => !esPrefijo(fabrica.raiz!, miembro.clave))
            .map((miembro) => miembro.nombre)
        : [],
    ).sort();

    expect(huerfanas).toEqual([
      "analyticsKeys.scoringBatch",
      "competitiveKeys.companyAwards",
      "competitiveKeys.companyProfile",
      "empresasKeys.detail",
      "empresasKeys.perfil",
      "empresasKeys.reviews",
      "empresasKeys.stats",
      "feedbackKeys.modelInfo",
      "feedbackKeys.queue",
      "feedbackKeys.stats",
      "fichaKeys.estado",
      // Eran claves privadas de /equipo colgadas de `members`; al registrarse
      // (las leen también los primeros pasos) conservan su literal.
      "organizationKeys.capabilities",
      "organizationKeys.members",
      "organizationKeys.nifs",
      "organizationKeys.settings",
    ]);
  });
});

describe("pursuitKeys.direccion", () => {
  it("la ventana entra en la clave: «12 meses» y «Este año» son dos respuestas", () => {
    expect(pursuitKeys.direccion(21, "2025-10-09T00:00:00.000Z")).not.toEqual(
      pursuitKeys.direccion(21, "2026-01-01T00:00:00.000Z"),
    );
    // Sin ventana es la misma clave que con los dos extremos a `null`.
    expect(pursuitKeys.direccion(21)).toEqual(pursuitKeys.direccion(21, null, null));
  });
});
