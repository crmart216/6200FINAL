// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { App } from "./App";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it("submits an independent index, renders authenticated text literally and handles token errors", async () => {
  const summary = { group_id: "group", capturing_member: "Bob", run_id: "run", cutoff: 7, epoch: 2, captured_at: "2026-01-01T00:00:00Z" };
  const fetch = vi.fn()
    .mockResolvedValueOnce(Response.json({ run_id: "run", groups: [{group_id: "group", group_name: "Study"}] }))
    .mockResolvedValueOnce(Response.json({capture: summary, rows: [
      { transcript_index: 9, epoch: 2, relation: "After T", result: "Decrypted", plaintext: "<b>nine</b>" }
    ]}))
    .mockResolvedValueOnce(Response.json({capture: summary, rows: []}))
    .mockResolvedValueOnce(Response.json({detail: "Invalid or expired capture token."}, {status: 401}));
  vi.stubGlobal("fetch", fetch);
  render(<App />);
  await screen.findByText("Study · group");
  fireEvent.change(screen.getByLabelText("Capture token"), {target: {value: "fixture"}});
  fireEvent.change(screen.getByLabelText("Transcript index"), {target: {value: "9"}});
  fireEvent.click(screen.getByText("Try index"));
  expect((await screen.findByText("<b>nine</b>")).children.length).toBe(0);
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({token:"fixture", run_id:"run", group_id:"group", transcript_index:9});
  fireEvent.click(screen.getByText("Try all messages"));
  await screen.findByText("No messages have been archived in this group.");
  fireEvent.click(screen.getByText("Try index"));
  expect((await screen.findByRole("alert")).textContent).toContain("Invalid or expired");
  expect(screen.queryByText("<b>nine</b>")).toBeNull();
});

it("allows retry after a server error and handles an empty group list", async () => {
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(Response.json({detail: "Archive unavailable"}, {status: 502}))
    .mockResolvedValueOnce(Response.json({run_id:"run", groups:[]})));
  render(<App />);
  expect((await screen.findByRole("alert")).textContent).toBe("Archive unavailable");
  fireEvent.click(screen.getByText("Reload groups"));
  await screen.findByText("Reload groups");
  expect((screen.getByText("Try all messages") as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText("No groups available")).toBeTruthy();
});
