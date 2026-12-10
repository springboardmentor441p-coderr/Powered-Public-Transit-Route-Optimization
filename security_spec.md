# Security Specification — RouteRanker Firestore Rules

## 1. Data Invariants
1. User profiles (`/users/{userId}`) are strictly private to the owning verified user (`request.auth.uid == userId`) or platform admin (`rkeerthivasan03@gmail.com` with `email_verified == true`), and users cannot self-assign `admin` roles.
2. Scenarios (`/scenarios/{scenarioId}`), Replay Sessions (`/replay_sessions/{sessionId}`), and Dataset Manifests (`/dataset_manifests/{manifestId}`) require `request.auth.uid == ownerId`, verified email, strict key allowlisting (`hasAll` + `hasOnly`), bounded string lengths, and server-enforced `request.time` timestamps.
3. Immutable ownership (`ownerId`) and creation timestamps (`createdAt`) cannot be altered on updates.
4. List queries strictly enforce `resource.data.ownerId == request.auth.uid` so no client can scrape other users' documents.

## 2. Adversarial Test Payloads ("Dirty Dozen")
1. **Unauthenticated read on `/users/u1`**: Denied (`request.auth == null`).
2. **Cross-user get on `/users/otherUid`**: Denied (`request.auth.uid != userId`).
3. **Self-assigned admin role on `/users/u1` create**: Denied (`role` enum only allows `'planner'` or `'analyst'`).
4. **Shadow field (`isAdmin: true`) injected on `/scenarios/s1` create**: Denied (`hasOnly` rejects unknown keys).
5. **Owner spoofing (`ownerId: 'victim'`) on `/scenarios/s1` create**: Denied (`ownerId == request.auth.uid`).
6. **Backdated `createdAt` on `/scenarios/s1` create**: Denied (`createdAt == request.time`).
7. **Oversized ID (`>128` chars or invalid chars) on `/scenarios/{id}`**: Denied (`isValidId`).
8. **Blanket list query on `/scenarios` without `where('ownerId', '==', uid)`**: Denied (`resource.data.ownerId == request.auth.uid`).
9. **Mutating `ownerId` during `/replay_sessions/r1` update**: Denied (`incoming().ownerId == existing().ownerId`).
10. **Invalid status transition value (`status: 'hacked'`) on `/replay_sessions/r1`**: Denied (enum check).
11. **Type poisoning (`speed: "fast"`) on `/replay_sessions/r1` update**: Denied (`data.speed is number`).
12. **Unverified email spoofing admin email**: Denied (`request.auth.token.email_verified == true`).
