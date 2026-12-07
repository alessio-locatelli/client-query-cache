# Spec Delta

## MODIFIED Requirements

### Requirement: Public manager members are documented or absent

Every public member of the synchronous and asyncio managers SHALL appear in the public guides or be absent from the public surface. Members that exist only to wire the manager to its cached views SHALL be private.

#### Scenario: A caller inspects the manager's public members

- **WHEN** a caller lists the public attributes of a manager
- **THEN** that list equals the documented set: `client`, `get_cached_collection`, `enable_telemetry`, `snapshot`, `stream_health_snapshot`, `stream_cost_snapshot`, `active_stream_cost_databases`, and `close`
- **AND** an asyncio manager exposes the same names

#### Scenario: A caller looks for an eligibility probe

- **WHEN** a caller looks for `ensure_cache_eligible`, `cache_ineligibility_reason`, `default_collation_for`, or `unique_keys_for` on a manager
- **THEN** none is public, and cached reads still use them internally
