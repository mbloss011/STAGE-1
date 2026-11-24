import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ago, TaskBadge, Toggle } from "./ui";

describe("ago", () => {
  const now = Date.now() / 1000;
  it("formats recent times", () => {
    expect(ago(now - 5)).toBe("just now");
    expect(ago(now - 600)).toBe("10m ago");
    expect(ago(now - 7200)).toBe("2h ago");
    expect(ago(now - 3 * 86400)).toBe("3d ago");
  });
});

describe("Toggle", () => {
  it("reports its state and flips on click", () => {
    const on = vi.fn();
    render(<Toggle on={false} onChange={on} label="Git isolation" />);
    const sw = screen.getByRole("switch", { name: "Git isolation" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    fireEvent.click(sw);
    expect(on).toHaveBeenCalledWith(true);
  });
});

describe("TaskBadge", () => {
  it("shows a status label", () => {
    render(<TaskBadge status="blocked" />);
    expect(screen.getByText(/blocked/i)).toBeInTheDocument();
  });
});
