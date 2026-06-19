# Changelog

All notable changes to this project are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-06-19

### Added
- Initial release of the USAspending.gov MCP server (Python / FastMCP). 10 tools,
  no API key required.
- Awards: `search_awards`, `award_count`, `award_details`.
- Recipients: `recipient_search`, `recipient_details`, `top_recipients`.
- Aggregations: `spending_by_category` (recipient, agency, NAICS, PSC, CFDA,
  geography, federal account, ...) and `spending_by_geography` (state / county /
  district, by recipient location or place of performance).
- Reference: `list_agencies` (toptier agency name -> code resolver) and
  `usaspending_status`.
- Friendly `award_category` groups (contracts, idvs, grants, direct_payments,
  loans, other, all) that expand to USAspending award-type codes; explicit
  `award_type_codes` override supported.
- 10-minute in-memory response cache.
- Offline test suite (`test_usaspending.py`) covering code resolution, filter
  building, cache keys, and tool registration.
