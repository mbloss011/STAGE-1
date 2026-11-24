import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const decide = vi.fn().mockResolvedValue({ ok: true });
const pending = [{ id: "a1", project: "p", session: "s", agent: "builder", tool: "bash", arguments: { command: "rm -rf build" }, note: "destructive", ts: 1, timeout: 600 }];
let list = [...pending];

vi.mock("../lib/api", () => ({ api: { approvals: () => Promise.resolve(list), decideApproval: (...a: unknown[]) => { list = []; return decide(...a); } } }));
vi.mock("../lib/socket", () => ({ live: { on: () => () => undefined } }));
vi.mock("../lib/store", () => ({ useStore: () => ({ agentMap: { builder: { name: "Builder" } }, canWork: true }) }));

import { ApprovalDock } from "./ApprovalDock";

describe("ApprovalDock", () => {
  it("shows a pending command and sends the decision", async () => {
    render(<ApprovalDock />);
    expect(await screen.findByText("rm -rf build")).toBeInTheDocument();
    expect(screen.getByText(/Builder wants to run/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Approve/ }));
    await waitFor(() => expect(decide).toHaveBeenCalledWith("a1", true));
    await waitFor(() => expect(screen.queryByText("rm -rf build")).not.toBeInTheDocument());
  });
});
