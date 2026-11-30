# Durable membership delivery

The founder publishes the next consecutive roster revision with
`PUT /api/groups/{group_id}/epochs/{epoch}`. The existing `epoch` field
identifies the roster used to authorize an archive entry. For a member
addition, publish the claimed invitation ID with the new roster.

The publication includes `member_user_ids` and a `membership` object with
`leaf_user_ids` and `deliveries`. Slots remain stable and `null` marks a
vacancy. A new member receives a `welcome` encrypted for that invitation
package and signed by the founder. Continuing members receive a `commit`
with the founder's signature on the new roster and its context. A removed
member receives a `removed` delivery with an empty payload. PostgreSQL stores
these delivery artifacts without the raw group key or nonce.

Roster publication, delivery records, and invitation completion commit in one
transaction. Retry a published revision with the same roster, invitation ID,
delivery IDs, and payloads. Recipients use `GET /api/membership-inbox` and
acknowledge a delivery with `PUT /api/membership-inbox/{delivery_id}/ack`
after saving the update locally. The inbox serves only the authenticated
recipient.

## Archive ordering

The group row lock serializes new archive writes and roster publication.
The server assigns monotonically increasing transcript indexes across
membership changes. An authorized, exact retry returns its first receipt.
A new upload for a closed revision returns HTTP 409 with
`X-Archive-Rejection: epoch-closed`. Current roster membership is required
even for a retry.

`GET /api/groups/{group_id}/messages/status?epoch=N` returns the active
revision, requested revision, and accepted count. The ordinary transcript
and ciphertext reads enforce current and historical membership. SQLite
retains the applied roster metadata needed to verify historical senders.
The group key and nonce stay the same when membership changes.
The existing `encrypted_sender_data` wire field carries the authenticated
group, revision, and message ID header. The sender information, signature,
and body are encrypted together.
