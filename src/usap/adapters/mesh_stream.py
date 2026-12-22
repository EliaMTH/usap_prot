"""
Header/streaming readers for large meshes.

Registration needs exactly two things from a mesh file: how many faces it has
(the index space annotations are written against) and its bounding box (the
derived 2D extent for the GIS layer). ``trimesh.load`` materializes the whole
mesh to produce them, which for a 10 GB city mesh means 10-20 GB of RAM for
two numbers per part.

These readers stream instead: a PLY, OFF or VTK face count comes straight out
of the header, and bounds come from one pass over the vertex block. Nothing
here builds a face array.

Scope is deliberately narrow — PLY, OBJ, OFF and legacy VTK, one part per
file. trimesh splits a grouped OBJ into one geometry per ``o``/``g`` group,
and ``part_path`` is what annotations bind to, so a file that would decompose
differently is refused rather than silently registered under a different part
identity.

OFF and VTK are read *only* here, whatever their size: trimesh turns the
quads and polygons of an OFF file into triangles and moves them after the
file's triangles, so its face i is not the file's i-th face record, and it
has no VTK reader at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..errors import USAPError


# Vertices are read in chunks of this many so a 10 GB file never lands in
# memory at once.
_VERTEX_CHUNK = 1_000_000

_PLY_SCALAR_DTYPES = {
    "char": "i1", "int8": "i1",
    "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2",
    "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4",
    "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4",
    "double": "f8", "float64": "f8",
}


@dataclass(frozen=True)
class StreamedMeshPart:
    """What registration needs from a mesh file, without loading it."""

    name: str
    face_count: int
    minx: float | None
    miny: float | None
    minz: float | None
    maxx: float | None
    maxy: float | None
    maxz: float | None


def _bounds_from_chunks(chunks) -> tuple[float | None, ...]:
    minimum: np.ndarray | None = None
    maximum: np.ndarray | None = None

    for chunk in chunks:
        if chunk.size == 0:
            continue

        chunk_min = chunk.min(axis=0)
        chunk_max = chunk.max(axis=0)

        minimum = chunk_min if minimum is None else np.minimum(minimum, chunk_min)
        maximum = chunk_max if maximum is None else np.maximum(maximum, chunk_max)

    if minimum is None:
        return (None,) * 6

    return (
        float(minimum[0]), float(minimum[1]), float(minimum[2]),
        float(maximum[0]), float(maximum[1]), float(maximum[2]),
    )


def _read_ply_header(handle) -> dict:
    """
    Parse a PLY header into {format, elements: [(name, count, properties)]}.

    Only what the bounds pass needs: element order, counts, and each element's
    property types (to know how many bytes a vertex occupies).
    """
    if handle.readline().strip() != b"ply":
        raise USAPError("Not a PLY file (missing 'ply' magic).")

    ply_format: str | None = None
    elements: list[tuple[str, int, list[tuple[str, str]]]] = []

    while True:
        line = handle.readline()

        if not line:
            raise USAPError("Malformed PLY: header ended without 'end_header'.")

        parts = line.split()

        if not parts:
            continue

        keyword = parts[0]

        if keyword == b"end_header":
            break

        if keyword == b"format":
            ply_format = parts[1].decode()

        elif keyword == b"element":
            elements.append((parts[1].decode(), int(parts[2]), []))

        elif keyword == b"property":
            if not elements:
                raise USAPError("Malformed PLY: property before any element.")

            if parts[1] == b"list":
                elements[-1][2].append(("list", parts[2].decode()))
            else:
                elements[-1][2].append((parts[2].decode(), parts[1].decode()))

    if ply_format is None:
        raise USAPError("Malformed PLY: no format line.")

    return {"format": ply_format, "elements": elements}


def read_ply_part(path: Path) -> StreamedMeshPart:
    """
    Read face count and bounds from a PLY file without loading its faces.
    """
    with open(path, "rb") as handle:
        header = _read_ply_header(handle)
        elements = header["elements"]
        ply_format = header["format"]

        by_name = {name: (count, props) for name, count, props in elements}

        if "vertex" not in by_name or "face" not in by_name:
            raise USAPError(
                f"PLY file has no vertex/face elements: {path.name}. "
                "Register it with stream=False if it is small enough to load."
            )

        face_count = by_name["face"][0]
        vertex_count, vertex_props = by_name["vertex"]

        names = [name for name, _ in vertex_props]

        if names[:3] != ["x", "y", "z"]:
            raise USAPError(
                f"PLY vertices in {path.name} do not start with x/y/z "
                f"(found {names[:3]}); use stream=False."
            )

        if any(kind == "list" for kind, _ in vertex_props):
            raise USAPError(
                f"PLY vertex element in {path.name} has a list property, "
                "which has no fixed stride; use stream=False."
            )

        if ply_format == "ascii":
            bounds = _ply_ascii_bounds(handle, vertex_count)
        elif ply_format in ("binary_little_endian", "binary_big_endian"):
            byte_order = "<" if ply_format.endswith("little_endian") else ">"
            bounds = _ply_binary_bounds(
                handle, vertex_count, vertex_props, byte_order
            )
        else:
            raise USAPError(f"Unsupported PLY format: {ply_format!r}.")

    return StreamedMeshPart("default", face_count, *bounds)


def _ply_ascii_bounds(handle, vertex_count: int) -> tuple[float | None, ...]:
    def chunks():
        remaining = vertex_count

        while remaining > 0:
            take = min(remaining, _VERTEX_CHUNK)
            rows = []

            for _ in range(take):
                line = handle.readline()

                if not line:
                    raise USAPError("Malformed PLY: fewer vertices than declared.")

                rows.append([float(value) for value in line.split()[:3]])

            remaining -= take
            yield np.asarray(rows, dtype=np.float64)

    return _bounds_from_chunks(chunks())


def _ply_binary_bounds(
    handle,
    vertex_count: int,
    vertex_props: list[tuple[str, str]],
    byte_order: str,
) -> tuple[float | None, ...]:
    fields = []

    for index, (name, ply_type) in enumerate(vertex_props):
        scalar = _PLY_SCALAR_DTYPES.get(ply_type)

        if scalar is None:
            raise USAPError(f"Unsupported PLY property type: {ply_type!r}.")

        fields.append((name or f"field_{index}", byte_order + scalar))

    dtype = np.dtype(fields)

    def chunks():
        remaining = vertex_count

        while remaining > 0:
            take = min(remaining, _VERTEX_CHUNK)
            raw = handle.read(take * dtype.itemsize)

            if len(raw) < take * dtype.itemsize:
                raise USAPError("Malformed PLY: vertex block ends early.")

            records = np.frombuffer(raw, dtype=dtype, count=take)
            remaining -= take

            yield np.stack(
                [
                    records["x"].astype(np.float64),
                    records["y"].astype(np.float64),
                    records["z"].astype(np.float64),
                ],
                axis=1,
            )

    return _bounds_from_chunks(chunks())


def read_obj_part(path: Path) -> StreamedMeshPart:
    """
    Read face count and bounds from an OBJ file in one streaming pass.

    Refuses a file carrying more than one ``o``/``g`` group: trimesh would
    split it into several geometries, hence several asset parts with
    different part_paths, and annotations bind to those names.
    """
    minimum: np.ndarray | None = None
    maximum: np.ndarray | None = None
    face_count = 0
    group_names: set[str] = set()

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        buffer: list[list[float]] = []

        for line in handle:
            if line.startswith("v "):
                buffer.append([float(value) for value in line.split()[1:4]])

                if len(buffer) >= _VERTEX_CHUNK:
                    chunk = np.asarray(buffer, dtype=np.float64)
                    chunk_min, chunk_max = chunk.min(axis=0), chunk.max(axis=0)
                    minimum = (
                        chunk_min if minimum is None
                        else np.minimum(minimum, chunk_min)
                    )
                    maximum = (
                        chunk_max if maximum is None
                        else np.maximum(maximum, chunk_max)
                    )
                    buffer = []

            elif line.startswith("f "):
                face_count += 1

            elif line.startswith(("o ", "g ")):
                group_names.add(line[2:].strip())

    if buffer:
        chunk = np.asarray(buffer, dtype=np.float64)
        chunk_min, chunk_max = chunk.min(axis=0), chunk.max(axis=0)
        minimum = chunk_min if minimum is None else np.minimum(minimum, chunk_min)
        maximum = chunk_max if maximum is None else np.maximum(maximum, chunk_max)

    if len(group_names) > 1:
        raise USAPError(
            f"OBJ file {path.name} declares {len(group_names)} object/group "
            "names. Streaming registration treats a file as one part, while "
            "a normal load would split it into one part per group — and "
            "annotations are bound to part names. Split the file, or pass "
            "stream=False to load it in full."
        )

    bounds: tuple[float | None, ...]

    if minimum is None:
        bounds = (None,) * 6
    else:
        bounds = (
            float(minimum[0]), float(minimum[1]), float(minimum[2]),
            float(maximum[0]), float(maximum[1]), float(maximum[2]),
        )

    return StreamedMeshPart("default", face_count, *bounds)


# The 3D ASCII variants of the OFF keyword: optional ST (texture
# coordinates), C (colour) and N (normal) prefixes, which only add values
# after x y z on each vertex line. 4OFF (homogeneous coordinates) and nOFF
# (any dimension) put something else in the first three values.
_OFF_KEYWORD = re.compile(r"(ST)?C?N?OFF")


def _off_records(handle):
    """Token lists of an OFF file: '#' comments and blank lines dropped."""
    for line in handle:
        tokens = line.split("#", 1)[0].split()

        if tokens:
            yield tokens


def read_off_part(path: Path) -> StreamedMeshPart:
    """
    Read face count and bounds from an ASCII OFF file in one streaming pass.

    The face count is the number of face records, whatever the number of
    vertices of each: face i is the i-th face record of the file
    (usap:off-face-record-order-v1). Every face record must be there, one per
    line; a file with fewer vertices or faces than its header declares is
    refused, since its index space would not be the declared one.

    Accepted: OFF and its 3D variants (ST, C, N prefixes; extra values after
    x y z are ignored), comments, blank lines, and the counts either on the
    keyword line or on the next one. Refused: binary OFF, 4OFF and nOFF.
    """
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        records = _off_records(handle)
        first = next(records, None)

        if first is None or not first[0].endswith("OFF"):
            raise USAPError(f"Not an OFF file (missing 'OFF' keyword): {path.name}.")

        keyword, counts = first[0], first[1:]

        if counts and counts[0].upper() == "BINARY":
            raise USAPError(
                f"Binary OFF is not supported: {path.name}. Write it as ASCII OFF."
            )

        if not _OFF_KEYWORD.fullmatch(keyword):
            raise USAPError(
                f"Unsupported OFF variant {keyword!r} in {path.name}: only 3D "
                "OFF (with optional ST, C, N prefixes) is read; 4OFF and nOFF "
                "do not carry x y z as their first three values."
            )

        if not counts:
            counts = next(records, [])

        try:
            vertex_count, face_count = int(counts[0]), int(counts[1])
        except (IndexError, ValueError):
            raise USAPError(
                f"Malformed OFF: {path.name} has no 'vertices faces [edges]' "
                "count line."
            ) from None

        if vertex_count < 0 or face_count < 0:
            raise USAPError(f"Malformed OFF: negative counts in {path.name}.")

        def chunks():
            remaining = vertex_count

            while remaining > 0:
                take = min(remaining, _VERTEX_CHUNK)
                rows = []

                for _ in range(take):
                    tokens = next(records, None)

                    if tokens is None or len(tokens) < 3:
                        raise USAPError(
                            f"Malformed OFF: {path.name} has fewer vertices "
                            "than declared, or a vertex without x y z."
                        )

                    rows.append([float(value) for value in tokens[:3]])

                remaining -= take
                yield np.asarray(rows, dtype=np.float64)

        try:
            bounds = _bounds_from_chunks(chunks())
        except ValueError:
            raise USAPError(
                f"Malformed OFF: a vertex of {path.name} is not three numbers."
            ) from None

        for index in range(face_count):
            tokens = next(records, None)

            if tokens is None:
                raise USAPError(
                    f"Malformed OFF: {path.name} declares {face_count} faces "
                    f"and holds {index}."
                )

            try:
                size = int(tokens[0])
            except ValueError:
                size = -1

            if size < 1 or len(tokens) < size + 1:
                raise USAPError(
                    f"Malformed OFF: face record {index} of {path.name} is not "
                    "'n v1 ... vn'."
                )

    return StreamedMeshPart("default", face_count, *bounds)


# ---------------------------------------------------------------------------
# Legacy VTK
# ---------------------------------------------------------------------------

_VTK_HEADER = re.compile(
    r"#\s*vtk\s+DataFile\s+Version\s+(\d+)(?:\.\d+)?", re.IGNORECASE
)

# The cell sections of a polydata other than POLYGONS. VTK numbers a
# polydata's cells vertices, lines, polygons, strips, so any of them would
# move every polygon's cell id, and its CELL_DATA row, away from its record
# index; and a strip is one cell but several triangles.
_VTK_NON_POLYGON_CELLS = {"VERTICES", "LINES", "TRIANGLE_STRIPS"}

# FIELD array types whose ASCII values are one token each, so an array can be
# skipped by count. Strings may hold spaces and are not.
_VTK_NUMERIC_TYPES = {
    "bit", "char", "signed_char", "unsigned_char", "short", "unsigned_short",
    "int", "unsigned_int", "long", "unsigned_long", "vtktypeint64",
    "vtktypeuint64", "vtkidtype", "float", "double",
}

# Cell values are checked in chunks of this many, so a 10 GB file never lands
# in memory at once. They are held as strings until converted, ~60 MB a
# chunk; 4 M values cost ~200 MB more peak memory and no time.
_VTK_CELL_CHUNK = 1_000_000


class _VTKTokens:
    """
    The whitespace-separated tokens of a legacy VTK file, read line by line.

    The format is token-based: VTK's own writer puts three points on a line,
    and nothing forbids a record spanning lines, so values are taken by
    count, never by line.
    """

    def __init__(self, handle) -> None:
        self._handle = handle
        self._tokens: list[str] = []
        self._position = 0

    def _fill(self) -> bool:
        for line in self._handle:
            tokens = line.split()

            if tokens:
                self._tokens, self._position = tokens, 0
                return True

        return False

    def peek(self) -> str | None:
        if self._position >= len(self._tokens) and not self._fill():
            return None

        return self._tokens[self._position]

    def next(self) -> str | None:
        token = self.peek()

        if token is not None:
            self._position += 1

        return token

    def take(self, count: int) -> list[str]:
        """The next `count` tokens; fewer only where the file ends."""
        taken: list[str] = []

        while len(taken) < count:
            if self._position >= len(self._tokens) and not self._fill():
                break

            end = self._position + count - len(taken)
            taken.extend(self._tokens[self._position:end])
            self._position = min(end, len(self._tokens))

        return taken

    def skip_metadata(self) -> None:
        """Skip a METADATA block: the lines up to the next blank one."""
        self._tokens, self._position = [], 0

        for line in self._handle:
            if not line.strip():
                return


def _vtk_count(token: str | None, what: str, path: Path) -> int:
    try:
        count = int(token)
    except (TypeError, ValueError):
        count = -1

    if count < 0:
        raise USAPError(
            f"Malformed VTK: {what} in {path.name} is not a count ({token!r})."
        )

    return count


def _vtk_points_bounds(
    tokens: _VTKTokens, point_count: int, path: Path
) -> tuple[float | None, ...]:
    def chunks():
        remaining = point_count

        while remaining > 0:
            take = min(remaining, _VERTEX_CHUNK)
            values = tokens.take(3 * take)

            if len(values) < 3 * take:
                raise ValueError("the file ends inside POINTS")

            remaining -= take
            yield np.asarray(values, dtype=np.float64).reshape(take, 3)

    try:
        return _bounds_from_chunks(chunks())
    except ValueError:
        raise USAPError(
            f"Malformed VTK: {path.name} has fewer points than its POINTS "
            "header declares, or a coordinate that is not a number."
        ) from None


def _check_vtk_polygons(
    tokens: _VTKTokens, polygon_count: int, size: int, path: Path
) -> None:
    """
    Walk the 'k i1 ... ik' records of a POLYGONS section: there must be
    exactly polygon_count of them, each of at least one point, filling exactly
    `size` values. polygon_count is the index space registered, and VTK's own
    reader trusts it without looking.
    """
    records = 0
    carry = 0  # values of the last record that run on into the next chunk
    remaining = size

    while remaining > 0:
        wanted = min(remaining, _VTK_CELL_CHUNK)
        values = tokens.take(wanted)

        if len(values) < wanted:
            raise USAPError(
                f"Malformed VTK: the POLYGONS section of {path.name} ends "
                f"before the {size} values its header declares."
            )

        remaining -= wanted

        try:
            chunk = np.asarray(values, dtype=np.int64)
        except ValueError:
            raise USAPError(
                f"Malformed VTK: a POLYGONS value in {path.name} is not an "
                "integer."
            ) from None

        position = carry

        while position < len(chunk):
            k = int(chunk[position])

            if k < 1:
                raise USAPError(
                    f"Malformed VTK: polygon {records} of {path.name} has "
                    f"{k} points."
                )

            # A run of records of the same size is checked in one step: the
            # usual case is a mesh of triangles.
            stride = k + 1
            whole = (len(chunk) - position) // stride
            run = 1

            if whole > 1:
                heads = chunk[position : position + whole * stride : stride]
                mismatch = np.flatnonzero(heads != k)
                run = whole if mismatch.size == 0 else int(mismatch[0])

            records += run
            position += run * stride

        carry = position - len(chunk)

    if carry or records != polygon_count:
        raise USAPError(
            f"Malformed VTK: the POLYGONS section of {path.name} declares "
            f"{polygon_count} polygons in {size} values, and its records do "
            "not add up to that."
        )


def _skip_vtk_field(tokens: _VTKTokens, path: Path) -> None:
    """Skip a FIELD block of numeric arrays, each optionally with METADATA."""
    tokens.next()  # the field's name
    array_count = _vtk_count(tokens.next(), "the FIELD array count", path)

    for _ in range(array_count):
        name = tokens.next()

        if name == "NULL_ARRAY":
            continue

        components = _vtk_count(tokens.next(), f"FIELD array {name!r}", path)
        tuples = _vtk_count(tokens.next(), f"FIELD array {name!r}", path)
        data_type = tokens.next()

        if (data_type or "").lower() not in _VTK_NUMERIC_TYPES:
            raise USAPError(
                f"Unsupported VTK: FIELD array {name!r} in {path.name} is of "
                f"type {data_type!r}; only numeric FIELD data is skipped."
            )

        if len(tokens.take(components * tuples)) < components * tuples:
            raise USAPError(
                f"Malformed VTK: FIELD array {name!r} in {path.name} ends "
                "early."
            )

        if (tokens.peek() or "").upper() == "METADATA":
            tokens.next()
            tokens.skip_metadata()


def read_vtk_part(path: Path) -> StreamedMeshPart:
    """
    Read face count and bounds from a legacy ASCII VTK polydata in one
    streaming pass.

    The face count is the number of POLYGONS records, whatever the number of
    points of each: face i is the i-th polygon record of the file
    (usap:vtk-face-record-order-v1). Only polygon cells are accepted: VTK
    numbers a polydata's cells vertices, lines, polygons, strips, so with any
    other cell the polygons' cell ids, and their CELL_DATA rows, would start
    past them. With polygons alone, face i is VTK's cell i and the i-th
    CELL_DATA row.

    Accepted: versions up to 4.2 (the 'n size' cell layout), ASCII, DATASET
    POLYDATA, values spread over lines in any way, FIELD and METADATA blocks.
    The geometry ends at the first POINT_DATA or CELL_DATA, whose count must
    be the points' or the polygons'. Refused: BINARY, version 5 and later
    (OFFSETS/CONNECTIVITY cells), every other DATASET, VERTICES, LINES,
    TRIANGLE_STRIPS, and a section that does not hold what its header
    declares.
    """
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        header = handle.readline()
        version = _VTK_HEADER.match(header.strip())

        if version is None:
            hint = (
                " XML VTK (.vtp, .vtu) is not read; write a legacy .vtk."
                if header.lstrip().startswith("<")
                else ""
            )
            raise USAPError(
                f"Not a legacy VTK file (missing '# vtk DataFile Version' "
                f"header): {path.name}.{hint}"
            )

        handle.readline()  # the title: free text, never parsed
        tokens = _VTKTokens(handle)
        file_type = (tokens.next() or "").upper()

        if file_type == "BINARY":
            raise USAPError(
                f"Binary VTK is not supported: {path.name}. Write it as ASCII."
            )

        if file_type != "ASCII":
            raise USAPError(
                f"Malformed VTK: {path.name} is neither ASCII nor BINARY."
            )

        if int(version.group(1)) >= 5:
            raise USAPError(
                f"Unsupported VTK version in {path.name}: version 5 and later "
                "write cells as OFFSETS/CONNECTIVITY arrays, which are not "
                "read. Write it in the legacy 4.2 format or earlier."
            )

        if (tokens.next() or "").upper() != "DATASET":
            raise USAPError(f"Malformed VTK: {path.name} has no DATASET line.")

        dataset = tokens.next()

        if (dataset or "").upper() != "POLYDATA":
            raise USAPError(
                f"Unsupported VTK dataset {dataset!r} in {path.name}: only "
                "POLYDATA is read."
            )

        point_count: int | None = None
        polygon_count: int | None = None
        bounds: tuple[float | None, ...] = (None,) * 6

        while True:
            token = tokens.next()

            if token is None:
                break

            keyword = token.upper()

            if keyword == "POINTS":
                if point_count is not None:
                    raise USAPError(
                        f"Malformed VTK: {path.name} has two POINTS sections."
                    )

                point_count = _vtk_count(tokens.next(), "the POINTS count", path)
                tokens.next()  # the data type: in ASCII every type reads alike
                bounds = _vtk_points_bounds(tokens, point_count, path)

            elif keyword == "POLYGONS":
                if polygon_count is not None:
                    raise USAPError(
                        f"Malformed VTK: {path.name} has two POLYGONS sections."
                    )

                polygon_count = _vtk_count(
                    tokens.next(), "the POLYGONS count", path
                )
                size = _vtk_count(tokens.next(), "the POLYGONS size", path)
                _check_vtk_polygons(tokens, polygon_count, size, path)

            elif keyword in _VTK_NON_POLYGON_CELLS:
                raise USAPError(
                    f"Unsupported VTK: {path.name} has a {keyword} section. "
                    "Only polydata made of POLYGONS alone are read: VTK "
                    "numbers a polydata's cells vertices, lines, polygons, "
                    "strips, so other cells would move each polygon's cell id "
                    "and CELL_DATA row away from its record index, and a strip "
                    "is one cell but several triangles."
                )

            elif keyword == "METADATA":
                tokens.skip_metadata()

            elif keyword == "FIELD":
                _skip_vtk_field(tokens, path)

            elif keyword in ("POINT_DATA", "CELL_DATA"):
                count = _vtk_count(tokens.next(), f"the {keyword} count", path)

                if keyword == "POINT_DATA":
                    expected, what = point_count or 0, "points"
                else:
                    expected, what = polygon_count or 0, "polygons"

                if count != expected:
                    raise USAPError(
                        f"Malformed VTK: {keyword} in {path.name} has {count} "
                        f"values for {expected} {what}."
                    )

                break

            else:
                raise USAPError(
                    f"Malformed VTK: unexpected {token!r} in the geometry of "
                    f"{path.name}."
                )

    if point_count is None:
        raise USAPError(f"Malformed VTK: {path.name} has no POINTS section.")

    return StreamedMeshPart("default", polygon_count or 0, *bounds)


def read_streamed_parts(path: Path) -> list[StreamedMeshPart]:
    """
    Stream the registration facts out of a mesh file, or raise if its format
    has no streaming reader.
    """
    suffix = path.suffix.lower()

    if suffix == ".ply":
        return [read_ply_part(path)]

    if suffix == ".obj":
        return [read_obj_part(path)]

    if suffix == ".off":
        return [read_off_part(path)]

    if suffix == ".vtk":
        return [read_vtk_part(path)]

    raise USAPError(
        f"No streaming reader for {suffix!r} meshes (only .ply, .obj, .off "
        "and .vtk). Pass stream=False to load the file in full."
    )
