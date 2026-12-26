# Proton Photo Hub

A local-first photo intelligence hub that indexes an encrypted Proton Photos library on the user's own hardware for private semantic search, family member identification, and multi-device browsing.

## Language

**Media Item**:
A single photo or video tracked from the user's Proton Photos timeline, uniquely identified by its Proton node UID.
_Avoid_: File, asset, node, entry

**Person**:
A named individual (such as a family member) represented by one or more linked Face Clusters and searchable across Media Items.
_Avoid_: Family member, subject, tag, identity

**Face Detection**:
A single detected face region within a Media Item together with its biometric representation.
_Avoid_: Face box, crop, face vector

**Face Cluster**:
An automatically grouped set of visually matching Face Detections that can be named as a Person, merged into an existing Person, split, or ignored.
_Avoid_: Face group, unnamed person, bucket

**Collection**:
A local virtual grouping of Media Items managed inside the hub without modifying Proton Drive; may be curated manually or backed by a saved search query.
_Avoid_: Album, folder, playlist, group

**Smart Collection**:
A Collection defined by a saved search query whose membership updates dynamically as Media Items sync or Persons are curated.
_Avoid_: Dynamic album, saved view, filter preset

**Event**:
An automatically generated time-bounded grouping of Media Items representing a distinct occasion such as a day out or trip, whose user-edited title is preserved across sync refreshes.
_Avoid_: Trip, moment, story, cluster

**Place**:
A human-readable city, region, and country label resolved offline from a Media Item's valid GPS coordinates for place search, timeline filters, and Event title prefixes.
_Avoid_: Location, geotag, address, pin

**Proton Connector**:
The isolated read-only boundary responsible for authenticating with Proton, reading timeline updates, fetching thumbnails, and streaming full-resolution Media Items on demand.
_Avoid_: Syncer, scraper, bridge-cli

**Pairing Token**:
A revocable local-network credential issued via a short-lived PIN so a secondary device (such as Google TV or a smartphone) can access the hub, transported via an `HttpOnly` cookie for paired browsers or `Authorization: Bearer` for non-browser clients.
_Avoid_: API key, password, session cookie
