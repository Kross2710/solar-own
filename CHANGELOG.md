# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- OpenAI-compatible Assistant providers (custom base URL) (#43)
- JSON landing page at the API root (#50)
- GitHub Actions CI: Python tests + frontend build (#47)
- System info + software version panel in Settings (#82)
- SemVer versioning: `version.json` as the single source of truth, release-please automation

### Fixed

- EVN portal: surface non-login error states instead of silent empty success (#59); typed `EvnPortalError`/`EvnAuthError` for non-JSON and HTTP-error responses (#64, #69); portal state/alert included in HTTP-error messages (#71); pinned login failure and auth/transient backoff behaviour (#65, #70)
- Cloud (SEMS+): surface fetch failures instead of serving the frozen cache as online (#58); retry with backoff on rate limit (#49); read daily history one day at a time (#48); half-sine curtailment fallback when satellite data is missing (#48)
- Money/savings: price tariff-schedule coverage gaps at the earliest entry and guard `/api/money` (#57); report the real `prev_cycle` window length when the cut clamps (#56); align savings grouping and EVN bill mapping with `cycle_start_day` (#55); use all-time history for Total savings and payback recovery (#54); stop pre-commissioning months from diluting payback pace (#51)
- Assistant: surface OpenAI-compatible provider errors instead of empty replies (#43)
- Notifications: renew the offline notice while the outage continues (#52)
- Forecast: bound shutdown when training is mid-flight (#53)
- UI: compact trend layout for short mobile viewports (#73); VND currency code in the English interface (#72); battery percentage labelled as current charge (#45); explicit billing comparison period (#44)

### Security

- Require API token for owner endpoints; rate-limit write actions (#46)

### Removed

- Obsolete Solar API and static dashboard code (#50)

## [0.1.0-rc.1] - 2026-11-24

First release candidate: Home Solar dashboard with EVN portal sync, generation
forecasting, money/savings tracking and the REST API.