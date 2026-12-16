# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0](https://github.com/Kross2710/solar-own/compare/v0.2.0...v0.3.0) (2026-12-16)


### Added

* gentle fade + rise page transition ([#90](https://github.com/Kross2710/solar-own/issues/90)) ([fa0f8bd](https://github.com/Kross2710/solar-own/commit/fa0f8bd73df1328d2743a5edafe4222e2a17e2ec))
* gentle fade + rise page transition + stable content frame ([8e46e53](https://github.com/Kross2710/solar-own/commit/8e46e5389c333f5bab996310ddf33908b787986e))

## [0.2.0](https://github.com/Kross2710/solar-own/compare/v0.1.0-rc.1...v0.2.0) (2026-12-16)


### chore

* force 0.2.0 release version ([0f5773b](https://github.com/Kross2710/solar-own/commit/0f5773b7563566bc7eed09f64c1277a8f02c9be2))


### Added

* add system version + host info to settings ([#82](https://github.com/Kross2710/solar-own/issues/82)) ([61fa5f2](https://github.com/Kross2710/solar-own/commit/61fa5f2195d49db272dcd5ff0769c7a1a4d94fb0))
* **assistant:** support OpenRouter and OpenAI-compatible providers ([100be65](https://github.com/Kross2710/solar-own/commit/100be654f5c5546ebb631adbc51df492d839e9a3))
* establish SemVer versioning with release-please ([#84](https://github.com/Kross2710/solar-own/issues/84)) ([af0c80e](https://github.com/Kross2710/solar-own/commit/af0c80e4ff498f012bd5238d9325468dbc275359))


### Fixed

* **api:** require API token for owner endpoints and rate-limit write actions ([615dd48](https://github.com/Kross2710/solar-own/commit/615dd484b66db5ad8d06ecd94492c33ecc6d7a85))
* **assistant:** surface OpenAI-compatible provider errors instead of empty replies ([5141e50](https://github.com/Kross2710/solar-own/commit/5141e50bb376baf5a4ddb6d03a36012847faf0f4))
* **cloud:** read SEMS daily history one day at a time ([fab4072](https://github.com/Kross2710/solar-own/commit/fab407253869292a764b496b11ae22132ac611a1))
* **cloud:** retry SEMS requests with backoff on rate limit ([42f16dc](https://github.com/Kross2710/solar-own/commit/42f16dc07df3df81d38fb12bc73ec2bb331eb37b))
* **cloud:** surface SEMS+ fetch failures instead of serving the frozen cache as online ([#58](https://github.com/Kross2710/solar-own/issues/58)) ([86ded62](https://github.com/Kross2710/solar-own/commit/86ded626ada9dbb1a6d0999427c50684b748ccf5))
* **curtailment:** fall back to half-sine estimate when satellite data is missing ([3cc02f6](https://github.com/Kross2710/solar-own/commit/3cc02f61024c9c93408c06ccc75cd2d13c452b3d))
* **evn:** include portal state/alert in the _post HTTP-error message ([#71](https://github.com/Kross2710/solar-own/issues/71)) ([92aded3](https://github.com/Kross2710/solar-own/commit/92aded36985331c18af02633287e5572889346ff))
* **evn:** raise typed EvnAuthError for non-JSON login responses ([#69](https://github.com/Kross2710/solar-own/issues/69)) ([c9d7d6a](https://github.com/Kross2710/solar-own/commit/c9d7d6a4ba4bcb8188c9db06a1355652b90c1438))
* **evn:** raise typed EvnPortalError for non-JSON and HTTP-error responses ([#64](https://github.com/Kross2710/solar-own/issues/64)) ([8c49b39](https://github.com/Kross2710/solar-own/commit/8c49b394d806f08befee777d5c04963e8a1815ab))
* **evn:** surface non-login portal error states instead of silent empty success ([#59](https://github.com/Kross2710/solar-own/issues/59)) ([e1e3605](https://github.com/Kross2710/solar-own/commit/e1e3605c8dde2c40aba1eb2cab57d829ff9b25e0))
* **forecast:** bound shutdown when training is mid-flight ([#53](https://github.com/Kross2710/solar-own/issues/53)) ([9e72eb9](https://github.com/Kross2710/solar-own/commit/9e72eb975b95f778e02d49f336c6fc6f9273edf6))
* **money:** align savings grouping and EVN bill mapping with cycle_start_day ([#55](https://github.com/Kross2710/solar-own/issues/55)) ([04479c4](https://github.com/Kross2710/solar-own/commit/04479c40a7c5ad3e0b7541021b5f8999b8ad187b))
* **money:** price tariff-schedule coverage gaps at the earliest entry, guard /api/money ([#57](https://github.com/Kross2710/solar-own/issues/57)) ([43468ae](https://github.com/Kross2710/solar-own/commit/43468aef7d70842b221d3840a729cf58d36a8af8))
* **money:** report the real prev_cycle window length when the cut clamps ([#56](https://github.com/Kross2710/solar-own/issues/56)) ([62d9826](https://github.com/Kross2710/solar-own/commit/62d9826a8490fbaf5417a78807e28c1bcb9fb18f))
* **money:** stop pre-commissioning months from diluting payback pace ([#51](https://github.com/Kross2710/solar-own/issues/51)) ([981f3d6](https://github.com/Kross2710/solar-own/commit/981f3d6b71a4eab430a9900cb0ac7abef60d94c2))
* **money:** use all-time history for Total savings and payback recovery ([#54](https://github.com/Kross2710/solar-own/issues/54)) ([fc9fcea](https://github.com/Kross2710/solar-own/commit/fc9fcea83b7260aa95883efdae72629128b646f2))
* **notices:** renew the offline notice while the outage continues ([59603e7](https://github.com/Kross2710/solar-own/commit/59603e725b1135141475a746d3a7544faac4f088))
* **overview:** compact trend layout for short mobile viewports ([#73](https://github.com/Kross2710/solar-own/issues/73)) ([7c65153](https://github.com/Kross2710/solar-own/commit/7c65153118038e68e9987f6b01c27649459ee8dd))
* **ui:** label battery percentage as current battery charge ([ba55aed](https://github.com/Kross2710/solar-own/commit/ba55aed9e00f831cbcf4154a04fa2b443cebb5fd))
* **ui:** make billing comparison period explicit for both amounts ([eb151b0](https://github.com/Kross2710/solar-own/commit/eb151b05a50da2defe18ff9b059c37241a5aa8e0))
* **ui:** show the VND currency code in the English interface ([#72](https://github.com/Kross2710/solar-own/issues/72)) ([537c813](https://github.com/Kross2710/solar-own/commit/537c8130548fe8f88ceb21464b49d95ed0b28d60))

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
