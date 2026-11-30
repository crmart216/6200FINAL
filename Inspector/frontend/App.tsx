import {useRef, useState, type ClipboardEvent, type FormEvent} from "react";

type CiphertextRow = {
  transcript_index: number;
  message_id: string;
  ciphertext: string;
};
type DecryptedRow = {
  message_id: string;
  sender: string | null;
  plaintext: string | null;
  error: string | null;
};

async function request<T>(path: string, options: RequestInit): Promise<T> {
  const response = await fetch(path, {...options, cache: "no-store"});
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The Inspector rejected the request.");
  return data as T;
}

export function App() {
  const [group, setGroup] = useState("");
  const [transcript, setTranscript] = useState<CiphertextRow[] | null>(null);
  const [decrypted, setDecrypted] = useState<Map<string, DecryptedRow>>(new Map());
  const [key, setKey] = useState("");
  const [nonce, setNonce] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"loading" | "decrypting" | null>(null);
  const pending = useRef<AbortController | null>(null);

  function changeGroup(value: string) {
    pending.current?.abort();
    setGroup(value);
    setTranscript(null);
    setDecrypted(new Map());
    setError("");
    setBusy(null);
    setKey("");
    setNonce("");
  }

  function pastePair(event: ClipboardEvent<HTMLInputElement>) {
    try {
      const pair = JSON.parse(event.clipboardData.getData("text/plain"));
      if (typeof pair?.key === "string" && typeof pair?.nonce === "string") {
        event.preventDefault();
        setKey(pair.key);
        setNonce(pair.nonce);
      }
    } catch {
      // A single Base64 value is inserted by the normal paste action.
    }
  }

  async function perform(kind: "loading" | "decrypting") {
    const groupId = group.trim();
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(groupId)) {
      setError("Enter the group ID shown by Copy group ID in the chat client.");
      return;
    }
    pending.current?.abort();
    const operation = new AbortController();
    pending.current = operation;
    const base = "/inspector/groups/" + encodeURIComponent(groupId);
    setBusy(kind);
    setError("");
    setDecrypted(new Map());
    try {
      if (kind === "loading") {
        setTranscript(null);
        const rows = await request<CiphertextRow[]>(base + "/transcript", {signal: operation.signal});
        if (!operation.signal.aborted) setTranscript(rows);
      } else {
        const last = transcript?.at(-1);
        if (!last) return;
        const rows = await request<DecryptedRow[]>(base + "/decrypt?through=" + last.transcript_index, {
          method: "POST", signal: operation.signal, headers: {"Content-Type": "application/json"},
          body: JSON.stringify({key, nonce}),
        });
        if (!operation.signal.aborted) setDecrypted(new Map(rows.map(row => [row.message_id, row])));
      }
    } catch (failure) {
      if (!operation.signal.aborted) {
        setError(failure instanceof TypeError || failure instanceof SyntaxError
          ? "Could not read the Inspector response. Check that the demo is running."
          : failure instanceof Error ? failure.message : "The inspection failed.");
      }
    } finally {
      if (!operation.signal.aborted) setBusy(null);
    }
  }

  function inspect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void perform("loading");
  }

  function decrypt(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void perform("decrypting");
  }

  return <div className="transcript-app">
    <header className="inspector-brand">6200 Foward-Secure Group Messaging</header>
    <main>
      <h1>Malory's Message Decryption Tool</h1>
      <section>
        <form onSubmit={inspect}>
          <label>Group chat ID<input value={group} onChange={event => changeGroup(event.target.value)}
            autoComplete="off" spellCheck={false}/></label>
          <button disabled={busy !== null || !group.trim()}>Inspect Encrypted Messages</button>
        </form>
      </section>
      {busy && <p role="status">{busy === "loading" ? "Loading encrypted messages…" : "Decrypting transcript…"}</p>}
      {error && <p role="alert">{error}</p>}
      {transcript && <section>
        <h2>Encrypted transcript</h2>
        {transcript.length === 0 ? <p>No encrypted messages have been archived in this group.</p> : <>
          <form onSubmit={decrypt}>
            <p>Paste the copied JSON into Group key, or enter the two Base64 values individually.</p>
            <div className="pair-fields">
              <label>Group key<input type="password" value={key} onPaste={pastePair}
                onChange={event => setKey(event.target.value)} autoComplete="off" spellCheck={false}/></label>
              <label>Nonce<input type="password" value={nonce}
                onChange={event => setNonce(event.target.value)} autoComplete="off" spellCheck={false}/></label>
            </div>
            <button disabled={busy !== null || !key.trim() || !nonce.trim()}>Decrypt</button>
          </form>
          <div className="scroll"><table>
            <thead><tr><th>Index</th><th>Original ciphertext</th><th>Decryption result</th></tr></thead>
            <tbody>{transcript.map(row => {
              const result = decrypted.get(row.message_id);
              return <tr key={row.message_id}>
                <th scope="row">#{row.transcript_index}</th><td className="ciphertext">{row.ciphertext}</td>
                <td>{result?.error ? <span className="error">{result.error}</span> : result ? <>
                  <strong className="success">{result.sender}</strong><div className="plaintext">{result.plaintext}</div>
                </> : "Encrypted"}</td>
              </tr>;
            })}</tbody>
          </table></div>
        </>}
      </section>}
    </main>
  </div>;
}
