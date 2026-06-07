# Remote Deployment

This guide covers the optional remote Streamable HTTP deployment path for KSeF MCP.
The personal default remains local stdio. Use remote mode only when a cloud MCP client, such as
ChatGPT Apps or Claude.ai, must reach the server over HTTPS.

The current implementation is an OAuth 2.1 resource server. It validates bearer JWTs against a
configured issuer, audience, JWKS URL, and required scope. It does not issue tokens, host login
pages, perform PKCE, implement Client ID Metadata Documents, or implement Dynamic Client
Registration. Those authorization-server responsibilities must stay with an external provider or
hosting platform.

## Current Primary Sources

Checked on 2026-06-07:

- MCP authorization draft:
  `https://modelcontextprotocol.io/specification/draft/basic/authorization`
- MCP Python SDK authorization docs:
  `https://py.sdk.modelcontextprotocol.io/authorization/`
- OpenAI remote MCP and ChatGPT developer-mode docs:
  `https://developers.openai.com/api/docs/mcp`
  and `https://developers.openai.com/api/docs/guides/developer-mode`
- Cloudflare remote MCP and security docs:
  `https://developers.cloudflare.com/agents/model-context-protocol/guides/remote-mcp-server/`
  and `https://developers.cloudflare.com/agents/model-context-protocol/guides/securing-mcp-server/`
- Auth0 tenant settings and MCP audience caveat:
  `https://auth0.com/docs/get-started/tenant-settings`
  and `https://support.auth0.com/center/s/article/mcp-audience-error-with-auth0`
- Clerk MCP overview:
  `https://clerk.com/docs/mcp/overview`
- Stytch MCP authorization overview:
  `https://stytch.com/docs/guides/connected-apps/mcp-server-overview`
- WorkOS Connect docs entry point:
  `https://workos.com/docs`

## Server Contract

Remote mode expects:

- Public HTTPS URL for this server, normally with the MCP endpoint at `/mcp`.
- `MCP_TRANSPORT=http`.
- `MCP_PUBLIC_URL` set to the public MCP resource URL, for example
  `https://ksef-mcp.example.com/mcp`.
- `OAUTH_ISSUER` set to the authorization server issuer URL.
- `OAUTH_AUDIENCE` set to the audience/resource value that appears in access tokens.
- `OAUTH_JWKS_URL` set to the issuer JWKS endpoint.
- `OAUTH_REQUIRED_SCOPES` set to a least-privilege scope, default `ksef.mcp`.
- `KSEF_ENV=test` until live TEST readiness and invoice-send smokes pass.
- `KSEF_ALLOW_PROD=false` unless the operator is intentionally enabling production sends.

Example:

```bash
MCP_TRANSPORT=http \
MCP_PUBLIC_URL=https://ksef-mcp.example.com/mcp \
OAUTH_ISSUER=https://issuer.example.com/ \
OAUTH_AUDIENCE=https://ksef-mcp.example.com/mcp \
OAUTH_JWKS_URL=https://issuer.example.com/.well-known/jwks.json \
OAUTH_REQUIRED_SCOPES=ksef.mcp \
KSEF_ENV=test \
KSEF_ALLOW_PROD=false \
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp
```

Container mode uses the same variables through `.env`:

```bash
cp .env.example .env
# Fill KSEF_*, MCP_PUBLIC_URL, and OAuth values.
docker compose up --build ksef-mcp
```

Before publishing or handing the URL to a cloud MCP client, run the local no-network remote
preflight:

```bash
UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-remote-preflight
```

It validates that `MCP_TRANSPORT=http`, OAuth resource-server settings, KSeF auth material, TEST
environment, and production-send disablement are locally coherent. The command does not start the
HTTP server, fetch JWKS, call OAuth discovery, call KSeF, or write files; expected evidence includes
`server_started=false`, `network_used=false`, `oauth_network_used=false`, `ksef_touched=false`,
`writes_files=false`, and `secrets_included=false`. Passing it does not prove provider token
issuance or remote client login; those still require the live HTTP OAuth smoke.

## Authorization Requirements

Current MCP authorization guidance treats the MCP server as a protected resource and prioritizes
Client ID Metadata Documents, pre-registration, then Dynamic Client Registration. Older clients may
still depend on Dynamic Client Registration, so choose a provider that fits the client you need.

The external provider must supply:

- OAuth 2.1 or OIDC discovery metadata.
- Authorization-code flow with PKCE for public clients.
- A token endpoint.
- JWKS for JWT verification.
- Access tokens with issuer, audience/resource, expiry, issued-at, and scope claims that match this
  server configuration.
- Either Client ID Metadata Documents, client pre-registration, or Dynamic Client Registration.

This server validates the resulting access token. It does not validate refresh tokens, maintain user
sessions, or proxy upstream OAuth consent.

## Provider Notes

### Cloudflare

Cloudflare is a good fit when you want Workers, public HTTPS, and OAuth plumbing close to the edge.
Cloudflare's Agents documentation uses Streamable HTTP for remote MCP, and
`workers-oauth-provider` can host authorize, token, and registration routes for a Worker MCP server.

For this Python server, the pragmatic Cloudflare shape is:

- Run KSeF MCP as a container or VM service behind Cloudflare.
- Put Cloudflare Access, Workers, or another OAuth-aware gateway in front.
- Make sure the access token forwarded to the Python server is a JWT with stable `iss`, `aud`, and
  scope claims.
- Keep consent and CSRF handling in the OAuth/gateway layer.

Do not use an unauthenticated public MCP URL for this project. The tool surface can prepare and
submit invoices.

### Auth0

Auth0 can work as the external authorization server if you configure an API/resource for the MCP
audience and expose the tenant JWKS. Dynamic Client Registration exists in Auth0 tenant settings,
but enabling it allows third parties to create applications in the tenant, so use it deliberately.

MCP clients may send a `resource` parameter. Auth0 has documented audience issues around MCP and
DCR when the expected API audience is not selected. Test the full client login path and inspect the
issued JWT before trusting the deployment:

- `iss` equals `OAUTH_ISSUER`.
- `aud` contains `OAUTH_AUDIENCE`.
- `scope` includes `ksef.mcp` or the configured replacement scope.
- The signing key appears in `OAUTH_JWKS_URL`.

### Clerk

Clerk documents MCP-oriented OAuth support including consent, token verification, and Dynamic
Client Registration. It is a candidate provider when you want hosted user management and an
MCP-aware OAuth setup rather than a custom authorization server.

Use Clerk as the issuer and configure this server with Clerk's issuer, JWKS URL, expected audience,
and scope. Verify whether the target MCP client expects Client ID Metadata Documents, DCR, or
pre-registered client credentials before publishing the remote URL.

### Stytch

Stytch Connected Apps documents MCP authorization with protected-resource metadata, authorization
server metadata, PKCE, consent, and Dynamic Client Registration. It is a good match when you want an
OAuth provider that explicitly supports AI-agent/MCP clients.

Enable DCR only when the chosen client requires it. For stricter enterprise setups, prefer
pre-registered clients and fixed redirect URIs.

### WorkOS

WorkOS advertises Connect support for MCP and OAuth applications. Treat it as a candidate hosted
authorization provider for organization-oriented deployments. Before using it for this server,
confirm the exact client registration mode, issuer URL, JWKS URL, audience claim, and scope claim
shape in the WorkOS project.

## Client Notes

### ChatGPT Apps

OpenAI's current docs call custom ChatGPT MCP integrations "apps". Developer mode supports full MCP
tool access, including write tools, and supports OAuth, no-auth, and mixed-auth apps. For this
server, use OAuth only.

When creating the app:

- Use the public MCP endpoint URL, for example `https://ksef-mcp.example.com/mcp`.
- Prefer Client ID Metadata Documents when your authorization server supports them and the app setup
chooses CIMD.
- Use Dynamic Client Registration only when the authorization provider and ChatGPT app setup are
configured for it.
- Keep write-tool approval enabled. This server already marks `ksef_submit_invoice` as destructive,
but users must still review write calls carefully.

### Claude.ai

Claude.ai remote MCP also needs a publicly reachable HTTPS MCP server. Use OAuth for any
internet-exposed KSeF deployment. Authless remote mode is not appropriate for invoice tools.

### Local Clients

For Claude Desktop, Claude Code, Cursor, and other local tools, prefer stdio until remote access is
actually required. The stdio path avoids exposing the server and KSeF credentials to the internet.

## Smoke Checklist

Automated tests can verify configuration parsing, JWKS validation, tool registration, and local
HTTP startup shape. A live smoke still needs a real hosted URL and provider account:

Use `docs/MANUAL_SMOKE_RUNBOOK.md` for the full evidence checklist and pass/fail criteria.

1. Start with `KSEF_ENV=test` and `KSEF_ALLOW_PROD=false`.
2. Run `UV_CACHE_DIR=/tmp/uv-cache uv run ksef-mcp-remote-preflight` locally and confirm
   `server_started=false`, `network_used=false`, and `oauth_network_used=false`.
3. Verify `.well-known/oauth-protected-resource` and OAuth discovery from the client side.
4. Connect the MCP client and complete OAuth login.
5. Call `ksef_session_status`; confirm it does not expose secrets.
6. Call `ksef_test_connection_check` with TEST credentials or TEST certificate mode.
7. Prepare a small TEST draft only after readiness succeeds.
8. Submit one TEST invoice only after reviewing the confirmation token and XML preview.
9. Download UPO.
10. Keep production disabled until the same deployment has passed the TEST live smoke.

Document the exact provider, issuer, audience, JWKS URL, client registration mode, client app name,
and smoke date in your private deployment notes. Do not commit real tokens, certificate material, or
invoice payloads.
