import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "./StatusBadge.jsx";
import { RUN_PHASES } from "../../lib/runPhase.js";

describe("StatusBadge", () => {
  it("renders text labels for all phases", () => {
    render(<StatusBadge phase={RUN_PHASES.AWAITING_REVIEW} />);
    expect(screen.getByText("Awaiting review")).toBeInTheDocument();
  });
});
