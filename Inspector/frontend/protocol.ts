export type Identity = {id: string; display_name: string};
export type TreeNode = {
  id: number; parent_id: number | null; left_id: number | null; right_id: number | null;
  leaf_index: number | null; occupied: boolean | null; member_id: string | null;
  public_key_fingerprint: string | null; has_private_key: boolean; next_generation: number | null;
};
export type Snapshot = {client: Identity; group: Identity; epoch: number; root_id: number | null; nodes: TreeNode[]};
type Chain = {generation: number; value: string};
export type Trace = {kind: "synthetic"; input_chain: Chain; next_chain: Chain; message_key: string; nonce: string};
type Envelope = {version: 1; stream_id: string; sequence: number};
export type Message = Envelope & {
  type: "message_sent" | "message_received"; group_id: string; message_id: string; epoch: number;
  sender_leaf: number | null; generation: number | null; transcript_index: number | null; trace: Trace | null;
};
type Epoch = Envelope & {
  type: "epoch_applied"; group_id: string; previous_epoch: number | null; epoch: number;
  snapshot: Snapshot | null; changed_public_node_ids: number[] | null;
};
type Frame = Message | Epoch | (Envelope & {type: "snapshot"; snapshot: Snapshot})
  | (Envelope & {type: "error"; code: string; message: string});

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const counter = (v: unknown): v is number => typeof v === "number" && Number.isSafeInteger(v) && v >= 0;
const numberOrNull = (v: unknown) => v === null || counter(v);
const string = (v: unknown): v is string => typeof v === "string";
const textOrNull = (v: unknown) => v === null || string(v);
const identity = (v: unknown) => record(v) && string(v.id) && string(v.display_name);
const node = (v: unknown) => record(v) && counter(v.id) && numberOrNull(v.parent_id)
  && numberOrNull(v.left_id) && numberOrNull(v.right_id) && numberOrNull(v.leaf_index)
  && (v.occupied === null || typeof v.occupied === "boolean") && textOrNull(v.member_id)
  && textOrNull(v.public_key_fingerprint) && typeof v.has_private_key === "boolean" && numberOrNull(v.next_generation);
const snapshot = (v: unknown): v is Snapshot => record(v) && identity(v.client) && identity(v.group)
  && counter(v.epoch) && numberOrNull(v.root_id) && Array.isArray(v.nodes) && v.nodes.every(node);
const chain = (v: unknown) => record(v) && counter(v.generation) && string(v.value);
const trace = (v: unknown) => record(v) && v.kind === "synthetic" && chain(v.input_chain) && chain(v.next_chain)
  && string(v.message_key) && string(v.nonce);

export function parseFrame(data: unknown): Frame | null {
  if (!string(data)) return null;
  let frame: unknown;
  try { frame = JSON.parse(data); } catch { return null; }
  if (!record(frame) || frame.version !== 1 || !string(frame.stream_id) || !frame.stream_id
      || !counter(frame.sequence) || frame.sequence === 0) return null;
  switch (frame.type) {
    case "snapshot":
      return snapshot(frame.snapshot) ? frame as Frame : null;
    case "error":
      return string(frame.code) && string(frame.message) ? frame as Frame : null;
    case "epoch_applied":
      return string(frame.group_id) && counter(frame.epoch) && numberOrNull(frame.previous_epoch)
        && (frame.snapshot === null || snapshot(frame.snapshot))
        && (frame.changed_public_node_ids === null
          || (Array.isArray(frame.changed_public_node_ids) && frame.changed_public_node_ids.every(counter)))
        ? frame as Frame : null;
    case "message_sent":
    case "message_received":
      return string(frame.group_id) && string(frame.message_id) && counter(frame.epoch)
        && numberOrNull(frame.sender_leaf) && numberOrNull(frame.generation) && numberOrNull(frame.transcript_index)
        && (frame.trace === null || trace(frame.trace)) ? frame as Frame : null;
    default:
      return null;
  }
}

export function endpoint(value: string): string | null {
  try {
    const url = new URL(value.trim());
    return (url.protocol === "ws:" || url.protocol === "wss:") && url.hostname
      && !url.username && !url.password && !url.hash ? url.href : null;
  } catch {
    return null;
  }
}
