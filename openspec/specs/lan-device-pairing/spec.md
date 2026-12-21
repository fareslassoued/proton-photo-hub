# lan-device-pairing Specification

## Purpose

Allows frictionless access from the local host PC browser while protecting non-loopback local-network access with short-lived PIN/QR-issued, revocable Pairing Tokens for future Google TV and smartphone clients.

## Requirements

### Requirement: Loopback host access without login
The system SHALL allow requests originating directly from loopback addresses (`127.0.0.1` or `::1`) to access hub endpoints without a Pairing Token. The system MUST determine loopback origin from the direct client socket address and ignore client-supplied forwarding headers.

#### Scenario: Local PC browser accesses hub directly
- **WHEN** a browser on the host PC sends a request from socket address `127.0.0.1` with no Pairing Token
- **THEN** the hub processes the request normally without prompting for login

#### Scenario: Spoofed forwarding header blocked
- **WHEN** a non-loopback LAN client sends a request containing `X-Forwarded-For: 127.0.0.1` and no valid Pairing Token
- **THEN** the hub rejects the request with HTTP 401 Unauthorized

### Requirement: PIN and QR Pairing Token issuance for LAN clients
The system SHALL reject unauthenticated requests from non-loopback addresses and allow the host PC to generate a short-lived, single-use 6-digit PIN and corresponding QR pairing payload. Exchanging a valid unexpired PIN SHALL issue a named Pairing Token whose secret is stored only as a cryptographic hash, return the token in the JSON response for native/API clients, and set an `HttpOnly`, `SameSite=Lax`, `Path=/` session cookie for paired browser clients.

#### Scenario: Successful LAN device pairing
- **WHEN** the host creates a pairing PIN and a LAN client exchanges that PIN with device name "Living Room TV" before expiry
- **THEN** the hub returns a Pairing Token in JSON, sets the `HttpOnly` `SameSite=Lax` pairing cookie, invalidates the PIN against reuse, and accepts subsequent LAN requests authenticated via either `Authorization: Bearer` or the pairing cookie

#### Scenario: Expired or reused PIN rejected
- **WHEN** a LAN client submits a pairing PIN that has already been redeemed or has expired
- **THEN** the hub rejects the exchange with HTTP 401 Unauthorized and does not issue a Pairing Token or set a pairing cookie

#### Scenario: Paired browser checks session and logs out cleanly
- **WHEN** a paired browser queries `GET /api/v1/pairing/session` and later calls `POST /api/v1/pairing/logout`
- **THEN** the session endpoint reports `authenticated: true` with `mode: "paired"` before logout, and logout clears the `HttpOnly` cookie and revokes that device's Pairing Token immediately

### Requirement: Paired device management and revocation
The system SHALL list all paired devices with their name, creation timestamp, last-used timestamp, and revocation status, and SHALL allow the host to revoke any Pairing Token with immediate effect.

#### Scenario: Revoked device immediately loses access
- **WHEN** the host revokes the Pairing Token for "Living Room TV"
- **THEN** the very next request using that Pairing Token is rejected with HTTP 401 Unauthorized

### Requirement: Query-token rejection and cookie CSRF protection
The system MUST NOT accept Pairing Tokens in URL query parameters (`?token=`) on any endpoint, and SHALL reject cross-site state-changing requests authenticated via the pairing cookie.

#### Scenario: Media request with query token rejected on LAN
- **WHEN** a non-loopback LAN client requests `/api/v1/media/{uid}/thumbnail?token=<valid_token>` without a valid `Authorization: Bearer` header or pairing cookie
- **THEN** the hub rejects the request with HTTP 401 Unauthorized

#### Scenario: Cross-site cookie mutation rejected
- **WHEN** a non-loopback LAN client sends a `POST`, `PATCH`, or `DELETE` request authenticated only by the pairing cookie with `Sec-Fetch-Site: cross-site` or a mismatched `Origin` host
- **THEN** the hub rejects the request with HTTP 403 Forbidden
