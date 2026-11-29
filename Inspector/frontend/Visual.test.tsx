// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, within} from "@testing-library/react";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {App} from "./App";
import type {Snapshot, Trace, TreeNode} from "./protocol";

class DemoSocket extends EventTarget {
  static connections: DemoSocket[] = [];
  send = vi.fn();
  close = vi.fn();

  constructor(readonly url: string) {
    super();
    DemoSocket.connections.push(this);
  }

  open() { this.dispatchEvent(new Event("open")); }
  frame(stream_id: string, sequence: number, payload: object) {
    this.dispatchEvent(new MessageEvent("message", {data: JSON.stringify({version: 1, stream_id, sequence, ...payload})}));
  }
}

const directory = ["Alice", "Bob", "Edith"].map(display_name => ({
  display_name, alias: display_name.toLowerCase(),
  websocket_path: `/inspector/protocol/feed/${display_name.toLowerCase()}`,
}));
const fetchDirectory = vi.fn();
const response = (clients = directory) => ({ok: true, json: async () => clients});

beforeEach(() => {
  history.replaceState(null, "", "/visual");
  DemoSocket.connections = [];
  vi.stubGlobal("WebSocket", DemoSocket);
  fetchDirectory.mockReset().mockImplementation(async () => response());
  vi.stubGlobal("fetch", fetchDirectory);
});

afterEach(() => {
  cleanup();
  history.replaceState(null, "", "/");
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function leaf(id: number, member: string | null, parent_id: number): TreeNode {
  return {id, parent_id, left_id: null, right_id: null, leaf_index: id / 2,
    occupied: member !== null, member_id: member, public_key_fingerprint: member ? `fingerprint-of-${member}` : null,
    has_private_key: member === "alice", next_generation: member ? 0 : null};
}

function snapshot(client: "alice" | "bob", epoch = 1, id = "study"): Snapshot {
  return {client: {id: client, display_name: client === "alice" ? "Alice" : "Bob"},
    group: {id, display_name: id === "study" ? "Study group" : "Next group"}, epoch, root_id: 3,
    nodes: [
      leaf(0, "alice", 1),
      {id: 1, parent_id: 3, left_id: 0, right_id: 2, leaf_index: null, occupied: null, member_id: null,
        public_key_fingerprint: "inner-node-key", has_private_key: false, next_generation: null},
      leaf(2, "bob", 1),
      {id: 3, parent_id: null, left_id: 1, right_id: 4, leaf_index: null, occupied: null, member_id: null,
        public_key_fingerprint: null, has_private_key: false, next_generation: null},
      leaf(4, null, 3),
    ]};
}

function subscribe(group = "study", second = "bob") {
  fireEvent.change(screen.getByLabelText("Group ID"), {target: {value: group}});
  fireEvent.click(screen.getByRole("button", {name: /^(Connect|Apply connection)$/}));
  const sockets = DemoSocket.connections.slice(-2);
  const origin = location.origin.replace(/^http/, "ws");
  expect(sockets.map(socket => socket.url)).toEqual([
    origin + "/inspector/protocol/feed/alice", origin + "/inspector/protocol/feed/" + second,
  ]);
  act(() => sockets.forEach(socket => socket.open()));
  for (const socket of sockets) {
    expect(socket.send).toHaveBeenCalledWith(JSON.stringify({version: 1, type: "subscribe", group_id: group}));
  }
  return sockets;
}

async function chooseClients() {
  await act(async () => { render(<App/>); });
  expect(fetchDirectory).toHaveBeenCalledWith("/inspector/protocol/clients", expect.anything());
  const first = screen.getByLabelText("Client 1");
  const second = screen.getByLabelText("Client 2");
  fireEvent.change(first, {target: {value: (within(first).getByRole("option", {name: "Alice"}) as HTMLOptionElement).value}});
  fireEvent.change(second, {target: {value: (within(second).getByRole("option", {name: "Bob"}) as HTMLOptionElement).value}});
}

async function start() {
  await chooseClients();
  const [alice, bob] = subscribe();
  act(() => {
    alice.frame("alice", 1, {type: "snapshot", snapshot: snapshot("alice")});
    bob.frame("bob", 1, {type: "snapshot", snapshot: snapshot("bob")});
  });
  return [alice, bob];
}

function clientRow(name: string) {
  return within(screen.getByRole("row", {name: new RegExp("^" + name + " ")}));
}

function clientEpoch(name: string) {
  return clientRow(name).getAllByRole("cell")[0].textContent;
}

const trace: Trace = {kind: "synthetic", input_chain: {generation: 0, value: "initial-chain-sample"},
  message_key: "matching-key-sample", nonce: "nonce-sample", next_chain: {generation: 1, value: "next-chain-sample"}};

function message(type: "message_sent" | "message_received", id = "message-id") {
  return {type, epoch: 1, group_id: "study", message_id: id, sender_leaf: 0, generation: 0, transcript_index: 1, trace};
}

function advance(client: "alice" | "bob") {
  return {type: "epoch_applied", group_id: "study", previous_epoch: 1, epoch: 2,
    snapshot: snapshot(client, 2), changed_public_node_ids: [3], membership_changes: []};
}

it("opens /visual directly and navigates back to the transcript inspector", async () => {
  await act(async () => { render(<App/>); });
  expect(screen.getByRole("heading", {name: "Live protocol view"})).toBeTruthy();
  expect(screen.getByRole("link", {name: "Transcript inspector"}).getAttribute("href")).toBe("/");
  expect(screen.getByRole("link", {name: "Live protocol view"}).getAttribute("aria-current")).toBe("page");
  expect(screen.queryByLabelText("Demo capture JSON")).toBeNull();
});

it("shows both snapshots, vacant leaves, public fingerprints and the selected client's tree", async () => {
  const [alice, bob] = await start();
  expect(clientRow("Alice").getByText("Live")).toBeTruthy();
  expect(clientRow("Bob").getByText("Live")).toBeTruthy();
  expect(screen.getByRole("button", {name: /Vacant, Leaf 2/})).toBeTruthy();
  fireEvent.click(screen.getByRole("button", {name: /Alice, Leaf 0/}));
  expect(screen.getByText("fingerprint-of-alice")).toBeTruthy();
  act(() => alice.frame("alice", 2, advance("alice")));
  expect(clientEpoch("Alice")).toBe("2");
  expect(clientEpoch("Bob")).toBe("1");
  expect(screen.getByRole("button", {name: /Root.*Changed public tree node/})).toBeTruthy();
  fireEvent.change(screen.getByLabelText("View from"), {target: {value: "1"}});
  expect(screen.getByText(/Epoch 1 · Labels/)).toBeTruthy();
  expect(screen.queryByRole("button", {name: /Root.*Changed public tree node/})).toBeNull();
  act(() => bob.frame("bob", 2, advance("bob")));
  expect(screen.getByText(/Epoch 2 · Labels/)).toBeTruthy();
  expect(screen.getByRole("button", {name: /Root.*Changed public tree node/})).toBeTruthy();
});

it("correlates messages, highlights the sending leaf and preserves the trace epoch after rotation", async () => {
  const [alice, bob] = await start();
  act(() => alice.frame("alice", 2, message("message_sent")));
  const sender = within(screen.getByRole("article", {name: "Sender trace"}));
  const receiver = within(screen.getByRole("article", {name: "Receiver trace"}));
  expect(sender.getByText("Input chain · Generation 0")).toBeTruthy();
  expect(sender.getByText("Next chain · Generation 1")).toBeTruthy();
  expect(sender.getByText("Synthetic values")).toBeTruthy();
  expect(receiver.getByText("Awaiting receipt")).toBeTruthy();
  expect(within(screen.getByRole("button", {name: /Alice.*Sending leaf/})).getByText("Next gen 1")).toBeTruthy();

  act(() => bob.frame("bob", 2, message("message_received", "other-message")));
  fireEvent.change(screen.getByLabelText("Message"), {target: {value: JSON.stringify(["study", "message-id"])}});
  expect(receiver.getByText("Awaiting receipt")).toBeTruthy();
  act(() => bob.frame("bob", 3, message("message_received")));
  expect(receiver.queryByText("Awaiting receipt")).toBeNull();
  expect(receiver.getByText("matching-key-sample")).toBeTruthy();
  expect(receiver.getByText("nonce-sample")).toBeTruthy();
  expect(screen.getByText("Synthetic message keys match.")).toBeTruthy();

  act(() => alice.frame("alice", 3, advance("alice")));
  expect(screen.queryByRole("button", {name: /Sending leaf/})).toBeNull();
  expect(screen.getByText("Message #1 · Epoch 1 · Generation 0")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("View from"), {target: {value: "1"}});
  expect(screen.getByRole("button", {name: /Sending leaf/})).toBeTruthy();
});

it("requires a fresh snapshot after a gap and ignores superseded sockets after group changes", async () => {
  vi.useFakeTimers();
  const [alice] = await start();
  act(() => alice.frame("alice", 2, {type: "error", code: "event_gap", message: "Event history was lost."}));
  expect(clientRow("Alice").getByText(/Event history was lost/)).toBeTruthy();
  expect(screen.queryByRole("button", {name: /Vacant/})).toBeNull();

  act(() => vi.advanceTimersByTime(400));
  const firstRetry = DemoSocket.connections[2];
  act(() => {
    firstRetry.open();
    firstRetry.frame("retry", 1, message("message_sent"));
    alice.frame("alice", 3, {type: "snapshot", snapshot: snapshot("alice", 99)});
  });
  expect(screen.getByText(/No current tree/).textContent).toContain("Snapshot required");
  expect(screen.queryByText("Message #1 · Epoch 1 · Generation 0")).toBeNull();

  act(() => vi.advanceTimersByTime(800));
  const secondRetry = DemoSocket.connections[3];
  act(() => {
    secondRetry.open();
    secondRetry.frame("new", 1, {type: "snapshot", snapshot: snapshot("alice", 2)});
  });
  expect(clientEpoch("Alice")).toBe("2");
  act(() => secondRetry.frame("new", 3, message("message_sent")));
  expect(clientRow("Alice").getByText(/Stream interrupted/)).toBeTruthy();

  const [newAlice, newBob] = subscribe("new_group");
  act(() => {
    newAlice.frame("a2", 1, {type: "snapshot", snapshot: snapshot("alice", 4, "new_group")});
    newBob.frame("b2", 1, {type: "snapshot", snapshot: snapshot("bob", 4, "new_group")});
    secondRetry.frame("new", 4, {type: "snapshot", snapshot: snapshot("alice", 99)});
  });
  expect(clientEpoch("Alice")).toBe("4");
  expect(screen.queryByText("Study group")).toBeNull();
  expect(screen.getByText("Next group")).toBeTruthy();
  act(() => vi.advanceTimersByTime(400));
  expect(DemoSocket.connections).toHaveLength(6);
});


it("refreshes the directory, retains an expired selection, and switches to a different client", async () => {
  vi.useFakeTimers();
  const [alice, bob] = await start();
  fetchDirectory.mockResolvedValueOnce(response(directory.filter(client => client.alias !== "bob")));
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });

  const second = screen.getByLabelText("Client 2") as HTMLSelectElement;
  expect(second.value).toBe("bob");
  expect(within(second).getByRole("option", {name: "Bob (offline)"})).toBeTruthy();
  expect(clientRow("Bob").getByText(/Offline in directory/)).toBeTruthy();
  expect(DemoSocket.connections).toHaveLength(2);

  fireEvent.change(second, {target: {value: "edith"}});
  const [newAlice, edith] = subscribe("study", "edith");
  expect(alice.close).toHaveBeenCalledOnce();
  expect(bob.close).toHaveBeenCalledOnce();
  act(() => {
    newAlice.frame("new", 1, {type: "snapshot", snapshot: snapshot("alice")});
    edith.frame("edith", 1, {type: "snapshot", snapshot: {
      ...snapshot("bob"), client: {id: "edith", display_name: "Edith"},
    }});
    bob.frame("bob", 2, message("message_received"));
  });
  expect(clientRow("Edith").getByText("Live")).toBeTruthy();
  expect(screen.queryByText("Message #1 · Epoch 1 · Generation 0")).toBeNull();
});

it("gives instructions when the directory is empty", async () => {
  fetchDirectory.mockResolvedValueOnce(response([]));
  await act(async () => { render(<App/>); });
  expect(screen.getByRole("status").textContent).toMatch(/Start the Compose demo clients/);
  expect(DemoSocket.connections).toHaveLength(0);
});
