import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { GeografiaReparto } from "../geografia-graficos";

const DATA = [
  { ccaa: "Madrid", count: 3, importe: 600, pct: 50 },
  { ccaa: "Galicia", count: 2, importe: 300, pct: 33 },
  { ccaa: "Otros", count: 1, importe: 100, pct: 17 },
];

describe("GeografiaReparto", () => {
  it("cada comunidad filtra y dice si está puesta; el grupo «Otros» no se puede pulsar", () => {
    const onSelect = vi.fn();
    render(<GeografiaReparto data={DATA} activas={new Set(["Galicia"])} onSelect={onSelect} isLoading={false} />);

    const botones = screen.getAllByRole("button");
    expect(botones).toHaveLength(2);
    expect(botones[0]).toHaveTextContent(/Madrid60(,0)?\s*%/);
    expect(botones[0]).toHaveAttribute("aria-pressed", "false");
    expect(botones[1]).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(botones[0]!);
    expect(onSelect).toHaveBeenCalledExactlyOnceWith("Madrid");
  });

  it("sin importes lo dice en vez de repartir cero", () => {
    render(
      <GeografiaReparto
        data={[{ ccaa: "Madrid", count: 3, importe: 0, pct: 100 }]}
        activas={new Set()}
        onSelect={vi.fn()}
        isLoading={false}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Sin importes");
    expect(screen.queryByRole("button")).toBeNull();
  });
});
