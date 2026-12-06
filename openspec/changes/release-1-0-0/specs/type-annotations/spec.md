# Spec Delta

## MODIFIED Requirements

### Requirement: Shared constrained aliases have one source

Reusable constrained aliases SHALL be defined in one private library module, and each SHALL have at least one use in the repository. Other modules SHALL use annotation metadata inline only for a constraint no shared alias can express, such as an exact length. Public examples SHALL NOT import the private alias module; they SHALL state each constraint with inline annotation metadata or with a constrained type of a library they already use.

#### Scenario: A second module needs a positive integer

- **WHEN** another module annotates a positive integer
- **THEN** it reuses the shared alias instead of declaring its own constraint

#### Scenario: A public example annotates a counter

- **WHEN** a public example annotates a count that cannot be negative
- **THEN** its annotation states the non-negative range without importing a private `client_query_cache` module

### Requirement: Numbers that cannot be negative state their range

Repository Python code SHALL write every integer or floating-point type whose values cannot be negative as `NonNegativeInt`, `NonNegativeFloat`, or a narrower shared alias, including annotations, type arguments, type aliases, and `cast` targets. Public examples SHALL state the same range through the inline metadata or library types that the shared-alias requirement permits them. Numeric types whose domain includes negative values SHALL remain bare `int` or `float`.

#### Scenario: A counter is annotated

- **WHEN** a field, parameter, or return value holds a count that starts at zero and only increases
- **THEN** its annotation is `NonNegativeInt`

#### Scenario: A duration is annotated

- **WHEN** a field, parameter, or return value holds an elapsed time or a monotonic timestamp
- **THEN** its annotation is `NonNegativeFloat` or `PositiveFloat`

#### Scenario: A signed value is annotated

- **WHEN** a number can be negative, such as a sort direction, a hash, or a clock-skewed lag
- **THEN** its annotation remains `int` or `float`
