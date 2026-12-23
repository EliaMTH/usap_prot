# USAP — Urban Semantic Annotation Package

USAP is a prototype Python package and SQLite/GeoPackage-style data model for storing **semantic annotations over urban 3D assets**.

The current prototype bundles adapters for:

- **LAS/LAZ point clouds** using stable point indices.
- **Mesh files** (`.obj`/`.ply`/`.stl`/`.off`/`.vtk`) using stable face indices.
- **CityGML semantic objects** using imported `gml:id` / object identifiers.

However, any asset with stable integer-indexed elements of one of the four kinds — point, face, vertex, or feature (`feature` is declared but not yet exercised) — can be declared directly via `register_asset` + `register_asset_part`, without an adapter.

USAP is designed for concepts from:

- **CityGML standard concepts** read from the OGC CityGML 3.0 XSDs you supply
  (`load_citygml_schema`), hierarchy included.
- **ADE-like/custom concepts** loaded from an external vocabulary registry.
- **minimal local schemes** (names only, optional parents) for exploratory
  work without an ontology.

USAP does **not** copy geometry into the package. Instead, it stores references to external assets and compact membership blocks that identify which points, faces, or elements are annotated.

The motivation and mental model are in [README.md](../README.md); this file is the reference manual.

---

## Project status

This repository contains a working MVP. The file format, schema, and API may still change, and packages created with this version should be treated as experimental.

The current schema is profile version **0.6.0**. There is no migration path from
any older profile: 0.3.0 renamed the relationship endpoints and made the link
type a foreign key into a new table, 0.4.0 moved membership and value blocks
under `usap_assessment` and dropped `usap_annotation.label`, 0.5.0 brought
that label back as a column and added `usap_path_block`, the ordered-sequence
sidecar, and 0.6.0 changed indexes only — no table, column or row — which still
makes a 0.5.0 package an older profile. `USAPPackage.open` refuses an older
package with an explicit "unsupported profile version" error rather than
misreading it. Rebuild rather than migrate.

What the prototype can do, end to end:

```text
Given:
  a CityGML file (or a minimal vocabulary — INGESTION.md procedure 2),
  the OGC CityGML 3.0 schemas, for the concepts that file uses,
  at least one 3D asset representing (at least one of) the city objects listed in the CityGML file,

USAP can:
  create a package,
  register all assets,
  load accepted concepts from the schemas,
  import CityGML semantic objects and their typed relationships,
  apply JSON annotation batches,
  attach annotations to 3D assets,
  link annotations to city objects,
  query annotations from selected elements,
  validate package integrity.
```

---

## Repository structure

```text
usap_prot/
  pyproject.toml
  README.md            motivation and mental model
  US.md                the user stories this prototype is built against
  docs/                API.md, REFERENCE.md, HANDOFF.md, INGESTION.md,
                       TESTS.md, SCHEMA_WIRING.md, and the design records

  src/usap/             the Python SDK: core, validation, geopackage,
                        domain_vocab, batch, project_builder, synthetic
    adapters/           LAS / mesh / CityGML adapters
    data/schema.sql     the package schema (USAP tables + GeoPackage
                        metadata tables + GIS views)
    data/vocabularies/  example concept registries (ADE prototype, minimal
                        local scheme). No CityGML registry ships: concepts
                        come from the OGC XSDs you supply.
  examples/             runnable CLI scripts: build, validate, smoke test,
                        batch apply, demos
  project_configs/      example_project.json — template project config
  scripts/              synthetic benchmark + profiling
  tests/                pytest suite — every test described in TESTS.md
```

---

## Installation

We suggest creating a virtual environment. Install the package in editable
mode:

```bash
python -m pip install -e .
```

LAS is supported by the base install; LAZ and CRS parsing each need a backend
of their own, so they are optional extras:

```bash
python -m pip install -e ".[laz,crs]"
```

Without an extra, a `.laz` file fails to open and reading a CRS raises a
capability error — neither degrades silently into "this file has no CRS".

Ontologies are **RDF/XML only** and need no extra: they are parsed with the
lxml USAP already depends on. A `.ttl` (or `.n3` / `.nt` / `.trig` /
`.jsonld`) is refused with a "convert to RDF/XML" message — including inside a
configuration folder, where being passed over would show up as "no concepts".

Installing is not required to try the SDK: the scripts under `examples/` put
`src/` on `sys.path` themselves when `usap` is not already importable, so they
run straight from a clone. An installed copy always wins.

Run the test suite (described in [TESTS.md](TESTS.md)):

```bash
python -m pytest
```

---

## Key concepts

### Package identity

Every package carries a stable identifier in `usap_profile.package_iri`, minted
at creation as a UUID URN (`urn:uuid:...`) and readable with
`pkg.get_package_iri()`. A UUID is globally unique by construction, so this
needs no domain, registry, or namespace — nothing external can make it fail,
and the caller never has to supply one:

```python
with USAPPackage.create("area.usap.gpkg", overwrite=True) as pkg:
    print(pkg.get_package_iri())      # urn:uuid:1f25293f-...

# only to adopt an identity that already exists elsewhere
USAPPackage.create("area.usap.gpkg", package_iri="https://example.org/pkg/area")
```

Identity has to be born with the package: one invented at read time would
differ between two readers of the same file, which is the opposite of what it
is for.

### 3D Asset

An external file registered in USAP, like a LAS/LAZ point cloud or an OBJ/PLY/STL/OFF/VTK mesh. USAP stores the path, kind, media type, optional content hash, and metadata.

The content hash is stored canonically as `algorithm:digest` — e.g.
`sha256:a48f...`. The algorithm is part of the stored value because
`usap_asset` is unique on `(uri, content_hash)`: a bare digest could not be
told apart from the same file hashed differently, and changing the spelling
later would register one file as two assets. A bare 64-character hex digest is
still *read* as SHA-256, so older records stay comparable; `deep` validation
reports anything that is not a recognizable digest as
`NON_CANONICAL_CONTENT_HASH` (a warning — such a value can never be verified
against the file).

**One uri, one row — unless the rows are two versions.** The uniqueness key
makes the same uri at two *different* hashes legal and deliberate: the old file
and the new one, kept apart so each keeps the annotations indexed against its
own geometry. What is never intentional is a uri whose rows include one with no
hash at all, which `basic` validation reports as `DUPLICATE_ASSET_URI` (a
warning). The two rows are one file recorded twice: `resolve_asset` raises
`USAPAmbiguityError` for that uri from then on, and because each row takes its
own asset parts — `UNIQUE(asset_id, part_path, element_kind)` permits the same
`part_path` under a different `asset_id` — annotations written against one row's
parts cannot be found from a reverse query against the other's, while every
other check still passes. Older builds produced it whenever a registration
omitted a hash the stored row had, or supplied one it lacked; `register_asset`
now resolves on the uri and fills or reuses the row instead. Re-register with
the content hash to merge the records.

**Reproducing the digest outside Python.** Readers in other languages have to
compute the identical string, so the rules are exact:

- **SHA-256 over the complete raw bytes of the file**, with no normalisation
  whatsoever — no line-ending translation, no trailing-newline handling, no
  encoding step. The file is bytes.
- The digest is **lowercase hex**, and the algorithm token is **lowercase**.
  `sha256:a48f…` parses; `sha256:A48F…` does **not**, and is reported as
  non-canonical.
- The one asymmetry worth knowing: a **bare** 64-hex digest is accepted in
  either case and lowercased on read, because such values predate the canonical
  form. Only the prefixed spelling is strict.

`usap.canonical_hash(path)` returns exactly this string, and
`usap.parse_content_hash(value)` applies exactly these rules — both are exported,
so no consumer needs to reimplement them from this prose.

### 3D Asset part

A stable indexable part of an asset. Each part stores its `element_kind` (point or face) and its `element_count` (number of points or faces). Element indices into a part are the coordinate system annotations live in.

A part also records an optional **`indexing_profile`**: which convention
assigned those indices, e.g. `usap:ply-face-record-order-v1`. A content hash
proves the source bytes are unchanged but says nothing about how a reader turns
them into face 0, 1, 2 — two readers of one PLY can disagree on face order and
each be self-consistent, which would repoint every membership without changing
a stored index. The adapters write a token per format; re-registering a part
under a different one raises. What each token means normatively (parsing,
triangulation, duplicate handling) is not yet specified, so the field is
advisory.

### Semantic class / concept

A registered concept accepted by USAP, e.g. `RoofSurface`, `Window`, `EnergyRoof`. Concepts come from a CityGML registry, an ADE/custom registry, or a minimal local scheme (see "Concept registries").

### City object

A semantic object, usually imported from CityGML, e.g. `building_1`, `building_1_roof_1`, `building_1_window_1`.

City objects are wired to each other by **typed, directed** edges in
`usap_city_object_relationship` (`link_city_objects`), grouped into named
graphs (`usap_default` is the default everywhere).

Directed is not hierarchical. `from`/`to` record which way the source asserted
an edge; whether that makes the target a *part* of the source is a property of
the link **type**, held in `usap_relationship_type`:

| Column | |
|---|---|
| `local_name` + `code_space` | the QName the source wrote — `boundary` in `http://www.opengis.net/citygml/3.0`. Together they are the type's identity, so the same name from two namespaces stays two types. |
| `category` | `containment`, `peer`, `generalization`, `grouping`, or NULL. |

"This object **and its parts**" — what `elements_for_city_object` and
`list_city_objects(descendants_of=...)` expand — follows the `containment`
category. A `peer` edge (`adjacentTo`, `predecessor`) relates two objects
without either being part of the other, so it is recorded and simply not
followed. Every query can override:

```python
pkg.list_city_objects(descendants_of="building_1")                       # containment
pkg.list_city_objects(descendants_of="b1",
                      relationship_categories=("containment", "peer"))
pkg.list_city_objects(descendants_of="b1",
                      relationship_types=[("boundary", CITYGML_3_0_CORE_NS)])
pkg.list_city_objects(related_to="b1", direction="both")                 # one hop
```

A type name is resolved within its code space, and a `(name, code_space)` pair
is accepted anywhere a name is — one query routinely spans modules. An
unregistered name **raises**: a typo must not answer "this object has no
parts".

**Where `category` comes from.** For most CityGML 3.0 relation properties the
standard says it: the conceptual model marks the association as an
aggregation, and the GML encoding gives such a property a type extending
`gml:AbstractFeatureMemberType`. For the rest it says nothing — `boundary`,
`filling` and `fillingSurface` are plain associations, and no CityGML artifact
states that a window is part of its wall. USAP therefore ships a default for
each of the 35 CityGML 3.0 relation properties, and `USAPPackage.create`
registers them in the same transaction as the schema, so an imported CityGML
3.0 edge is classified without anyone asserting it. Anything else an import
meets — a CityGML 2.0 property, an ADE's, a `relationType` value — registers
unclassified: it is stored, queryable by name, and reported as
`UNCLASSIFIED_RELATIONSHIP_TYPE` — never silently treated as containment.

**The CityGML 3.0 defaults.** The table is
`CITYGML_3_0_RELATIONSHIP_CATEGORIES` in `usap.constants`; this is it, row for
row. A default is a starting point, not a policy: declare whatever your data
means differently (see *Declaring a category* below).

| Property | Module namespace | Category | In the model |
|---|---|---|---|
| `boundary` | `…/citygml/3.0` | `containment` | association |
| `relatedTo` | `…/citygml/3.0` | `peer` | association, via `CityObjectRelation` |
| `generalizesTo` | `…/citygml/3.0` | `generalization` | reference |
| `filling` | `…/citygml/construction/3.0` | `containment` | association |
| `fillingSurface` | `…/citygml/construction/3.0` | `containment` | association |
| `buildingPart` | `…/citygml/building/3.0` | `containment` | aggregation |
| `buildingRoom` | `…/citygml/building/3.0` | `containment` | aggregation¹ |
| `buildingInstallation` | `…/citygml/building/3.0` | `containment` | aggregation |
| `buildingConstructiveElement` | `…/citygml/building/3.0` | `containment` | aggregation¹ |
| `buildingFurniture` | `…/citygml/building/3.0` | `containment` | aggregation |
| `buildingSubdivision` | `…/citygml/building/3.0` | `containment` | aggregation |
| `buildingUnit` | `…/citygml/building/3.0` | `peer` | association² |
| `storey` | `…/citygml/building/3.0` | `peer` | association² |
| `bridgePart` | `…/citygml/bridge/3.0` | `containment` | aggregation |
| `bridgeRoom` | `…/citygml/bridge/3.0` | `containment` | aggregation |
| `bridgeInstallation` | `…/citygml/bridge/3.0` | `containment` | aggregation |
| `bridgeConstructiveElement` | `…/citygml/bridge/3.0` | `containment` | aggregation |
| `bridgeFurniture` | `…/citygml/bridge/3.0` | `containment` | aggregation |
| `tunnelPart` | `…/citygml/tunnel/3.0` | `containment` | aggregation |
| `hollowSpace` | `…/citygml/tunnel/3.0` | `containment` | aggregation |
| `tunnelInstallation` | `…/citygml/tunnel/3.0` | `containment` | aggregation |
| `tunnelConstructiveElement` | `…/citygml/tunnel/3.0` | `containment` | aggregation |
| `tunnelFurniture` | `…/citygml/tunnel/3.0` | `containment` | aggregation |
| `section` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `intersection` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `trafficSpace` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `auxiliaryTrafficSpace` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `clearanceSpace` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `hole` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `marking` | `…/citygml/transportation/3.0` | `containment` | aggregation |
| `predecessor` | `…/citygml/transportation/3.0` | `peer` | reference |
| `successor` | `…/citygml/transportation/3.0` | `peer` | reference |
| `reliefComponent` | `…/citygml/relief/3.0` | `containment` | aggregation |
| `groupMember` | `…/citygml/cityobjectgroup/3.0` | `grouping` | aggregation, via `Role` |
| `parent` | `…/citygml/cityobjectgroup/3.0` | `grouping` | reference |

Namespaces are written in full in a config; the elided prefix is
`http://www.opengis.net/`. *Reference* means `gml:ReferenceType`: an xlink, no
inline form.

The rule is that an aggregation is `containment` and a link pointing both ways
or along a network is `peer`. The rest is USAP's reading, and the first thing to
check against your data. `boundary`, `filling` and `fillingSurface` are read as
containment: the surfaces bounding a space, and a wall's openings, are its
parts. `relatedTo` is a peer and `generalizesTo` a generalization. The two
group links are `grouping`, `groupMember` included although it is an
aggregation, because a group's members are not its parts.

¹ Also declared, without aggregation, by `Storey` and `BuildingUnit`. A type's
identity is its name and namespace, not the class declaring it, so one category
covers both: a room is part of its building and of its storey (reached twice,
returned once). `buildingFurniture` and `buildingInstallation` are declared by
`Storey` and `BuildingUnit` too, as aggregations.
² `Storey` and `BuildingUnit` point at each other. As containment the pair
would be a cycle.

The 35 are every property through which one CityGML 3.0 city object refers to
another. `cityObjectMember` (from `CityModel`) and `sensorLocation` (from a
`Dynamizer`'s `SensorConnection`) start outside the city-object branch and are
not link types. An edge from a CityGML 2.0 document keeps its 2.0 namespace and
is not covered.

**Declaring a category.** `register_relationship_type`, a project-config
`relationship_types` block, an ontology's `usap:category` and
`link_city_objects(category=...)` all declare one, under the same rule:

- a category that is still NULL is filled in;
- a default gives way to the first declaration: a different category replaces
  it, the same one confirms it, and either way the type is declared from then
  on;
- a declared category is never overwritten: contradicting it raises, so two
  sources that disagree fail in whichever order they arrive.

A declaration with no category changes nothing. Which categories are still
defaults is on the row: `metadata_json` carries `"usap:category_source":
"default"` until a declaration removes it, and `list_relationship_types()`
returns that column. Replacing or confirming a default is recorded in
`usap_edit_log`.

`category` is a column on `usap_relationship_type`, so a package keeps its
classification and a later `open()` repeats nothing — and adds nothing. A
package created before 0.6.1 has no defaults at all;
`pkg.register_default_relationship_types()` adds them. It fills only what is
missing, a type the package lacks or one it has with no category, and returns
what it did (`registered`, `classified`). Every type the package classifies
differently comes back in `kept` instead of raising, so one disagreement does
not block the rest. To create a package without the defaults, as 0.6.0 did,
pass `USAPPackage.create(..., default_relationship_types=False)`.

Containment must be acyclic — a cycle would make an object its own part, and
`validate_report()` flags it as `CITY_OBJECT_GRAPH_CYCLE`. A cycle of peer
edges is legitimate and is not flagged.

An edge may point **outside the package**: `to_external_uri` holds an
`xlink:href` the import could not resolve locally, with `to_city_object_id`
NULL. Such a target has no object row, so `list_city_objects` cannot show it —
`related_city_objects()` returns edges rather than objects and is the only way
to see one.

Descendants are walked from the edges on every query; USAP stores no
precomputed object closure, so an object never has to be "rebuilt into" the
graph and one created with no edges at all still answers for itself.

### Annotation

A semantic claim linked to one concept and optionally to one city object.

The primary city object is stored both as `usap_annotation.primary_city_object_id` and
as a `represents` row in `usap_annotation_object`; the SDK keeps the two in step, and
`validate_report()` reports any disagreement. Other rows in `usap_annotation_object`
carry secondary links (`concerns`, `derivedFrom`, …); city-object queries follow
`represents` links only unless asked otherwise
(`elements_for_city_object(..., link_types=(...))`).

**What belongs in USAP vs the semantic source.** USAP is authoritative for the *claim layer*: which elements, under which concept, with what status, confidence, and provenance. The CityGML/ADE (or other semantic source) is authoritative for the *meaning layer*: which concepts and objects exist, their
properties, and their hierarchy. Accordingly, an annotation's `attributes` must hold **claim-level metadata only** — how and by what the claim was produced (`method`, `source`, and for value fields `unit`, `validAt`). *When* it was made is the assessment's `assessed_at` column, not an attribute.
Object properties (e.g., roof slope) stay in the semantic source, reachable through the linked city object, so there is exactly one authority for them and nothing to keep synchronized.

**A `label` for display.** An annotation carries a `label`: free text, a caption
for a human reading a list or a detail panel. It is returned by every read path
— `get_annotation`, `list_annotations` and `annotations_for_elements` — so a
selection result list can show a name per hit without a second query.

It is deliberately **not** an identifier: no UNIQUE constraint, no index, and no
`resolve_*` or `get_annotation` lookup accepts it. Two annotations may carry the
same caption. That rule is the whole of what keeps it from becoming a fourth
name to reconcile beside `annotation_uid`, `object_uid` and `gml_id`. It is also
optional and never set implicitly, so an application wants a fallback — see
[HANDOFF.md](HANDOFF.md) §4.

**`attributes` is subordinate to the columns.** No key may duplicate a column,
and where a package somehow carries both, the column is authoritative and the
key is data USAP does not read. So a caption belongs in `label`, a state in
`status`, a score in `confidence` and a date in the assessment's `assessed_at` —
never in `attributes` as well. What is left for `attributes` is genuinely
claim-level metadata the schema does not model: `method`, `source`, and for
value fields `unit` and `validAt`.

**The reserved `usap:` prefix.** Keys beginning `usap:` inside `attributes`
belong to the format rather than to the writer, so a reader can interpret them
without knowing which application wrote the package. Do not invent your own
`usap:`-prefixed keys; use a prefix of your own.

- **`usap:path` is no longer a storage location, and is refused on write.** It
  was the interim home for an ordered element sequence. An ordered sequence now
  lives in [`usap_path_block`](#path-block), written with
  `set_annotation_path()`.

  The reason it had to move is that its value is a list of bare integers, and
  **element indices restart at zero in every asset part** — so the key could not
  say which part it ran through, and was well defined only for an annotation
  covering a single `(asset part, element kind)` pair. A road centreline
  crossing a tile boundary, which is the commonest case for an ordered claim,
  was exactly the case it could not express. A column can name the part; a JSON
  list of integers cannot.

  A package written under 0.5.0's interim rule may still carry the key.
  `validate_report()` reports it as `PATH_IN_ATTRIBUTES` (a warning — the
  package is not broken, but the order in it is stranded and nothing reads it).
  There is no automatic conversion: it cannot name the part when an annotation
  spans several, which is the whole reason for the table.

Example:

```text
annotation_uid: ann_energy_roof_001
concept: EnergyRoof
primary city object: building_1_roof_1
attributes: claim metadata (method, source)
```

### Assessment

One dated evaluation of an annotation against one 3D asset. The annotation is
the *logical* claim ("this is a RoofSurface, and it is building_1_roof_1"); an
assessment is one concrete evaluation of it — when it was made, which asset it
was made against, and which elements of that asset it covers. Re-surveying the
same roof next year is a second assessment of the same annotation, **not** a
second annotation: that is what keeps the concept and the city-object link from
being duplicated across evaluations and drifting apart.

Every membership and value block belongs to an assessment, so an annotation
that has any geometry has at least one. **You do not have to think about them
until you want two.** A write that names none uses the annotation's single
assessment on that part's asset, creating an undated one if there is none — so
`annotate_elements(...)` and `attach_annotation_elements(...)` behave exactly as
they did before assessments existed. Once a second assessment exists on the same
asset, an unqualified write raises `USAPAmbiguityError` rather than guessing,
because picking the newest would silently rewrite a historical evaluation.

An assessment is bound to an **asset**, not an asset part: a mesh registers one
part per geometry, so an evaluation of "that mesh" routinely spans several
parts. The rule that every block of an assessment lives in a part of *its* asset
is enforced on write and re-checked by `validate_report()`
(`MEMBERSHIP_OUTSIDE_ASSESSMENT_ASSET`).

```text
annotation ann_energy_roof_001            (concept + city object, once)
├── assessment asm_… assessed_at 2026-03-01, asset area_lod2 → faces [100..140]
└── assessment asm_… assessed_at 2027-03-01, asset area_lod2 → faces [120..160]
```

`assessed_at` is free-form text, stored as given: the format is the caller's,
and refusing an unfamiliar spelling would be worse than storing it. At most one
*undated* assessment may exist per (annotation, asset) — enforced by a partial
unique index, because SQLite treats NULLs as distinct and a plain `UNIQUE` would
not have constrained them.

| Call | Does |
|---|---|
| `pkg.create_assessment(annotation_id, asset, assessed_at=…)` | create or reuse one evaluation (idempotent on annotation + asset + date) |
| `pkg.list_assessments(annotation_id=…)` | every evaluation, undated first then by date |
| `pkg.get_assessment` / `update_assessment` / `delete_assessment` | read, edit metadata, remove one evaluation and its blocks |
| `pkg.elements_for_annotation(id, assessment=…)` | the elements of one evaluation |
| `pkg.annotations_for_elements(..., assessment=…)` | restrict a reverse lookup to one evaluation |

`annotations_for_elements` returns **one entry per (annotation, assessment)**,
each tagged with `assessment_id` and `assessed_at`. With one assessment per
annotation that is one entry per annotation, as before; two entries appear only
once the same asset really has been evaluated twice, which is exactly when they
must be distinguishable. The two extents are never merged — a union would report
a coverage no single evaluation ever claimed.

Each entry carries both `primary_city_object_uid` and
`primary_city_object_gml_id`, the same pair `get_annotation` and
`list_annotations` return, so a selection list and a detail panel name the same
object identically. (Added in 0.4.2; before that the reverse query returned the
uid alone.) Both are `None` for an annotation with no city object — the normal
case for a free lasso claim, and for every value field.

The asset of an assessment cannot be changed after the fact: its membership is
indexed against that asset's parts, so re-pointing it would silently make every
stored index mean different geometry. Record a new assessment instead.

### Membership block

A compressed set of selected element indices for one **assessment**, one asset part, and one element kind (the owning annotation is carried alongside, so forward queries stay one indexed lookup). Stored as a **roaring bitmap** in CRoaring's portable serialization (`encoding = 'roaring'`), so the payload is readable by any roaring implementation, not only this SDK. Indices are partitioned into blocks of `usap_profile.default_block_size` (16384) and held as within-block offsets; `block_start` is what the reverse element query prunes on, and for a sparse selection also each block's stored `min_element_index`/`max_element_index`, so a block whose range holds no selected index is never decoded.

Example:

```text
annotation ann_energy_roof_001
assessment assessed_at 2026-03-01
asset part area.las points/all
selected point indices [100, 101, 102]
```

#### The historical `u32-zlib` encoding

Packages written before roaring landed hold `encoding = 'u32-zlib'` instead, and
they are still in circulation. This SDK no longer decodes it — `USAPPackage.open`
refuses their profile outright (see [Project status](#project-status)) — but a
third-party reader meeting one in the wild needs to know what it is:

- the payload is a contiguous array of little-endian `uint32` **block-relative
  offsets**, ascending and duplicate-free, exactly the values roaring now holds;
- zlib-compressed at the default level, with a standard zlib header — **not** raw
  deflate, and **not** gzip;
- there is no count prefix, so the element count is `len(decompressed) / 4`.

**The codec is not keyed on `profile_version`.** Roaring landed while
`SUPPORTED_PROFILE_VERSIONS` was still `("0.1.0",)`, so a package stamped 0.1.0
may hold *either* encoding. The per-row `encoding` column is the only correct
discriminator — a reader that switches on the profile version will decode some
0.1.0 packages as the wrong format.

### Value block (annotation on a whole 3D asset)

A compressed dense array of per-element scalar values for one assessment and one asset part: element *i*'s value is `decoded[i - block_start]`. Membership stores *which* elements are a concept; value blocks store the *value* of a property at each element (e.g. shadow fraction per face). Rule of thumb: booleans and categories are **sets** (native membership, like "shadowed at 14:00", is just a concept plus the shadowed faces); reach for a value field only for genuinely **continuous** values. Value fields are bound to the geometry asset only, never to a city object, and must cover every element of the part (v1; NaN = "no value" in float fields). Stored little-endian, dtype per block (`f4` default; see `VALUE_DTYPES`), with per-block min/max for decode-free stats and query pruning.

Example:

```text
annotation ann_shadow_1400 (concept ShadowFraction, no city object)
asset part area_lod2.obj geometry/0
values float32 [0.0, 0.73, 0.5, ...]   one per face
```

---

### Path block

An **ordered** element sequence for one assessment: the claim membership cannot
express. Membership is a roaring bitmap — a *set* — so it comes back ascending
and deduplicated, and the order is destroyed at write time, not merely
unstored. That is right for a roof and wrong for a road: a centreline is faces
in traversal order, from one end to the other.

A row is one **segment**: a contiguous stretch of the sequence whose indices all
live in one asset part. Read order is `segment_ordinal`. A **run** — one
disjoint stretch of the path — is a maximal span of segments in which every
segment after the first carries `continues_previous = 1`.

```text
segment_ordinal  0   part 7 (tile A)   [..., 49998, 49999]   continues 0  ┐ run 0
segment_ordinal  1   part 8 (tile B)   [0, 1, 2, ...]        continues 1  ┘
segment_ordinal  2   part 8 (tile B)   [500, 501]            continues 0    run 1
```

`continues_previous` is the only thing distinguishing "the road carried on into
the next tile" from "the road stopped, and a separate stretch begins here". When
nothing crosses a part boundary every value is `0`, one row is one run, and
`segment_ordinal` simply numbers the runs.

**The path is the source; the membership is its index.** `set_annotation_path()`
writes both in one transaction: the membership of each part is the sorted,
de-duplicated set of that part's path indices. So a path may legitimately
revisit an element — a route doubling back over the same face — and its
`element_count` (positions) may exceed the membership it derives.

Because the two must not drift, a membership write onto an assessment that
carries a path **raises**. Pass `drop_path=True` to discard the order
deliberately and keep a plain set; that drops the assessment's path entirely,
since removing the middle of a sequence leaves the segments either side no
longer joined up. `validate_report()` re-checks the invariant as
`PATH_MEMBERSHIP_MISMATCH`, which is the half of the rule that reaches a
third-party writer going straight to SQL.

**No existing read changes.** Membership still comes back ascending from every
reader that returns it. Discovery is unconditional instead: `get_annotation`,
`list_annotations`, `get_assessment`, `list_assessments` and the
`usap_annotations_view` all report `path_run_count`, so an application learns an
annotation is ordered from the call it already makes — `0` means there is
nothing to fetch.

| Call | Does |
|---|---|
| `pkg.set_annotation_path(annotation_id, segments, assessment=…)` | write the order, derive the membership |
| `pkg.set_annotation_path(annotation_id, None)` | drop the order, keep the membership |
| `pkg.path_for_annotation(id, assessment=…, expand=…)` | the runs, in order |

```python
pkg.set_annotation_path(annotation_id, [
    {"asset_part_id": tile_a, "element_indices": [49998, 49999]},
    {"asset_part_id": tile_b, "element_indices": [0, 1, 2],
     "continues_previous": True},
    {"asset_part_id": tile_b, "element_indices": [500, 501]},
])
```

Every segment must name a part of the assessment's own asset: a path spanning
two assets would need two assessments, and one ordinal sequence cannot span
them.

#### The `u32-seq-zlib` encoding

A path payload is a contiguous array of little-endian `uint32`, zlib-compressed
at the default level with a standard zlib header, and no count prefix — so the
number of indices is `len(decompressed) / 4`.

That is **byte-identical to the historical `u32-zlib` layout** described above,
and the token deliberately differs anyway, because three rules are inverted:

| | `u32-zlib` (historical membership) | `u32-seq-zlib` (path) |
|---|---|---|
| values are | offsets relative to `block_start` | **absolute** element indices |
| order | strictly ascending | **sequence order** |
| duplicates | forbidden | **allowed** |

A reader that already decodes `u32-zlib` has almost nothing to add, but it must
not reuse its assumptions: there is no `block_start` to add, and the result is
not sorted. The per-row `encoding` column is the discriminator, as it is for
membership. `u32-zlib` itself remains out of support.

## Integrating USAP into an application

USAP is a Python library, not a service or a viewer. An application drives the
`USAPPackage` object for interactive edits, or `build_project_package_from_file`
for bulk import. What follows is the set of things that are cheap to get right at
the start and expensive to discover later.

**USAP stores no source geometry.** A viewer or processing pipeline stays
responsible for meshes and point clouds. USAP identifies annotated elements by
their stable integer index within an asset part, so the application maps a
viewer pick to `(asset_part_id, element_index)` and keeps the registered source
version immutable.

**Register assets from the code that loads them for display.** This is the one
integration mistake nothing can detect afterwards. The application owns the
loader, so it produces the indices USAP stores; if that loader triangulates
quads, dedupes vertices, or orders faces differently from whatever counted the
elements at registration, every membership silently points at the wrong geometry
and no validation level will notice. Registering through the generic
`register_asset` + `register_asset_part` path *from the same code that builds the
render buffers* makes count and order agree by construction — and sidesteps the
mesh adapter's `.glb`/`.gltf` refusal, since the adapter is then not involved.
Record the convention in `indexing_profile`; `validate_report()` warns
`ASSET_PART_NO_INDEXING_PROFILE` when an annotated part declares none, and
`list_asset_parts()` returns it so an application can compare it against what
its own loader would produce. When that loader keeps the file's face-record
order — face *i* is the *i*-th face record, a quad counted once —
`register_mesh_asset_with_geometries` is the shorter way: it takes the loader's
per-geometry face counts and bounds, reads the file only to hash it, and writes
the rows `register_mesh_asset` would, marked `"facts_source": "caller"` in
their metadata. The counts are the caller's word: nothing re-reads the file to
check them.

**Register under a uri relative to the package.** It is resolved against the
directory holding the `.usap.gpkg`, so a project folder can be moved, copied to
another machine, or handed to someone else and every asset still verifies. An
absolute path records one machine's layout and reports `missing` on every
other. The uri is also what an annotation batch names the asset by.

**City objects need not come from CityGML.** When the semantic source belongs to
another system, create carriers on demand —
`create_city_object(object_uid=gml_id, object_status="temporary")` — and skip
`import_citygml_semantics` entirely. Consequence: with no imported link graph
there is nothing for `elements_for_city_object(include_descendants=True)` to
walk, so an application that wants "this Building and all its surfaces" walks its
own hierarchy and passes the set to `elements_for_city_objects([...])`.

**Create carriers classless.** A carrier is an identity anchor; its class lives
in the semantic source, by the same division of authority that keeps attributes
there. This matters because an annotation's concept (`EnergyRoof`) is usually
*not* the object's class (`RoofSurface`), so passing the former here is an easy
mistake — one that used to be swallowed, and since 0.4.2 raises. The annotation
batch follows this rule too: with `create_missing_city_objects`, the carriers it
mints are classless, and the entry's concept classes the *annotation* only.

Note that nothing *validates* the pairing — both are ordinary
`usap_semantic_class` rows, and no rule anywhere constrains which concept may
class a city object. The objection is provenance, not typing, which is exactly
what makes a guessed class dangerous rather than merely wrong: the package
validates clean at every level, and the contradiction surfaces only when the
CityGML import that should align the carrier meets a class already stored.

**Filling in a carrier later.** Creating an object that already exists fills in
whatever is still NULL — its class, `gml_id`, `source_asset_id`,
`source_object_id` and `attributes_json` — and raises only where a stored value
would have to change. That is how a carrier acquires its real identity when the
CityGML import arrives, in one `create_city_object` call. Idempotency on
`object_uid` compares only the fields a call actually supplies, so the bare
`create_city_object(uid)` lookup keeps working against a populated row.

The exception worth knowing before it costs you an import: a carrier that
already holds its own `attributes_json` cannot be aligned, because the CityGML
import writes provenance into that column and a stored value it would have to
change raises — aborting the whole import, not just that object. Leave a
carrier's `attributes_json` alone; see HANDOFF.md §2.2.

An empty string is treated as absent for `gml_id` and `source_object_id`: a
writer that emits `""` for "unknown" gets the same treatment as one that omits
the field, and a row already holding `""` is completed by the next call that
supplies a real value.

**Clearing the marker is a second call.** Backfilling does not touch
`object_status`: a supplied status cannot be told from the default, so
`create_city_object` never writes one to a row that exists.
`accept_city_object(city_object)` moves a carrier from `temporary` to
`accepted`, and `import_citygml_semantics` calls it for you on every object it
aligns. It is one-way and idempotent, and it changes nothing about what the
object *is* — that arrives through the backfill above, from the semantic source
that owns it. Without it an aligned object stays listed by
`list_city_objects(object_status="temporary")` — "still awaiting alignment" —
for the life of the package. Call it yourself when something other than the
CityGML importer settled the object's identity.

**A `gml_id` names one object.** `resolve_city_object` matches on `object_uid`
*or* `gml_id`, so two rows claiming the same `gml_id` make every reference to
that value ambiguous from then on. `validate_report()` reports it as
`DUPLICATE_GML_ID`, an error. The usual cause is a carrier minted under a name
of the annotator's own while carrying someone else's `gml_id`: the CityGML
import matches carriers by `object_uid`, so it creates a sibling rather than
aligning the carrier — which is why §2.1 of the handoff asks for `object_uid`
to *be* the `gml:id` wherever one exists.

**Register the semantic source with `compute_hash=False`, or not at all.** If
another system edits the CityGML, a hash recorded here reports
`ASSET_FILE_CHANGED` at the `external` validation level for a file USAP does not
own.

**The vocabulary is seeded into the package, not read at annotation time.**
`load_vocabulary_folder` (or the individual loaders) copies concepts into
`usap_semantic_class`; CRUD then validates against that copy, which is why a
package is portable and why a concept cannot vanish from under existing
annotations when a config file is edited. Seed on create and **re-seed on open**:
seeding is idempotent and enriching, filling in what is missing and raising only
on a genuine contradiction — which the application should surface rather than
swallow. A load that fails leaves nothing written: each file is one
transaction, and `load_vocabulary_folder` makes the whole folder one, so a
corrected configuration re-runs from clean. Its error keeps its type and names
the file to fix (the schema folder, for the `.xsd` files, which load as one
set). Note the asymmetry: concepts are gated (an unregistered one raises),
link types are not (an unregistered name auto-registers).

**One thread per connection.** `sqlite3` connections are thread-bound; using a
`USAPPackage` from a worker thread raises `ProgrammingError` at runtime, not at
review. Confine USAP to one thread, or open a connection per thread.

**A city-object link and an asset membership are different things.** The
city-object link identifies the authoritative semantic instance a claim
represents or concerns; membership blocks identify selected points or faces in
operational assets. `attach_annotation_elements` adds another geometric
membership to the same claim — it does not create another city object.

**Large source files stay outside the edit path.** After registration, changing
an annotation updates the USAP package rather than rewriting the mesh, point
cloud, or semantic authority. Query cost is governed by the stored blocks and the
result size, not by rereading the source asset.

**Errors.** Catch `usap.USAPError` (bad references, constraint violations,
out-of-range indices, unsupported dtypes) and its subclass
`usap.USAPAmbiguityError` (a reference matching more than one record).

---

## Concept registries

USAP ships **no** built-in taxonomy and does not enforce one. A new package starts with **zero** concepts; it holds only whatever vocabulary you seed into it.

**Register a concept before you annotate with it.** Every annotation references exactly one concept so the concept must already exist in the package, carrying at least its minimal identity:

- `scheme` — the vocabulary/namespace it belongs to
- `local_name` — its label
- `class_uri` — its globally-unique identifier (optional: derived as
  `scheme:local_name` when omitted)
- *(optional)* `parent_uri` (parent concept, for hierarchy), `scheme_version`, `is_ade`
- *(optional, provenance)* `source_namespace`, `concept_iri` — see below

Annotations then **reference** the registered concept; they do not re-describe it.

**The vocabulary format is the contract.** Concepts are loaded with `seed_vocabulary_file()`, which expects a JSON registry of this minimal shape (one file per scheme; list parents before children):

```json
{
  "scheme": "citygml",
  "scheme_version": "3.0",
  "is_ade": false,
  "concepts": [
    { "local_name": "AbstractThematicSurface",
      "class_uri": "http://www.opengis.net/citygml/3.0#AbstractThematicSurface" },
    { "local_name": "RoofSurface",
      "class_uri": "http://www.opengis.net/citygml/construction/3.0#RoofSurface",
      "parent_uri": "http://www.opengis.net/citygml/3.0#AbstractThematicSurface" }
  ]
}
```

Required: top-level `scheme`; `concepts[]` each with `local_name`. Optional: `class_uri` (derived as `scheme:local_name` when omitted — recommended explicit for ontology-backed schemes), `parent_uri` (accepts a `class_uri` **or** the local name of an already-registered concept, resolved within the same scheme first), `scheme_version`, `is_ade`. **Any other keys are ignored.** This minimal shape is intentionally a thin JSON form of a **SKOS** concept scheme (`class_uri` → concept IRI, `local_name` →
`skos:prefLabel`, `parent_uri` → `skos:broader`, `scheme` → `skos:ConceptScheme`). Richer per-concept metadata (definitions, units, properties) is deliberately out of scope — that is the *application schema* (e.g. a CityGML ADE XSD / SHACL), not the concept scheme.

**CityGML concepts do not use this format.** They are read directly from the
OGC XSDs with `load_citygml_schema(pkg, path)`, which takes identity from each
element's `targetNamespace` and the hierarchy from its `substitutionGroup`.
That is the normative source, and it is the only one that carries the class
hierarchy at all — a CityGML OWL rendering names every class but asserts
almost no `rdfs:subClassOf`.

The JSON format above remains the way to register an **ADE or a local scheme**
that has no schema to read, and a taxonomy in some other format can still be
converted into it.

#### Initialising on an ontology

`load_ontology(pkg, path)` reads an **RDF/XML** ontology and registers what it
declares:

| Read | Becomes |
|---|---|
| `owl:ObjectProperty` | a link type, identified by the IRI's namespace + local name |
| `usap:category` | that type's category; for a CityGML 3.0 property, it replaces the default |
| `owl:Class` (+ `rdfs:subClassOf`) | a concept and its parent, for ADE classes |

```xml
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:owl="http://www.w3.org/2002/07/owl#"
         xmlns:usap="urn:usap:">
  <owl:ObjectProperty rdf:about="http://www.opengis.net/citygml/3.0#boundary">
    <usap:category>containment</usap:category>
  </owl:ObjectProperty>
</rdf:RDF>
```

`urn:usap:category` is a URN because the predicate has to be globally unique
without USAP owning a domain — the same reasoning as `package_iri`.

This is what makes a package *depend* on its ontology: supply a different one
and the link vocabulary changes with it, over the very same document. Loading
is idempotent and order-independent — classify before or after the import, the
result is the same. A category is a declaration (see *Declaring a category*):
it replaces a CityGML 3.0 default, and one that contradicts a declared category
raises rather than overwriting it.

**RDF/XML is the only syntax read**, picked by suffix: `.owl` / `.rdf` /
`.rdfs` / `.xml` go through a narrow built-in reader that uses the `lxml` USAP
already depends on, so ontology loading adds no install and the package carries
no second RDF stack.

`.ttl` / `.n3` / `.nt` / `.trig` / `.jsonld` **raise**, with the remedy in the
message (convert to RDF/XML — Protégé's "Save as" does it). They raise inside
`load_vocabulary_folder` too, which is the point: a folder walk that quietly
ignored them would seed fewer concepts than the configuration names, and
nothing downstream could tell that apart from a folder that held less.

One deliberate limit remains: **`owl:imports` is not followed** — the imported
IRIs are returned so you can load them yourself, but fetching over the network
during a package build is not something the SDK does for you. To seed a whole
configuration directory in one call — schemas, ontologies, and JSON
vocabularies — use `load_vocabulary_folder(pkg, path)`.

A category only bites if the property's IRI namespace matches the namespace the
source document writes; that pair *is* the type's identity. Mismatch it and the
category lands on a type nothing uses, while the one the import registered
keeps its CityGML 3.0 default — or, having none, stays unclassified, which
`validate_report()` reports.

#### Concept provenance

Two further optional fields record where a concept came from in its authority:

- **`source_namespace`** — the authority's namespace. For a CityGML-derived
  concept this is the XML namespace URI, which together with `local_name` is
  the QName the `.gml` actually uses, and so the only exact join key back to
  the source. May be given once at the top level as the default for the whole
  file and overridden per concept (a CityGML registry spans several module
  namespaces).
- **`concept_iri`** — the authority's own IRI for the concept, when it
  publishes one.

```json
{
  "scheme": "citygml",
  "scheme_version": "3.0",
  "source_namespace": "http://www.opengis.net/citygml/construction/3.0",
  "concepts": [
    { "local_name": "RoofSurface",
      "class_uri": "http://www.opengis.net/citygml/construction/3.0#RoofSurface" }
  ]
}
```

Both are nullable and neither is populated by the shipped registries yet.
`class_uri` remains the *internal* key — unique, and what seeding is idempotent
on; these two are the *external* facts. Recording them is what keeps a stable
identifier **derivable** later without re-deciding anything, which is why the
format carries them before any decision about IRIs has been made (see
[FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md](../FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md)).

**Re-seeding is enriching, not just additive.** A field still `NULL` on an
existing concept is filled in, so provenance added to a registry later reaches
packages that already exist by re-seeding rather than rebuilding. A field that
already holds a *different* value raises instead of being silently rewritten —
seeding must never change what a package already asserts. Concept identity
(`scheme`, `class_uri`, `local_name`) is never backfilled: a change there is a
different concept, not an enrichment. A parent arriving late is propagated into
the class closure, so subclass queries see the new edge.

### Example registries

The files under `src/usap/data/vocabularies/` ship with the package but are
**examples only**, not a built-in taxonomy — a new package starts with zero
concepts and seeds only what you ask for:

```text
src/usap/data/vocabularies/usap_ade_prototype.json
src/usap/data/vocabularies/local_minimal_example.json
```

The ADE one is reachable in code as `DEFAULT_ADE_VOCABULARY_PATH`
(`usap.domain_vocab`), and `seed_default_ade_vocabulary(pkg)` loads it in one
call. Both are **explicit**: a project config that wants these concepts must
name the file in `"vocabularies"`, or put a copy in its `"vocabulary_folder"`.
Nothing seeds them on a caller's behalf — which is what "seeds only what you
ask for" above has to mean to be worth anything.

**No CityGML registry ships.** There used to be a hand-written
`citygml_3_0_mvp.json`, and every error it accumulated came from being
hand-written: thematic surfaces filed under `building` instead of
`construction`, `Window` parented to `AbstractFillingSurface` rather than
`AbstractFillingElement`, a `WaterClosureSurface` that exists only in CityGML
2.0, and twenty concepts short-circuited past the space/space-boundary layer.
Deriving them from the schema removes the whole class of error, and means USAP
asserts nothing of its own about what CityGML contains.

The ADE registry is an ADE-ready custom registry for project-specific concepts such as:

```text
EnergyBuilding
EnergyFacade
EnergyRoof
PermeabilityExternalSurface
PermeabilityUrbanZone
AcousticBuilding
AcousticUrbanArea
VisualBuilding
VisualFacade
```

To consult the list of accepted concepts in a `.usap.gpkg` (without `--db`
the script builds a throwaway demo package instead):

```bash
python examples/list_concepts_demo.py --db my_area.usap.gpkg
python examples/list_concepts_demo.py --db my_area.usap.gpkg --search Roof
python examples/list_concepts_demo.py --db my_area.usap.gpkg --used
```

In Python:

```python
from usap import USAPPackage, load_citygml_schema, seed_default_ade_vocabulary

with USAPPackage.create("concepts.usap.gpkg", overwrite=True) as pkg:
    load_citygml_schema(pkg, "citygml-3.0-schemas/")   # the OGC XSDs
    seed_default_ade_vocabulary(pkg)

    for concept in pkg.list_accepted_concepts(search="Roof"):
        print(concept["local_name"], concept["class_uri"], concept["in_use"])
```

### Minimal vocabulary without an ontology

When no CityGML registry or ontology is provided, a vocabulary file only needs a `scheme` and concept `local_name`s — `class_uri` is derived as `scheme:local_name` when omitted, and `parent_uri` accepts either a `class_uri` or the local name of an already-registered concept (same-scheme resolution first). Declare just the names you need under a temporary scheme and annotate right away:

```json
{
  "scheme": "local",
  "concepts": [
    { "local_name": "TempRoof" },
    { "local_name": "TempChimney", "parent_uri": "TempRoof" }
  ]
}
```

See [`src/usap/data/vocabularies/local_minimal_example.json`](../src/usap/data/vocabularies/local_minimal_example.json).
Re-loading an updated copy is additive, idempotent, and enriching — new concepts are added and fields still `NULL` on existing ones are filled in; changing an existing concept's parent (or any other field that already has a value) raises. Concepts declared this way stay identifiable by their scheme (`list_accepted_concepts(scheme="local")`), so annotations made this way can later be aligned to a full ontology-based package (the latter is WIP).

---

## Build a real project package

> The three supported ingestion/editing procedures (CityGML init,
> minimal-vocabulary init, editing) are documented end to end in
> [INGESTION.md](INGESTION.md). This section describes the config keys.

One example config is provided —
[`project_configs/example_project.json`](../project_configs/example_project.json),
a generic template: edit its `../data/area.*` paths to point at your own data
files (paths are resolved relative to the config file; the data files
themselves are not committed to git). Abridged here to one of its three
meshes:

```json
{
  "db_path": "../outputs/example_project.usap.gpkg",
  "manifest_path": "../outputs/example_project_manifest.json",

  "citygml_schema": "../citygml-3.0-schemas",

  "relationship_types": [
    { "local_name": "boundary",
      "code_space": "http://www.opengis.net/citygml/3.0",
      "category": "containment" },
    { "local_name": "fillingSurface",
      "code_space": "http://www.opengis.net/citygml/construction/3.0",
      "category": "containment" }
  ],

  "citygml": {
    "path": "../data/area.gml",
    "compute_hash": true
  },

  "las": [
    {
      "path": "../data/area.las",
      "part_path": "points/all",
      "compute_hash": true
    }
  ],

  "meshes": [
    {
      "path": "../data/area_lod2.obj",
      "uri": "area_lod2",
      "representation_name": "buildings_lod2",
      "representation_kind": "building_mesh",
      "lod": "LoD2",
      "compute_hash": true
    }
  ],

  "annotation_batches": [
    "../examples/batches/example_annotation_batch.json"
  ]
}
```

Key notes:

- `"relationship_types"` — optional. A category per link type: it replaces the
  CityGML 3.0 default where there is one, and classifies anything else (a
  CityGML 2.0 or ADE property). The two entries above restate defaults. See
  *City object* → *Declaring a category*.
- `"annotation_batches"` — batch files applied right after the assets are
  registered, so one build call ingests the annotations too.
- an asset's optional `"uri"` (a stable logical name, `area_lod2` above) lets
  batch memberships reference parts as `"asset_uri": "<that name>"` instead of
  the numeric `asset_part_id` from the manifest.
- `"srs_id": 25833` (+ optional `"srs_wkt"`) — declares the package CRS for the
  GIS extent layer (one CRS per package). Without it, an EPSG code found in the
  LAS files' CRS WKT is promoted automatically when they all agree; otherwise
  the layer stays in the undefined SRS (−1), which is honest for
  local-coordinate meshes.
- `"vocabulary_folder"` — one configuration directory, ingested by
  `load_vocabulary_folder` in a single pass (`.xsd`, `.owl`, `.json`). This is
  the path an application takes at startup, so a config using it exercises what
  the application will really do. It can be combined with the two keys below;
  the folder is loaded first.
- **Concept sources are never implicit.** `"citygml_schema"` and
  `"vocabularies"` have no defaults: a config that names no vocabulary builds a
  package with **zero concepts**, and annotating against an unregistered
  concept then raises. Anything else would let the package contain a taxonomy
  the config never mentioned. (`"schema_path"` *is* optional and defaults to
  the shipped file — that one is the database schema, not a vocabulary.)
- **Unrecognised keys raise**, at the top level and inside `citygml`, `las`,
  `meshes` and `relationship_types` entries. A config is written by hand, and a
  key nothing reads is a key whose intent was dropped: `"annotation_batch"` for
  `"annotation_batches"` used to build a package with no annotations at all,
  successfully. Keys beginning with `_` are ignored, for comments.
- `"validation_level"` — the level the build validates at before committing
  (`deep` by default; see Validation).
- the whole build is **one transaction**: on failure a fresh build leaves no
  package behind at all, and an `update=True` run leaves the previous package
  exactly as it was.

Run:

```bash
python examples/build_project_package.py project_configs/example_project.json
```

Expected outputs:

```text
outputs/example_project.usap.gpkg
outputs/example_project_manifest.json
```

The manifest lists each part's `asset_part_id` (usable in batches as an
alternative to `asset_uri`).

To apply a config to an **existing** package — add assets, apply editing
batches — pass `--update` (Python: `build_project_package_from_file(path,
update=True)`). Registration is idempotent, and in update mode batches run
with `replace_existing=True`.

### The edit log

Every package keeps an edit log, the `usap_edit_log` table. A method called on
its own — `pkg.create_annotation(...)`, `pkg.register_asset(...)` — records one
row, as it always has. A **command** records **one row for everything it did**:

| Command | Row (`operation`) | Its own fields in `details_json` |
|---|---|---|
| `build_project_package` | `build_project_package`, or `update_project_package` with `update=True` | `profile_version`, `package_iri`, `config` (file name), `srs_id`, `validation_level`, `annotation_batches`, `package_totals` |
| `create_synthetic_package` | `create_synthetic_package` | `package_iri`, `building_count`, `annotation_count`, `total_face_count` |
| `apply_annotation_batch`, `apply_annotation_batch_file` | `apply_annotation_batch` | `batch` (file name, from `_file`), `replace_existing`, `annotations`, `memberships`, `value_fields`, `path_segments`, `created_city_objects` |
| `import_citygml_semantics` | `import_citygml_semantics` | `citygml`, `citygml_version`, `asset_id`, `graph_name`, `city_objects`, `relationships`, `unresolved_targets` |
| `register_las_asset` | `register_las_asset` | `las`, `asset_id`, `point_count`, `srs_id` |
| `register_mesh_asset`, `register_mesh_asset_with_geometries` | `register_mesh_asset` | `mesh`, `asset_id`, `representation_name`, `parts`, `faces` |
| `seed_vocabulary_file`, `load_citygml_schema`, `load_ontology`, `load_vocabulary_folder` | the function's name | the file or folder name, the scheme, and what it added |

Every command row also carries `usap_version` (the SDK that ran it),
`detailed_log`, and `operations`: how many writes of each kind the command
made. A build of the test project:

```json
{
  "usap_version": "0.6.4",
  "detailed_log": false,
  "profile_version": "0.6.0",
  "package_iri": "urn:uuid:326c8bf3-9c1d-40a2-9cae-3d4a40143b91",
  "config": "project.json",
  "srs_id": -1,
  "validation_level": "deep",
  "annotation_batches": 1,
  "package_totals": {"accepted_concepts": 66, "city_objects": 3,
                     "annotations": 1, "las_assets": 1, "mesh_assets": 0},
  "operations": {"register_default_relationship_types": 1,
                 "create_semantic_class": 66, "register_asset": 2,
                 "create_city_object": 3, "link_city_objects": 2,
                 "register_asset_part": 1, "create_annotation": 1,
                 "create_assessment": 1, "replace_annotation_membership": 1}
}
```

- `package_totals` are the package's after the build, so an update row
  describes the package it left; what that run wrote is in `operations`.
- A command run **by another** writes no row of its own: a build that imports
  CityGML and applies three batch files is one row, not five.
- A command that **changed nothing** writes no row. Seeding is meant to be
  re-run on every open (`load_vocabulary_folder`), and an unchanged re-run
  must not grow the log.
- The row is written in the command's **transaction**: a command that fails
  leaves neither its writes nor its row.
- A fresh build is the package's **only** row. `USAPPackage.create()` alone
  records the CityGML 3.0 link defaults in a row of their own; the build
  registers them inside its own command instead.

**The detailed log** records each write as well, ahead of the command's row
— a row per object, edge, annotation and membership, as every command wrote
before 0.6.4. It is off by default. Turn it on with `--detailed-log`
(`examples/build_project_package.py`, `examples/apply_annotation_batch.py`),
or in Python with `detailed_log=True` on `build_project_package` /
`build_project_package_from_file`, `create_synthetic_package`, or
`USAPPackage.create` / `USAPPackage.open`, which sets `pkg.detailed_log` for
every command then run on that package.

A command of your own records itself the same way:

```python
with pkg.logged_command("my_import") as details:
    ...                                   # any SDK writes
    details["source"] = path.name         # your fields in the row
```

To see which concepts a built package accepts — optionally filtered — point
the concept lister at it (each line shows local name, CityGML vs ADE/custom,
`used:N`/`unused`, scheme, and full `class_uri`):

```bash
python examples/list_concepts_demo.py --db outputs/my_area.usap.gpkg
python examples/list_concepts_demo.py --db outputs/my_area.usap.gpkg --search Roof
python examples/list_concepts_demo.py --db outputs/my_area.usap.gpkg --used
```

---

## Opening a package in QGIS

A `.usap.gpkg` is a valid GeoPackage. Adding it to QGIS (or listing it with `ogrinfo`) shows four read-only layers:

```text
usap_annotations_view    attributes   annotations with concept, city object,
                                      status, and element counts
usap_concepts_view       attributes   accepted concept registry + usage
usap_city_objects_view   attributes   city objects (carriers show
                                      object_status = 'temporary')
usap_asset_extents       features     one derived 2D bounding box per
                                      registered asset
```

Notes:

- The extent boxes are **derived summaries** (the union of each asset's part
  bounds, captured at registration) — never actual geometry. They are written
  automatically, kept by `ON DELETE CASCADE`, and checked by `validate_report()`
  against the part bounds.
- The layer CRS defaults to the undefined SRS (−1) until declared — see the
  `"srs_id"` config key above or `set_package_srs(pkg.conn, epsg)` from Python
  (safe before or after registration; existing boxes are re-encoded).
- Declaring a CRS **requires its definition**: pass `"srs_wkt"` alongside
  `"srs_id"`, or install `usap[crs]` so the WKT can be looked up from the EPSG
  code. GeoPackage reserves "undefined" definitions for the built-in SRS ids
  −1 and 0 and requires a record defining every SRS a package actually uses.
- `set_package_srs` re-stamps the CRS id on the stored extent boxes but does
  **not** transform coordinates: USAP assumes one CRS per package. Assets
  registered in different CRSs are reported as a `MIXED_ASSET_CRS` warning
  rather than silently misplaced.
- Each view exposes its key as `OGC_FID`, the alias GDAL recognises as a
  view's feature id (a column merely called `fid` is carried as an ordinary
  attribute, so features got GDAL's own row numbers instead of USAP ids), and
  aggregate columns are `CAST` to INTEGER so they are not inferred as strings.
- Fine-grained content — element memberships, value fields — is not exposed as
  layers; use the Python API for those.
- USAP registers itself in `gpkg_extensions` as an Extended GeoPackage. The
  `definition` column currently holds a **placeholder** URI
  (`https://usap.invalid/...`) until the extension document has a public home
  — the file is readable everywhere, but the registration is not yet a
  resolvable reference.

---

## Run an end-to-end smoke test

After building a project package:

```bash
python examples/smoke_test_project_package.py \
  outputs/example_project.usap.gpkg \
  outputs/example_project_manifest.json \
  --batch-out outputs/smoke_batch.json
```

This creates one annotation, attaches it to:

```text
one CityGML city object
one LAS point asset part
one mesh face asset part
```

and then queries it back from both a selected LAS point and a selected mesh face.

Useful flags:

- `--replace-existing` — rerun and replace the same smoke annotation.
- `--city-object-uid YOUR_GML_ID` — use a specific CityGML object.
- `--mesh-representation-name buildings_lod2` — use a specific mesh
  representation.

---

## Reproduce the benchmark

The synthetic benchmark measures build and query performance on a generated
city — the evidence behind the project's performance claim (no external data
needed; run from the repo root):

```bash
python scripts/benchmark_phase1.py --buildings 1000 --repeat 5 --md bench.md
```

It generates a synthetic city (`create_synthetic_package` / `SyntheticConfig`,
also runnable standalone via `examples/build_synthetic.py`), times the build
and the core queries, validates the package, and writes the report to the
`--md`/`--json` paths. `--schema` defaults to the packaged schema; sizes are
tunable with `--buildings`, `--roof-faces`, `--wall-faces`, `--ground-faces`.

---

## Batch annotation format

Batch annotations (the "linking JSON" of [INGESTION.md](INGESTION.md)) are
JSON files. Several fields are derivable, so the minimal entry is just
*object + elements* (procedure 1) or *object + concept + elements*
(procedure 2):

- `concept` — optional when the linked city object already has a class
  (inherited from it); required otherwise, and when creating carriers.
- `annotation_uid` — optional when a city object is linked; derived as
  `ann_{object_uid}_{concept_local_name}` (stable across re-runs, so
  re-applying with `--replace-existing` edits in place). **The derivation is
  scoped to one object/concept pair**, which is what makes a re-run idempotent
  rather than duplicating — so two assertions that differ only in *when* or
  *how* they were made (the same concept on the same object at two timesteps,
  or from two methods) collide on it. Give those an explicit `annotation_uid`.
  Value-field annotations link no city object, so they already require one.
- `element_kind` — optional; defaults to the asset part's stored kind.
- parts are referenced by `asset_part_id` (int) **or** `asset_uri`
  (+ `part_path` when the asset has several parts) — exactly one of the two.
- `gml_id` and `source_object_id` — optional; what the entry knows about the
  *object* in the CityGML, so the package is not orphaned with respect to the
  source it was annotated against. Written on the same terms as
  `create_city_object` itself — a column still empty is filled, a column
  already holding something else raises — and written whether the entry created
  the object or merely named one that already existed. They are not conditional
  on `create_missing_city_objects`: an object that is already there is exactly
  the case that flag does not cover, and it is the case every re-run takes.
  Where the object has a `gml:id`, prefer using it *as* the `city_object_uid`;
  a carrier named otherwise cannot be recognised by a later CityGML import, and
  the two rows then collide on `DUPLICATE_GML_ID`.
- top-level `"create_missing_city_objects": true` (minimal-vocabulary
  procedure only) lets unknown `city_object_uid`s create carrier city
  objects: an identity, `object_status='temporary'` (the marker for later
  CityGML alignment), and whatever identity fields the entry supplies. They are
  **classless** — the entry's concept classes the annotation, not the object —
  so a later entry naming the same carrier must carry its own `concept`.
  Without the flag, unknown names fail loudly.
- `label` — optional; the annotation's display caption. On a re-run with
  `--replace-existing` it follows the partial-update rule: an entry that does
  not mention it leaves the stored one alone, and `"label": null` clears it.
  So a caption a user typed in the application survives the next run of a
  generator that knows nothing about it.
- `attributes` **replaces** an existing annotation's attributes on a re-run with
  `--replace-existing`; it does not merge. A key set from the application and
  not carried in the entry is discarded by the next re-ingestion, so anything
  that must survive a re-run has to be in the entry. (The Python API has both
  forms: `update_annotation(attributes=…)` merges, `attributes_json=` replaces.
  The batch payload has only the replacing one.)
- a key this list does not name raises rather than being silently dropped;
  prefix it with `_` to keep it as a comment.

Full-form example:

```json
{
  "annotations": [
    {
      "annotation_uid": "ann_energy_roof_001",
      "concept": "EnergyRoof",
      "city_object_uid": "building_1_roof_1",
      "label": "Roof plane, north wing",
      "status": "draft",
      "assessed_at": "2026-06-30T14:00:00Z",
      "confidence": 0.8,
      "attributes": {
        "domain": "energy_emissions",
        "method": "roof_detector_v2",
        "source": "survey_2026_06"
      },
      "memberships": [
        {
          "asset_part_id": 2,
          "element_kind": "point",
          "element_indices": [100, 101, 102]
        },
        {
          "asset_uri": "area_lod2",
          "element_indices": [40, 41, 42]
        }
      ]
    }
  ]
}
```

Apply a batch:

```bash
python examples/apply_annotation_batch.py \
  outputs/example_project.usap.gpkg \
  path/to/batch.json
```

Replace an existing annotation with the same `annotation_uid`:

```bash
python examples/apply_annotation_batch.py \
  outputs/example_project.usap.gpkg \
  path/to/batch.json \
  --replace-existing
```

An annotation may carry `"value_fields"` or `"path"` instead of (or alongside)
`"memberships"` — at least one of the three is required. Values are listed inline, one per element of the
asset part, with JSON `null` meaning "no value" (stored as NaN; float dtypes only):

```json
{
  "annotations": [
    {
      "annotation_uid": "ann_shadow_1400",
      "concept": "ShadowFraction",
      "attributes": { "validAt": "2026-06-21T14:00:00Z", "unit": "fraction" },
      "value_fields": [
        {
          "asset_part_id": 3,
          "element_kind": "face",
          "values": [0.0, 0.73, null, 0.5],
          "value_dtype": "f4"
        }
      ]
    }
  ]
}
```

A `"path"` is an **ordered** sequence, and a sibling of `"memberships"` rather
than a key inside one — a memberships entry is per-part, and a path is
cross-part. Each segment names its own part; `continues_previous` marks a
segment that carries on the previous one's run instead of starting a new one.
The membership is derived from the path, so an entry may carry `"path"` and no
`"memberships"` at all — and listing both for the same part raises, since that
states the same geometry twice:

```json
{
  "annotations": [
    {
      "annotation_uid": "ann_road_via_roma",
      "concept": "RoadCentreline",
      "label": "Via Roma, centreline",
      "path": [
        { "asset_part_id": 7, "element_indices": [49998, 49999] },
        { "asset_part_id": 8, "element_indices": [0, 1, 2],
          "continues_previous": true }
      ]
    }
  ]
}
```

On a re-run with `--replace-existing`, an entry that writes `"memberships"` onto
an assessment that already carries a path **raises** rather than stranding the
order. Carry the `"path"` key in the re-run too, or drop the path deliberately
through the Python API.

The batch importer validates:

```text
concept is registered (or inheritable from the linked object's class)
city object exists (unless create_missing_city_objects is set)
asset part exists and the asset_uri reference is unambiguous
element kind matches asset part (when given; defaulted otherwise)
path segments name a part of one asset; no part is both a path and a membership
element indices are in range
value fields cover the whole asset part; dtype is supported
annotation UID is not duplicated unless replacement is requested
```

---

## Python API examples

### Create a package and load concepts

```python
from usap import USAPPackage, load_citygml_schema, seed_default_ade_vocabulary

with USAPPackage.create("demo.usap.gpkg", overwrite=True) as pkg:
    # Concepts and their hierarchy, read from the OGC CityGML 3.0 XSDs.
    # USAP ships none of its own; download them from
    # schemas.opengis.net/citygml/citygml-3_0_0.zip.
    load_citygml_schema(pkg, "citygml-3.0-schemas/")

    seed_default_ade_vocabulary(pkg)

    # Which link types mean "part of". The 35 CityGML 3.0 relation properties
    # arrive classified (see "The CityGML 3.0 defaults"); declare only what your
    # data reads differently, or a link type outside them, such as an ADE's.
    # Here a building unit's storeys become its parts.
    pkg.register_relationship_type(
        "storey",
        code_space="http://www.opengis.net/citygml/building/3.0",
        category="containment",
    )
```

(`schema_path` defaults to the schema shipped inside the package, so this works
from a plain wheel install; pass it explicitly only to use a modified schema.)

### Register LAS and mesh assets

```python
from usap import register_las_asset, register_mesh_asset

las = register_las_asset(pkg, "data/area.las")

mesh = register_mesh_asset(
    pkg,
    "data/area_lod2.obj",
    representation_name="buildings_lod2",
    representation_kind="building_mesh",
    lod="LoD2",
)
```

### Import CityGML semantics

```python
from usap import import_citygml_semantics

result = import_citygml_semantics(pkg, "data/area.gml")

print(result.object_count)
print(result.relationship_count)
```

### Annotate elements with a CityGML concept

```python
from usap import ELEMENT_KIND_FACE

annotation = pkg.annotate_elements(
    concept="RoofSurface",
    annotation_uid="ann_roof_faces_001",
    asset_part_id=mesh.primary_asset_part_id,
    element_kind=ELEMENT_KIND_FACE,
    element_indices=[10, 11, 12],
    status="accepted",
)
```

### Annotate elements with an ADE/custom concept

```python
from usap import ELEMENT_KIND_POINT

annotation = pkg.annotate_elements(
    concept="EnergyRoof",
    annotation_uid="ann_energy_roof_points_001",
    city_object_uid="building_1_roof_1",
    asset_part_id=las.asset_part_id,
    element_kind=ELEMENT_KIND_POINT,
    element_indices=[100, 101, 102],
    attributes={
        "domain": "energy_emissions",
        "method": "manual_selection",
        "assessed_at": "2026-06-30T14:00:00Z",
    },
)
```

### Attach a second representation to the same annotation

```python
annotation = pkg.attach_annotation_elements(
    annotation_id=annotation["annotation_id"],
    asset_part_id=mesh.primary_asset_part_id,
    element_kind="face",
    element_indices=[40, 41, 42],
)
```

### Query annotations from selected elements

```python
matches = pkg.annotations_for_elements(
    asset_part_id=las.asset_part_id,
    element_kind="point",
    selected_indices=[101],
)

for match in matches:
    print(match["annotation_uid"], match["semantic_class"])
```

### Read, list, update, and delete annotations

```python
annotation = pkg.get_annotation(annotation_uid="ann_energy_roof_points_001")

items = pkg.list_annotations(
    semantic_class_local_name="EnergyRoof",
    status="draft",
)

updated = pkg.update_annotation(
    annotation["annotation_id"],
    status="accepted",
    confidence=0.9,
)

# Moving an annotation to another city object rewrites its 'represents' link
# in the same transaction, so it stops answering queries for the old object.
pkg.update_annotation(
    annotation["annotation_id"],
    primary_city_object_id=pkg.resolve_city_object("building_1_roof_2"),
)

pkg.delete_annotation(annotation["annotation_id"])
```

### Per-element value fields

```python
import numpy as np

# one value per face of the asset part; NaN = "no value"
shadow = np.clip(np.random.default_rng(0).normal(0.4, 0.2, mesh_face_count), 0, 1)

ann = pkg.annotate_value_field(
    concept="ShadowFraction",          # any registered concept: CityGML, ADE, or local
    asset_part_id=mesh_part_id,
    element_kind="face",
    values=shadow,                     # dtype: explicit > whitelisted ndarray dtype > 'f4'
    attributes={"validAt": "2026-06-21T14:00:00Z", "unit": "fraction"},
)
annotation_id = ann["annotation_id"]   # primary_city_object_id is always NULL

values = pkg.values_for_annotation(annotation_id)          # full dense array back
faces = pkg.elements_where(annotation_id, (">", 0.5))      # sorted face-index set
dim = pkg.elements_where(annotation_id, lambda v: (v > 0.2) & (v < 0.8))
stats = pkg.value_field_stats(annotation_id)               # min/max/count, no decode

# editing is whole-field rewrite (the exception path)
pkg.replace_value_field(annotation_id, mesh_part_id, "face", corrected_values)
```

---

## Element kinds

The user-facing API accepts readable element-kind names — `point`/`points`,
`face`/`faces`, `triangle`/`triangles` — and normalizes them to USAP
constants internally, so `element_kind="point"` and
`element_kind=ELEMENT_KIND_POINT` are equivalent.

---

## CityGML support

The CityGML importer is semantic-only: identities and relationships, never
geometry.

It imports:

```text
gml:id / object identity
semantic class, matched on the exact QName the document writes
typed relationships, in every serialization CityGML allows
source provenance
```

It does not import:

```text
full CityGML geometry
full schema validation
complete ADE XML interpretation
```

**Concepts are a precondition, not an output.** The import classifies elements
against concepts already registered, and raises if none are — it will not
invent a vocabulary, which is how a CityGML 2.0 `Building` used to end up filed
under a 3.0 class URI. Load `load_citygml_schema()` (or an ADE registry) first.

### Relationships: nesting is a serialization, not the relationship

The relationship is the **named property element**; whether its target sits
inside that element or behind an `xlink:href` only says where the target is
*defined*. Most CityGML properties accept either form — a surface shared
between two features *must* be written by reference — and six accept nothing
else (`generalizesTo`, `relatedTo`, `predecessor`, `successor`, `groupMember`,
`parent`).

The importer therefore runs two passes: one creating every city object and
indexing it by element and `gml:id`, then one resolving each relationship
property against that index. Three shapes are handled behind one resolver:

| Shape | |
|---|---|
| inline | the target is written inside the property element |
| xlink | the property carries `xlink:href`; the target is elsewhere in the document, or outside it |
| objectified | the property holds a `CityObjectRelation` or a `Role`, which carries the qualifier and then points at the target |

For an objectified `CityObjectRelation` the stored link type is the
`relationType` **code value** with its `codeSpace` — `adjacentTo`, not the
generic `relatedTo` carrier — so an open relation stays queryable in SQL. A
`Role` supplies the edge's `role`.

An `xlink:href` that does not resolve in this document is kept as an edge with
`to_external_uri` set, warned about at import, and reported by
`validate_report()` as `UNRESOLVED_RELATIONSHIP_TARGET`. A reference that is
not a city-object link at all — an appearance href, say — is skipped and
listed in `result.skipped_references` rather than minting a bogus edge.

The import writes **one graph** (`usap_default` unless `graph_name` says
otherwise). It used to write every edge twice, mirroring into `usap_default`,
which made half the relationship table a duplicate.

**What counts as CityGML.** Elements become city objects only when their
namespace is a CityGML one (`*opengis.net/citygml*`, any module, versions
1.0/2.0/3.0) — an element merely *named* `Building` in some other vocabulary
is skipped, and a document declaring no CityGML namespace at all is refused
rather than imported as zero objects. Likewise, only a real `gml:id`
(`*opengis.net/gml*`) is adopted as object identity; an `id` attribute from
another namespace is ignored and a generated uid is used instead.

**Version provenance.** The detected CityGML version is recorded in the asset
metadata (`citygml_version_hint`), and both concepts and link types carry the
namespace the document actually used — so a 2.0 `Building` and a 3.0 one are
different rows, and neither is silently filed under the other. This used to be
a known limitation: concepts came from a shipped 3.0 registry regardless of
what the file said.

---

## Mesh support

The mesh adapter reads **`.obj`, `.ply`, `.stl`, `.off` and `.vtk`** and is not limited to
LoD1/LoD2: building meshes, city triangulations, TIN terrain, photogrammetry
or simulation meshes all register the same way. Two conditions:

- **Face indices must remain stable for the registered file version.** If a
  mesh is remeshed, simplified, reordered, or re-exported in a way that
  changes face order, register it as a new asset.
- **Vertices must already be in their final coordinates.** The adapter reads
  geometries, not scenes.

`.glb`/`.gltf` are therefore **refused** rather than partially supported: a
glTF scene positions its geometries with node transforms and may instance one
geometry at several nodes, so reading the geometries alone yields bounds in
the wrong place and one asset part where the scene has several instances —
wrong data rather than missing data. Export with transforms baked in, or wait
for scene-graph support (see the future-work notes).

**OFF** (ASCII, with the optional `ST`, `C`, `N` prefixes) is read only by
USAP's own reader, whatever its size, and registered with
`usap:off-face-record-order-v1`: face *i* is the *i*-th face record of the
file, a quad or a polygon counting as one. trimesh is never used for it,
because it splits quads and polygons into triangles and moves them after the
file's triangles, so its face *i* is not the file's; `stream=False` on an OFF
file raises. A file with fewer vertices or faces than its header declares is
refused, and so are binary OFF, `4OFF` and `nOFF`. OFF has no registered media
type: the asset records `application/octet-stream`, and `"format": "off"` in
its metadata.

**VTK** (legacy ASCII, `DATASET POLYDATA`, versions up to 4.2) is read only by
USAP's own reader too — trimesh has no VTK reader — and registered with
`usap:vtk-face-record-order-v1`: face *i* is the *i*-th record of the
`POLYGONS` section, a quad or a polygon counting as one. Only polydata made of
polygons alone are read. VTK numbers a polydata's cells vertices, lines,
polygons, strips, so a `VERTICES` or `LINES` section would move every
polygon's cell id, and its `CELL_DATA` row, away from its record index, and a
triangle strip is one cell but several triangles; files with any of the three
are refused. With polygons alone, face *i* is VTK's cell *i* and the *i*-th
`CELL_DATA` row, so a per-face value the file carries is written against the
registered index space. The reader checks that the `POLYGONS` records add up
to the count and size their header declares, and that a `CELL_DATA` or
`POINT_DATA` count matches the polygons or the points. Refused as well:
`BINARY`, version 5 and later (cells written as `OFFSETS`/`CONNECTIVITY`
arrays), every other dataset (`UNSTRUCTURED_GRID`, …) and XML VTK
(`.vtp`, `.vtu`). Like OFF it records `application/octet-stream`, with
`"format": "vtk"`.

**Warning — OBJ and PLY with quads or polygons.** The face-record convention
(`usap:obj-face-record-order-v1`, `usap:ply-face-record-order-v1`) holds on the
streaming path only. Loaded with trimesh (`stream=False`, or a file under the
threshold) the same file is counted in triangles: an OBJ quad becomes two
faces in place, and a PLY's quads and polygons become triangles moved after
the file's own triangles. One file can therefore register with two different
index spaces depending on its size or on `stream`, and the recorded profile
does not describe the loaded one. Until this is resolved, register OBJ and PLY
meshes made of triangles only, or always register a given file through the
same path. Triangle-only files are unaffected, and STL holds triangles only.

### Large meshes

Registration is the **only** step that opens a mesh file. Everything after it
— annotating, editing, querying — works from the element count stored on the
asset part, so a 10 GB mesh is no more expensive to annotate than a 10 MB one.

Registration itself needs just two facts (face count, bounding box), and
loading a whole mesh to get them does not survive a large file. Files over
**256 MB** are therefore read in a streaming pass instead; `stream=True` /
`stream=False` overrides the threshold:

```python
register_mesh_asset(pkg, "city.ply", representation_name="city")               # auto
register_mesh_asset(pkg, "city.ply", representation_name="city", stream=True)  # forced
```

Measured on a 174 MB binary PLY (6 M faces), both paths recording identical
face counts and bounds:

| | time | peak RSS |
|---|---:|---:|
| `stream=False` (trimesh load) | 2.40 s | 758 MB |
| `stream=True` | 0.68 s | 121 MB |

Streaming readers exist for **`.ply`** (ASCII and binary), **`.obj`**,
**`.off`** and **`.vtk`** (ASCII; for OFF and VTK the only reader, see above)
only, and treat one file as one part. Two cases raise instead of guessing:

- an OBJ carrying several `o`/`g` groups — a normal load would split it into
  one part per group, and annotations bind to part names, so the same file
  must not register differently depending on its size;
- any other format (`.stl`) — no streaming reader, so load it in full.

`compute_hash=True` (the default) re-reads the whole file to SHA-256 it, which
is minutes on a 10 GB asset. It is what makes a later change to that file
detectable (`validate_report(level="external")`), so skip it deliberately, not
by accident.

An application that already holds the mesh has both facts in its own arrays,
and need not have the file read again at all:

```python
register_mesh_asset_with_geometries(
    pkg, "city.obj",
    [("default", face_count, (minx, miny, minz, maxx, maxy, maxz))],
    representation_name="city",
)
```

The file is then read only for its hash, and not at all with
`compute_hash=False`. On a 172 MB OBJ, `register_mesh_asset` took 2.40 s
(2.39 s of it reading geometry) and this 0.14 s, the cost of the hash alone. The
face counts are the caller's word — see "Integrating USAP into an application"
for when that word is safe to give.

---

## Validation

Validate a package in Python:

```python
report = pkg.validate_report()          # level="deep" by default
report.print()
```

Or run the command-line validator, which the wheel installs on PATH — no
Python needed to check a package:

```bash
usap validate outputs/example_project.usap.gpkg
usap validate outputs/example_project.usap.gpkg --level external
```

For a pipeline, `--json` emits the report as
`{"is_ok": bool, "issues": [{"severity", "code", "message", "table", "row_id",
"details"}]}` on stdout, and `--fail-on-warning` exits non-zero on warnings too
(the default follows `is_ok`, which counts errors only). The exit code is 0 when
the package passes and 1 when it does not.

### Levels

Validation costs scale with what it is allowed to read, so it comes in three
levels. `report.is_ok` always means "no errors **at the level you asked
for**" — a clean `basic` report is not a claim about payloads, and a clean
`deep` report is not a claim about the files on disk.

| Level | Reads | Use it for |
|---|---|---|
| `basic` | SQL columns only — never a block payload | packages with millions of membership blocks, or a fast pre-flight |
| `deep` *(default)* | + every membership/value/path payload | the normal correctness check |
| `external` | + every registered asset file (SHA-256) | before trusting a package whose sources may have moved or changed |

```text
basic     GeoPackage metadata and registered layers
          USAP profile presence and package_iri (INVALID_PACKAGE_IRI)
          orphan references
          membership/value block structure (counts, bounds, element kinds)
          path segment structure:
            encoding                     (UNSUPPORTED_PATH_ENCODING)
            empty segment                (EMPTY_PATH_SEGMENT)
            ordinals contiguous from 0   (PATH_SEGMENT_ORDINAL_GAP)
            first segment continues none (PATH_FIRST_SEGMENT_CONTINUES)
            segment inside its assessment's asset
                                        (PATH_OUTSIDE_ASSESSMENT_ASSET)
          assessment integrity:
            block annotation matches its assessment's
                                        (ASSESSMENT_ANNOTATION_MISMATCH)
            block stays inside its assessment's asset
                                        (MEMBERSHIP_OUTSIDE_ASSESSMENT_ASSET,
                                         VALUE_BLOCK_OUTSIDE_ASSESSMENT_ASSET)
            assessment status domain     (ASSESSMENT_UNKNOWN_STATUS)
            assessment covering nothing  (ASSESSMENT_WITHOUT_MEMBERSHIP, warning)
          semantic class closure
          concept registry duplicates
          two city objects claiming one gml_id (DUPLICATE_GML_ID)
          one asset uri split across a hashed and an unhashed row
                                        (DUPLICATE_ASSET_URI, warning)
          annotation primary object / 'represents' link agreement
          duplicate relationship edges (warning)
          unclassified relationship types in use (warning)
          relationship targets outside the package (warning)

deep      + membership payload decoding, offsets, stored min/max agreement
          + value payload decoding and stored min/max agreement
          + path payload decoding (CORRUPT_PATH_PAYLOAD, PATH_COUNT_MISMATCH,
            PATH_OUT_OF_ASSET_PART_RANGE) and the path/membership invariant
            (PATH_MEMBERSHIP_MISMATCH)
          + a stranded 'usap:path' attributes key (PATH_IN_ATTRIBUTES, warning)
          + asset extent recomputation
          + more than one CRS across the registered assets
                                         (MIXED_ASSET_CRS, warning)
          + content hash canonical form  (NON_CANONICAL_CONTENT_HASH, warning)
          + annotated asset part with no declared indexing convention
                                         (ASSET_PART_NO_INDEXING_PROFILE, warning)
          + city object containment cycles (containment category only)
          + annotation status / confidence / attributes-JSON domain values

external  + asset file exists            (ASSET_FILE_MISSING)
          + asset file hash unchanged    (ASSET_FILE_CHANGED)
          + asset registered unhashed    (ASSET_NOT_HASHED, warning)
```

`verify_assets(pkg.conn)` runs the external check on its own and returns one
record per asset (`ok` / `missing` / `changed` / `unhashed`) instead of a
report. Note what this does **not** do: USAP can detect that a file changed,
but it cannot rebind annotations to it — element indices into the new file
may mean something entirely different. Re-register the new version as its own
asset.

**Where an asset uri points.** A relative `uri` is resolved against the
directory holding the package, not the process's working directory, so a
package and its assets can be moved or renamed together and still verify — the
rule glTF applies to external buffers and 3D Tiles to tileset content. An
absolute uri is used as given. Registering `uri="area.las"` beside the package
is therefore portable; registering `/home/me/data/area.las` records one
machine's layout, and reports `missing` on every other.

`build_project_package` validates at `deep` before committing; set
`"validation_level"` in the project config to change that.

### Domain values

`status`, `object_status` and `confidence` are constrained, on write
(`create_annotation`/`update_annotation`/`create_city_object` raise) and at
the `deep` validation level for packages written another way:

```text
annotation status    draft | accepted | rejected | superseded
city object status   accepted | temporary
confidence           NULL, or a number in [0, 1]
label                NULL, or any text. Not unique, not an identifier
attributes_json      NULL, or text that parses as JSON
```

Timestamps (`usap_annotation.created_at` / `updated_at`,
`usap_edit_log.created_at`) are UTC ISO-8601 to the second, with the `Z`
offset — `2026-08-08T14:37:30Z`. Not SQLite's `CURRENT_TIMESTAMP`
(`YYYY-MM-DD HH:MM:SS`), which has no date/time separator and no timezone
marker and so is not an `xsd:dateTime`.

---

## Standards positioning

USAP's annotation model lines up with the **W3C Web Annotation Data Model**:
an annotation carries bodies identifying the semantic concept and the
authoritative city object, and targets selecting indexed elements of
operational 3D assets. The concept-registry format is likewise a thin JSON
form of a SKOS concept scheme (see "Concept registries").

**Full adoption is future work** — a published JSON-LD context, a USAP
vocabulary for the 3D-specific terms W3C leaves extensible (a digest-based
state and an indexed-element selector), and conforming export/import. USAP
does **not** currently claim conformance, and a `.usap.gpkg` is not a W3C
JSON-LD document.

What is already in place are the parts that could not be added afterwards
without rewriting existing packages:

```text
package identity      usap_profile.package_iri, minted as a UUID URN
content hashes        canonical 'algorithm:digest'
timestamps            UTC ISO-8601 with 'Z'
index provenance      usap_asset_part.indexing_profile
concept provenance    source_namespace / concept_iri, backfillable by re-seeding
```

Deliberately still open: which namespace concept IRIs live under. Nothing
above depends on that choice — recording provenance is what keeps the
identifier *derivable* whenever the namespace is settled.

The full mapping, the remaining work, and the conformance classes it would
introduce are in
[FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md](../FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md).