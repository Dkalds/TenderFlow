/** Las tarjetas de Ops › Hoy: qué falla, qué espera una decisión y cuánto ocupa la base. */
import { describe, expect, it } from "vitest";
import { screen, within } from "@testing-library/react";
import type { Schemas } from "@/lib/api-types";
import { AvisosCard } from "../_components/observabilidad/avisos-card";
import { BaseDatosCard } from "../_components/observabilidad/base-datos-card";
import { PendientesCard } from "../_components/observabilidad/pendientes-card";
import { fallo, montarOps } from "./montar-ops";

const haceHoras = (horas: number) => new Date(Date.now() - horas * 3_600_000).toISOString();

const CHEQUEO: Schemas["ChequeoGuardado"] = {
  comprobado_at: haceHoras(2),
  estado: "degraded",
  viejo: false,
  parcial: false,
  avisos: [
    {
      codigo: "dlq_above_threshold",
      titulo: "Hay registros sin guardar: 60",
      que_hacer: "Reintenta la cola.",
      gravedad: "importante",
      enlace: "/ops?vista=ejecuciones",
      desde: haceHoras(72),
    },
  ],
};

const avisos = (
  chequeo: Schemas["ChequeoGuardado"] | null,
  enviados: Schemas["AvisoEnviado"][] = [],
): Schemas["AvisosOperador"] => ({ chequeo, enviados, ventana_dias: 7 });

describe("AvisosCard", () => {
  it("dice qué falla, desde cuándo, qué hacer y dónde se ve", async () => {
    montarOps(<AvisosCard />, () => avisos(CHEQUEO));

    const fila = within(await screen.findByRole("listitem"));
    expect(fila.getByText("Hay registros sin guardar: 60")).toBeInTheDocument();
    expect(fila.getByText("Reintenta la cola.")).toBeInTheDocument();
    expect(fila.getByText("Importante")).toBeInTheDocument();
    expect(fila.getByText(/^Detectado hace 3 días/)).toBeInTheDocument();
    expect(fila.getByRole("link", { name: "Ver en Ejecuciones" })).toHaveAttribute("href", "/ops?vista=ejecuciones");
    expect(screen.getByText("Comprobado hace 2 horas")).toBeInTheDocument();
  });

  it("sin chequeo no dice que no haya fallos", async () => {
    montarOps(<AvisosCard />, () => avisos(null));

    expect(await screen.findByText("El chequeo aún no ha corrido")).toBeInTheDocument();
    expect(screen.queryByText(/no encontró ningún fallo/)).not.toBeInTheDocument();
  });

  it("un chequeo viejo o a medias lo avisa aunque no traiga fallos", async () => {
    montarOps(<AvisosCard />, () =>
      avisos({ ...CHEQUEO, avisos: [], viejo: true, parcial: true, comprobado_at: haceHoras(48) }),
    );

    expect(await screen.findByText(/^El último chequeo es de (hace 2 días|anteayer)$/)).toBeInTheDocument();
    expect(screen.getByText("Parte del chequeo no se pudo hacer")).toBeInTheDocument();
  });

  it("un aviso sin explicación sale con su código y lo dice", async () => {
    montarOps(<AvisosCard />, () =>
      avisos({
        ...CHEQUEO,
        avisos: [{ ...CHEQUEO.avisos[0], titulo: "codigo_nuevo:3", que_hacer: null, enlace: null }],
      }),
    );

    expect(await screen.findByText("codigo_nuevo:3")).toBeInTheDocument();
    expect(screen.getByText(/todavía no tiene explicación/)).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });

  it("lo avisado por correo va plegado, y lo que no salió se ve sin abrirlo", async () => {
    const enviado = { nivel: "warn", primera: haceHoras(50), ultima: haceHoras(5), veces: 3 };
    montarOps(<AvisosCard />, () =>
      avisos(CHEQUEO, [
        { ...enviado, titulo: "Healthcheck degradado", correo: "enviado" },
        { ...enviado, titulo: "Falló la carga", correo: "fallido" },
      ]),
    );

    const resumen = await screen.findByText(/Avisado por correo en los últimos 7 días \(2\)/);
    expect(resumen).toHaveTextContent("1 no salió");
    expect(resumen.closest("details")).not.toHaveAttribute("open");
  });

  it("sin correos en la lista no asegura que no se mandara ninguno", async () => {
    montarOps(<AvisosCard />, () => avisos(CHEQUEO));

    expect(
      await screen.findByText(/^No consta ningún aviso por correo.*GitHub Actions.*no sale aquí\.$/),
    ).toBeVisible();
  });

  it("si la API falla lo dice y deja reintentar", async () => {
    montarOps(<AvisosCard />, fallo);

    expect(await screen.findByText("No se pudieron cargar los avisos")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reintentar" })).toBeInTheDocument();
  });
});

describe("PendientesCard", () => {
  // Los tres abiertos se contrastan solos: ninguna de las colas los cuenta.
  const montar = (quality: unknown, solicitudes: unknown, por_decidir: number, invitados: unknown = []) =>
    montarOps(<PendientesCard />, (url) => {
      if (url.startsWith("/api/v1/analytics/quality")) return quality;
      if (url.startsWith("/api/v1/admin/solicitudes-acceso/invitados")) return invitados;
      if (url.startsWith("/api/v1/admin/solicitudes-acceso")) return solicitudes;
      return { items: [], total: 9, abiertos: 3, por_decidir };
    });

  it("enlaza cada cola que tiene algo, con cuánto", async () => {
    // Eva pidió acceso y además la invitaron: es una persona, no dos.
    montar(
      { duplicados_pendientes: 4, organos_revision_pendiente: 0 },
      [
        { id: 1, email: "ana@x.es" },
        { id: 2, email: "eva@x.es" },
      ],
      1,
      [
        { id: 3, email: "Eva@x.es", tiene_acceso: false, caducada: false },
        { id: 4, email: "bea@x.es", tiene_acceso: false, caducada: false },
        { id: 5, email: "leo@x.es", tiene_acceso: true, caducada: false },
      ],
    );

    expect(await screen.findByRole("link", { name: "Personas que esperan acceso 3" })).toHaveAttribute(
      "href",
      "/ops?vista=administracion",
    );
    expect(screen.getByRole("link", { name: "Posibles duplicados 4" })).toHaveAttribute("href", "/ops?vista=calidad");
    expect(
      screen.getByRole("link", { name: "Datos marcados como erróneos, sin poder contrastar 1" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Órganos dudosos")).not.toBeInTheDocument();
  });

  it("sin nada pendiente es una línea", async () => {
    montar({ duplicados_pendientes: 0, organos_revision_pendiente: 0 }, [], 0);

    expect(await screen.findByText("Nada espera una decisión tuya")).toBeInTheDocument();
  });

  it("una cola que no se pudo contar no pasa por vacía", async () => {
    montar({ duplicados_pendientes: 0, organos_revision_pendiente: null }, [{ id: 1 }], 0, fallo());

    expect(await screen.findByText("Hay colas que no se han podido contar")).toBeInTheDocument();
    expect(screen.getByText("Personas que esperan acceso, Órganos dudosos")).toBeInTheDocument();
    expect(screen.queryByText("Nada espera una decisión tuya")).not.toBeInTheDocument();
  });
});

describe("BaseDatosCard", () => {
  const GB = 1024 ** 3;
  const MB = 1024 ** 2;

  it("sin foto de hace un mes dice que aún no hay dato, no que no haya crecido", async () => {
    const base: Schemas["BaseDatos"] = {
      total: 6 * GB,
      foto_7d: "2026-12-24",
      foto_30d: null,
      crece_7d: 120 * MB,
      crece_30d: null,
      tablas: [
        { nombre: "licitaciones", bytes: 2 * GB, filas: 300_000, crece_7d: 0, crece_30d: null },
        { nombre: "raw_entries", bytes: GB, filas: null, crece_7d: -5 * MB, crece_30d: null },
      ],
    };
    montarOps(<BaseDatosCard />, () => base);

    expect(await screen.findByText("6 GB")).toBeInTheDocument();
    expect(screen.getByText("+120 MB")).toBeInTheDocument();
    expect(screen.getByText("sin dato aún")).toBeInTheDocument();
    const [, licitaciones, crudos] = screen.getAllByRole("row");
    expect(licitaciones).toHaveTextContent("licitaciones2 GB300.000Igual—");
    expect(crudos).toHaveTextContent("raw_entries1 GB—−5 MB—");
  });

  it("si la API falla lo dice", async () => {
    montarOps(<BaseDatosCard />, fallo);

    expect(await screen.findByText("No se pudo medir la base")).toBeInTheDocument();
  });
});
