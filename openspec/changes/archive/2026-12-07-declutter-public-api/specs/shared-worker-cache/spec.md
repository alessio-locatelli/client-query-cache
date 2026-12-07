# Spec Delta

## ADDED Requirements

### Requirement: Shared managers expose only documented members

Every public member of the synchronous and asyncio shared managers SHALL appear in the public guides. Members that wire the manager to its attachment, key encoders, local index, or observation state SHALL be private.

#### Scenario: A caller inspects a shared manager's public members

- **WHEN** a caller lists the public attributes of a synchronous shared manager
- **THEN** that list equals `client`, `get_cached_collection`, `enable_telemetry`, `snapshot`, `owner_snapshot`, and `close`
- **AND** an asyncio shared manager exposes the same names plus `attach`
