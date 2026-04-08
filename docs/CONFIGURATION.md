# Configuration

This document describes the environment variables used by the Squeezebox Touch tools.

## Environment Variables

### SQUEEZEBOX_SSH_PASSWORD

SSH password used for device connections via the device connector.

- **Used by:** `tools/device/connector.py`
- **Default:** None (will prompt or leave unset, allowing key-based auth)
- **Example:** `export SQUEEZEBOX_SSH_PASSWORD="mypassword"`

### BLUOS_AUTH_DISABLED

Disables HTTP basic authentication on the BluOS facade server. Intended for local development or trusted-network deployments only.

- **Used by:** `tools/bluos/http.py`
- **Default:** Auth is enabled
- **Values:** Set to `"1"` to disable authentication
- **Example:** `export BLUOS_AUTH_DISABLED=1`

### NVD_API_KEY

API key for the NIST National Vulnerability Database. Providing a key raises the rate limit from the anonymous tier, which is important when scanning many packages.

- **Used by:** `tools/security/security_auditor.py`
- **Default:** None (uses anonymous rate limits)
- **Example:** `export NVD_API_KEY="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"`
- **Obtain a key at:** <https://nvd.nist.gov/developers/request-an-api-key>
