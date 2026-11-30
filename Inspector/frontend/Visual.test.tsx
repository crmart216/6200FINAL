// @vitest-environment jsdom
import {act, cleanup, fireEvent, render, screen, within} from "@testing-library/react";
import {afterEach, beforeEach, expect, it, vi} from "vitest";
import {App} from "./App";
import type {Snapshot, Message, TreeNode} from "./protocol";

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

const directory = ["Alice", "Bob", "Edith", "Fred", "Greg"].map(display_name => ({
  display_name, alias: display_name.toLowerCase(),
  websocket_path: `/inspector/protocol/feed/${display_name.toLowerCase()}`,
}));
const fetchDirectory = vi.fn();
const response = (clients = directory.slice(0, 3)) => ({ok: true, json: async () => clients});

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

function snapshot(client: string, epoch = 1, members: (string | null)[] = ["alice", "bob"], id = "study"): Snapshot {
  return {client: {id: client, display_name: directory.find(entry => entry.alias === client)!.display_name},
    group: {id, display_name: id === "study" ? "Study group" : "Next group"}, epoch, root_id: 3,
    nodes: [
      leaf(0, members[0] ?? null, 1), leaf(2, members[1] ?? null, 1),
      {id: 1, parent_id: 3, left_id: 0, right_id: 2, leaf_index: null, occupied: null, member_id: null,
        public_key_fingerprint: "inner-node-key", has_private_key: false, next_generation: null},
      {id: 3, parent_id: null, left_id: 1, right_id: 5, leaf_index: null, occupied: null, member_id: null,
        public_key_fingerprint: null, has_private_key: false, next_generation: null},
      {id: 5, parent_id: 3, left_id: 4, right_id: 6, leaf_index: null, occupied: null, member_id: null,
        public_key_fingerprint: null, has_private_key: false, next_generation: null},
      leaf(4, members[2] ?? null, 5), leaf(6, members[3] ?? null, 5),
    ]};
}

function open(alias: string, group = "study") {
  const url = location.origin.replace(/^http/, "ws") + "/inspector/protocol/feed/" + alias;
  const socket = [...DemoSocket.connections].reverse().find(connection => connection.url === url);
  expect(socket).toBeDefined();
  act(() => socket!.open());
  expect(socket!.send).toHaveBeenLastCalledWith(JSON.stringify({version: 1, type: "subscribe", group_id: group}));
  return socket!;
}

function selectGroup(group = "study") {
  fireEvent.change(screen.getByLabelText("Group ID"), {target: {value: group}});
  fireEvent.click(screen.getByRole("button", {name: /^(Connect|Apply group)$/}));
}

async function start(members = ["alice", "bob"]) {
  await act(async () => { render(<App/>); });
  expect(fetchDirectory).toHaveBeenCalledWith("/inspector/protocol/clients", expect.anything());
  selectGroup();
  return Object.fromEntries(members.map(member => {
    const socket = open(member);
    act(() => socket.frame(member, 1, {type: "snapshot", snapshot: snapshot(member, 1, members)}));
    return [member, socket];
  }));
}

function clientRow(name: string) {
  return within(screen.getByRole("row", {name: new RegExp("^" + name + " ")}));
}

const clientEpoch = (name: string) => clientRow(name).getAllByRole("cell")[0].textContent;
const viewer = () => screen.getByLabelText("View as") as HTMLSelectElement;
const viewNames = () => Array.from(viewer().options).map(option => option.textContent);
const viewAs = (alias: string) => fireEvent.change(viewer(), {target: {value: alias}});
const receivers = () => screen.getAllByRole("article", {name: /^Receiver trace/});
const receiver = (name: string) => within(screen.getByRole("article", {name: `Receiver trace · ${name}`}));
const tick = async (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const unknown = {type: "error", code: "unknown_group", message: "No applied local state is available for that group."};

const trace: NonNullable<Message["trace"]> = {
  kind: "real", input_chain: {generation: 0, value: "ac".repeat(32)},
  message_key: "12".repeat(16), effective_nonce: "cd".repeat(12), next_chain: {generation: 1, value: "ef".repeat(32)},
};

function message(type: Message["type"], id = "message-id", epoch = 1) {
  return {type, epoch, group_id: "study", message_id: id, sender_leaf: 0, generation: 0, transcript_index: epoch, trace};
}

function advance(client: string, epoch = 2, members?: (string | null)[]) {
  return {type: "epoch_applied", group_id: "study", previous_epoch: epoch - 1, epoch,
    snapshot: snapshot(client, epoch, members), changed_public_node_ids: [3], membership_changes: []};
}

it("opens /visual directly and links back to the transcript inspector", async () => {
  await act(async () => { render(<App/>); });
  expect(screen.getByRole("heading", {name: "Live protocol view"})).toBeTruthy();
  expect(screen.getByRole("link", {name: "Transcript inspector"}).getAttribute("href")).toBe("/");
  expect(screen.getByRole("link", {name: "Live protocol view"}).getAttribute("aria-current")).toBe("page");
  expect(screen.queryByLabelText("Demo capture JSON")).toBeNull();
});

it("shows the complete selectable bundle for the selected message from the sender or a receiver", async () => {
  const {alice, bob} = await start();
  act(() => alice.frame("alice", 2, {...message("message_sent", "one"), trace: null}));
  expect(screen.getByText("Message key unavailable.")).toBeTruthy();
  expect(screen.queryByRole("button", {name: "Copy message key"})).toBeNull();
  const first = "v1." + btoa("1".repeat(28));
  const second = "v1." + btoa("2".repeat(28));
  act(() => {
    bob.frame("bob", 2, {...message("message_received", "one"), demo_message_key: first});
    alice.frame("alice", 3, {...message("message_sent", "two"), transcript_index: 2, demo_message_key: second});
  });
  const bundle = () => screen.getByRole<HTMLInputElement>("textbox", {name: "Message key"});
  expect(bundle().value).toBe(second);
  const option = screen.getByRole("option", {name: "#1 · Epoch 1"}) as HTMLOptionElement;
  fireEvent.change(screen.getByLabelText("Message"), {target: {value: option.value}});
  const input = bundle();
  expect(input.readOnly).toBe(true);
  input.focus();
  input.select();
  expect(input.value.slice(input.selectionStart!, input.selectionEnd!)).toBe(first);
  expect(screen.queryByRole("button", {name: "Copy message key"})).toBeNull();
});

it("marks older and missing traces unavailable while advancing the public tree counter", async () => {
  const {alice, bob} = await start();
  const legacy = {kind: "synthetic", input_chain: {generation: 0, value: "legacy-chain"},
    message_key: "legacy-key", nonce: "legacy-nonce", next_chain: {generation: 1, value: "legacy-next"}};
  act(() => {
    alice.frame("alice", 2, {...message("message_sent"), trace: legacy});
    bob.frame("bob", 2, {...message("message_received"), trace: undefined});
  });
  expect(screen.getAllByText("Real ratchet values unavailable.")).toHaveLength(2);
  expect(screen.queryByText("legacy-chain")).toBeNull();
  expect(screen.queryByText("Synthetic values")).toBeNull();
  const tree = within(screen.getByRole("region", {name: "Scrollable public ratchet tree"}));
  expect(within(tree.getByRole("button", {name: /Alice.*Sending leaf/})).getByText("Next gen 1")).toBeTruthy();
});

it("subscribes by group, filters nonmembers, and keeps healthy sockets through polls", async () => {
  vi.useFakeTimers();
  const {alice, bob} = await start();
  expect(DemoSocket.connections).toHaveLength(3);
  const edith = open("edith");
  act(() => edith.frame("edith", 1, unknown));
  expect(clientRow("Edith").getByText("Group state unavailable")).toBeTruthy();
  expect(viewNames()).toEqual(["Alice", "Bob"]);
  act(() => alice.frame("alice", 2, message("message_sent")));
  expect(receivers()).toHaveLength(1);
  expect(receiver("Bob").getByText("Awaiting receipt")).toBeTruthy();
  await tick(400);
  expect(edith.send).toHaveBeenCalledTimes(2);
  act(() => edith.frame("edith", 2, unknown));
  await tick(10_000);
  expect(fetchDirectory).toHaveBeenCalledTimes(3);
  expect(DemoSocket.connections).toHaveLength(3);
  expect(alice.close).not.toHaveBeenCalled();
  expect(bob.send).toHaveBeenCalledOnce();
});

it("discovers a join after unknown_group and preserves the presenter's selection", async () => {
  vi.useFakeTimers();
  const {bob, alice} = await start();
  viewAs("bob");
  const edith = open("edith");
  act(() => edith.frame("edith", 1, unknown));
  await tick(399);
  expect(edith.send).toHaveBeenCalledOnce();
  const members = ["alice", "bob", "edith"];
  act(() => alice.frame("alice", 2, advance("alice", 2, members)));
  expect(edith.send).toHaveBeenCalledTimes(2);
  act(() => edith.frame("edith", 2, unknown));
  await tick(799);
  expect(edith.send).toHaveBeenCalledTimes(2);
  await tick(1);
  expect(edith.send).toHaveBeenCalledTimes(3);
  act(() => {
    alice.frame("alice", 3, advance("alice", 3, members));
    edith.frame("edith", 3, unknown);
  });
  expect(edith.send).toHaveBeenCalledTimes(4);
  act(() => edith.frame("edith", 4, {type: "snapshot", snapshot: snapshot("edith", 3, members)}));
  expect(viewNames()).toEqual(["Alice", "Bob", "Edith"]);
  expect(viewer().value).toBe("bob");
  expect(clientEpoch("Bob")).toBe("1");
  expect(bob.send).toHaveBeenCalledOnce();
});

it("discovers a registration after a membership update and keeps the initial tree selection", async () => {
  vi.useFakeTimers();
  fetchDirectory.mockResolvedValueOnce(response(directory.slice(0, 2)));
  await act(async () => { render(<App/>); });
  selectGroup();
  const bob = open("bob");
  act(() => bob.frame("bob", 1, {type: "snapshot", snapshot: snapshot("bob")}));
  act(() => bob.frame("bob", 2, advance("bob", 2, ["alice", "bob", "edith"])));
  const alice = open("alice");
  act(() => alice.frame("alice", 1, {type: "snapshot", snapshot: snapshot("alice")}));
  expect(viewer().value).toBe("bob");
  await tick(5000);
  const edith = open("edith");
  act(() => edith.frame("edith", 1, {type: "snapshot", snapshot: snapshot("edith", 2, ["alice", "bob", "edith"])}));
  expect(viewNames()).toEqual(["Alice", "Bob", "Edith"]);
  expect(viewer().value).toBe("bob");
  expect(DemoSocket.connections).toHaveLength(3);
});

it("correlates early receipts by identity and deduplicates replays without overwriting traces", async () => {
  fetchDirectory.mockResolvedValueOnce(response(directory));
  const {alice, bob, edith, fred} = await start(["alice", "bob", "edith", "fred"]);
  act(() => {
    fred.frame("fred", 2, {...message("message_received"), trace: {...trace, effective_nonce: "fa".repeat(12)}});
    edith.frame("edith", 2, {...message("message_received"), trace: {...trace, effective_nonce: "ed".repeat(12)}});
  });
  const sender = within(screen.getByRole("article", {name: "Sender trace"}));
  expect(sender.getByText("Send event unavailable")).toBeTruthy();
  expect(receiver("Bob").getByText("Awaiting receipt")).toBeTruthy();
  act(() => {
    alice.frame("alice", 2, message("message_sent"));
    bob.frame("bob", 2, {...message("message_received"), trace: {...trace, effective_nonce: "b0".repeat(12)}});
    fred.frame("fred", 2, message("message_received"));
    edith.frame("edith", 3, message("message_received"));
  });
  expect(sender.getByText("Input chain · Generation 0")).toBeTruthy();
  expect(sender.getByText(trace.input_chain.value)).toBeTruthy();
  expect(sender.getByText("AES-GCM key")).toBeTruthy();
  expect(sender.getByText(trace.message_key)).toBeTruthy();
  expect(sender.getByText("Effective nonce")).toBeTruthy();
  expect(sender.getByText(trace.effective_nonce)).toBeTruthy();
  expect(sender.getByText("Next chain · Generation 1")).toBeTruthy();
  expect(sender.getByText(trace.next_chain.value)).toBeTruthy();
  expect(sender.queryByText("Synthetic values")).toBeNull();
  expect(receivers()).toHaveLength(3);
  expect(receiver("Bob").getByText("b0".repeat(12))).toBeTruthy();
  expect(receiver("Edith").getByText("ed".repeat(12))).toBeTruthy();
  expect(receiver("Fred").getByText("fa".repeat(12))).toBeTruthy();
  expect(screen.getAllByText("Message keys match.")).toHaveLength(3);
  expect(screen.getAllByText(/Edith received message/)).toHaveLength(1);
  act(() => {
    alice.frame("alice", 3, advance("alice", 2, ["alice", "bob", "edith"]));
    alice.frame("alice", 4, message("message_sent", "next-epoch", 2));
  });
  expect(receivers()).toHaveLength(2);
  const previous = screen.getByRole("option", {name: "#1 · Epoch 1"}) as HTMLOptionElement;
  fireEvent.change(screen.getByLabelText("Message"), {target: {value: previous.value}});
  expect(screen.getByText("Message #1 · Epoch 1 · Generation 0")).toBeTruthy();
  expect(receiver("Bob").getByText("b0".repeat(12))).toBeTruthy();
  expect(receiver("Edith").getByText("ed".repeat(12))).toBeTruthy();
  expect(receiver("Fred").getByText("fa".repeat(12))).toBeTruthy();
});

it("updates local epochs and counters independently while preserving historical receiver lists", async () => {
  const {alice, bob} = await start();
  act(() => alice.frame("alice", 2, message("message_sent")));
  expect(within(screen.getByRole("button", {name: /Alice.*Sending leaf/})).getByText("Next gen 1")).toBeTruthy();
  viewAs("bob");
  expect(within(screen.getByRole("button", {name: /Alice.*Sending leaf/})).getByText("Next gen 0")).toBeTruthy();
  viewAs("alice");
  act(() => {
    alice.frame("alice", 3, advance("alice", 2, ["alice", "bob", "edith"]));
    alice.frame("alice", 4, message("message_sent", "second", 2));
  });
  expect(clientEpoch("Alice")).toBe("2");
  expect(clientEpoch("Bob")).toBe("1");
  expect(screen.getByRole("button", {name: /Root.*Changed public tree node/})).toBeTruthy();
  expect(receiver("Bob").getByText(/Catching up/)).toBeTruthy();
  expect(receiver("edith").getByText("Receipt status unknown")).toBeTruthy();
  act(() => {
    alice.frame("alice", 5, advance("alice", 3, ["alice", null, "edith"]));
    alice.frame("alice", 6, message("message_sent", "third", 3));
    bob.frame("bob", 2, advance("bob", 2, ["alice", "bob", "edith"]));
    bob.frame("bob", 3, {...advance("bob", 3), snapshot: null, changed_public_node_ids: null});
  });
  expect(receivers()).toHaveLength(1);
  expect(receiver("edith").getByText("Receipt status unknown")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Message"), {target: {value: JSON.stringify(["study", "message-id"])}});
  expect(receivers()).toHaveLength(1);
  expect(receiver("Bob").getByText(/Removed from group/)).toBeTruthy();
  viewAs("bob");
  expect(screen.getByText("Stale snapshot · Removed from group")).toBeTruthy();
  expect(screen.getByText("Message #1 · Epoch 1 · Generation 0")).toBeTruthy();
  expect(receivers()).toHaveLength(1);
  expect(DemoSocket.connections).toHaveLength(3);
});

it("marks missing historical rosters and fills in only from the matching epoch", async () => {
  const {alice, bob} = await start();
  act(() => bob.frame("bob", 2, message("message_received", "old", 0)));
  expect(screen.getByText("Roster unavailable for epoch 0. Showing observed receivers.")).toBeTruthy();
  expect(receivers()).toHaveLength(1);
  expect(receiver("Bob").getByText(trace.input_chain.value)).toBeTruthy();
  act(() => alice.frame("alice", 2, advance("alice")));
  expect(screen.getByText("Roster unavailable for epoch 0. Showing observed receivers.")).toBeTruthy();
  const edith = open("edith");
  act(() => edith.frame("edith", 1, {type: "snapshot", snapshot: snapshot("edith", 0, ["alice", "bob", "edith"])}));
  expect(screen.queryByText(/Roster unavailable/)).toBeNull();
  expect(receivers()).toHaveLength(2);
});

it("matches feed identities to roster IDs even when directory aliases differ", async () => {
  await act(async () => { render(<App/>); });
  selectGroup();
  const alice = open("alice");
  const bob = open("bob");
  const members = ["sender-id", "receiver-id"];
  act(() => {
    alice.frame("alice", 1, {type: "snapshot",
      snapshot: {...snapshot("alice", 1, members), client: {id: "sender-id", display_name: "Sender One"}}});
    bob.frame("bob", 1, {type: "snapshot",
      snapshot: {...snapshot("bob", 1, members), client: {id: "receiver-id", display_name: "Receiver Two"}}});
    alice.frame("alice", 2, message("message_sent"));
  });
  expect(viewNames()).toEqual(["Sender One", "Receiver Two"]);
  expect(receiver("Receiver Two").getByText("Awaiting receipt")).toBeTruthy();
  act(() => bob.frame("bob", 2, message("message_received")));
  expect(receivers()).toHaveLength(1);
  expect(receiver("Receiver Two").getByText("Message keys match.")).toBeTruthy();
});

it("retains expired snapshots as stale, reconnects with a fresh snapshot and rejects late frames", async () => {
  vi.useFakeTimers();
  const {alice, bob} = await start();
  viewAs("bob");
  fetchDirectory.mockResolvedValueOnce(response(directory.slice(0, 3).filter(client => client.alias !== "bob")));
  await tick(5000);
  expect(viewer().value).toBe("bob");
  expect(viewNames()).toEqual(["Alice", "Bob (stale)"]);
  expect(screen.getByText("Stale snapshot · Offline in directory")).toBeTruthy();
  expect(bob.close).toHaveBeenCalledOnce();
  act(() => {
    bob.frame("bob", 2, message("message_received"));
    alice.frame("alice", 2, message("message_sent"));
  });
  expect(receiver("Bob").getByText(/Offline/)).toBeTruthy();
  await tick(5000);
  const returned = open("bob");
  expect(returned).not.toBe(bob);
  act(() => returned.frame("returned", 1, {type: "snapshot", snapshot: snapshot("bob")}));
  expect(receiver("Bob").getByText("Awaiting receipt")).toBeTruthy();
  expect(viewer().value).toBe("bob");
  expect(viewNames()).toEqual(["Alice", "Bob"]);
});

it("recovers one connection after a gap and closes sockets and retries on a group switch", async () => {
  vi.useFakeTimers();
  const {alice, bob} = await start();
  const edith = open("edith");
  act(() => {
    edith.frame("edith", 1, unknown);
    alice.frame("alice", 3, message("message_sent"));
    bob.frame("bob", 2, advance("bob"));
  });
  expect(clientRow("Alice").getByText(/Stream interrupted/)).toBeTruthy();
  expect(clientEpoch("Bob")).toBe("2");
  expect(bob.close).not.toHaveBeenCalled();
  await tick(400);
  const retry = open("alice");
  act(() => {
    alice.frame("alice", 4, {type: "snapshot", snapshot: snapshot("alice", 99)});
    retry.frame("retry", 1, {type: "snapshot", snapshot: snapshot("alice", 2)});
    retry.frame("retry", 2, {type: "error", code: "event_gap", message: "Event history was lost."});
    edith.frame("edith", 2, unknown);
  });
  expect(clientEpoch("Alice")).toBe("2");
  expect(clientRow("Alice").getByText(/Event history was lost/)).toBeTruthy();
  selectGroup("new_group");
  const newAlice = open("alice", "new_group");
  act(() => {
    newAlice.frame("new", 1, {type: "snapshot", snapshot: snapshot("alice", 4, undefined, "new_group")});
    bob.frame("bob", 3, advance("bob", 3));
  });
  expect(clientEpoch("Alice")).toBe("4");
  expect(screen.getByText("Next group")).toBeTruthy();
  expect(bob.close).toHaveBeenCalledOnce();
  await tick(800);
  expect(DemoSocket.connections).toHaveLength(7);
  expect(edith.send).toHaveBeenCalledTimes(2);
});

it("bounds the selectable message history", async () => {
  const {alice} = await start();
  act(() => {
    for (let n = 0; n < 50; n++) alice.frame("alice", n + 2, message("message_sent", String(n)));
  });
  const picker = screen.getByLabelText("Message") as HTMLSelectElement;
  expect(picker.options.length).toBe(49);
  expect(Array.from(picker.options).some(option => option.value === JSON.stringify(["study", "0"]))).toBe(false);
});

it("gives instructions when the directory is empty", async () => {
  fetchDirectory.mockResolvedValueOnce(response([]));
  await act(async () => { render(<App/>); });
  expect(screen.getByRole("status").textContent).toMatch(/Start the Compose demo clients/);
  expect(DemoSocket.connections).toHaveLength(0);
});
