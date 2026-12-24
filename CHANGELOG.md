# Changelog

## 1.3.2 - 2026-12-24

Fixes for false alerts, database growth and lost settings:

- Maintenance on an upstream target now covers dependents that stop answering. Previously they went `offline` and fired events during planned work.
- A dependent target that still answers keeps its own status. Previously a failed probe of the upstream target marked healthy dependents `dependency_offline`.
- Disabling monitoring on an upstream target no longer marks its dependents `dependency_offline`.
- One slow response no longer switches the status to `degraded` and back. Slow responses now use the existing failure and recovery thresholds, 2 and 1 by default.
- The recorder no longer stores the latency history, counters and configuration attributes with every probe (about 7 KB each time). The attributes remain available to cards, templates and automations. Use the individual sensors for history.
- Maintenance and monitoring settings are saved within 10 seconds even when probes are frequent. Previously frequent probes could postpone the save until Home Assistant stopped, so a power failure lost them. Probe counters are saved at most every 5 minutes.
- Entity IDs, configuration and card layouts are unchanged. Existing recorder data shrinks as Home Assistant purges old history.
- GitHub release notes are now taken from this file.


## 1.3.1 - 2026-11-16

Security and Home Assistant compatibility hardening:

- Reject externally fetching CSS `url()`, `image-set()` and legacy executable CSS expressions in card theme configuration while preserving legitimate CSS colors, variables and layout dimensions.
- Use a null-prototype mapping for custom field labels to avoid inherited-property lookup surprises.
- Add hostile CSS injection regression coverage to the existing frontend smoke suite.
- Target Home Assistant Core 2026.11.1 with an explicit import qualification job, preserving all card modes, entity IDs and user layouts.
- Runtime functionality remains dependent on the owner installation; no live Home Assistant deployment was tested.


## 1.3.0 - 2026-10-02

Fully customizable card-layout pass.

- Added a fourth Target-card mode, `custom`, with up to eight user-defined rows.
- Added a reusable field-layout engine so users choose exactly which metrics/status values appear and which line they appear on.
- Added per-field `:value`, `:inline`, and `:stack` rendering modifiers.
- Added structural layout fields including `spacer`, `divider`, `sparkline`, `icon`, and `status_dot`.
- Expanded the field palette to include response-time statistics, availability, jitter, thresholds, relative checked time, service type, monitoring/maintenance state, dependency state, flapping, outage statistics, probe counters, retry/timeout settings, and runtime probe timing.
- Added custom label overrides and optional empty-value suppression.
- Added configurable card padding, row gap, and field gap.
- Added sensible default Custom rows so switching modes never produces a blank card.
- Added the same row-layout engine to Overview-card target rows with up to four lines per target.
- Added hostile-label escaping, row-order, default-row, field-rendering, and custom Overview regression coverage.
- Bumped backend, manifest, and frontend bundle together to 1.3.0 so Home Assistant loads the new card editor and layout engine instead of a cached 1.2.x bundle.

## 1.2.2 - 2026-10-02

Responsive Sections-layout patch.

- Added flexible Home Assistant grid width ranges instead of treating every card as a fixed-width block.
- Target cards default to 6 columns but can be resized from 3 through 12 columns.
- Summary cards can be resized from 6 through 12 columns.
- Overview and Manager cards default to a full Section row to avoid the short-card/tall-card row-gap problem in Home Assistant Sections.
- Replaced viewport-width styling with CSS container queries so each card reflows according to its actual allocated width.
- Long names, addresses, group names, dependency labels, metrics, and Extended details now wrap instead of being forcibly ellipsized.
- Overview latency and status fields reflow onto additional rows when the card becomes narrow.
- Metric, Summary, Extended-detail, and Manager layouts progressively collapse at narrow card widths.
- Added regression coverage for the responsive grid sizing contract.
- Bumped the frontend resource version so Home Assistant cannot reuse the 1.2.1 card bundle from cache.

## 1.2.1 - 2026-10-02

Card layout/cache-busting patch.

- Removed the redundant default `HA Probulator` title from Overview cards, including previously saved legacy default titles.
- Switched Target, Overview, Summary, and Manager cards to Home Assistant natural Section-grid height with `rows: "auto"` so cards no longer reserve large empty blocks below their content.
- Bumped the backend and frontend resource version so Home Assistant loads the corrected dashboard bundle instead of reusing cached 1.2.0 JavaScript.
- Added regression coverage for legacy-title suppression and natural grid sizing.

## 1.2.0 - 2026-10-01

Operational intelligence and large-installation polish.

- Added role-based setup presets for routers, switches, servers, NAS, HTTPS, DNS, Home Assistant, Proxmox VE, SSH, SMTP, and generic TCP targets.
- Added persistent native Monitoring and Maintenance switches without deleting/recreating config entries.
- Added timed maintenance and administrator-only Probe, Set monitoring, Start maintenance, and End maintenance Home Assistant actions with target/group/all scoping.
- Added target dependency relationships, dependency-loop prevention, dependency-offline status, dependent refresh propagation, and a Home Assistant Repairs warning for missing dependencies.
- Added rolling flap detection, the Unstable status, a native Flapping binary sensor, and transition/window diagnostics.
- Added adaptive polling with separate healthy/degraded/offline intervals.
- Added deterministic startup staggering and a shared 20-probe concurrency limiter for large installations.
- Added hidden probe-cycle and queue-wait diagnostic sensors for runtime self-health.
- Persisted lifetime probe counters, last success/failure, last outage duration, maintenance state, and monitoring enabled state across Home Assistant restarts.
- Added a status-aware HA Probulator Manager dashboard card with live search, group filtering, and per-target operational controls.
- Added multi-select bulk Probe, Maintenance, End maintenance, Enable, and Disable operations to the Manager card.
- Expanded cards for maintenance, disabled, dependency-offline, and unstable states.
- Added frontend/backend version handshake and a cache-busted resource URL keyed to the integration version.
- Added reduced-motion support and hostile target-text rendering tests.
- Added explicit config-entry migration to the 1.2 schema while preserving existing target IDs/entity identities.
- Added administrator-only portable clone/import/export actions with dependency remapping and normal config-flow validation.
- Added non-invasive target suggestions from network-address attributes already known to Home Assistant; no subnet or port scan is performed.
- Added native Overall and per-group aggregate devices with Healthy, Availability, and Average response time entities.
- Removed the redundant default `HA Probulator` heading from Overview cards, including legacy saved defaults, while preserving explicitly customized titles.
- Switched dashboard cards to Home Assistant's natural Section-grid height so cards no longer reserve large empty row blocks below their rendered content.

## 1.1.0 - 2026-10-01

Hardening, observability, and distribution pass.

- Added strict host/name/group normalization without requiring the target to be online during setup.
- Added IPv4/IPv6/IDNA handling and unambiguous bracketed IPv6 host:port presentation.
- Rejected URLs, embedded ports, control characters, malformed numeric IPv4-like targets, and oversized input.
- Added a 60-second worst-case probe-cycle budget to prevent pathological timeout/retry configurations.
- Replaced raw operating-system exception strings with stable probe failure categories.
- Preserved task cancellation correctly and enabled Happy Eyeballs connection behavior for dual-stack hostnames.
- Added p95 response time, last check, last status change, successful/failed probe counters, and current/last outage duration.
- Added rolling TCP latency jitter as a native Home Assistant sensor, attribute, and optional card metric.
- Expanded `ha_probulator_status_changed` event data with stable target IDs, p95 latency, sanitized failure category, and check timestamp.
- Redacted monitored hosts/targets from Home Assistant diagnostics intended for sharing.
- Added monitoring customization during initial target setup instead of silently forcing defaults.
- Fixed duplicate detection during reconfiguration when only the friendly name changes.
- Improved custom cards with status-first sorting, IPv6-safe target display, p95 latency, check/status timestamps, outage duration, and keyboard behavior.
- Added native visual editors for Target, Overview, and Summary cards, including metric visibility and common theme controls.
- Expanded the regression suite for validation, cancellation, failure classification, percentile statistics, debounce behavior, and outage tracking.
- Pinned GitHub Actions to immutable commit SHAs and added Dependabot for action updates.
- Added deterministic tagged-release packaging with manifest/tag verification and SHA-256 checksums.
- Prevented HACS validation from intentionally failing CI while the repository remains private.

## 1.0.0 - 2026-10-01

Initial HA Probulator release.

- Converted the proven Network Probe concept into a distributable Home Assistant integration.
- Added UI-only target setup, reconfiguration, and monitoring options.
- Added TCP reachability probing with retries, timeouts, and failure/recovery debounce thresholds.
- Added current and rolling latency statistics, success rate, counters, and success/failure timestamps.
- Added native Home Assistant binary sensor, sensor, and manual probe button entities.
- Added diagnostics and `ha_probulator_status_changed` events.
- Added optional bundled Target, Overview, and Summary dashboard cards.
- Preserved Minimal, Normal, and Extended single-target card modes.
- Added theme variables and card-level presentation overrides.
- Added HACS metadata, validation workflow, documentation, and unit tests.
