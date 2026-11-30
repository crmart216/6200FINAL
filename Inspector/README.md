# Malory's Message Decryption Tool

Run the [disposable demo](../README.md#run-the-demo) with `ENABLE_DEMO=true`
and open `http://127.0.0.1:8766/`. The server grants the Inspector a
demo-scoped ciphertext read. Ordinary archive reads still require current
membership and membership in the roster that authorized each message.

## Demonstrate disclosure at T

1. Have Alice create a group and invite Bob. Accept the invitation in Bob's
   client. Complete the join from Alice's client and sync Bob's membership.
2. Open the group's chat on both clients. Send two messages as Alice and
   two as Bob. Confirm that both clients see the transcript. Use **Copy
   group ID** to get the ID.
3. Enter the ID in the Inspector and click **Inspect Encrypted Messages**.
   Confirm that the four encrypted rows appear in archive order.
4. At time T, click **Copy demo capture** in either client's chat. Paste the
   copied JSON into **Group key** in the Inspector. It fills both inputs with
   the standard Base64 key and nonce. Click **Decrypt**. All four messages
   should open.
5. Send eight more messages, alternating senders. This takes the total above
   the former seven-message rotation limit. Click **Inspect Encrypted
   Messages** again with the same group ID, then click **Decrypt** again. All
   12 messages should open using the original pair.
6. Restart Bob with the same client data and verify the same pair and ordered
   history return. Remove Bob and have Alice send a message. Bob loses
   ordinary archive access. The original pair can still decrypt that
   ciphertext in the Inspector after reloading.
7. Try a different group, a valid-looking unknown group ID, a malformed
   Base64 field, and a different key or nonce of the correct length. Expect
   an empty transcript for a new group, an unknown-group error, an input
   error, and per-row authentication failures respectively.

The capture JSON has exactly two fields, `key` and `nonce`. They encode a
32-byte AES key and a 12-byte nonce. The Inspector keeps the pair in page
memory. Changing the group clears the pair and the displayed results.
Keep the demo on a disposable deployment and clear the clipboard afterward.

Run the frontend and PostgreSQL-backed Inspector checks with
`python run_all_tests.py` from the repository root. Set `RUN_INSPECTOR_TK=1`
in a graphical session to exercise the Tk capture button during the rehearsal.
