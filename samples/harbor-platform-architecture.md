# Harbor Platform Architecture

Maintained by Priya Nair and the platform team at Saltmarsh Instruments. Last reviewed
2 October 2026.

Harbor is the cloud platform that receives readings from Kestrel buoys, stores them, and
raises alerts. This note describes how a reading travels from the water to a customer's
dashboard, and where the design is weak.

## Ingestion

A Kestrel S2 sends a reading every five minutes over LoRaWAN. Gateways on shore forward the
packets to our MQTT broker, and the ingest service subscribes to the broker, validates each
payload and writes it to the database.

```json
{"buoy": "KS2-04417", "ts": "2026-09-14T06:10:00Z", "do_mg_l": 8.4, "ph": 7.9, "ntu": 3.1}
```

The broker is a single point of failure for live data. If it is unreachable, buoys keep 72
hours of readings on board and replay them when the link comes back, so an outage delays
data rather than losing it. That is what happened on 14 September 2026.

## Storage

Readings are stored in PostgreSQL with the TimescaleDB extension. Each customer has a
hypertable partitioned by week. Raw readings are kept for two years; hourly aggregates are
kept indefinitely.

| Service | Language | Depends on |
| --- | --- | --- |
| ingest | Go | MQTT broker, PostgreSQL |
| alerts | Python | PostgreSQL |
| dashboard API | TypeScript | PostgreSQL |

## Alerting

The alerts service evaluates customer-defined rules every minute, for example "dissolved
oxygen below 5 mg/L for 15 minutes". Fjordline Aquaculture runs 212 such rules across its
salmon farms and is the heaviest user of this feature.

## Known limitations

Harbor cannot tell a fouled sensor from a real change in the water. When biofouling makes
turbidity readings drift upward, customers see a slow rise and some alerts fire falsely.
Drift detection is planned as part of the anomaly detection work on the 2027 roadmap.

Certificates on the MQTT broker are renewed by hand. Automating this is the main action from
the September incident.
