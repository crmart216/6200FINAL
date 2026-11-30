// @vitest-environment jsdom
import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { App } from "./App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const compactCapture = {
  format_version: "1",
  metadata: {group_id: "gid", group_name: 'Demo "A": [room]', user_id: "bob", display_name: "Bob",
    applied_epoch: 2, last_transcript_index: 7, captured_at: "2025-01-01T00:00:00Z"},
  epoch_transcript_hash: btoa("a".repeat(32)),
  sender_data_secret: btoa("b".repeat(32)),
  leaves: [null],
};

function paste(input: HTMLTextAreaElement, text: string) {
  return fireEvent.paste(input, {clipboardData: {getData: () => text}});
}

it("formats a complete pasted capture without submitting or changing its JSON data", () => {
  const fetch = vi.fn();
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  const input = screen.getByLabelText<HTMLTextAreaElement>("Demo capture JSON");
  expect(paste(input, JSON.stringify(compactCapture))).toBe(false);
  expect(input.value).toBe(JSON.stringify(compactCapture, null, 2));
  expect(JSON.parse(input.value)).toEqual(compactCapture);
  expect(fetch).not.toHaveBeenCalled();

  input.select();
  const exactCounter = "9007199254740993";
  expect(paste(input, JSON.stringify(compactCapture).replace('"last_transcript_index":7',
    '"last_transcript_index":' + exactCounter))).toBe(false);
  expect(input.value).toContain('"last_transcript_index": ' + exactCounter);
});

it.each(['{"format_version":', '{"format_version": nope}'])(
  "leaves an invalid or incomplete paste editable (%s)", (malformed) => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    render(<App/>);
    const input = screen.getByLabelText<HTMLTextAreaElement>("Demo capture JSON");
    expect(paste(input, malformed)).toBe(true);
    // jsdom leaves native paste insertion to the caller.
    fireEvent.change(input, {target: {value: malformed}});
    expect(input.value).toBe(malformed);
    fireEvent.change(input, {target: {value: '{"format_version":"1"}'}});
    expect(input.value).toBe('{"format_version":"1"}');
    expect(fetch).not.toHaveBeenCalled();
  },
);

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

it("posts a key only for its row and restores the original ciphertext after a failed retry", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json({capture: {group_name: "Demo",
    group_id: "gid", user_id: "bob", display_name: "Bob", applied_epoch: 2, last_transcript_index: 7},
    rows: [
      {transcript_index: 6, epoch: 1, relation: "Before T", result: "Authentication failed", ciphertext: "old cipher"},
      {transcript_index: 7, epoch: 2, relation: "Before T", result: "Could not test", ciphertext: "first cipher"},
      {transcript_index: 8, epoch: 2, relation: "After T", result: "Could not test", ciphertext: "second cipher"},
    ]}))
    .mockResolvedValueOnce(Response.json({result: "Decrypted", plaintext: "verified seven"}))
    .mockResolvedValueOnce(Response.json({result: "Authentication failed", plaintext: null}))
    .mockResolvedValueOnce(Response.json({detail: "Invalid key format."}, {status: 422}))
    .mockResolvedValueOnce(Response.json({result: "Missing capture context", plaintext: null}));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  const capture = compactCapture;
  const captureInput = screen.getByLabelText<HTMLTextAreaElement>("Demo capture JSON");
  expect(paste(captureInput, JSON.stringify(capture))).toBe(false);
  expect(fetch).not.toHaveBeenCalled();
  fireEvent.click(screen.getByText("Inspect transcript"));
  const row = (index: number) => within(screen.getByRole("row", {name: new RegExp("^#" + index + " ")}));
  await screen.findByText("first cipher");
  expect(fetch.mock.calls[0][1].body).toBe(JSON.stringify(capture, null, 2));
  fireEvent.change(captureInput, {target: {value: "{}"}});

  function attempt(index: number, value: string) {
    fireEvent.change(row(index).getByLabelText("Message key"), {target: {value}});
    fireEvent.click(row(index).getByRole("button", {name: "Try key"}));
  }

  const key = "v1." + btoa("1".repeat(28));
  attempt(7, key);
  expect(await row(7).findByText("verified seven")).toBeTruthy();
  expect(row(7).getByText("Verified plaintext")).toBeTruthy();
  expect(row(8).getByText("second cipher")).toBeTruthy();
  expect(fetch.mock.calls[1][0]).toBe("/inspector/attempt-key");
  expect(fetch.mock.calls[1][1].method).toBe("POST");
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({capture, transcript_index: 7, message_key: key});

  attempt(8, key);
  expect(await row(8).findByText("Authentication failed")).toBeTruthy();
  expect(row(8).getByText("second cipher")).toBeTruthy();
  expect(row(7).getByText("verified seven")).toBeTruthy();

  attempt(7, "invalid");
  expect(await row(7).findByText("Invalid key format.")).toBeTruthy();
  expect(row(7).getByText("first cipher")).toBeTruthy();
  expect((row(7).getByLabelText("Message key") as HTMLInputElement).value).toBe("");

  attempt(6, key);
  expect(await row(6).findByText("Missing capture context")).toBeTruthy();
  expect(row(6).getByText("old cipher")).toBeTruthy();
});
