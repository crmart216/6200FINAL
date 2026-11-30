// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, within} from "@testing-library/react";
import {afterEach, expect, it, vi} from "vitest";
import {App} from "./App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const rows = [
  {message_id: "first", transcript_index: 1, ciphertext: "cipher-one"},
  {message_id: "second", transcript_index: 2, ciphertext: "cipher-two"},
];
const plaintext = [
  {message_id: "first", sender: "alice", plaintext: "before T", error: null},
  {message_id: "second", sender: "bob", plaintext: "after T", error: null},
];
const pair = {key: "group-key", nonce: "group-nonce"};
const groupInput = () => screen.getByLabelText("Group chat ID");
const click = (name: string) => fireEvent.click(screen.getByRole("button", {name}));
const selectGroup = (id: string) => fireEvent.change(groupInput(), {target: {value: id}});
const inspect = () => click("Inspect Encrypted Messages");
const decrypt = () => click("Decrypt");
const paste = () => fireEvent.paste(screen.getByLabelText("Group key"), {
  clipboardData: {getData: () => JSON.stringify(pair)},
});

it("loads ciphertext, then decrypts the current transcript in order with one pair after reloading", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(rows.slice(0, 1)))
    .mockResolvedValueOnce(Response.json(plaintext.slice(0, 1)))
    .mockResolvedValueOnce(Response.json(rows)).mockResolvedValueOnce(Response.json(plaintext));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  expect(screen.getByRole("heading", {name: "Malory's Message Decryption Tool"})).toBeTruthy();
  expect(screen.queryByRole("navigation")).toBeNull();
  expect(screen.queryByRole("link", {name: /Live protocol view/})).toBeNull();
  expect(screen.queryByRole("button", {name: "Decrypt"})).toBeNull();

  selectGroup("study");
  inspect();
  expect(await screen.findByText("cipher-one")).toBeTruthy();
  expect(screen.queryByText("before T")).toBeNull();
  expect(paste()).toBe(false);
  expect(fetch).toHaveBeenCalledTimes(1);
  decrypt();
  expect(await screen.findByText("before T")).toBeTruthy();
  expect(fetch.mock.calls[1][0]).toBe("/inspector/groups/study/decrypt?through=1");
  expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual(pair);

  inspect();
  expect(await screen.findByText("cipher-two")).toBeTruthy();
  expect(screen.queryByText("before T")).toBeNull();
  decrypt();
  expect(await screen.findByText("after T")).toBeTruthy();
  expect(screen.getAllByRole("row").slice(1).map(row => within(row).getByRole("rowheader").textContent))
    .toEqual(["#1", "#2"]);
  expect(fetch.mock.calls[3][0]).toBe("/inspector/groups/study/decrypt?through=2");
  expect(JSON.parse(fetch.mock.calls[3][1].body)).toEqual(pair);
});

it("clears a loaded group and its pair, and displays unknown and empty group results", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(rows))
    .mockResolvedValueOnce(Response.json({detail: "Unknown group chat ID."}, {status: 404}))
    .mockResolvedValueOnce(Response.json([]));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  selectGroup("study");
  inspect();
  expect(await screen.findByText("cipher-two")).toBeTruthy();
  expect(paste()).toBe(false);
  selectGroup("missing");
  expect(screen.queryByText("cipher-one")).toBeNull();
  expect(screen.queryByLabelText("Group key")).toBeNull();
  inspect();
  expect((await screen.findByRole("alert")).textContent).toBe("Unknown group chat ID.");
  selectGroup("empty");
  inspect();
  expect(await screen.findByText("No encrypted messages have been archived in this group.")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});

it("shows useful input and authentication errors without substituting plaintext", async () => {
  const fetch = vi.fn().mockResolvedValueOnce(Response.json(rows))
    .mockResolvedValueOnce(Response.json({detail: "Enter a standard Base64 key encoding 32 bytes."}, {status: 422}))
    .mockResolvedValueOnce(Response.json([{message_id: "first", error: "Authentication failed."}]));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  selectGroup("study");
  inspect();
  expect(await screen.findByText("cipher-one")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Group key"), {target: {value: "malformed"}});
  fireEvent.change(screen.getByLabelText("Nonce"), {target: {value: "malformed"}});
  decrypt();
  expect((await screen.findByRole("alert")).textContent).toMatch(/Base64 key/);
  expect(paste()).toBe(false);
  decrypt();
  expect(await screen.findByText("Authentication failed.")).toBeTruthy();
  expect(screen.getByText("cipher-one")).toBeTruthy();
  expect(screen.queryByText("before T")).toBeNull();
});

it("ignores an in-flight response after the selected group changes", async () => {
  let resolve!: (response: Response) => void;
  const fetch = vi.fn().mockImplementationOnce(() => new Promise<Response>(done => { resolve = done; }))
    .mockResolvedValueOnce(Response.json([]));
  vi.stubGlobal("fetch", fetch);
  render(<App/>);
  selectGroup("study");
  inspect();
  selectGroup("other");
  inspect();
  await act(async () => resolve(Response.json(rows)));
  expect(await screen.findByText("No encrypted messages have been archived in this group.")).toBeTruthy();
  expect(screen.queryByText("cipher-one")).toBeNull();
});
