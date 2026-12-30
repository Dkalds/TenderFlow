/**
 * El buscador de órganos del alta: sólo se elige lo que existe, con ratón y con
 * teclado, y un órgano de otra cuenta no se puede elegir (el servidor daría 409).
 */
import * as React from "react";
import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

const { useBuscarOrganos } = vi.hoisted(() => ({ useBuscarOrganos: vi.fn() }));
vi.mock("@/hooks/use-cuentas", () => ({ useBuscarOrganos }));

import { SelectorOrganos } from "@/app/(dashboard)/cuentas/_components/selector-organos";

const ECONOMIA = {
  organo_nombre: "Área de Gobierno de Economía del Ayuntamiento de Madrid",
  organo_norm: "a",
  expedientes: 11,
  cuenta_id: null,
  cuenta_nombre: null,
};
const INFORMATICA = {
  ...ECONOMIA,
  organo_nombre: "Organismo Autónomo Informática del Ayuntamiento de Madrid",
  organo_norm: "b",
  expedientes: 73,
};
const DE_OTRA = {
  ...ECONOMIA,
  organo_nombre: "Junta de Gobierno del Ayuntamiento de Madrid",
  organo_norm: "c",
  cuenta_id: 9,
  cuenta_nombre: "Madrid (antigua)",
};

/** El resultado de buscar «madrid». */
function conCandidatos(...candidatos: unknown[]) {
  const busqueda = { q: "madrid", activa: true, pendiente: false, candidatos, isFetching: false, isError: false };
  useBuscarOrganos.mockReturnValue(busqueda);
}

describe("SelectorOrganos", () => {
  it("con menos de tres letras pide más, y no enseña lista", () => {
    useBuscarOrganos.mockReturnValue({ q: "", activa: false, candidatos: [] });
    render(<SelectorOrganos seleccionados={[]} onChange={vi.fn()} />);

    expect(screen.getByText(/Escribe al menos 3 letras/)).toBeInTheDocument();
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("elige y deja de elegir con el ratón", () => {
    conCandidatos(ECONOMIA, INFORMATICA);
    const onChange = vi.fn();
    const { rerender } = render(<SelectorOrganos seleccionados={[]} onChange={onChange} />);

    const opcion = () => screen.getByRole("option", { name: /Organismo Autónomo Informática/ });
    expect(opcion()).toHaveTextContent("73 expedientes");
    fireEvent.mouseDown(opcion());
    expect(onChange).toHaveBeenLastCalledWith([INFORMATICA.organo_nombre]);

    rerender(<SelectorOrganos seleccionados={[INFORMATICA.organo_nombre]} onChange={onChange} />);
    expect(opcion()).toHaveAttribute("aria-selected", "true");
    fireEvent.mouseDown(opcion());
    expect(onChange).toHaveBeenLastCalledWith([]);
  });

  it("con el teclado: las flechas mueven la activa y Enter la elige sin enviar el formulario", () => {
    conCandidatos(ECONOMIA, INFORMATICA);
    const onChange = vi.fn();
    const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());
    render(
      <form onSubmit={onSubmit}>
        <SelectorOrganos seleccionados={[]} onChange={onChange} />
      </form>,
    );

    const campo = screen.getByRole("combobox");
    fireEvent.keyDown(campo, { key: "ArrowDown" });
    const activa = document.getElementById(campo.getAttribute("aria-activedescendant") ?? "");
    expect(activa).toHaveTextContent(INFORMATICA.organo_nombre);

    fireEvent.keyDown(campo, { key: "Enter" });
    expect(onChange).toHaveBeenLastCalledWith([INFORMATICA.organo_nombre]);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it.each([
    ["de otra cuenta dice de cuál", undefined, "aria-disabled", "ya está en la cuenta «Madrid (antigua)»"],
    ["de la cuenta que se edita sale marcado", 9, "aria-selected", "ya está en esta cuenta"],
  ])("un órgano %s, y no se puede elegir", (_, cuentaId, atributo, texto) => {
    conCandidatos(DE_OTRA);
    const onChange = vi.fn();
    render(<SelectorOrganos seleccionados={[]} onChange={onChange} cuentaId={cuentaId} />);

    const opcion = screen.getByRole("option", { name: /Junta de Gobierno/ });
    expect(opcion).toHaveAttribute(atributo, "true");
    expect(opcion).toHaveTextContent(texto);
    fireEvent.mouseDown(opcion);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("dice cuando no hay coincidencias", () => {
    conCandidatos();

    render(<SelectorOrganos seleccionados={[]} onChange={vi.fn()} />);

    expect(screen.getByText("Ningún órgano contiene «madrid».")).toBeInTheDocument();
  });
});
