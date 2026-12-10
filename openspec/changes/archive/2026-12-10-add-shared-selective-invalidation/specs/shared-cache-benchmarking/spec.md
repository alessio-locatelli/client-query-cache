# Spec Delta

## MODIFIED Requirements

### Requirement: Research result publication respects all writes

Every processed collection write SHALL invalidate its published find results, including writes with identities that cannot be canonicalized, unless a configured selective-invalidation proof shows that the write cannot affect them. Unrelated identity publications SHALL remain usable. Eviction, namespace reset, database availability and owner loss SHALL retain their existing safety behavior.

#### Scenario: A write changes sorted membership

- **WHEN** a processed write changes membership or ordering after a bounded result was published
- **THEN** the next local lookup cannot serve that publication

#### Scenario: A write crosses capture

- **WHEN** a write occurs after miss capture and before admission, and no configured selective-invalidation proof shows that it cannot affect the result, including every unknown or unproved write
- **THEN** the result is not published
- **AND** a write that a configured proof shows cannot affect the result does not prevent publication
