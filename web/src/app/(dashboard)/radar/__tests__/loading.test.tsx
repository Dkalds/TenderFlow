import { render } from "@testing-library/react";
import { expect, it } from "vitest";

import RadarLoading from "../loading";

it("el esqueleto replica la lista del Radar y reserva el inspector solo desde xl, como la pantalla", () => {
  const { container } = render(<RadarLoading />);

  expect(container.querySelectorAll('[data-slot="fila-esqueleto"]')).toHaveLength(10);
  expect(container.querySelector("aside")).toHaveClass("hidden", "xl:flex", "w-[432px]");
});
