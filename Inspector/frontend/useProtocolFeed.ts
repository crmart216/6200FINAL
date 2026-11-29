import {useEffect, useState} from "react";
import {type Identity, type Message, type Snapshot, parseFrame} from "./protocol";

export type PeerIndex = 0 | 1;
type Peer = {
  status: string; identity: Identity | null; epoch: number | null; snapshot: Snapshot | null; changed: number[];
};
export type ObservedMessage = {name: string; frame: Message};
export type MessagePair = {key: string; sent?: ObservedMessage; received?: ObservedMessage};
type EventRow = {key: string; title: string; detail: string};
type View = {peers: [Peer, Peer]; messages: MessagePair[]; events: EventRow[]};
export type Subscription = {group: string; urls: [string, string]};

const emptyPeer: Peer = {status: "Connecting", identity: null, epoch: null, snapshot: null, changed: []};
export const peerLabel = (index: PeerIndex) => `Client ${index + 1}`;

export function useProtocolFeed({group, urls}: Subscription): View {
  const [view, setView] = useState<View>({peers: [emptyPeer, emptyPeer], messages: [], events: []});

  useEffect(() => {
    function watchPeer(index: PeerIndex) {
      let active = true;
      let current: WebSocket | null = null;
      let retry: number | undefined;
      let deadline: number | undefined;
      let delay = 400;

      function updatePeer(change: Partial<Peer>) {
        setView(previous => {
          const peers: View["peers"] = [...previous.peers];
          peers[index] = {...peers[index], ...change};
          return {...previous, peers};
        });
      }

      function reset(socket: WebSocket, reason: string, reconnect: boolean) {
        if (!active || current !== socket) return;
        current = null;
        window.clearTimeout(deadline);
        // Invalidate handlers before closing. The close event must not schedule a second retry.
        socket.close();
        updatePeer({status: reason, epoch: null, snapshot: null, changed: []});
        if (reconnect) {
          retry = window.setTimeout(connect, delay);
          delay = Math.min(delay * 2, 5000);
        }
      }

      function connect() {
        if (!active) return;
        let socket: WebSocket;
        try { socket = new WebSocket(urls[index]); }
        catch { updatePeer({status: "Unable to open WebSocket"}); return; }
        current = socket;
        let stream: string | null = null;
        let sequence = 0;
        let ready = false;
        let identity: Identity | null = null;
        let epoch: number | null = null;
        deadline = window.setTimeout(() => reset(socket, "Snapshot timed out · Reconnecting", true), 8000);
        socket.addEventListener("open", () => {
          if (!active || current !== socket) return;
          updatePeer({status: "Waiting for snapshot"});
          socket.send(JSON.stringify({version: 1, type: "subscribe", group_id: group}));
        });
        socket.addEventListener("close", () => reset(socket, "Disconnected · Reconnecting", true));
        socket.addEventListener("error", () => reset(socket, "Connection failed · Reconnecting", true));
        socket.addEventListener("message", event => {
          if (!active || current !== socket) return;
          const frame = parseFrame(event.data);
          if (!frame || frame.sequence !== sequence + 1 || (stream !== null && stream !== frame.stream_id)) {
            reset(socket, "Stream interrupted · Reconnecting", true);
            return;
          }
          stream = frame.stream_id;
          sequence = frame.sequence;
          if (frame.type === "error") {
            const recoverable = frame.code === "event_gap" || frame.code === "snapshot_unavailable";
            reset(socket, recoverable ? `${frame.message} Reconnecting…` : frame.message, recoverable);
            return;
          }
          if (frame.type === "snapshot") {
            if (ready || frame.snapshot.group.id !== group) {
              reset(socket, "Unexpected snapshot · Reconnecting", true);
              return;
            }
            ready = true;
            identity = frame.snapshot.client;
            epoch = frame.snapshot.epoch;
            window.clearTimeout(deadline);
            delay = 400;
            updatePeer({identity, epoch, snapshot: frame.snapshot, changed: [], status: "Live"});
            return;
          }
          if (!ready || frame.group_id !== group) {
            reset(socket, "Snapshot required · Reconnecting", true);
            return;
          }
          if (frame.type === "epoch_applied" && frame.snapshot
              && (frame.snapshot.group.id !== group || frame.snapshot.client.id !== identity?.id
                  || frame.snapshot.epoch !== frame.epoch)) {
            reset(socket, "Unexpected epoch snapshot · Reconnecting", true);
            return;
          }

          const name = identity?.display_name ?? peerLabel(index);
          const key = `${index}/${frame.stream_id}/${frame.sequence}`;
          if (frame.type === "epoch_applied") {
            if (frame.previous_epoch !== epoch) {
              reset(socket, "Epoch interrupted · Reconnecting", true);
              return;
            }
            epoch = frame.epoch;
          }
          setView(previous => {
            const peers: View["peers"] = [...previous.peers];
            const peer = peers[index];
            let messages = previous.messages;
            let row: EventRow;
            if (frame.type === "epoch_applied") {
              peers[index] = {...peer, epoch: frame.epoch, snapshot: frame.snapshot,
                changed: frame.changed_public_node_ids ?? [], status: frame.snapshot ? "Live" : "Removed from group"};
              row = {key, title: `${name} applied epoch ${frame.epoch}`,
                detail: frame.snapshot ? `Previous epoch ${frame.previous_epoch ?? "unavailable"}` : "Local tree unavailable"};
            } else {
              const snapshot = peer.snapshot;
              const generation = frame.trace?.next_chain.generation ?? (frame.generation === null ? null : frame.generation + 1);
              if (snapshot?.epoch === frame.epoch && generation !== null && frame.sender_leaf !== null) {
                peers[index] = {...peer, snapshot: {...snapshot, nodes: snapshot.nodes.map(node =>
                  node.leaf_index === frame.sender_leaf
                    ? {...node, next_generation: Math.max(node.next_generation ?? 0, generation)}
                    : node)}};
              }
              const pairKey = JSON.stringify([frame.group_id, frame.message_id]);
              const known = messages.find(message => message.key === pairKey);
              const side = frame.type === "message_sent" ? "sent" : "received";
              const pair = {...known, key: pairKey, [side]: {name, frame}};
              messages = known ? messages.map(message => message.key === pairKey ? pair : message)
                : [pair, ...messages].slice(0, 48);
              row = {key, title: `${name} ${side} message ${frame.transcript_index === null ? frame.message_id : "#" + frame.transcript_index}`,
                detail: `Epoch ${frame.epoch} · Generation ${frame.generation ?? "unavailable"}`};
            }
            return {peers, messages, events: [row, ...previous.events].slice(0, 30)};
          });
        });
      }
      connect();
      return () => {
        active = false;
        window.clearTimeout(retry);
        window.clearTimeout(deadline);
        current?.close();
        current = null;
      };
    }

    const stopFirst = watchPeer(0);
    const stopSecond = watchPeer(1);
    return () => { stopFirst(); stopSecond(); };
  }, [group, urls]);

  return view;
}
