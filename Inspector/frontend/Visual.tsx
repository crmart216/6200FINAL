import {useState, type FormEvent} from "react";
import type {Snapshot, TreeNode} from "./protocol";
import {feedUrl, useClientDirectory, type DemoClient} from "./useClientDirectory";
import {useProtocolFeed, type ObservedMessage, type PeerIndex, type Subscription} from "./useProtocolFeed";
import "./visual.css";

const unavailable = "Unavailable";

function nodeName(node: TreeNode, snapshot: Snapshot, names: Map<string, string>) {
  if (node.occupied === false) return "Vacant";
  if (node.member_id !== null) return names.get(node.member_id) ?? node.member_id;
  return node.id === snapshot.root_id ? "Root" : `Node ${node.id}`;
}

function positionTree(snapshot: Snapshot) {
  const nodes = new Map(snapshot.nodes.map(node => [node.id, node]));
  const positions = new Map<number, {x: number; y: number}>();
  const visited = new Set<number>();
  let columns = 0;
  let rows = 0;

  function visit(id: number | null, level: number): number | null {
    if (id === null || visited.has(id)) return null;
    const node = nodes.get(id);
    if (!node) return null;
    visited.add(id);
    const left = visit(node.left_id, level + 1);
    const right = visit(node.right_id, level + 1);
    const x = left !== null && right !== null ? (left + right) / 2 : left ?? right ?? 70 + columns++ * 132;
    positions.set(id, {x, y: 52 + level * 94});
    rows = Math.max(rows, level + 1);
    return x;
  }

  visit(snapshot.root_id, 0);
  return {positions, width: Math.max(columns * 132 + 8, 300), height: rows * 94 + 8};
}

function RatchetTree({snapshot, names, changed, senderLeaf, selected, onSelect}: {
  snapshot: Snapshot; names: Map<string, string>; changed: number[]; senderLeaf: number | null;
  selected: number | null; onSelect: (id: number) => void;
}) {
  const {positions, width, height} = positionTree(snapshot);
  if (!positions.size) return <p className="visual-empty">This snapshot has no tree nodes.</p>;
  return <div className="visual-graph" role="region" aria-label="Scrollable public ratchet tree" tabIndex={0}>
    <div className="visual-canvas" style={{width, height}}>
      {snapshot.nodes.map(node => {
        const child = positions.get(node.id);
        const parent = node.parent_id === null ? null : positions.get(node.parent_id);
        if (!child || !parent) return null;
        const dx = child.x - parent.x, dy = child.y - parent.y;
        return <span key={node.id} className="visual-edge" aria-hidden="true"
          style={{left: parent.x, top: parent.y, width: Math.hypot(dx, dy), transform: `rotate(${Math.atan2(dy, dx)}rad)`}}/>;
      })}
      {snapshot.nodes.map(node => {
        const position = positions.get(node.id);
        if (!position) return null;
        const name = nodeName(node, snapshot, names);
        const updated = changed.includes(node.id);
        const sending = senderLeaf !== null && node.leaf_index === senderLeaf;
        return <button type="button" key={node.id} style={{left: position.x, top: position.y}}
          aria-pressed={selected === node.id}
          aria-label={[name, node.leaf_index === null ? `Node ${node.id}` : `Leaf ${node.leaf_index}`,
            updated && "Changed public tree node", sending && "Sending leaf"].filter(Boolean).join(", ")}
          className={`visual-node${node.occupied === false ? " vacant" : ""}${updated ? " changed" : ""}${sending ? " sending" : ""}`}
          onClick={() => onSelect(node.id)}>
          <strong>{name}</strong>
          <small>{node.leaf_index !== null
            ? node.occupied ? `Next gen ${node.next_generation ?? "—"}` : `Leaf ${node.leaf_index}`
            : node.public_key_fingerprint?.slice(0, 12) ?? "Blank key"}</small>
        </button>;
      })}
    </div>
  </div>;
}

function NodeDetails({node, snapshot, names}: {node: TreeNode; snapshot: Snapshot; names: Map<string, string>}) {
  return <><div className="visual-node-name">{nodeName(node, snapshot, names)}
    <span> · {node.leaf_index === null ? `Node ${node.id}` : `Leaf ${node.leaf_index}`}</span></div>
    <dl className="visual-facts">
      {node.member_id !== null && <div><dt>Member ID</dt><dd>{node.member_id}</dd></div>}
      <div><dt>Public tree key fingerprint</dt><dd>{node.public_key_fingerprint ?? unavailable}</dd></div>
      <div><dt>Local private key presence</dt><dd>{node.has_private_key ? "Held by this client" : "Absent"}</dd></div>
      {node.occupied && <div><dt>Next generation</dt><dd>{node.next_generation ?? unavailable}</dd></div>}
    </dl></>;
}

function TraceCard({side, observation}: {side: "Sender" | "Receiver"; observation?: ObservedMessage}) {
  const trace = observation?.frame.trace;
  return <article className="visual-trace-card" aria-label={side + " trace"}>
    <h3>{side}{observation && ` · ${observation.name}`}</h3>
    {!observation ? <p>{side === "Receiver" ? "Awaiting receipt" : "Send event unavailable"}</p> : trace ? <>
      <span className="visual-chip">Synthetic values</span>
      <div className="visual-step"><span>Input chain · Generation {trace.input_chain.generation}</span>
        <code>{trace.input_chain.value}</code></div>
      <div className="visual-step-arrow">↓ Ratchet step</div>
      <div className="visual-outputs">
        <div className="visual-step"><span>Message key</span><code>{trace.message_key}</code>
          <span>Nonce</span><code>{trace.nonce}</code></div>
        <div className="visual-step"><span>Next chain · Generation {trace.next_chain.generation}</span>
          <code>{trace.next_chain.value}</code></div>
      </div>
    </> : <p>Derivation trace unavailable.</p>}
  </article>;
}

type ClientSession = Subscription & {key: number; clients: [DemoClient, DemoClient]};

function LiveSession({subscription, available}: {
  subscription: ClientSession; available: DemoClient[] | null;
}) {
  const {peers, messages, events} = useProtocolFeed(subscription);
  const [viewer, setViewer] = useState<PeerIndex>(0);
  const [nodeId, setNodeId] = useState<number | null>(null);
  const [messageKey, setMessageKey] = useState("");
  const peer = peers[viewer];
  const clientName = (index: PeerIndex) => peers[index].identity?.display_name ?? subscription.clients[index].display_name;
  const isOffline = (index: PeerIndex) => available !== null
    && !available.some(client => client.alias === subscription.clients[index].alias);
  const snapshot = peer.snapshot;
  const pair = messages.find(message => message.key === messageKey) ?? messages[0];
  const message = pair?.sent?.frame ?? pair?.received?.frame;
  const names = new Map(peers.flatMap(item => item.identity ? [[item.identity.id, item.identity.display_name]] : []));
  const selected = snapshot?.nodes.find(node => node.id === (nodeId ?? snapshot.root_id))
    ?? snapshot?.nodes.find(node => node.id === snapshot.root_id);
  const group = snapshot?.group ?? peers[viewer === 0 ? 1 : 0].snapshot?.group;
  const senderTrace = pair?.sent?.frame.trace;
  const receiverTrace = pair?.received?.frame.trace;

  return <>
    <div className="visual-stats" aria-live="polite">
      <div className="visual-stat"><span>Group</span><strong>{group?.display_name ?? subscription.group}</strong></div>
      <div className="visual-stat"><span>Selected applied epoch</span><strong>{peer.epoch ?? "—"}</strong></div>
      <div className="visual-stat"><span>Transcript index</span><strong>{message?.transcript_index == null ? "—" : "#" + message.transcript_index}</strong></div>
      <div className="visual-stat"><span>Occupied leaves</span><strong>{snapshot?.nodes.filter(node => node.occupied).length ?? "—"}</strong></div>
    </div>
    <div className="visual-layout">
      <section className="visual-panel">
        <div className="visual-panel-heading"><h2>Public ratchet tree</h2>
          <label>View from <select value={viewer} onChange={event => {
            setViewer(event.target.value === "1" ? 1 : 0);
            setNodeId(null);
          }}>
            <option value={0}>{clientName(0)}</option>
            <option value={1}>{clientName(1)}</option>
          </select></label>
        </div>
        {snapshot ? <>
          <p>Epoch {snapshot.epoch} · Labels show each sender’s next generation.</p>
          <RatchetTree snapshot={snapshot} names={names} changed={peer.changed} selected={selected?.id ?? null}
            senderLeaf={message?.epoch === snapshot.epoch ? message.sender_leaf : null} onSelect={setNodeId}/>
          <p className="visual-legend"><span>Mint border · Changed public node</span><span>Violet outline · Sending leaf</span></p>
        </> : <p className="visual-empty">No current tree for this client. {peer.status}.</p>}
        <table className="visual-progress"><caption>Client progress</caption>
          <thead><tr><th>Client</th><th>Applied epoch</th><th>Connection and snapshot</th></tr></thead>
          <tbody>{peers.map((item, index) => <tr key={index}>
            <th scope="row">{clientName(index as PeerIndex)}</th>
            <td>{item.epoch ?? "—"}</td><td><span className={item.status === "Live" ? "visual-live" : ""} role="status">{item.status}</span>
              {isOffline(index as PeerIndex) && <span role="status"> · Offline in directory</span>}</td>
          </tr>)}</tbody>
        </table>
      </section>
      <aside className="visual-aside">
        <section className="visual-panel"><h2>Node details</h2>
          {snapshot && selected ? <NodeDetails node={selected} snapshot={snapshot} names={names}/> : <p>Waiting for a tree snapshot.</p>}
        </section>
        <section className="visual-panel"><h2>Protocol events</h2>
          {events.length ? <ol className="visual-events">{events.map(event => <li key={event.key}>
            {event.title}<small>{event.detail}</small></li>)}</ol> : <p>Events appear here as clients apply them.</p>}
        </section>
      </aside>
    </div>
    <section className="visual-panel visual-traces" aria-label="Message derivation">
      <div className="visual-panel-heading"><h2>Message key derivation</h2>
        {messages.length > 0 && <label>Message <select value={messageKey && pair?.key === messageKey ? messageKey : ""}
          onChange={event => setMessageKey(event.target.value)}>
          <option value="">Latest message</option>
          {messages.map(item => {
            const event = (item.sent ?? item.received)!.frame;
            return <option key={item.key} value={item.key}>
              {event.transcript_index == null ? event.message_id : `#${event.transcript_index}`} · Epoch {event.epoch}
            </option>;
          })}
        </select></label>}
      </div>
      {message ? <>
        <p className="visual-message-meta">Message {message.transcript_index == null ? "index unavailable" : "#" + message.transcript_index}
          {" · "}Epoch {message.epoch} · Generation {message.generation ?? unavailable}</p>
        <p className="visual-message-id">{message.message_id}</p>
        <div className="visual-trace-grid">
          <TraceCard side="Sender" observation={pair.sent}/><TraceCard side="Receiver" observation={pair.received}/>
        </div>
        {senderTrace && receiverTrace && <p className="visual-trace-match" role="status">
          {senderTrace.message_key === receiverTrace.message_key ? "Synthetic message keys match." : "Synthetic message keys differ."}
        </p>}
      </> : <p>Send a message in either chat client to see its trace.</p>}
    </section>
  </>;
}

function ClientSelector({label, clients, selected, other, onChange}: {
  label: string; clients: DemoClient[]; selected: DemoClient | null; other: DemoClient | null;
  onChange: (client: DemoClient | null) => void;
}) {
  const offline = selected && !clients.some(client => client.alias === selected.alias);
  return <label>{label} <select value={selected?.alias ?? ""}
    onChange={event => onChange(clients.find(client => client.alias === event.target.value) ?? null)}>
    <option value="">Choose a client</option>
    {offline && <option value={selected.alias}>{selected.display_name} (offline)</option>}
    {clients.map(client => <option key={client.alias} value={client.alias} disabled={client.alias === other?.alias}>
      {client.display_name}
    </option>)}
  </select></label>;
}

export function Visual() {
  const [group, setGroup] = useState("");
  const [first, setFirst] = useState<DemoClient | null>(null);
  const [second, setSecond] = useState<DemoClient | null>(null);
  const [session, setSession] = useState<ClientSession | null>(null);
  const [error, setError] = useState("");
  const {clients, failed} = useClientDirectory();
  const choices = clients ?? [];

  function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const groupId = group.trim();
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(groupId)) {
      setError("Enter the group ID shown by Copy group ID in a chat client.");
      return;
    }
    const firstClient = choices.find(client => client.alias === first?.alias);
    const secondClient = choices.find(client => client.alias === second?.alias);
    if (!firstClient || !secondClient || firstClient.alias === secondClient.alias) {
      setError("Choose two different online clients.");
      return;
    }
    setError("");
    setSession(previous => ({
      key: (previous?.key ?? 0) + 1, group: groupId,
      urls: [feedUrl(firstClient), feedUrl(secondClient)], clients: [firstClient, secondClient],
    }));
  }

  return <div className="visual-page">
    <main className="visual-main">
      <header className="visual-hero">
        <h1>Live protocol view</h1>
        <p>Follow each client’s ratchet tree, applied epochs, and message key derivation.</p>
      </header>
      <form className="visual-controls" onSubmit={connect}>
        <label>Group ID <input value={group} onChange={event => setGroup(event.target.value)} placeholder="Paste a shared group ID" autoComplete="off" spellCheck={false}/></label>
        <ClientSelector label="Client 1" clients={choices} selected={first} other={second} onChange={setFirst}/>
        <ClientSelector label="Client 2" clients={choices} selected={second} other={first} onChange={setSecond}/>
        <button type="submit">{session ? "Apply connection" : "Connect"}</button>
      </form>
      {failed && <p className="visual-error" role="status">Client directory unavailable. Check that the Inspector backend is running. This page will retry automatically.</p>}
      {!failed && clients === null && <p role="status">Loading demo clients…</p>}
      {!failed && clients?.length === 0 && <p role="status">No demo clients are registered. Start the Compose demo clients with the protocol feed enabled and a shared registration key. This page will refresh automatically.</p>}
      {error && <p className="visual-error" role="alert">{error}</p>}
      {session ? <LiveSession key={session.key} subscription={session} available={clients}/> : <section className="visual-panel visual-empty">
        <h2>Connect two clients</h2>
        <p>Use <strong>Copy group ID</strong> in chat, then choose two clients in that group.</p>
      </section>}
    </main>
  </div>;
}
