// @vitest-environment jsdom
import React from "react";
import { expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { App } from "./App";

it("submits only the pasted capture, focuses a row and clears results on retry", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({capture: {group_name: "Demo",
    group_id: "gid", user_id: "bob", display_name: "Bob", applied_epoch: 2, last_transcript_index: 7},
    rows: [{transcript_index: 7, epoch: 1, relation: "Before T", result: "Authentication failed",
      ciphertext: "<cipher>"}, {transcript_index: 8, epoch: 2, relation: "After T",
      result: "Decrypted", plaintext: "<b>eight</b>"}]}))
    .mockResolvedValueOnce(Response.json({detail: "Paste the complete capture."}, {status: 422}));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  expect(screen.getAllByRole("textbox")).toHaveLength(1);
  fireEvent.change(screen.getByLabelText("Demo capture JSON"), {target: {value: '{"format_version":"1"}'}});
  fireEvent.click(screen.getByText("Inspect transcript"));
  expect((await screen.findByText("<b>eight</b>")).children.length).toBe(0);
  expect(screen.getByText("<cipher>").children.length).toBe(0);
  expect(fetch.mock.calls[0][1].body).toBe('{"format_version":"1"}');
  fireEvent.click(screen.getByText("After T"));
  expect(screen.getByText("#8").getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(screen.getByText("Inspect transcript"));
  expect(screen.queryByText("<b>eight</b>")).toBeNull();
  expect((await screen.findByRole("alert")).textContent).toContain("Paste the complete capture");
});
