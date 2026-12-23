# USAP test suite

What each test protects and why. Run everything with:

```bash
python -m pytest
```

(pytest is configured in `pyproject.toml`: `pythonpath=["src"]`,
`testpaths=["tests"]` — run it from the repo root.)

## Shared helpers and fixtures (`tests/conftest.py`)

- `SCHEMA_PATH` — the packaged `src/usap/data/schema.sql` (re-exported from
  `usap.DEFAULT_SCHEMA_PATH`, so the suite passes against an installed wheel).
- `make_pkg(tmp_path, name=..., default_relationship_types=True)` — create a
  fresh package: no concepts, no objects, and the CityGML 3.0 link categories
  `create()` registers. `default_relationship_types=False` gives the empty link
  vocabulary of a package created before 0.6.1.
- `make_mesh_part(pkg, element_count=...)` — register a bare mesh asset with
  one face part; returns the `asset_part_id`.
- `pkg` / `mesh_part` — pytest fixtures wrapping the two helpers; `bare_pkg`,
  a package created without the link defaults, as 0.6.0 created it.
- `assert_package_valid(pkg)` — assert `validate_report()` is clean, printing
  the issues on failure.
- `executed_plans(pkg, call)` — the `EXPLAIN QUERY PLAN` of every query
  `call` runs, recorded from the connection itself. Plan tests use it so they
  check the SQL the SDK actually executes, not a copy pasted into the test.
- `write_tiny_las(path, point_count)` / `write_tiny_mesh(path)` — minimal real
  LAS / 2-triangle mesh files for adapter and end-to-end tests.

`seed_citygml_concepts()` stands in for the concept source a package normally
supplies itself: it loads `tests/fixtures/citygml_3_0_subset/` — a faithful
subset of the OGC schemas, every name and `substitutionGroup` copied verbatim.
USAP ships no CityGML vocabulary, so the suite brings its own rather than
depending on the full OGC distribution. Which properties mean part-of needs no
helper: `create()` registers the shipped CityGML 3.0 categories
(`usap.constants.CITYGML_3_0_RELATIONSHIP_CATEGORIES`), and
`CITYGML_CONTAINMENT_CONFIG` is the same table as a config fragment.

## Core data model — `test_core.py`

- `test_selected_face_returns_roof_annotation` — the central promise: selecting
  elements returns the annotations that cover them, with matched indices.
- `test_annotation_membership_is_split_into_two_blocks` — memberships must be
  stored in blocks (bounded decode cost), not one giant blob.
- `test_city_object_query_uses_usap_default_descendants` — object queries
  traverse the relationship graph (building → parts), not just direct links.
- `test_city_object_query_finds_annotation_without_object_link` — annotations
  attached to a descendant's elements are found even without an explicit
  annotation↔object link row; validation still reports the missing link, since
  the package breaks the primary-object invariant.
- `test_city_object_query_follows_only_representing_links` — object queries
  follow `represents` links only, so a `derivedFrom` link does not make the
  annotation's elements part of the object it was derived from.
- `test_standalone_object_answers_for_itself` — an object with no edges at all
  is still its own only part, so its annotations survive the default
  `include_descendants=True` (they used to disappear, silently and validly).
- `test_descendants_follow_containment_edges_only` — the object graph is
  typed: an `adjacentTo` edge must not report the neighbour's elements as
  parts of this object, while `relationship_categories=`/`relationship_types=`
  can opt into it.
- `test_link_city_objects_is_idempotent` — re-linking an identical edge
  returns the existing `relationship_id` instead of inserting a duplicate,
  while a variant edge (different role) still inserts; CityGML re-imports in
  update mode rely on this.
- `test_log_edit_writes_row` — the edit log is the package's provenance trail;
  a custom operation recorded via the public API must land in `usap_edit_log`.
- `test_create_failure_leaves_no_artifacts` — a failed `create()` must not
  leave a half-initialized file or open connection behind (a retry would
  otherwise hit "Database already exists"), including when the broken script
  manages its own transaction and so takes the run-as-given route.
- `test_create_runs_the_schema_in_one_transaction` — `executescript` runs
  each statement in autocommit, one commit and one disk sync per `CREATE` (9 s
  for an empty package on a slow disk). Counting `COMMIT` statements cannot
  catch that, since an autocommit never appears as one and the old code also
  issued a single explicit `COMMIT`; so a traced connection checks that every
  statement but the `BEGIN` ran inside the transaction. The trace sees a
  statement with the comments above it in the file, which are stripped first.
- `test_create_builds_the_same_package_with_or_without_its_own_transaction` —
  a `schema_path` wrapped in `BEGIN`/`COMMIT` (as City3D's is) is run as given
  and builds the same package as the default route: same `sqlite_master`,
  pragmas, `gpkg_*` rows and profile, valid, foreign keys on. A `CREATE
  TRIGGER`, whose body has a `BEGIN` of its own, is not mistaken for such a
  script and still runs in one transaction.
- `test_default_paths_work_from_any_cwd` — default schema/vocabulary paths
  are package-anchored, not CWD-dependent (and ship in the wheel).
- `test_annotations_for_elements_survives_huge_selection` — id lists larger
  than SQLite's variable limit are chunked (and chunked results merged).
- `test_elements_for_city_object_survives_many_descendants` — a thousand
  descendants stay one query (the CTE binds no per-id variables), and an
  annotation reachable by two paths is still returned once.
- `test_raw_write_then_sdk_write_both_persist` — an implicit transaction
  opened by a raw `pkg.conn` write is adopted and committed by the next SDK
  write.
- `test_normalize_element_kind_is_strict` — unknown element kinds raise.
- `test_list_assets_and_parts` — the enumeration an application's layer panel
  runs: every registered asset with its part and element counts, filtered by
  kind, then drilled into one asset's parts.
- `test_elements_for_city_objects_is_the_call_an_app_owns_its_tree_uses` — the
  plural call, for the integration where the object hierarchy lives outside
  USAP. `docs/HANDOFF.md` tells the application to use only this form, so it is
  tested in the state that makes the singular form dangerous: a carrier-only
  package with an empty link graph, where `elements_for_city_object("b1")`
  returns nothing while looking like it asked for the subtree. Also pins that
  blocks carry `asset_part_id` for viewport routing, and that an annotation
  reached through two of the given objects is returned once.
- `test_list_city_objects_and_children` — the same for an object tree: list
  all, filter to carriers (`object_status="temporary"` — the alignment hook),
  and expand a node to its direct children by id or by uid.
- `test_reregistering_an_asset_with_different_values_raises` /
  `test_reregistering_a_part_with_a_different_count_raises` — idempotent
  registration must mean "already registered **as the same thing**"; a
  conflicting kind or element count raises instead of returning a row that
  describes something the caller did not register.
- `test_omitting_the_hash_finds_a_hashed_row` /
  `test_supplying_a_hash_fills_a_row_that_has_none` — `(uri, content_hash)` is a
  uniqueness key, not a lookup the caller must reproduce, so the hash follows
  the same omission rule as every other field. Each asserts the row *count* as
  well as the id: the failure these pin was a silent second row, not a wrong
  return value.
- `test_a_different_hash_is_still_a_separate_asset` /
  `test_a_uri_at_several_hashes_cannot_be_named_without_one` — the limits of
  that fallback. A disagreeing hash is a new version and stays its own asset;
  once a uri has two, the bare call raises `USAPAmbiguityError` rather than
  guessing, as `resolve_asset` does for the same shape.
- `test_recreating_a_city_object_with_a_different_class_raises` — the same
  doctrine for city objects. Idempotency on `object_uid` is what makes a
  `gml:id` usable as the key, but a repeat call naming a *different* class had
  been discarding it silently — and that arises naturally, since an
  annotation's concept (`EnergyRoof`) is usually not the object's CityGML class
  (`RoofSurface`). Only supplied fields are compared, so the bare
  `create_city_object(uid)` lookup still resolves.
- `test_annotation_domain_values_are_refused` — an unknown status, a
  confidence of 7.5, and non-JSON attributes are refused on create *and* on
  update; each of them breaks a reader rather than merely looking odd.
- `test_open_refuses_a_foreign_sqlite_file` /
  `test_open_refuses_an_unsupported_profile_version` — `open()` gates on the
  package being USAP and readable by this build, instead of failing later
  with "no such table: usap_asset".

## Annotation CRUD — `test_annotation_crud.py`

- `test_get_and_update_annotation` — read/update round-trip of the editable
  claim fields (status, confidence, attributes).
- `test_list_annotations_with_filters` — listing filters (status, concept,
  city object) return exactly the matching annotations.
- `test_list_annotations_by_object_matches_the_primary_and_every_link` — the
  object filter, case by case: the primary object, a `usap_annotation_object`
  link alone, a link whose `relation_type` is not `represents`, an unknown
  uid or id, and the combination with `status`, `limit` and the other object
  spelling — with the order pinned too. 0.6.0 rewrote the SQL behind it (an
  indexed `IN (… UNION …)` instead of `OR EXISTS`), and the answer must not
  have moved.
- `test_list_annotations_asset_filter_separates_two_assets` — the `asset_id` /
  `asset_part_id` filters, which are how an application loads the annotations
  of the asset it has just opened. **Two** assets and two parts are what make
  this testable at all: with one of each, the filters are indistinguishable
  from no-ops — they return everything either way, so a broken implementation
  looks exactly like a working one. The fixture mirrors the real case, a point
  cloud and a mesh of the same area, and includes a claim spanning both (it
  must appear under each: this is a filter, not a partition) and one with no
  membership at all (it belongs to no asset).
- `test_reverse_query_reports_the_same_identifiers_as_the_detail_read` — a
  lasso and a detail panel must name the same CityObject the same way.
  `annotations_for_elements` used to return `object_uid` alone while
  `get_annotation` and `list_annotations` also returned `gml_id`. The fixture
  deliberately gives the object a `gml_id` *different* from its `object_uid`,
  since with them equal a column aliased to the wrong one would still pass.
  Also pins the unlinked case: both fields `None`, not absent.
- The `update_annotation(attributes=…)` merge group —
  `test_update_annotation_attributes_merges_rather_than_replacing`,
  `..._replaces_a_key_it_names`, `..._none_removes_a_key`,
  `..._merges_into_an_empty_field`, `..._emptied_stays_an_object`,
  `test_update_annotation_refuses_attributes_and_attributes_json_together`,
  `..._refuses_a_non_object_stored_value`, `..._requires_a_dict`.
  `attributes_json` is a multi-key field whose contents are prescribed
  (`method`, `source`, the reserved `usap:` keys), so changing one key by
  rewriting the column discarded the rest — the merge form exists to make that
  impossible. What the group pins beyond the happy path: `None` removes a key
  rather than storing a null (a null key still reads as present); an emptied
  result stays `'{}'` rather than becoming NULL, since blanking the field is
  `attributes_json=None`'s job; and a stored value that is valid JSON but not an
  object is refused rather than silently replaced.
- The `label` group — `test_label_round_trips_through_every_read_path`,
  `test_label_is_editable_and_clearable`,
  `test_omitting_the_label_leaves_it_alone`,
  `test_the_label_is_not_an_identifier`. The first asserts all **three** read
  paths, because a column added to one SELECT and forgotten in another is
  exactly how the 0.4.2 `gml_id`/`object_uid` mismatch happened. The last is the
  reason the column is safe to have: no UNIQUE, no lookup accepts it, and two
  annotations may share a caption — so it cannot become a fourth name to
  reconcile beside `annotation_uid`, `object_uid` and `gml_id`.
- `test_delete_annotation_cascades_membership` — deleting an annotation must
  not orphan its membership blocks.
- `test_create_annotation_rejects_conflicting_concept` — re-using an
  `annotation_uid` with a different concept must raise, not silently replace
  the existing claim.
- `test_integrity_violations_raise_usap_error` — constraint violations
  surface as `USAPError`, not raw `sqlite3` exceptions.
- `test_update_annotation_moves_primary_object_link` /
  `test_update_annotation_clearing_primary_object_removes_link` — changing (or
  clearing) `primary_city_object_id` moves the `represents` link with it, so
  the annotation stops answering queries for the object it left.
- `test_update_annotation_keeps_other_object_links` — a move rewrites only the
  old primary link; other link types (e.g. `derivedFrom`) record separate facts
  and survive.
- `test_update_annotation_link_move_rolls_back_with_its_transaction` — column
  and link row move together or not at all.
- `test_update_annotation_repairs_missing_primary_object_link` — re-stating the
  current primary object restores a missing link row.

## Concept layer

`test_concept_registry.py`:

- `test_vocabulary_seeding_is_idempotent` — re-seeding the same vocabulary
  must not duplicate concepts.
- `test_seeding_a_vocabulary_file_commits_once` /
  `test_loading_a_citygml_schema_commits_once` — one file, one `COMMIT`.
  `create_semantic_class` opens its own transaction, so outside an outer one
  every concept used to commit and sync on its own: City3D's first annotation
  timed out seeding 889 concepts. What is written must be identical to seeding
  inside a caller's transaction.
- `test_a_vocabulary_file_that_fails_halfway_leaves_nothing` /
  `test_a_citygml_schema_that_fails_halfway_leaves_nothing` — a failure after
  some concepts were created leaves none of them, so the file can be fixed and
  re-run from clean. The schema case fails on a contradiction with an existing
  `Building`, after the abstract classes were created parents-first.
- `test_list_accepted_concepts` — the registry listing (scheme, uri, ADE flag)
  is queryable.
- `test_get_semantic_class_and_concept_exists` — point lookups of registered
  concepts.
- `test_unknown_concept_fails_loudly` — annotating with an unregistered
  concept is an error, not a silent auto-create.
- `test_ambiguous_local_name_requires_scheme_or_uri` — the same local name in
  two schemes must raise an ambiguity error, not pick one silently.

`test_concept_layer.py` (minimal local vocabularies + hierarchy):

- `test_minimal_vocabulary_seeds_and_annotates` — a names-only vocabulary
  (derived `class_uri`, parent by name) is enough to annotate.
- `test_minimal_vocabulary_reingest_is_additive` — re-loading an updated
  vocabulary file adds concepts without duplicating existing ones.
- `test_changing_parent_on_reingest_raises` — silently re-parenting a concept
  would corrupt the hierarchy closure; it must raise.
- `test_reingest_backfills_missing_provenance` — a registry that gains
  provenance later must be able to reach packages that already exist. Without
  backfill, seeding reports success and silently keeps the old `NULL`s, so
  enriching a package would mean rebuilding it.
- `test_reingest_does_not_overwrite_existing_provenance` — backfill fills
  gaps only; re-seeding must never become a quiet way to change what a
  concept already claims to be.
- `test_backfilled_parent_reaches_the_closure` — the closure is written
  eagerly at insert, so a parent arriving through a backfill has to be
  propagated too, or the hierarchy looks right in `usap_semantic_class` while
  subclass queries keep missing the edge.
- `test_list_accepted_concepts_in_use_flag` — `in_use`/`annotation_count`
  scouting reflects actual annotations.
- `test_subclass_block_query_uses_indexes` — hierarchy-accelerated queries
  must be served by the closure/index tables, not table scans
  (asserts on `EXPLAIN QUERY PLAN`; may need updating on SQLite upgrades).
- `test_ambiguous_vocabulary_parent_reports_ambiguity` — a vocabulary parent
  name matching concepts in several schemes reports ambiguity, not
  "not registered".

`test_external_vocabulary.py`:

- `test_citygml_concepts_are_derived_from_the_schema` /
  `test_relation_objects_are_concepts_but_not_city_objects` /
  `test_seed_default_ade_vocabulary`
  — the bundled example registries load and expose their expected concepts.

## Concept-first annotation API — `test_concept_annotation_api.py`

- `test_annotate_elements_with_citygml_concept` — `annotate_elements` accepts
  a concept by name and creates the annotation + membership in one call.
- `test_annotate_elements_with_ade_concept_and_city_object` — an ADE/custom
  concept can make a *different* claim on a CityGML object (e.g. `EnergyRoof`
  on a `RoofSurface`), linked to that object.
- `test_attach_annotation_elements_adds_second_representation` — attaching a
  second asset part's elements to an existing annotation spans representations
  without duplicating the claim.

## Value fields — `test_value_fields.py`

The v1 contract: dense full-coverage scalar fields bound to an asset part,
typed by a registered concept, queryable by value, edited by whole-field
rewrite.

- `test_round_trip_with_nan_holes` — NaN means "no value" and survives the
  round-trip.
- `test_elements_where_query_intent` — value queries return sorted element
  indices, same shape as membership queries.
- `test_concept_must_be_registered_and_field_is_asset_bound` — fields obey the
  same concept rule as annotations and can never reference a city object.
- `test_minimal_local_vocabulary_concept_works` — value fields work with
  names-only vocabularies too.
- `test_chunking_and_block_pruning` — large fields are stored in chunks and
  queries prune blocks via per-block min/max instead of decoding everything.
- `test_replace_overwrites_old_field` — whole-field rewrite is the only edit
  path; stale blocks must not survive.
- `test_dtype_fidelity` — each supported dtype round-trips bit-exactly.
- `test_narrowing_cast_allows_rounding_but_not_overflow` — strict casting must
  not block legitimate f8→f4 precision rounding, but a value that would become
  `inf` must raise.
- `test_error_paths` — partial coverage, NaN in integer fields, unsupported
  dtypes, and unknown annotations all fail loudly.
- `test_validation_flags_corrupt_value_blocks` — `validate_report()` catches
  hand-corrupted payloads, not just the readers.
- `test_batch_value_fields` — the batch format carries value fields (JSON
  `null` = "no value").
- `test_value_field_stats` — decode-free stats (min/max/count) agree with the
  decoded values.
- `test_integer_dtype_rejects_out_of_range_and_truncation` — integer value
  dtypes never wrap or truncate silently.
- `test_mixed_dtype_field_fails_validation` — a field mixing dtypes across
  blocks fails `validate_report()`, not only the readers.
- `test_all_value_readers_reject_partial_fields` — all three readers enforce
  the full-coverage contract.

## Asset adapters

`test_asset_adapters.py`:

- `test_register_asset_and_annotate_elements[las|mesh]` — one parametrized
  round-trip per adapter: registering an external asset yields an asset part
  whose elements can be annotated and queried back; per-adapter blocks pin
  what registration must capture (LAS point count from the header; mesh parts,
  face counts, and representation metadata).
- `test_gltf_mesh_registration_is_refused` — a glTF scene carries node
  transforms and instancing that this adapter cannot see, so registering one
  would record wrong bounds and part identity rather than none; `.glb`/`.gltf`
  must be refused, leaving nothing half-registered.
- `test_mesh_registration_records_the_indexing_profile[ply|obj|stl|off|vtk]` /
  `test_las_registration_records_the_indexing_profile` — a content hash proves
  the source bytes, not how a reader turns them into element 0, 1, 2. Each
  adapter must record the convention it used.
- `test_reregistering_a_part_under_a_different_profile_raises` — reading one
  part under two conventions would repoint every membership without changing
  a single stored index, so it is refused like any other conflicting
  re-registration.
- `test_known_geometries_write_the_rows_register_mesh_asset_writes[ply|obj|off|vtk]` —
  `register_mesh_asset_with_geometries`, given the facts `register_mesh_asset`
  reads, writes the same asset, parts and extent, metadata included, except
  for `facts_source` (`"caller"`) and `streamed` (null). Re-registering with
  the same facts is idempotent; registering the file through the other
  function too is a conflicting re-registration.
- `test_known_geometries_are_not_read_from_the_file` — the point of the
  function: a file no mesh reader could parse registers fine, the hash is the
  only read, and `compute_hash=False` reads nothing.
- `test_known_geometries_keep_the_part_index_of_skipped_ones` — several
  geometries, one without faces: it is skipped and the others keep their
  position in `part_path`; numpy scalars and arrays, which is what a loader
  hands over, are accepted.
- `test_inconsistent_known_geometries_are_refused` — a negative, fractional or
  boolean face count, a repeated or non-string name, an entry that is not a
  triple, bounds that are not six finite numbers (trimesh's `(2, 3)` shape
  included, with the way to flatten it in the message) or that have a min
  above its max: `USAPError`, nothing written.
- `test_known_geometries_without_faces_raise_like_register_mesh_asset` — no
  geometry, or none with faces: the same `ValueError`s as
  `register_mesh_asset`.
- `test_known_geometries_keep_the_file_checks` — the file is not read but must
  exist, and glTF stays refused.

`test_citygml_adapter.py`:

- `test_import_tiny_citygml_semantics` — the semantic-only import: objects by
  `gml:id`, classes matched on the exact QName, relationships typed by the
  CityGML property they came through (`boundary`, not a renamed `boundedBy`)
  and carrying that property's namespace — never geometry.
- `test_import_without_concepts_fails_loud` — concepts are a precondition:
  USAP ships no CityGML vocabulary, and importing zero objects would read as
  "this file has no buildings".
- `test_parts_are_reachable_at_every_depth` — both CityGML 3.0 containment
  properties are followed, `core:boundary` and `con:fillingSurface`, so a
  window nested under a wall is part of the building — with nothing declared,
  from the defaults alone. The predecessor hardcoded four CityGML *2.0*
  tokens, so `fillingSurface` was recorded and then never traversed.
- `test_uncategorised_links_are_recorded_but_not_traversed` — what happens to
  a link type nothing classifies (here, on a package created without the
  defaults): every edge is still stored and queryable by name,
  `descendants_of` returns the root alone, and validation warns
  `UNCLASSIFIED_RELATIONSHIP_TYPE`. It must be visible, never silent.
- `test_malformed_citygml_fails_loud` — a truncated/invalid file must refuse
  to import (it used to be silently half-parsed with `recover=True`).
- `test_non_citygml_namespace_is_refused` — matching on element local names
  alone imported any XML using the word "Building" as a CityGML building;
  the namespace must gate it, and a non-CityGML document is refused outright
  rather than importing zero objects.
- `test_foreign_id_attribute_is_not_a_gml_id` — only a real `gml:id` becomes
  object identity; an `id` attribute from another vocabulary must not be
  adopted as the uid annotations bind to.

## Relationship serialization — `test_citygml_xlink.py`

A CityGML relationship is the named *property element*; nesting and
`xlink:href` are two ways to serialize the same thing. The adapter this
replaces read nesting only, so a document written by reference imported as a
pile of unrelated roots with no warning.

- `test_inline_and_xlink_produce_the_same_graph` — the headline test. The same
  semantics in both serializations must give identical edge sets, asserted
  non-empty (two empty sets are also equal, which is the bug being guarded).
  Before the two-pass rewrite this was 3 edges versus 0.
- `test_xlink_only_properties_are_visible` — `generalizesTo` and `relatedTo`
  accept no inline form at all, so a nesting-only reader could never see them
  however the file was written. An objectified `CityObjectRelation` stores the
  `relationType` code value with its `codeSpace`, so `adjacentTo` is queryable
  in SQL rather than buried in JSON.
- `test_group_role_populates_the_role_column` — `grp:Role.role` is the only
  role qualifier in CityGML 3.0; it is read from the document, never derived
  from the target's class as the old adapter did.
- `test_target_outside_the_document_is_kept_and_warned` — a cross-document
  href is a real typed statement: it is stored with `to_external_uri`, warns
  at import, and reports as a warning rather than an error.
- `test_appearance_hrefs_do_not_become_city_object_edges` — the appearance
  module is also under `opengis.net/citygml`, so an unguarded xlink path would
  mint a bogus edge and a bogus link type from `<app:target>`.
- `test_import_writes_one_graph` — the import used to write every edge twice,
  mirroring into `usap_default`; half the relationship table was a duplicate.

## The typed object graph — `test_relationship_graph.py`

- `test_category_is_a_default_not_a_policy` — the default follows containment,
  a wider category reaches a peer, and naming a type exactly reaches it while
  excluding the parts. That triple is what makes the default a choice.
- `test_one_query_can_name_several_link_types` — a `(name, code_space)` pair
  per entry, because one query routinely spans modules and a single
  `code_space` argument cannot express that.
- `test_empty_type_filter_matches_nothing` / `test_unknown_type_or_category_raises`
  — an explicit empty filter is not "no filter", and a typo raises rather than
  quietly answering "this object has no parts".
- `test_traversal_direction` / `test_one_hop_direction_and_default_type_filter`
  / `test_unknown_direction_raises` — edges are directed but not hierarchical,
  so direction is a query argument. One-hop defaults to *every* type: a "what
  is related to this" that hid peer links would be a trap.
- `test_related_city_objects_returns_edges` /
  `test_external_target_is_stored_and_only_visible_as_an_edge` — the only view
  that can show a target outside the package, since such an edge has no object
  row for `list_city_objects` to return.
- `test_registering_is_idempotent_and_enriching` /
  `test_same_name_in_two_code_spaces_stays_distinct` /
  `test_list_relationship_types_counts_edges` — the registry: a category
  arriving late is filled in (on a CityGML 2.0 type, which no default covers),
  a contradicting one raises, and the same name from two namespaces stays two
  types.
- `test_type_cache_is_dropped_when_a_transaction_rolls_back` — an
  auto-registration inside a failed transaction no longer exists, and a cache
  still handing out its id would make the next insert die on the foreign key.
- `test_exactly_one_endpoint_is_enforced` /
  `test_duplicate_type_identity_is_rejected_by_the_database` — the `CHECK`,
  and the COALESCE'd unique index (NULLs are distinct in a SQLite unique
  index, so a plain constraint would admit `('boundary', NULL)` twice).
- `test_descendant_walk_uses_its_index` — the 400x regression detector:
  `EXPLAIN QUERY PLAN` over the recursive CTE, in all three directions, must
  look edges up by their anchor and never scan or range over the relationship
  table. It binds **two** relationship types on purpose: with one, SQLite picks
  the right index even when the external-target filter is not kept out of index
  selection, which is how that regression went unnoticed.
- `test_one_hop_outward_branch_uses_the_from_index` — the one-hop queries
  (`related_to`, `related_city_objects(include_external=False)`) have the same
  trap: read as a range on `to_city_object_id`, the target's `NOT NULL` moved
  the `out` branch onto `usap_rel_by_to_graph` and every call read nearly every
  edge — with one edge in the package and no type filter.
- `test_target_not_null_filter_keeps_its_meaning` — what the unary `+` must
  not change: an edge leaving the document stays out of every traversal, in
  every direction, with and without a type filter.
- `test_both_directions_terminate_and_do_not_duplicate` — `UNION` in the
  recursive term both deduplicates and stops a two-way walk oscillating
  across one edge.

## The CityGML 3.0 link defaults — `test_relationship_defaults.py`

`USAPPackage.create` registers a category for the 35 CityGML 3.0 relation
properties. These tests pin that they are defaults and not a policy, and that
none of it is a schema change.

- `test_the_table_names_35_distinct_citygml_3_0_properties` — the shipped
  table: 35 distinct `(local_name, code_space)` keys, all in CityGML 3.0
  namespaces, with valid categories, and the two pairs that point both ways
  (`storey`/`buildingUnit`, `predecessor`/`successor`) never containment, or a
  file using both directions would make each object its own part.
- `test_a_new_package_carries_the_citygml_3_0_defaults` /
  `test_the_defaults_survive_close_and_reopen` — a new package lists exactly
  the table, every row marked as a default, the profile version unchanged,
  and one edit-log entry for the lot.
- `test_create_can_leave_the_defaults_out` — `default_relationship_types=False`
  gives the empty link vocabulary 0.6.0 created.
- `test_a_declaration_replaces_a_default_once` /
  `test_a_declaration_that_agrees_turns_the_default_into_a_declaration` /
  `test_a_declaration_without_a_category_leaves_the_default` — the rule. A
  declaration replaces a default and is logged; one that agrees turns it into a
  declaration, so "confirm, then contradict" raises in either loading order;
  a declaration with no category changes nothing.
- `test_the_defaults_fill_a_package_created_before_them` — the upgrade path:
  on a package built without the defaults, with edges, one category declared
  differently and the import's own types unclassified,
  `register_default_relationship_types` fills the empty ones, keeps and reports
  the different one without raising, leaves the package valid, and is
  idempotent. What it filled is still a default a declaration may replace.
- `test_the_defaults_keep_the_metadata_a_type_already_has` — the marker joins
  the keys already in `metadata_json` and leaves with the default; metadata
  that is not a JSON object is never overwritten, and the category goes in
  unmarked.
- `test_a_citygml_3_0_import_is_classified_from_creation` — the acceptance
  case: a Building reaches its surfaces, opening, room and subdivisions, a
  Bridge its part and room, a Road its section and traffic spaces, with no
  `UNCLASSIFIED_RELATIONSHIP_TYPE` and no cycle from the two peer pairs.
- `test_an_external_xlink_of_a_default_property_is_kept` — the import trusts
  an xlink leaving the document only for a link type it already knows, so a
  `buildingRoom` pointing at another file is now stored as an external edge;
  without the defaults it is skipped, as before.
- `test_the_reference_table_lists_exactly_the_shipped_defaults` — the table in
  REFERENCE.md and the constant cannot drift apart.

`tests/test_realdata.py` adds
`test_n2_the_link_defaults_are_every_relation_property_of_the_schemas`: with
`--realdata-dir`, it derives every property linking two city objects from the
real OGC XSDs and requires the table to equal it, nothing missing and nothing
extra. The list this one replaced held CityGML 2.0 tokens, and nothing compared
it with a schema. It skips when the vocabulary lacks one of the modules.

## Query plans — `test_query_plans.py`

What the profile-0.6.0 indexes and query shapes are for. Each test records
the SQL a public call actually executes (`executed_plans`) and checks SQLite
answers it by index. With no `ANALYZE` statistics the plan does not depend on the row count,
so a handful of rows gets the plan the Catania package gets; each test notes
what the regression cost there. Asserts on `EXPLAIN QUERY PLAN` text, so it
may need updating on SQLite upgrades.

- `test_new_packages_carry_the_0_6_0_indexes` — the indexes exist, on the
  columns the queries need, and the `gml_id` one is **not** unique: a
  duplicate `gml_id` is a validation finding (`DUPLICATE_GML_ID`), not an
  insert the schema refuses.
- `test_city_object_annotations_are_found_by_index` — `elements_for_city_object`
  (with and without descendants) and `elements_for_city_objects` reach
  annotations through `usap_annotation_by_primary_object` and
  `usap_annotation_object_by_object`, never by reading either table whole.
- `test_list_annotations_by_object_is_answered_by_index` — the object filter
  of `list_annotations`, by id and by uid. An `OR EXISTS` here scans every
  annotation whatever the indexes, which is why the indexes alone did not fix
  it.
- `test_resolving_a_name_is_a_multi_index_or` — `resolve_city_object` by
  `object_uid` or `gml_id` is two index lookups, not a scan of every city
  object; it runs once per batch entry.
- `test_candidate_blocks_are_found_inside_the_range_index` — the reverse
  query's prefilter, for a sparse selection over ten blocks, keeps the
  selection as the outer loop and finds the overlapping blocks inside
  `usap_mb_by_element_range` without reading a payload.
- `test_candidate_block_lookup_keeps_the_selection_outside` — the same query
  on a package whose range index is swapped for the old three-column one.
  There a plain `JOIN` puts the block table outside from eight `VALUES` rows
  up and rescans every block of the part per row; on the range index it gets
  the right plan anyway, which is why the check needs this package. The
  `CROSS JOIN` must hold either way.

## The reverse query — `test_reverse_query.py`

Which blocks `annotations_for_elements` decodes, and that both ways of
choosing them give the same answer. A sparse selection goes in two steps (the
stored `[min, max]` prefilter, then the payloads left); a dense one reads its
blocks by `block_start` in one pass. Every test pins the answer, order
included, against an oracle that decodes every block of the part.

- `test_one_element_decodes_only_the_blocks_whose_range_holds_it` — forty
  claims side by side in one block: choosing candidates by `block_start` alone
  decoded all forty to find the one holding the picked face; the prefilter
  decodes one.
- `test_both_routes_give_the_same_answer_in_the_same_order` — one element,
  several blocks, interleaved claims, nothing there, an empty selection, a
  full block and the whole part: the default route, the two-step route and the
  `block_start` route (forced through `_DENSE_SELECTION_FRACTION`) must all
  agree with the oracle.
- `test_two_assessments_in_one_block_keep_their_order` — two assessments of one
  annotation in one block tie on `block_start` and `annotation_id`; the block
  written first is reported first, as before the prefilter existed.
- `test_an_assessment_filter_applies_on_both_routes` — `assessment=` restricts
  the answer to that evaluation on either route.
- `test_the_threshold_picks_the_route_and_not_the_answer` — a selection just
  below the density threshold takes the two-step route and one at it takes
  the `block_start` route, with the same answer.

## Ontology loading — `test_ontology_loading.py`

- `test_ontology_supplies_the_categories` — `usap:category` from an RDF/XML
  ontology classifies the link types; a property declared without one stays
  NULL, never assumed to be containment. On a package without the defaults,
  so the ontology is the only source.
- `test_iso_19150_class_property_names_are_split` — CityGML's published OWL
  renderings name a property `Class.property`; keeping the class prefix would
  give a type name no document writes, so the category would land on a type
  nothing uses.
- `test_ade_classes_and_their_parents_are_registered` — `owl:Class` +
  `rdfs:subClassOf` become concepts and closure rows.
- `test_the_ontology_classifies_a_real_import` — end to end: concepts from the
  schema, edges from the document, and what counts as a part from the
  ontology. The same stored edges answer differently before and after.
- `test_swapping_the_ontology_swaps_the_vocabulary` — the governing
  requirement as a test: two ontologies over one document, one of which does
  not consider an opening part of the building — and so replaces the
  `fillingSurface` default.
- `test_loading_is_idempotent_and_order_independent` /
  `test_a_contradicting_category_raises` — classify before or after the edges
  exist, re-load freely, but a category that contradicts a declared one raises
  rather than overwriting it, even when the declaration itself replaced a
  default.
- `test_xml_that_is_not_rdf_is_refused` — XML that is not RDF is refused by the
  built-in reader with a message naming what it expected.
- `test_reads_a_real_world_ade` — runs against an actual ADE when one is in
  the checkout, and skips otherwise (`*.owl` is gitignored).

## Ingestion procedures — `test_ingestion_procedures.py`

End-to-end tests of the three INGESTION.md procedures:

- `test_procedure_1_citygml_init_is_one_call` — CityGML + assets + linking
  JSON in one build call; concept and uid derived from the CityGML class.
- `test_procedure_2_minimal_init_is_fully_queryable` — no CityGML: carrier
  city objects (`object_status='temporary'`) answer the same queries; re-running
  in update mode edits in place.
- `test_a_citygml_import_completes_the_carrier_it_aligns` — the whole point of a
  carrier, end to end, which nothing exercised before: the import fills the
  class, fills the provenance, clears the `temporary` marker, and leaves **one**
  object rather than a sibling beside it. Each of the three is asserted
  separately, because they are three different calls.
- `test_unknown_city_object_fails_without_the_flag` — strict by default:
  unknown object names fail loudly unless `create_missing_city_objects` opts in.
- `test_carriers_are_queryable_in_every_graph` — a carrier created after a
  CityGML import has no edges in any graph; an edgeless object must still
  answer for itself in every graph, named or not.
- `test_new_carrier_requires_a_concept` — an entry creating a carrier still
  needs a `concept`, now because it is what classes the *annotation*: the
  carrier itself is created classless.
- `test_part_reference_strictness` — ambiguous or contradictory asset/part
  references in batches fail loudly; `part_path` disambiguates.
- `test_procedure_3_update_adds_assets_and_edits` — update mode adds assets
  idempotently and edits annotations in place via the stable derived uid.
- `test_update_rerun_does_not_duplicate_relationships` — re-running a CityGML
  config in update mode must not duplicate relationship edges (regression for
  the `link_city_objects` idempotency guard).
- `test_update_mode_requires_an_existing_package` — update on a missing file
  is an error, not a silent create.

## City object backfill — `test_city_object_backfill.py`

Filling in an object that already exists, and clearing the carrier marker. The
distinction these pin: a NULL is an enrichment and is written, a different value
is a contradiction and raises.

- `test_backfill_fills_every_still_empty_column` — the alignment call: a carrier
  acquires its class, `gml_id`, `source_asset_id`, `source_object_id` and
  `attributes_json` in one `create_city_object`, and the same row comes back.
- `test_backfill_is_recorded_in_the_edit_log` — a write nothing recorded is a
  write nobody can explain later.
- `test_a_contradiction_still_raises` — the 0.4.2 hardening's actual target
  keeps raising, the message names the column, and the refused call writes
  nothing.
- `test_the_bare_give_me_the_id_call_stays_valid` — requesting nothing claims
  nothing, so the carrier-lookup idiom survives a fully populated row.
- `test_an_empty_gml_id_is_stored_as_null` /
  `test_a_row_already_holding_an_empty_string_still_completes` — the two halves
  of the `""` problem: new rows stop acquiring it, and rows an older build wrote
  complete on the next real value without a migration.
- `test_attributes_json_respelled_is_not_a_conflict` — two spellings of the same
  JSON are the same claim, or an idempotent re-import would fail on whitespace.
- `test_accept_city_object_promotes_once_and_has_no_reverse` — `temporary` →
  `accepted`, idempotent, and no way back through the API.
- `test_accept_city_object_rejects_an_unknown_object`.

## Command line — `test_cli.py`

The machine-facing contract a pipeline gates on. The validation itself is
`validate_report`'s, tested under Validation; there is no second implementation
here to check.

- `test_validate_exits_zero_on_a_clean_package`.
- `test_validate_json_is_machine_readable` /
  `test_validate_json_carries_every_issue_field` — a gate that has to parse the
  human format is a gate that breaks when the wording improves, so `--json` is
  pinned to the full `ValidationIssue` field set.
- `test_warnings_do_not_fail_by_default` /
  `test_fail_on_warning_makes_a_pipeline_say_which_it_means` — `is_ok` counts
  errors only; the flag makes the default explicit rather than surprising.
- `test_an_unknown_level_is_refused`, `test_no_subcommand_prints_help`.
- `test_a_missing_package_is_a_message_not_a_traceback` — typing a path that is
  not there is ordinary, and this command exists for people who do not write
  Python. The exit code is 1 either way, so what is pinned is the output.
- `test_a_failure_under_json_is_still_json` — the same failure under `--json`
  has to be a document. A wrong path and an unsupported profile are this
  command's most ordinary failures, so emitting prose there means a gate piping
  stdout to a parser meets a decode error instead of a reason.
- `test_json_failed_matches_the_exit_code` — `is_ok` counts errors only, so
  under `--fail-on-warning` a warnings-only package is `is_ok: true` *and* exit
  1. `failed` is what the exit code reflects; without it the document says the
  opposite of what the command did.

## Batches — `test_batch_annotations.py`

- `test_apply_annotation_batch_with_las_and_mesh` — one batch entry spanning
  LAS points and mesh faces of the same object.
- `test_batch_rejects_unknown_concept` / `test_batch_rejects_out_of_range_indices`
  — batches obey the same registration and index-range rules as the API.
- `test_batch_replace_existing` — `replace_existing` replaces memberships for
  the same `annotation_uid` instead of duplicating.
- `test_batch_replace_preserves_omitted_fields` — a partial edit entry updates
  only the fields it carries; omitted ones are preserved, not nulled.
- `test_batch_replace_moves_primary_object_link` — re-applying an entry against
  a different city object moves the annotation instead of leaving it linked to
  both.
- `test_apply_annotation_batch_file` — the file entry point behaves exactly
  like the in-memory batch and fails loudly on a missing path.
- `test_batch_passes_gml_id_and_source_object_id_through` — the identity reaches
  the row, and the carrier stays classless: the entry's concept classes the
  annotation, not the object.
- `test_identity_reaches_an_object_that_already_existed` — the shape every
  re-run takes, and the one a writer that pre-creates its objects takes on the
  first run. The fields were once passed only where the batch created the
  object, so an entry naming an object something else had made reported success
  and wrote nothing.
- `test_identity_reaches_an_object_named_by_id` — `create_city_object` is keyed
  on the uid, so without a lookup the `city_object_id` form dropped the identity
  by construction rather than by accident.
- `test_identity_reaches_an_object_named_by_its_gml_id` — the two lookups do not
  agree: `resolve_city_object` matches `object_uid` **or** `gml_id`, while
  `create_city_object` is keyed on `object_uid` alone and inserts when it finds
  nothing. So the write has to be addressed to the row resolve matched, not to
  the string the entry gave — keying it by the string minted a phantom row
  instead, leaving two rows claiming one `gml_id` and that value ambiguous
  forever while the batch reported success. The fixture gives the object a
  `gml_id` *different* from its `object_uid`, since with them equal either
  spelling finds the same row and a broken implementation passes.
- `test_re_running_the_same_identity_is_not_a_conflict` — re-running is how a
  re-survey is imported, so the second pass must not trip over the first.
- `test_a_changed_identity_raises_rather_than_being_ignored` — a generator whose
  `gml_id` was wrong and has been corrected must hear that the package
  disagrees, and the refused call must write nothing.
- `test_an_item_referencing_a_carrier_must_carry_its_own_concept` — the one
  shape classless carriers break, pinned deliberately. The inherited class was
  the annotation's own concept laundered through the object.
- `test_an_item_supplying_its_own_concept_is_unaffected` — and the common shape
  is not disturbed.
- `test_a_batch_entry_can_carry_a_label` — the key whitelist refuses anything it
  does not name, so a column the batch forgot to list would make every entry
  carrying it fail. Batch files predating 0.4.0 do carry `label`.
- `test_a_re_run_without_a_label_leaves_the_stored_one` — replace is a partial
  update, so a caption typed in the application survives the next run of a
  generator that knows nothing about it, while `"label": null` still clears it.
  This is the failure the attributes-based label had, since an entry's
  `attributes` replaces the whole field.
- `test_an_unknown_item_key_is_refused` /
  `test_unknown_keys_are_refused_in_nested_blocks` /
  `test_an_unknown_top_level_key_is_refused` — a bad *value* already failed; what
  escaped was the key *name*, silently, on every entry of every run.
- `test_unknown_keys_are_refused_before_anything_is_written` — the check runs
  before the transaction opens, so a typo in the last entry prevents the write
  rather than rolling back every entry before it.
- `test_an_underscore_prefixed_key_is_a_comment` — the same escape project
  configs use.

### Ordered paths in a batch

- A **path-only entry** is applied: no `"memberships"` key at all, since the
  membership is derived.
- A batch path **preserves order**, and its membership reads back sorted.
- `"path"` and `"memberships"` **on the same part raise**; on different parts
  both apply.
- On a **`--replace-existing` re-run**, an entry that drops the `"path"` key and
  writes memberships raises rather than stranding the order; an entry that
  carries the key rewrites it.
- An **unknown key inside a path segment** raises, like every other block.

## Project builder — `test_project_builder.py`

- `test_build_project_package_from_config` — the full config build: CityGML +
  LAS + mesh + vocabularies, manifest contents included.
- `test_build_project_package_from_dict` — the dict entry point resolves
  relative paths against `base_dir`, not the CWD.
- `test_failed_build_leaves_no_package` — a build that dies part-way used to
  leave a package on disk with the concepts seeded and no assets; it looks
  real to everything downstream, so a failed build must leave nothing.
- `test_failed_update_leaves_the_previous_package_intact` — an `update=True`
  failure must not half-modify a package someone already has.
- `test_a_config_naming_no_vocabulary_seeds_no_concepts` — a package starts with
  zero concepts and USAP asserts no taxonomy of its own, so a build must load
  exactly what the config named. `vocabularies` used to default to the ADE
  registry shipped inside the package, quietly seeding 15 concepts nobody asked
  for — which made the config describe less than the package contained. Also
  pins the consequence as loud: resolving an unregistered concept raises.
- `test_vocabulary_folder_matches_the_key_by_key_form` — `vocabulary_folder` is
  the application startup path (US-DATA-04): one directory, dispatched by
  suffix in a single pass. It has to seed the same package as naming those
  sources one key at a time, or the config path and the app path would drift.
- `test_a_config_category_wins_over_the_citygml_defaults` — a config reading
  `storey` as containment builds, keeps its reading over the default, and
  re-applying it with `update=True` is a repetition, not a contradiction.
- `test_unrecognised_config_keys_are_refused` — the failure this exists for:
  `annotation_batch` for `annotation_batches` built a package with zero
  annotations, exit code 0 and a clean validation report, because nothing reads
  an unknown key and so nothing could say the intent had been dropped. Covers a
  top-level key, a nested one (`compute_hashh`, which silently left an asset
  unhashed), and that `_`-prefixed keys still pass as comments.
- `test_removed_mirror_key_is_refused_not_ignored` — `also_usap_default`
  switched off a mirror graph that no longer exists. Ignoring a retired config
  key would leave the file asserting behaviour the build does not perform, so
  it raises.

## The edit log — `test_edit_log_commands.py`

A command (a build, an import, a batch, a vocabulary load, an asset
registration) records one `usap_edit_log` row for everything it did; a method
called on its own still records its own. See REFERENCE.md → *The edit log*.

- `test_a_build_is_one_edit_log_row` — the point of the change: a build used
  to write a row per object, edge, annotation and membership, thousands for a
  real city. A fresh build is exactly one row, the `create()` link defaults
  included, carrying the SDK and profile versions, the package IRI, the config
  file's name, the validation level, the package totals and the per-operation
  write counts.
- `test_detailed_log_records_each_write_as_well` — off by default, not gone:
  with `detailed_log=True` every write has its row, the build's row comes last,
  and its counts add up to the rows before it.
- `test_an_update_adds_one_row` — `update=True` is a command too: one more row,
  `update_project_package`, whose totals describe the package it left.
- `test_a_failed_update_adds_no_row` — the row is written in the build's
  transaction and rolls back with it.
- `test_a_synthetic_package_is_one_row` — the synthetic generator is a creation
  like the build, and records itself the same way.
- `test_a_command_alone_is_one_row_and_a_method_alone_still_its_own` — only
  commands are summarised, and a command must not leave the counting on for
  the method called after it.
- `test_a_nested_command_writes_no_row_of_its_own` — `apply_annotation_batch_file`
  wraps `apply_annotation_batch` to name the file: one row, not two.
- `test_an_unchanged_rerun_writes_no_row` — seeding is meant to run on every
  open; a re-run that changes nothing wrote no row when every write had one,
  and must not start writing one per open.
- `test_a_failed_command_leaves_no_row_and_no_counting` — a command that raises
  leaves neither its writes nor its row, and the next method alone records
  normally.
- `test_detailed_log_is_a_package_setting` — `open(..., detailed_log=True)`
  applies to every command then run on the package.
- `test_usap_version_matches_pyproject` — every command row records
  `USAP_VERSION`; it must not drift from `pyproject.toml`'s version, the one
  bumped on release.

## Membership encoding — `test_encoding.py`

Element indices are the one place USAP handles data at asset scale (a
selection over a 10 GB point cloud is hundreds of millions of them).

- `test_index_normalization_sorts_and_deduplicates` /
  `test_index_normalization_accepts_arrays_and_lists_alike` — an ndarray from
  a selection tool and a list from a JSON batch must normalize identically;
  neither spelling is privileged.
- `test_non_integer_indices_are_refused` — truncating 3.5 to 3 would annotate
  a different element than the caller named; an exactly-integral float is
  still accepted, since JSON has no integer type.
- `test_negative_and_oversized_indices_are_refused` — the u32 index space is
  the storage format, so its edges are errors.
- `test_index_normalization_does_not_depend_on_the_input_dtype` — parametrised
  over seven integer dtypes. A caller holding a large selection as `uint32` to
  halve its memory is doing the obvious thing, and the monotonicity fast path
  was `np.diff(values) > 0`, which subtracts in the *input's* dtype: on an
  unsigned one a descending step wraps to a huge positive, so every unsigned
  array was taken for sorted and came back in the order given.
- `test_oversized_index_is_refused_wherever_it_sits` — the u32 range check
  reads the last element, which is only the upper bound once sorted. An
  unsorted `uint64` input hid 2\*\*40 behind a small final element, and
  `astype(uint32)` wrapped it to 0 — the annotation silently moved to a
  different element.
- `test_normalized_indices_split_into_blocks_without_loss` — the same root
  cause seen from the other end: `split_indices_into_blocks` finds its
  boundaries in sorted order, so unsorted input does not merely reorder the
  result, it **drops** elements — four indices came back as two, with no error
  anywhere.
- `test_unsorted_selection_is_range_checked_against_the_asset_part` — and the
  same again at the write path: `_validate_membership_indices` range-checks the
  last element only, trusting normalization to have sorted. When that trust was
  misplaced, an out-of-range index was accepted and written, surfacing only at
  `validate_report()` time.
- `test_blocks_split_on_block_boundaries` / `test_roundtrip_preserves_offsets`
  — the block split and the payload round-trip.
- `test_a_run_of_offsets_costs_a_fraction_of_the_indices_it_names` — a surface
  exports as a contiguous face range and must land in a roaring run container.
  A regression to per-element encoding still round-trips, so only size catches
  it.
- `test_decoding_refuses_a_malformed_payload` — USAP packages are meant to be
  exchanged, so decoding cannot rest on trusting the file. Roaring removes the
  decompression-bomb form of this threat (it is a structural format, so a small
  payload cannot expand into a large allocation), but it decodes in C: a
  malformed payload must surface as a `USAPError` rather than taking the
  process down or being read as if valid.
- `test_payload_is_readable_by_any_roaring_implementation` — the reason
  membership is roaring rather than a codec of USAP's own. A stored payload is
  CRoaring's portable serialization, asserted against bare `pyroaring` with no
  USAP code in the decode path, plus the format cookie. Without this, "we use
  the standard format" is an untested claim.
- `test_membership_write_accepts_a_numpy_selection` — end to end: an ndarray
  selection stores identically to the same selection as a list, and stored
  bounds are SQLite integers rather than numpy scalars smuggled in as BLOBs.

### Ordered-path codec (`u32-seq-zlib`)

- **Order and duplicates survive a round trip** — `[5, 3, 3, 9, 1]`. The single
  most important assertion in the file: if `encode_path` ever routes through
  `as_index_array`, nothing else catches it.
- **`as_sequence_array` neither sorts nor de-duplicates**, asserted against
  `as_index_array` on the same input so the contrast is explicit.
- **The payload is little-endian `uint32` with no count prefix**, checked by
  hand rather than through `decode_path` — it is the byte-level contract a
  third-party reader implements against.
- **A negative index is refused wherever it sits.** `as_index_array` can test
  the first element alone because it has already sorted; this one has not, so
  `[5, -1]` would otherwise store `4294967295`.
- **A truncated stream is corruption, not a count mismatch** — zlib returns what
  it managed to inflate without raising, so the decoder checks `eof`.
- **Decoding without a declared count reports no mismatch**, which is what lets
  validation read a row that lies about its own `element_count` and report
  `PATH_COUNT_MISMATCH` instead of corruption.

## Streaming mesh registration — `test_mesh_streaming.py`

- `test_streamed_registration_matches_loaded_registration[ply-binary|ply-ascii|obj]`
  — the property that lets streaming switch on by file size: both paths must
  record the same face count and bounds, or what a face index *means* would
  depend on how large the file happened to be.
- `test_large_files_stream_by_default` — the threshold decision is recorded on
  the asset rather than being invisible.
- `test_grouped_obj_is_refused_when_streaming` — a normal load splits a
  grouped OBJ into one part per group and annotations bind to part names, so a
  file that would decompose differently is refused, not guessed at.
- `test_streaming_an_unsupported_format_is_refused` — `.stl` has no streaming
  reader; say so instead of returning a wrong answer.
- `test_off_face_index_is_the_face_record` — face *i* of an OFF file is its
  *i*-th face record, a quad or a polygon counting as one: a quad, a triangle
  and a pentagon register as 3 faces (trimesh would load 6, the triangle
  first). Pins the profile `usap:off-face-record-order-v1`, the media type
  `application/octet-stream` with `"format": "off"`, and that the reader, not
  trimesh, read the file.
- `test_off_is_never_loaded_through_trimesh` — `stream=False` on an OFF file
  would mean trimesh's face order, so it is refused, not ignored, and nothing
  is registered.
- `test_off_of_triangles_matches_what_trimesh_reads` — for triangles alone the
  two orders agree, so the reader's face count and bounds must be trimesh's.
- `test_off_forms_are_read_alike[plain|counts-on-keyword-line|comments-and-blank-lines|coff|noff|coloured-faces]`
  — the forms the format allows (counts on the keyword line or the next,
  comments, blank lines, values after x y z, colours after a face's indices)
  give the same face count and bounds.
- `test_malformed_or_unsupported_off_is_refused[...]` — binary OFF, `4OFF`,
  `nOFF`, a non-OFF file, a missing count line, fewer faces or vertices than
  declared, a short face record, a non-numeric coordinate: `USAPError`,
  nothing registered. A file whose index space is not the declared one cannot
  be annotated against.
- `test_vtk_face_index_is_the_polygon_record` — face *i* of a VTK polydata is
  its *i*-th `POLYGONS` record, a quad or a polygon counting as one: a quad, a
  triangle and a pentagon register as 3 faces. Pins the profile
  `usap:vtk-face-record-order-v1`, the media type `application/octet-stream`
  with `"format": "vtk"`, and that the reader read the file.
- `test_vtk_is_never_loaded_through_trimesh` — trimesh has no VTK reader, so
  `stream=False` is refused, not ignored, and nothing is registered.
- `test_vtk_of_triangles_matches_what_trimesh_reads_of_the_same_mesh[one-point-per-line|vtk-writer-layout]`
  — trimesh reads no VTK, so the second opinion is the same triangles written
  as PLY: the reader's face count and bounds must be trimesh's, in cinolib's
  layout and in VTK's own (three points a line).
- `test_vtk_forms_are_read_alike[...]` — the forms the format allows (values
  spread over lines in any way, keywords in any case, a title made of
  keywords, `FIELD` and `METADATA` blocks, attribute data after the geometry,
  sections in any order) give the same face count and bounds.
- `test_vtk_polygon_records_are_walked_across_chunks` — the `POLYGONS` walk
  checks runs of same-sized records in one step and carries a record that
  straddles two chunks into the next; with chunks of 1 to 64 values the count
  must not move, and a header one polygon short must still be caught.
- `test_malformed_or_unsupported_vtk_is_refused[...]` — `BINARY`, version 5
  (`OFFSETS`/`CONNECTIVITY`), `UNSTRUCTURED_GRID`, XML, a non-VTK file, no
  `DATASET`; `VERTICES`, `LINES`, `TRIANGLE_STRIPS`; fewer points than
  declared, a non-numeric coordinate; `POLYGONS` records that do not add up to
  the header's count or size, an empty polygon, a non-integer index, two
  `POLYGONS` sections; a `CELL_DATA` or `POINT_DATA` count that is not the
  polygons' or the points'; no `POINTS`; an unknown section; a string `FIELD`
  array: `USAPError`, nothing registered.

`tests/test_realdata.py` adds
`test_n1_vtk_two_independent_readers_agree_on_the_face_count`: with
`--realdata-dir` holding `city_mesh.vtk`, the face count registered must be the
polygon records a second, line-based reader counts and the file's `CELL_DATA`
rows, with the same bounds.

## GIS interoperability — `test_gpkg_interop.py`

Conformance additions:

- `test_view_keys_and_aggregate_types` — GDAL recognises `OGC_FID` as a view's
  feature id; a column merely named `fid` is an ordinary attribute, so layers
  opened but their feature ids were GDAL row numbers. Aggregates need explicit
  `CAST`s or they come back as strings.
- `test_srs_row_needs_a_definition` / `test_incomplete_srs_row_is_repaired` —
  "undefined" definitions are reserved for srs_id −1/0, and an already-written
  incomplete row must be repairable (INSERT OR IGNORE left it broken forever).
- `test_srs_row_resolves_epsg_when_crs_extra_is_installed` — the other half of
  that contract: with `usap[crs]` present a bare EPSG code suffices, because
  pyproj carries the definition. Skipped on a bare install, which is the branch
  the CI extras job exists to cover.
- `test_mixed_asset_crs_is_reported` — one CRS per package is an assumption
  nothing enforced; mixed CRSs are warned about, not silently misplaced.
- `test_extension_definition_is_a_uri` — the standard asks for a reference to
  the defining document, not a prose description.

- `test_attribute_layers_are_registered` — the four read-only attribute
  layers exist in `gpkg_contents` so QGIS/GDAL can browse the package.
- `test_annotations_view_is_readable` / `test_city_objects_view_shows_temporary_carriers`
  — the views expose annotations/concepts/carriers as documented.
- `test_asset_extent_is_union_of_part_bounds` / `test_part_without_bounds_gets_no_extent`
  / `test_adapters_produce_extents` / `test_asset_delete_cascades_extent` —
  the derived per-asset extent boxes: written from part bounds at
  registration, absent when bounds are unknown, removed by cascade.
- `test_tampered_extent_fails_validation` — extent blobs are checked against
  part bounds, so GIS-side tampering is detected.
- `test_epsg_from_wkt` / `test_set_package_srs_updates_layer_and_blobs` /
  `test_builder_config_srs_and_las_sniffing` — the SRS plumbing: WKT1/WKT2
  EPSG extraction, late SRS declaration re-encodes existing boxes, config
  `srs_id` and unambiguous LAS EPSG promotion.

`test_geopackage.py`:

- `test_created_package_is_a_geopackage` — the container contract: GeoPackage
  application id/user version, SRS rows, and extension registration.
- `test_no_explicit_index_duplicates_a_unique_autoindex` — schema hygiene: no
  explicit index may duplicate a UNIQUE constraint's auto-index (asserts on
  `EXPLAIN QUERY PLAN`; may need updating on SQLite upgrades).

## Package identity and interchange format — `test_package_identity.py`

The facts a future W3C Web Annotation export has to build on, and that cannot
be added afterwards without rewriting existing packages (see
[FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md](../FW_FEATURE_W3C_WEB_ANNOTATION_PROFILE.md)).

- `test_package_iri_is_minted_and_stable` / `test_each_package_gets_its_own_iri`
  — identity is born with the package and survives reopening. One invented at
  read time would differ between two readers of the same file.
- `test_explicit_package_iri_is_honoured` — adopting an identity that already
  exists elsewhere must be possible; only the default is minted.
- `test_mint_package_iri_is_unique` — the minting function itself, below the
  package: two calls never collide.
- `test_blank_package_iri_is_reported` — the column is `NOT NULL`, so this is
  the shape a package written by something else could still take: validation
  reports `INVALID_PACKAGE_IRI` and the accessor raises.
- `test_profile_version_is_current` /
  `test_extension_definition_carries_the_profile_version` — the version rides
  in the `gpkg_extensions` URI path, so it must follow the version being
  written rather than whatever was current when the constant was last edited.
- `test_parse_content_hash_accepts_canonical_and_bare` /
  `test_parse_content_hash_rejects_non_digests` — `algorithm:digest` and a
  bare 64-hex digest both parse; a caller token comes back as "no comparable
  hash" rather than raising or being mistaken for a digest.
- `test_adapters_write_canonical_hashes` — every adapter stores the canonical
  form, since `(uri, content_hash)` is a uniqueness key and a change of
  spelling would register one file as two assets.
- `test_verify_assets_matches_a_legacy_bare_digest` /
  `test_verify_assets_detects_a_changed_file` — tolerant parsing must not cost
  detection: an older bare digest still verifies, a modified file still
  reports `changed`.
- `test_non_canonical_hash_is_a_deep_warning` — a warning, not an error:
  `register_asset` accepts any token, so this is unusual rather than corrupt.
  What it costs is verifiability.
- `test_annotation_timestamps_are_utc_iso8601` /
  `test_edit_log_timestamps_are_utc_iso8601` — stored timestamps are
  `xsd:dateTime`-shaped, and `update_annotation` writes the same spelling as
  the schema default so edited rows do not drift into a second format.

## Validation — `test_validation.py`

Each test corrupts one invariant and asserts `validate_report()` names it:

- `test_validation_report_is_ok_for_valid_synthetic_package` — a freshly built
  package validates clean (the baseline the others corrupt).
- `test_validation_catches_corrupt_membership_payload` /
  `test_validation_catches_membership_count_mismatch` /
  `test_validation_catches_unsupported_encoding` — membership block integrity.
- `test_validation_catches_missing_semantic_class_closure` — class-closure
  integrity (subclass queries would silently miss rows without it).
- `test_validation_catches_containment_cycle` /
  `test_non_containment_cycle_is_not_an_error` — containment must be a DAG
  (a cycle makes an object its own part), while a cycle of non-containment
  edges such as `adjacentTo` is legitimate and must not be flagged.
- `test_basic_level_skips_payload_decoding` — `basic` must really not read
  payloads (a corrupt one that `deep` reports goes unnoticed), which is the
  whole point of having the level for large packages.
- `test_unknown_validation_level_is_refused` — a mistyped level must raise,
  not silently fall back to a weaker check.
- `test_external_level_detects_changed_asset` — a changed or deleted asset
  file is reported at `external` only; the in-database levels cannot see it
  and must not claim to.
- `test_verify_assets_reports_unhashed_assets` — registering without a hash
  trades away change detection, and that trade has to be visible.
- `test_relative_asset_uri_resolves_against_the_package` — a relative uri is
  relative to the package making the reference, not to the caller's working
  directory: the rule glTF applies to external buffers and 3D Tiles to tileset
  content. The test moves a package and its asset together, from an unrelated
  cwd, and asserts they still verify — then that a real change is still caught
  through the same path. Without this, a package and its assets cannot be
  moved, and "does this file still match" depends on where you stood.
- `test_validation_catches_primary_object_without_represents_link` — an
  annotation whose `primary_city_object_id` has no matching `represents` link
  is reported as an **error** (`ANNOTATION_PRIMARY_OBJECT_LINK_MISSING`):
  city-object queries would disagree with the annotation row.
- `test_validation_warns_on_duplicate_relationship_edges` — duplicate
  relationship edges (legacy packages, raw SQL) are reported as a **warning**
  with code `DUPLICATE_RELATIONSHIP_EDGE`, and a warning does not make the
  package invalid.
- `test_validate_connection_accepts_plain_connection` — validation works on a
  bare `sqlite3.Connection` and restores the caller's row factory.

### Asset uris and re-registration

- `test_verify_assets_understands_the_file_scheme` — `Path("file://x.obj")` is
  the *relative* path `file:/x.obj`, so such an asset reported `missing`
  forever. Also pins that the uri is stored **as given**: the row's identity is
  `(uri, content_hash)`, so normalising on write would make a re-registration
  miss the row and insert a duplicate.
- `test_verify_assets_understands_absolute_file_uris`.
- `test_register_asset_refuses_a_scheme_usap_cannot_resolve` — `http://` raises
  at registration, while a Windows path (no `//`) is unaffected.
- `test_the_file_scheme_is_recognised_whatever_its_case` — registration compares
  the scheme lowercased, so resolution has to as well, or `FILE://` is stored
  happily and then reports `missing` for good.
- `test_update_asset_refuses_a_scheme_usap_cannot_resolve` — the same guard on
  the other door into the column. `update_asset` is what the asset-identity
  guideline tells integrators to call, so a uri refused at registration must not
  walk back in through it.
- `test_two_objects_sharing_a_gml_id_is_an_error` — `resolve_city_object`
  matches on `object_uid` *or* `gml_id`, so a second row claiming one makes
  every reference to that value ambiguous from then on. Reported at `basic`,
  since it is pure SQL and a caller who asked for the cheap check still wants
  to know its identities are broken.
- `test_distinct_gml_ids_and_absent_ones_are_fine` /
  `test_empty_gml_ids_written_by_an_older_build_are_not_duplicates` — any number
  of objects may have no `gml_id`: "unknown" is not a shared identity, and that
  holds for the `""` an older build may have stored as much as for NULL.
- `test_re_registering_an_asset_may_omit_fields` /
  `test_re_registering_an_asset_part_may_omit_fields` — omitting a field is a
  "give me the id" call, not a claim that it should be NULL. `element_count` is
  still always compared: existing memberships are indexed against it.
- `test_a_uri_split_across_a_hashed_and_an_unhashed_row_is_a_warning` — the
  shape older builds produced when a registration omitted a hash the stored row
  had. One file recorded twice: `resolve_asset` raises for the uri, and each row
  takes its own parts, so annotations on one are invisible from the other. Built
  with raw SQL, because the fixed `register_asset` can no longer create it.
- `test_one_uri_at_two_hashes_is_two_versions_and_is_not_reported` /
  `test_a_single_unhashed_asset_is_not_a_duplicate` — the negative cases that
  stop the check counting rows per uri. Two hashes is the old file and the new
  one, which the uniqueness key exists to keep apart; one unhashed row is an
  ordinary `compute_hash=False` registration.

## Ordered paths — `test_ordered_paths.py`

The contract from `docs/ORDERED_PATHS_DESIGN.md`. Every case is written against
an input that sorting would change — an ascending path would round-trip even if
the write had been routed through `as_index_array`, which is the one mistake
that silently removes the feature.

- **Round-trip in order, with repeats.** `[40, 12, 12, 7]` comes back exactly.
- **Membership is the path's sorted, unique set.** The same path reads back from
  `elements_for_annotation` as `[7, 12, 40]`: the path is the source, the
  membership is its index, and existing readers see what they always saw.
- **A run may cross asset parts.** The case the interim `usap:path` key could not
  express at all, and the reason the table exists: two segments, one
  `continues_previous`, and one run — plus a second, disjoint run after it.
- **Each part's membership is derived separately**, since indices restart at zero
  in every part.
- **A membership write over a path is refused**, and the path survives the
  refusal. With `drop_path=True` it succeeds and the order is gone.
- **`set_annotation_path(..., None)`** drops the order and keeps the set.
- **A reroute onto fewer parts leaves no stale membership** — otherwise the
  dropped part keeps a membership nothing orders, which is the drift the design
  exists to prevent arriving through the front door.
- **A path may not span two assets**, and the refusal rolls back whole: no path
  and no half-written membership.
- **Two assessments each carry their own path**, never merged.
- **`path_run_count` is reported without being asked for** — in
  `get_annotation`, `list_assessments` and `usap_annotations_view`, the last
  being the plain-SQL discovery path the C++ reader uses. An unordered
  annotation reports `0`.
- **Existing membership reads are unchanged by a path** — the compatibility
  promise, pinned so a future change to the reverse query has to break it
  deliberately.
- **Bounds and shape refusals**: an index past the part's `element_count`, an
  empty segment list, a segment without `asset_part_id`, an empty segment, a
  first segment marked `continues_previous`, an unknown key.
- **`usap:path` in attributes is refused** on create, on the merging
  `attributes=` form and on the replacing `attributes_json=` form.
- **Cascades**: deleting the assessment or the annotation removes the path.

## Synthetic generator — `test_synthetic.py`

- `test_synthetic_selected_roof_face_returns_roof_annotation` /
  `test_synthetic_city_object_query_returns_building_parts` /
  `test_synthetic_semantic_class_query_returns_roof_blocks` — the benchmark
  generator produces a package whose three query families all answer correctly.
- `test_selected_faces_across_multiple_blocks_return_annotations` — selections
  spanning block boundaries merge matches correctly.

## Assessments — `test_assessments.py`

US-ANN-08's two-level model: a logical annotation carrying N dated evaluations,
each bound to one 3D asset with its own membership. Written against the story's
acceptance criteria rather than the implementation.

- `test_annotating_without_mentioning_assessments_still_works` /
  `test_repeated_writes_reuse_the_one_assessment` — the compatibility claim the
  design rests on: a caller that never heard of assessments behaves exactly as
  before, and editing a lasso ten times is one evaluation, not ten.
- `test_second_assessment_keeps_the_same_annotation_and_city_object` — the
  point of the level existing: concept and city-object link are stored once.
- `test_each_assessment_has_a_unique_identifier` /
  `test_new_assessment_does_not_modify_the_previous_one` — the criteria the
  one-annotation-per-assessment workaround could not satisfy.
- `test_assessments_are_listed_distinguished_by_date_and_asset` — the listing
  US-ANN-08 asks for, across two dates and two assets.
- `test_selecting_an_assessment_highlights_only_its_elements` /
  `test_lasso_reports_each_assessment_separately` — a selection touching two
  evaluations answers twice, tagged; the extents are never merged into a
  coverage no single evaluation claimed.
- `test_deleting_one_assessment_leaves_the_others` /
  `test_deleting_the_annotation_removes_every_assessment` — cascade in both
  directions.
- `test_membership_outside_the_assessments_asset_is_refused` /
  `test_assessment_of_another_annotation_is_refused` /
  `test_validation_catches_a_block_pointing_at_a_foreign_asset` /
  `test_validation_catches_a_block_naming_the_wrong_annotation` — the two
  structural invariants, refused on write and re-checked by validation against
  a package corrupted underneath the API.
- `test_ambiguous_write_raises_rather_than_guessing` — once a second evaluation
  exists, an unqualified write has no right answer; picking the newest would
  silently rewrite history.
- `test_only_one_undated_assessment_per_annotation_and_asset` — the partial
  unique index, not just the write path's good manners: SQLite treats NULLs as
  distinct, so the plain UNIQUE would not have caught this.
- `test_create_assessment_is_idempotent_on_date` — re-running an import does not
  fork a claim's history; two evaluations of one asset on one date are one
  assessment.
- `test_assessment_carries_its_own_metadata` /
  `test_assessment_asset_cannot_be_repointed` — method and operator differ per
  evaluation; the asset cannot, because membership is indexed against it.
- `test_empty_assessment_is_a_warning_not_an_error` — recorded before its
  geometry is selected is a normal intermediate state.
- `test_value_fields_are_scoped_to_their_assessment` — a field measured at two
  dates is two fields, not one tiled twice.

## End-to-end — `test_integrated_prototype.py`

- `test_integrated_citygml_las_mesh_ade_annotation` — the full MVP story in
  one test: CityGML import + LAS + mesh + ADE concept + one annotation
  spanning all three representations, queried back from each.

## Ontology syntax dispatch and the configuration folder

Appended to `test_ontology_loading.py`:

- `test_turtle_is_refused_with_a_conversion_hint` — RDF/XML is the only syntax
  read, so a `.ttl` is refused by name with the remedy in the message, rather
  than being accepted or reported as broken XML.
- `test_unsupported_rdf_syntax_in_a_folder_raises_rather_than_being_skipped` —
  the failure mode dropping Turtle support could have introduced. The
  unsupported suffixes stay in the folder's file set on purpose: routed to
  `load_ontology` precisely so they raise. A walk that no longer recognised
  them would seed fewer concepts than the folder names and say nothing.
  Parametrised over `.ttl` `.n3` `.nt` `.trig` `.jsonld`, and it also asserts
  the folder's *other* files were not seeded — a partial load is the same lie
  in slower form.
- `test_unknown_ontology_suffix_is_refused` — an unrecognised suffix names the
  supported set rather than guessing.
- `test_vocabulary_folder_loads_schemas_and_ontologies_together` — US-DATA-04's
  "reads the configured file(s) at startup" as one call over a directory
  holding XSDs, an ontology, and a JSON vocabulary; re-running is a no-op, so
  re-seeding on every package open is safe.
- `test_vocabulary_folder_needs_a_directory_with_something_in_it` — an empty
  configuration folder is an error, not a silently empty vocabulary.
- `test_a_vocabulary_folder_loads_all_or_nothing` — schemas, an ontology and
  three JSON files, the second of which fails: nothing of the folder stays
  written, link types included. Fixed, it loads in one `COMMIT`, and the
  re-run on an already seeded package costs one empty one.
- `test_a_folder_error_names_its_file_and_keeps_its_type` — every way a file
  in the folder can fail: missing parent, malformed schema, a contradiction
  with an earlier file, an ambiguous parent, malformed JSON, a file not in
  UTF-8. All or
  nothing means the caller must be told which file to fix; the type stays what
  it was (`USAPAmbiguityError`, `json.JSONDecodeError` and
  `UnicodeDecodeError` included — the last two cannot be rebuilt from a
  message alone) and the original is chained as `__cause__`.
- `test_a_schema_error_names_the_schema_folder` — the `.xsd` files load as one
  set, so an error found while registering them names their folder.
- `test_a_folder_given_as_a_relative_path_is_still_named` — the "already
  named?" check matches the path as a whole: with the folder given as `"."`,
  a substring test would find `.` in any sentence and never add the file.
