# Durable membership delivery

All three endpoints require the account's bearer token.

## Publish an Add or Remove

The founder sends `PUT /api/groups/{group_id}/epochs/{epoch}` with
`member_user_ids` for the next consecutive epoch. An Add also supplies the
claimed `invitation_id`. For durable delivery, include:

```json
{
  "member_user_ids": ["alice", "bob"],
  "invitation_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "membership": {
    "leaf_user_ids": ["alice", "bob"],
    "deliveries": [
      {
        "delivery_id": "199efcec-c3e2-4533-8567-fde4f74a3dbe",
        "recipient_user_id": "bob",
        "kind": "welcome",
        "payload": "<standard Base64 of the encrypted Welcome artifact>"
      }
    ]
  }
}
```

A durable publication adds or removes one member. Leaf zero is the founder.
An Add appends a leaf. A Remove leaves a null slot and omits the invitation
ID. Continuing members other than the founder each receive a `commit`.
The joining member receives a `welcome`. The removed member receives a
`removed` notice with an empty payload. The server enforces these recipient
sets. Clients verify and apply the signed Commit or encrypted Welcome with
Security. Private snapshots and unencrypted epoch secrets stay in SQLite.

The roster, deliveries, and invitation completion commit together. Repeating
the same request returns the saved epoch even after recipients have
acknowledged it. Reusing an epoch with different contents or reusing a
delivery ID for another publication returns 409. Legacy roster-only updates
remain available for groups that have never published a durable epoch.
Durable publication starts at epoch one so there is an established leaf
mapping for every subsequent update.

## Replay and acknowledge

`GET /api/membership-inbox` returns pending deliveries for the authenticated
recipient in group and epoch order. Each entry includes the delivery's ID,
recipient, kind, and Base64 payload, plus `group_id`, `group_name`,
`founder_user_id`, `epoch`, `leaf_user_ids`, and nullable
`invitation_id` and `package_id`. The package ID is present for a Welcome.

Clients defer deliveries with missing prerequisites. Once a client saves
the applied state and delivery receipt in one local transaction,
`PUT /api/membership-inbox/{delivery_id}/ack` returns 204. Repeating the
acknowledgment returns 204. Another recipient gets 404. A delivery stays
pending until acknowledgment. The server retains acknowledged records to
check exact publication retries.

This protocol supports manual **Sync membership** for Add and Remove.
Application messaging, automatic epoch rotation, and live WebSocket
delivery are outside this milestone. The post-genesis snapshot codec
rejects a state with sender ratchet progress.
