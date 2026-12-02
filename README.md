# dispatchly

Real-time delivery dispatch and tracking backend built with **Django Channels (WebSockets)**, async Django, Celery on **RabbitMQ**, and **OpenID Connect** login.

A customer places an order, a dispatcher assigns the nearest available rider, and from then on the customer's app gets live pushes: status changes, and the rider's GPS position with distance and ETA, all over one authenticated WebSocket.

```mermaid
sequenceDiagram
  participant Cust as Customer app
  participant API as Django (ASGI / Daphne)
  participant L as Redis channel layer
  participant Rider as Rider app
  participant Q as RabbitMQ → Celery worker
  Cust->>API: WS /ws/orders/42/?token=JWT
  API-->>Cust: snapshot {status: pending}
  Note over API: POST /api/orders/42/assign/ (dispatcher)<br/>SELECT ... FOR UPDATE SKIP LOCKED → nearest rider
  API->>L: group_send order.42 (on commit)
  L-->>Cust: {status: assigned, rider_id}
  Rider->>API: WS /ws/rider/ {type: location, lat, lng}
  API->>L: group_send order.42
  L-->>Cust: {type: location, distance_km, eta_minutes}
  Rider->>API: POST transition → delivered
  API->>Q: notify_customer.delay(42)
  L-->>Cust: {status: delivered}
```

## What's interesting in here

**Real-time and async**
- **Two WebSocket consumers** (`delivery/consumers.py`): a read-only tracking feed per order, and the rider's channel for GPS pings and availability. Fan-out goes through the Redis channel layer, so it works across any number of ASGI workers.
- **JWT auth on the WebSocket handshake** (`accounts/ws_auth.py`), using the same short-lived access token as the REST API. Close codes `4401` and `4403` distinguish unauthenticated from forbidden, and "not your order" looks identical to "doesn't exist".
- **Broadcasts fire on `transaction.on_commit`**, so clients never see a status that later rolls back.
- **Location throttling**: an atomic `cache.aadd` in Redis caps each rider at one accepted ping per second across all workers. Phones on flaky networks burst-resend, and this sheds that load before it hits Postgres.
- **A native async Django view** (`/api/riders/nearby/`) uses the ORM's `async for`. DRF is sync-only, so this view shows the async path working alongside it.

**Correctness under concurrency**
- **Dispatching uses `SELECT ... FOR UPDATE SKIP LOCKED`**. Two dispatchers assigning two orders at the same instant lock different riders instead of double-booking the nearest one or deadlocking. Riders are ranked by distance in SQL, and anyone who hasn't pinged in 2 minutes is excluded.
- **An explicit state machine** (`delivery/services.py`) defines the allowed transitions, who may perform each one (only the assigned rider can mark picked up or delivered), row locks, an append-only `OrderEvent` audit trail, and rider release on delivery or cancellation.

**Auth**
- **OpenID Connect** (Authorization Code + PKCE) via Authlib works with Google, Entra ID, Keycloak or Auth0. The library validates state, nonce, the ID-token signature (JWKS), the issuer, the audience and the expiry. Users are matched on `(iss, sub)`, never email alone. An existing account is auto-linked **only if the provider says the email is verified**, which prevents account takeover through an unverified email. Login ends by issuing the app's own JWT pair.

**Background work**
- **Celery runs on RabbitMQ** with `acks_late`, so a worker crash mid-task means redelivery rather than a lost notification. Tasks retry with exponential backoff.

## Tests

21 tests run against real PostgreSQL, using Channels' `WebsocketCommunicator` for socket flows:

- WebSocket auth rejection codes, live status pushes, location and ETA streaming, throttling, and input validation
- REST to WebSocket: a status change through the API arrives on the customer's open socket
- nearest-rider selection, stale and busy riders excluded, illegal transitions, per-role permissions, the full lifecycle including the Celery email
- the OIDC redirect (PKCE, state, nonce), first login, repeat login, and verified vs unverified email linking
- the async staff-only view

```bash
pip install -r requirements-dev.txt
POSTGRES_HOST=localhost pytest
```

## Run it

```bash
docker compose up --build    # API + WebSockets on :8000, RabbitMQ UI on :15672
```

| Endpoint | Who |
|---|---|
| `POST /api/auth/token/` · `GET /api/auth/oidc/login/` | anyone |
| `POST /api/orders/` · `GET /api/orders/{id}/` | customer |
| `POST /api/orders/{id}/assign/` · `GET /api/riders/nearby/?lat=&lng=` | dispatcher (staff) |
| `POST /api/orders/{id}/transition/` `{"status": "picked_up" \| "delivered" \| "cancelled"}` | rider / customer |
| `WS /ws/orders/{id}/?token=` | customer, assigned rider, staff |
| `WS /ws/rider/?token=` → `{"type": "location", "lat", "lng"}`, `{"type": "availability", "available"}` | rider |

## Stack

Python 3.12 · Django 5.1 · Django Channels 4 · Daphne · DRF · SimpleJWT · Authlib (OIDC) · Celery · RabbitMQ · Redis · PostgreSQL 16 · Docker · GitHub Actions
