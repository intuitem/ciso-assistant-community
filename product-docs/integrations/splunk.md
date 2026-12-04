---
description: Forward the audit log to Splunk through the HTTP Event Collector (HEC)
---

# Splunk

This page sets up an [audit sink](audit-log-forwarding.md) that posts each audit event to the Splunk **HTTP Event Collector** (HEC), authenticated with a HEC token.

{% hint style="warning" %}
Use the HEC **raw** endpoint, `/services/collector/raw`, not `/services/collector/event`.

The `event` endpoint only accepts events wrapped in a Splunk envelope (`{"event": …}`). CISO Assistant sends the event itself as the request body, so the `event` endpoint answers `400 Event field is required` and every event is dropped after its retries.
{% endhint %}

## Overview

```mermaid
flowchart LR
  A[Audit log entry] --> B[Audit sink]
  B -->|POST JSON + Splunk token| H[HEC raw endpoint]
  H --> I[Splunk index]
```

***

## Splunk side

{% stepper %}
{% step %}
### Enable HEC

In **Settings → Data inputs → HTTP Event Collector → Global Settings**, set **All Tokens** to **Enabled** and keep **Enable SSL** checked. On Splunk Cloud, HEC is already enabled.
{% endstep %}

{% step %}
### Create a token

Click **New Token**, give it a name, and leave **Enable indexer acknowledgement** unchecked: CISO Assistant does not poll for acknowledgements. On the next screen, pick the index the events should land in (and add it to the allowed indexes).
{% endstep %}

{% step %}
### Copy the token value

You will paste it into the audit sink's headers.
{% endstep %}
{% endstepper %}

***

## CISO Assistant side

1. Enable **Audit log forwarding** under **Settings → Feature flags**.
2. Open the **Audit log forwarding** tab in **Settings** and click **Add audit sink**.
3. Fill in the sink:

| Field | Value |
| --- | --- |
| **Transport** | HTTP |
| **Event format** | OCSF |
| **URL** | see below |
| **Authentication** | Static headers |
| **HTTP headers** | see below |
| **Body envelope** | None |

**URL** — the raw endpoint, with the sourcetype and index as query parameters:

```
# Splunk Enterprise (self-hosted)
https://<splunk-host>:8088/services/collector/raw?sourcetype=_json&index=<index>

# Splunk Cloud Platform
https://http-inputs-<stack>.splunkcloud.com/services/collector/raw?sourcetype=_json&index=<index>
```

**HTTP headers** — the HEC token, plus a channel identifier (any UUID you generate once), as a JSON object on a single line:

```json
{"Authorization": "Splunk <hec-token>", "X-Splunk-Request-Channel": "<any-uuid>"}
```

The channel header is only required when indexer acknowledgement is on, but it is harmless otherwise, and some Splunk versions require it on the raw endpoint regardless.

4. Save.

***

## Verify

Make any change in CISO Assistant (edit an applied control, for example), then search in Splunk:

```
index=<index> sourcetype=_json class_uid=6003
| table _time actor.user.email_addr api.operation resources{}.type resources{}.name
```

Events usually appear within seconds. Delivery runs on the background worker, so it must be running.

***

## Event timestamps

The OCSF `time` field is epoch **milliseconds**. The stock `_json` sourcetype may not pick it up and fall back to the time Splunk received the event. For live traffic the gap is negligible, but events re-sent with **Replay events** would be stamped with the replay time.

To index events at their real time, create a dedicated sourcetype (for example in `props.conf` on the HEC receiver):

```ini
[ciso_assistant:ocsf]
INDEXED_EXTRACTIONS = json
KV_MODE = none
TIMESTAMP_FIELDS = time
TIME_FORMAT = %s%3N
```

and use `sourcetype=ciso_assistant:ocsf` in the sink URL instead of `_json`.

***

## Network and TLS

- **Internal Splunk host.** Sink URLs must resolve to a public address, at save time and at send time. To forward to a collector on a private network, start the backend and the worker with `ALLOW_PRIVATE_NETWORK_REQUESTS=True`.
- **Certificates.** TLS certificates are always verified. HEC on port 8088 ships with a self-signed certificate by default, which is refused. Either install a certificate signed by a trusted CA on HEC, or point the backend and the worker at your CA with `REQUESTS_CA_BUNDLE=/path/to/ca.pem`.
- **Redirects** are not followed: use the final HEC URL.

***

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `400` — `Event field is required` | URL points at `/services/collector/event` | Use `/services/collector/raw` |
| `400` — `Data channel is missing` | Channel header missing | Add `X-Splunk-Request-Channel` |
| `401` / `403` — `Invalid token` | Wrong token or missing `Splunk ` prefix | Header value is `Splunk <token>` |
| `400` — `Incorrect index` | Index not allowed for the token | Add the index to the token's allowed indexes |
| Sink refused on save, or nothing sent to an internal host | Private-address guard | `ALLOW_PRIVATE_NETWORK_REQUESTS=True` |
| TLS / certificate errors in worker logs | Self-signed HEC certificate | Trusted certificate, or `REQUESTS_CA_BUNDLE` |
| Events indexed at the wrong time | `_json` ignores the epoch-ms `time` | Use the custom sourcetype above |

## Related

- [Audit log forwarding](audit-log-forwarding.md) — sink options, payload reference, replay.
- [Microsoft Sentinel](sentinel.md) — the OAuth 2.0 equivalent for Azure.
