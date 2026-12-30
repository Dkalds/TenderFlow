/** Pestaña «Organización»: marca qué falta en el perfil y no ofrece escribir a quien solo lee. */
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { callUrl, jsonResponse } from "@/hooks/__tests__/fetch-call";
import { conProveedores } from "@/test/proveedores";

import { OrganizacionTab } from "../organizacion-tab";

const VACIA = { campos_incompletos: ["certificaciones", "facturacion", "referencias", "perfiles_equipo"] };
const PARCIAL = {
  certificaciones: [{ nombre: "ISO/IEC 27001", ambito: "company", vigente_hasta: "2027-01-01" }],
  campos_incompletos: ["facturacion", "referencias", "perfiles_equipo"],
};

/** Pinta la pestaña con ese perfil de capacidad; con `null`, el perfil y los NIF responden 500. */
function pintar(capacidad: object | null, { canManage = true, isPersonal = false } = {}) {
  const respuestas: Record<string, object | null> = {
    settings: { tecnologias: ["SAP"], tecnologias_disponibles: ["ORACLE", "SAP"] },
    "report-schedule": { tipo: "pipeline_semanal", activo: false, dia_semana: 0, hora_utc: 7, destinatarios: null },
    capabilities: capacidad,
    nifs: capacidad && { nifs: [] },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (...llamada: unknown[]) => {
      const cuerpo = respuestas[callUrl(llamada).split("/").at(-1)!];
      if (cuerpo === undefined) throw new Error(`URL no esperada: ${callUrl(llamada)}`);
      return cuerpo ? jsonResponse({ organization_id: 7, ...cuerpo }) : jsonResponse({ detail: "boom" }, 500);
    }),
  );
  render(<OrganizacionTab organizationId={7} canManage={canManage} isPersonal={isPersonal} />, {
    wrapper: conProveedores(),
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("OrganizacionTab", () => {
  it("marca las cuatro familias vacías para explicar los «desconocido»", async () => {
    pintar(VACIA);

    expect(await screen.findByText(/responderá «desconocido» en estas familias/i)).toBeInTheDocument();
    // Dos veces cada una: como aviso de lo que falta y como título de su sección. Las
    // certificaciones comparten sección con la documentación administrativa, con otro título.
    for (const familia of ["Facturación anual", "Referencias de contratos", "Perfiles de equipo"]) {
      expect(screen.getAllByText(familia).length).toBe(2);
    }
    expect(screen.getAllByText("Certificaciones").length).toBe(1);
    expect(screen.getByText("Certificaciones y documentación administrativa")).toBeInTheDocument();
  });

  it("deja de marcar una familia en cuanto tiene datos", async () => {
    pintar(PARCIAL);

    expect(await screen.findByDisplayValue("ISO/IEC 27001")).toBeInTheDocument();
    expect(screen.queryByText("Certificaciones")).not.toBeInTheDocument();
    expect(screen.getAllByText("Facturación anual").length).toBe(2);
  });

  it("quien no gestiona lee el perfil y las tecnologías sin poder cambiarlos", async () => {
    pintar(PARCIAL, { canManage: false });

    expect(await screen.findByDisplayValue("ISO/IEC 27001")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /guardar perfil/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Solo el propietario o un administrador pueden cambiar el perfil/i)).toBeInTheDocument();
    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeDisabled();
    expect(screen.queryByRole("button", { name: "Guardar tecnologías" })).not.toBeInTheDocument();
    // El informe es de Dirección: ni se enseña ni se pide.
    expect(screen.queryByText("Informe semanal por correo")).not.toBeInTheDocument();
  });

  it("con la lectura caída no afirma huecos ni NIFs que no ha leído", async () => {
    pintar(null);

    expect(await screen.findByText("No se pudo cargar el perfil de capacidad")).toBeInTheDocument();
    expect(await screen.findByText("No se pudo cargar la identidad fiscal")).toBeInTheDocument();
    expect(screen.queryByText(/responderá «desconocido»/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Todavía no hay ningún NIF declarado/)).not.toBeInTheDocument();
  });

  it("la personal no concurre, pero tiene biblioteca (CU-45), tecnologías e informe", async () => {
    pintar(VACIA, { isPersonal: true });

    expect(screen.getByText(/no concurre a licitaciones/i)).toBeInTheDocument();
    expect(screen.queryByText("Perfil de capacidad")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Biblioteca de documentos" })).toBeInTheDocument();
    // Acotan y resumen el Radar de quien trabaja solo.
    expect(await screen.findByRole("checkbox", { name: "SAP" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Oracle" })).not.toBeChecked();
    expect(await screen.findByRole("button", { name: /Guardar programación/ })).toBeInTheDocument();
  });
});
