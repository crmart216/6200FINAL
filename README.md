Here you will find the starting code that Zaeya made for our project. 
There are two branches in their final state

- Final-Insecure-State uses one fixed key and nonce per group. The demo shows how capturing that pair at time T lets the observer decrypt messages sent both before and after T.
- Final-Secure-State uses per-sender ratchets and epoch rekeying. The demo shows how a capture taken just after rotation can decrypt subsequent messages in that epoch while earlier messages remain encrypted.
