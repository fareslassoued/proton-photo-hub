# people-and-grouping Delta Specification

## ADDED Requirements

### Requirement: On-demand multi-prototype face re-matching
The system SHALL expose `POST /api/v1/people/rematch` to recompute centroids and multi-prototypes for all named Persons, retroactively match eligible unassigned, non-locked, non-ignored Face Detections against the updated prototypes using the configured confidence threshold and distinct-Person ambiguity margin, cluster remaining unassigned Face Detections, and return summary counts (`people_updated`, `matched_faces`, `new_clusters`, `remaining_unassigned`).

#### Scenario: Re-match pulls newly matched unassigned faces without touching overrides
- **WHEN** a client invokes `POST /api/v1/people/rematch` after existing Persons have multiple diverse appearances
- **THEN** the hub rebuilds prototypes for named Persons, assigns eligible unassigned Face Detections clearing the threshold and distinct-Person margin, preserves all `manual_lock` and `ignored` detections, and returns updated counts
