# Local transcript inspector

Use a dedicated demo database and one inspector process per run. The local backend
sends the environment-configured demo key in X-Demo-Key only to GET /api/groups/
and GET /api/groups/{group_id}/messages. The group list carries display names,
active epochs and committed high-water marks. The second read returns archived
envelopes ordered by transcript_index. Ordinary bearer reads keep their
membership-scoped list of transcript indexes, UUIDs and epochs.

With senders paused, Bob's worker registers the current epoch's receive state.
The local service issues a random token referencing an immutable in-memory capture.
The browser submits the token in a request body. Restarting the service discards
all captures. The capture cutoff includes the last committed index at T. For a
cutoff of seven, #7 is Before T and #8 is After T.

Each row records its boundary label independently of the authenticated result.
Only Decrypted carries recovered text. Authentication failed records a failed
cryptographic check. Could not test covers missing packets or chain context.
Malformed local requests return 422, invalid or expired tokens 401, run/group
mismatches or stale epochs 409, unknown groups 404 and upstream failures 502.
