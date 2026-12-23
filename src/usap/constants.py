from typing import Any

ELEMENT_KIND_FACE = 1
ELEMENT_KIND_POINT = 2
ELEMENT_KIND_VERTEX = 3
ELEMENT_KIND_FEATURE = 4

_ELEMENT_KINDS = {
    ELEMENT_KIND_FACE,
    ELEMENT_KIND_POINT,
    ELEMENT_KIND_VERTEX,
    ELEMENT_KIND_FEATURE,
}

_ELEMENT_KIND_BY_NAME = {
    "point": ELEMENT_KIND_POINT,
    "points": ELEMENT_KIND_POINT,
    "face": ELEMENT_KIND_FACE,
    "faces": ELEMENT_KIND_FACE,
    "triangle": ELEMENT_KIND_FACE,
    "triangles": ELEMENT_KIND_FACE,
    "vertex": ELEMENT_KIND_VERTEX,
    "vertices": ELEMENT_KIND_VERTEX,
    "feature": ELEMENT_KIND_FEATURE,
    "features": ELEMENT_KIND_FEATURE,
}

# Picked against roaring's container rules, not as a round number.
#
# Roaring stores a chunk as a sorted uint16 array up to 4096 members and as a
# flat 8 KiB bitmap above it. A block only 4096 wide can never hold more than
# 4096 members, so the bitmap container is unreachable and a scattered
# membership falls back to 2 uncompressed bytes per element — *larger* than
# the zlib-compressed uint32 blocks this replaced. 16384 is the narrowest
# width that clears the threshold.
#
# Wider still (32768, 65536) amortizes that fixed 8 KiB bitmap over more
# elements and compresses better again, but block_start is also what the
# reverse query prunes on: at 65536 annotations_for_elements measured 6-10x
# slower than at 4096, worse than the codec this replaced. 16384 keeps the
# reverse query at parity with it while compressing better on every shape.
DEFAULT_BLOCK_SIZE = 16384
DEFAULT_ENCODING = "roaring"

# How usap_value_block payloads are compressed (see encode_value_block).
# Membership and value blocks are compressed differently — roaring is a set
# codec and has nothing to say about a dense scalar array — so they name their
# encodings separately.
VALUE_BLOCK_ENCODING = "zlib"

# How usap_path_block payloads are compressed (see encode_path).
#
# The byte layout is identical to the historical 'u32-zlib' membership codec --
# contiguous little-endian uint32, zlib at the default level, no count prefix --
# but the token deliberately differs, because three rules are inverted: the
# values are absolute element indices rather than block-relative offsets, they
# are in sequence order rather than ascending, and duplicates are allowed. A
# reader meeting a familiar token in an unfamiliar column carries its familiar
# assumptions in with it, and one of those assumptions is the property a path
# exists to violate.
#
# 'u32-zlib' is also declared out of support (REFERENCE.md), so reusing the
# spelling would make this build both refuse and require it.
PATH_ENCODING = "u32-seq-zlib"

# An annotation is a revisable claim, so its lifecycle state is part of the
# format rather than free text: readers filter on it (list_annotations),
# and an unrecognised value silently drops out of every such filter.
ANNOTATION_STATUSES = ("draft", "accepted", "rejected", "superseded")

# Objects imported from a semantic source are 'accepted'; 'temporary' marks a
# carrier created by a batch, awaiting alignment with a real source object.
CITY_OBJECT_STATUSES = ("accepted", "temporary")

# Confidence is a probability-like score. Anything outside [0, 1] cannot be
# compared against another annotation's, which is the only reason to store it.
CONFIDENCE_RANGE = (0.0, 1.0)

# The version stamped on packages this build creates.
#
# 0.6.0 changed indexes only: usap_annotation_by_primary_object and
# usap_annotation_object_by_object, so a city object's annotations are found
# without scanning every annotation; usap_city_object_by_gml_id, so
# resolve_city_object does not scan every object; and usap_mb_by_element_range
# in place of usap_mb_by_element_block, so the reverse query discards blocks on
# their stored min/max before decoding any. No table, column, constraint or
# row changed -- but schema.sql did, and that is what the version tracks: a
# 0.5.0 package lacks the indexes these queries are planned against, and is
# rebuilt like any other.
#
# 0.5.0 also added usap_path_block, the ordered-sequence sidecar. Membership is
# a roaring bitmap and therefore a set, so a claim with a direction -- a road
# centreline, a traversal -- had nowhere to keep its order. The interim home,
# a reserved 'usap:path' key inside attributes, could not name the asset part
# its indices belonged to, and element indices restart at zero in every part;
# a route crossing a tile boundary was unreadable. That key is now refused on
# write and reported as PATH_IN_ATTRIBUTES.
#
# 0.5.0 added usap_annotation.label, a display name for a claim. 0.4.0 had
# dropped it; it comes back because every view an application builds shows it
# (US-SELECT-02, US-ANN-06) and because the objection that removed it -- that a
# column would assert the label is part of the semantic claim -- is answered by
# status and confidence, which are columns and are not the claim either. It is
# not an identifier: no UNIQUE, no index, and no lookup accepts it.
#
# 0.4.0 moved membership and value blocks under usap_assessment, so a claim can
# carry several dated evaluations, and dropped usap_annotation.label.
#
# 0.3.0 replaced the parent/child edge with a direction-neutral, typed one:
# usap_relationship_type as the link vocabulary, from_/to_city_object_id,
# to_external_uri for an xlink that leaves the document, and traversal driven
# by a relationship category instead of a hardcoded CityGML 2.0 token list.
# CityGML concepts stopped shipping with USAP at the same time; they are read
# from the schema or ontology a package is initialized on.
#
# 0.2.0 added usap_profile.package_iri, the canonical 'algorithm:digest'
# content hash, UTC ISO-8601 timestamps, concept provenance columns, and
# usap_asset_part.indexing_profile.
#
# No step has a migration path: columns were renamed, a type became a foreign
# key, blocks moved table, and a column came back -- so an older package cannot
# be read as a newer one. Packages are experimental and are rebuilt rather than
# migrated.
#
# NOT the SDK version. pyproject.toml's `version` moves with every release;
# this one moves only when schema.sql changes, because SUPPORTED_PROFILE_
# VERSIONS below carries no migration path — bumping it in step with a bugfix
# release would make this build refuse every package already written. The two
# have often read the same number (0.5.0, 0.6.0); that is a coincidence, not a
# rule.
CURRENT_PROFILE_VERSION = "0.6.0"

# The SDK version: pyproject.toml's `version`, repeated here because the
# examples and the tests run from a checkout, where no installed metadata
# exists to read it from (a test checks that the two agree). Recorded in the
# edit-log row of every command (USAPPackage.logged_command), so a package
# says which build of USAP wrote it.
USAP_VERSION = "0.6.4"

# Only packages written by a profile version this build understands can be
# opened; there is no migration path yet, so opening a newer one would
# silently misread it.
SUPPORTED_PROFILE_VERSIONS = (CURRENT_PROFILE_VERSION,)

DEFAULT_GRAPH_NAME = "usap_default"

# Every CityGML module namespace, in every version, sits under this host path.
# An element outside it (gml:, xAL:, xs:) is not a CityGML concept, and is the
# natural termination of a substitutionGroup chain.
CITYGML_NAMESPACE_MARKER = "opengis.net/citygml"

# The root of the city-object branch. A concept that reaches it by
# substitution is something a .gml can instantiate as a city object; one that
# does not — CityObjectRelation, Role, CityModel, Address, AbstractPointCloud,
# the appearance and versioning classes — is a real CityGML class but never an
# object, and creating one would put a relation object into usap_city_object.
CITY_OBJECT_ROOT_LOCAL_NAME = "AbstractCityObject"

# The real CityGML 3.0 module namespaces, for callers that create a concept by
# hand instead of loading a schema. Spelled out because guessing them is how a
# concept ends up filed under the wrong module: the thematic surfaces belong to
# `construction`, not `building`, and the module tokens are all-lowercase.
CITYGML_3_0_CORE_NS = "http://www.opengis.net/citygml/3.0"
CITYGML_3_0_BUILDING_NS = "http://www.opengis.net/citygml/building/3.0"
CITYGML_3_0_CONSTRUCTION_NS = "http://www.opengis.net/citygml/construction/3.0"
CITYGML_3_0_BRIDGE_NS = "http://www.opengis.net/citygml/bridge/3.0"
CITYGML_3_0_TUNNEL_NS = "http://www.opengis.net/citygml/tunnel/3.0"
CITYGML_3_0_TRANSPORTATION_NS = "http://www.opengis.net/citygml/transportation/3.0"
CITYGML_3_0_RELIEF_NS = "http://www.opengis.net/citygml/relief/3.0"
CITYGML_3_0_CITYOBJECTGROUP_NS = "http://www.opengis.net/citygml/cityobjectgroup/3.0"

# The handful of classes the synthetic generator and the examples create
# directly. Same identity load_citygml_schema derives, so the two agree and
# a package can hold both without the class arriving twice.
CITYGML_3_0_COMMON_CLASSES = {
    "Building": CITYGML_3_0_BUILDING_NS,
    "BuildingPart": CITYGML_3_0_BUILDING_NS,
    "RoofSurface": CITYGML_3_0_CONSTRUCTION_NS,
    "WallSurface": CITYGML_3_0_CONSTRUCTION_NS,
    "GroundSurface": CITYGML_3_0_CONSTRUCTION_NS,
}


def concept_uri(source_namespace: str, local_name: str) -> str:
    """
    The class_uri form load_citygml_schema derives, as a function.

    A hand-created concept must agree with the schema-derived one, or the same
    class arrives twice under two URIs and resolve_semantic_class starts
    raising on the local name. Build the URI here rather than writing it out.
    """
    return f"{source_namespace}#{local_name}"

# How a link type relates its two endpoints. Stored on usap_relationship_type,
# not on the edge: it is a property of the vocabulary, and every query can
# override it. NULL there means unclassified, which is why this tuple has no
# "unknown" member -- absence is the unclassified state.
#
#   containment     the target is part of the source; what "and its parts"
#                   follows (CityGML boundary, buildingPart, filling, ...)
#   peer            related without either being part of the other
#                   (adjacentTo, predecessor/successor)
#   generalization  the same real-world thing at another level of detail
#                   (generalizesTo)
#   grouping        membership in a user-defined group (groupMember)
#
# This replaces CONTAINMENT_RELATIONSHIP_TYPES, which hardcoded four CityGML
# *2.0* tokens: two of them ('contains', 'opening') are unreachable from any
# CityGML 3.0 property, and the 3.0 properties that do mean part-of were
# recorded and then never traversed.
RELATIONSHIP_CATEGORIES = (
    "containment",
    "peer",
    "generalization",
    "grouping",
)

# What "this object and its parts" means when a query does not say otherwise.
DEFAULT_TRAVERSAL_CATEGORIES = ("containment",)

# The category of every CityGML 3.0 property that links a city object to a
# city object: 35 of them, read from the OGC 21-006r2 schemas. USAPPackage.
# create registers them, so a CityGML 3.0 import is classified without anyone
# asserting it, and register_default_relationship_types adds them to a package
# created before 0.6.1.
#
# Defaults, not policy. Each row they create is marked in its metadata_json
# (RELATIONSHIP_CATEGORY_SOURCE_KEY below), and the first explicit declaration
# -- a config's relationship_types, an ontology's usap:category, a call to
# register_relationship_type -- replaces it. Two explicit declarations that
# disagree still raise.
#
# Where the conceptual model marks the association as an aggregation, shared or
# composite (in the XSD: a property type extending gml:AbstractFeatureMemberType),
# the category is containment. Where it does not, the category is USAP's
# reading:
#
#   boundary, filling,     plain associations, read as containment: the
#   fillingSurface         surfaces bounding a space, and a wall's openings,
#                          are its parts
#   storey, buildingUnit   plain, linking Storey and BuildingUnit both ways;
#                          as containment they would form a cycle
#   predecessor, successor references along a traffic network: peer
#   relatedTo              peer. An objectified CityObjectRelation carrying a
#                          relationType is typed by that value instead, which
#                          this table does not cover
#   generalizesTo          generalization
#   groupMember, parent    grouping
#
# A type's identity is its QName, not the class declaring it. buildingRoom and
# buildingConstructiveElement are aggregations from AbstractBuilding and plain
# from AbstractBuildingSubdivision, so containment covers both: a room is part
# of its building and of its storey (reached twice, returned once).
#
# Keyed on the namespace each property is declared in, which is the code space
# an import records. An edge from a CityGML 2.0 document keeps its 2.0
# namespace and is not covered.
CITYGML_3_0_RELATIONSHIP_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    # core
    ("boundary", CITYGML_3_0_CORE_NS, "containment"),
    ("relatedTo", CITYGML_3_0_CORE_NS, "peer"),
    ("generalizesTo", CITYGML_3_0_CORE_NS, "generalization"),
    # construction
    ("filling", CITYGML_3_0_CONSTRUCTION_NS, "containment"),
    ("fillingSurface", CITYGML_3_0_CONSTRUCTION_NS, "containment"),
    # building
    ("buildingPart", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingRoom", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingInstallation", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingConstructiveElement", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingFurniture", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingSubdivision", CITYGML_3_0_BUILDING_NS, "containment"),
    ("buildingUnit", CITYGML_3_0_BUILDING_NS, "peer"),
    ("storey", CITYGML_3_0_BUILDING_NS, "peer"),
    # bridge
    ("bridgePart", CITYGML_3_0_BRIDGE_NS, "containment"),
    ("bridgeRoom", CITYGML_3_0_BRIDGE_NS, "containment"),
    ("bridgeInstallation", CITYGML_3_0_BRIDGE_NS, "containment"),
    ("bridgeConstructiveElement", CITYGML_3_0_BRIDGE_NS, "containment"),
    ("bridgeFurniture", CITYGML_3_0_BRIDGE_NS, "containment"),
    # tunnel
    ("tunnelPart", CITYGML_3_0_TUNNEL_NS, "containment"),
    ("hollowSpace", CITYGML_3_0_TUNNEL_NS, "containment"),
    ("tunnelInstallation", CITYGML_3_0_TUNNEL_NS, "containment"),
    ("tunnelConstructiveElement", CITYGML_3_0_TUNNEL_NS, "containment"),
    ("tunnelFurniture", CITYGML_3_0_TUNNEL_NS, "containment"),
    # transportation
    ("section", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("intersection", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("trafficSpace", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("auxiliaryTrafficSpace", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("clearanceSpace", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("hole", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("marking", CITYGML_3_0_TRANSPORTATION_NS, "containment"),
    ("predecessor", CITYGML_3_0_TRANSPORTATION_NS, "peer"),
    ("successor", CITYGML_3_0_TRANSPORTATION_NS, "peer"),
    # relief
    ("reliefComponent", CITYGML_3_0_RELIEF_NS, "containment"),
    # cityobjectgroup
    ("groupMember", CITYGML_3_0_CITYOBJECTGROUP_NS, "grouping"),
    ("parent", CITYGML_3_0_CITYOBJECTGROUP_NS, "grouping"),
)

# The metadata_json key, and its value, marking a category as one of the
# defaults above rather than a declaration. Only register_default_relationship_
# types writes it, so a category anyone declared -- and every row of a package
# created before 0.6.1 -- is unmarked and is never replaced.
RELATIONSHIP_CATEGORY_SOURCE_KEY = "usap:category_source"
RELATIONSHIP_CATEGORY_SOURCE_DEFAULT = "default"

# Which way an edge is followed. Edges are directed but not hierarchical, so
# the direction is a query argument rather than a property of the data:
# 'out' from_ -> to_, 'in' the reverse, 'both' either way.
RELATIONSHIP_DIRECTIONS = ("out", "in", "both")

# Per-element value fields. Dtype tags are numpy-style and stored
# little-endian on disk regardless of the host byte order.
VALUE_DTYPES = frozenset({"u1", "i1", "u2", "i2", "u4", "i4", "f2", "f4", "f8"})
DEFAULT_VALUE_DTYPE = "f4"
VALUE_CHUNK_SIZE = 65536  # elements per value block


def normalize_value_dtype(value: Any) -> str:
    """
    Validate a value-field dtype tag against the supported whitelist.
    """
    if isinstance(value, str):
        tag = value.strip().lower()

        if tag in VALUE_DTYPES:
            return tag

    raise ValueError(
        f"Unsupported value_dtype {value!r}. "
        f"Use one of: {', '.join(sorted(VALUE_DTYPES))}."
    )


def normalize_element_kind(value: Any) -> int:
    """
    Convert human-readable element kind names to USAP internal constants.

    Accepted user-facing values:
      - "point", "points"
      - "face", "faces", "triangle", "triangles"
      - "vertex", "vertices"
      - "feature", "features"
      - the ELEMENT_KIND_* integer constants

    Anything else raises ValueError.
    """
    if isinstance(value, int) and value in _ELEMENT_KINDS:
        return value

    if isinstance(value, str):
        kind = _ELEMENT_KIND_BY_NAME.get(value.strip().lower())

        if kind is not None:
            return kind

    raise ValueError(
        f"Unsupported element_kind {value!r}. "
        "Use 'point', 'face', 'vertex', 'feature', "
        "or a USAP element-kind constant."
    )