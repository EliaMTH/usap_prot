"""
Streaming mesh registration.

Registration is the only step that opens a mesh file, and it needs two facts
from it: the face count (the index space annotations are written against) and
the bounding box. trimesh.load produces both by materializing the mesh, which
does not survive a 10 GB asset. These tests pin that the streaming readers
produce *identical* facts — a registration that disagreed with the loaded one
would silently change what an element index means.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from conftest import make_pkg, write_vtk_polydata
from usap import USAPError, register_mesh_asset


def _write_grid_mesh(path: Path, rows: int = 12, encoding: str | None = None) -> None:
    """A deterministic, non-degenerate mesh with distinct bounds per axis."""
    xs, ys = np.meshgrid(np.arange(rows), np.arange(rows))

    vertices = np.column_stack(
        [
            xs.ravel().astype(float),
            ys.ravel().astype(float) * 2.0,
            (xs.ravel() + ys.ravel()).astype(float) * 0.5,
        ]
    )

    faces = []

    for row in range(rows - 1):
        for col in range(rows - 1):
            a = row * rows + col
            faces.append([a, a + 1, a + rows])
            faces.append([a + 1, a + rows + 1, a + rows])

    mesh = trimesh.Trimesh(
        vertices=vertices, faces=np.array(faces), process=False
    )

    if encoding is None:
        mesh.export(path)
    else:
        mesh.export(path, encoding=encoding)


@pytest.mark.parametrize(
    ("filename", "encoding"),
    [
        pytest.param("grid.ply", None, id="ply-binary"),
        pytest.param("grid_ascii.ply", "ascii", id="ply-ascii"),
        pytest.param("grid.obj", None, id="obj"),
    ],
)
def test_streamed_registration_matches_loaded_registration(
    tmp_path: Path,
    filename: str,
    encoding: str | None,
) -> None:
    # The property that makes streaming safe to switch on by file size: the
    # two paths must record the same index space and the same bounds, or the
    # meaning of a face index would depend on how big the file happened to be.
    mesh_path = tmp_path / filename
    _write_grid_mesh(mesh_path, encoding=encoding)

    def register(stream: bool) -> dict:
        with make_pkg(tmp_path, name=f"{stream}.usap.gpkg") as pkg:
            result = register_mesh_asset(
                pkg,
                mesh_path,
                representation_name="grid",
                stream=stream,
            )

            part = result.parts[0]

            return {
                "total_face_count": result.total_face_count,
                "part_count": len(result.parts),
                "face_count": part.face_count,
                "bounds": [
                    part.minx, part.miny, part.minz,
                    part.maxx, part.maxy, part.maxz,
                ],
            }

    streamed = register(stream=True)
    loaded = register(stream=False)

    assert streamed["total_face_count"] == loaded["total_face_count"] == 242
    assert streamed["part_count"] == loaded["part_count"] == 1
    assert streamed["face_count"] == loaded["face_count"]
    assert streamed["bounds"] == pytest.approx(loaded["bounds"])


def test_large_files_stream_by_default(tmp_path: Path) -> None:
    # The threshold is what makes this reachable without every caller opting
    # in, so the decision itself is recorded on the asset.
    from usap.adapters.mesh_adapter import MESH_STREAM_THRESHOLD_BYTES

    mesh_path = tmp_path / "small.ply"
    _write_grid_mesh(mesh_path)

    assert mesh_path.stat().st_size < MESH_STREAM_THRESHOLD_BYTES

    with make_pkg(tmp_path) as pkg:
        result = register_mesh_asset(
            pkg, mesh_path, representation_name="grid"
        )

        metadata = pkg.conn.execute(
            "SELECT metadata_json FROM usap_asset WHERE asset_id = ?",
            (result.asset_id,),
        ).fetchone()["metadata_json"]

        assert '"streamed": false' in metadata


def test_grouped_obj_is_refused_when_streaming(tmp_path: Path) -> None:
    # A normal load splits a grouped OBJ into one geometry per group, i.e.
    # several asset parts with different part_paths — and annotations are
    # bound to those names. A streaming pass sees one file. Rather than
    # register the same file under a different part identity depending on its
    # size, refuse and say why.
    mesh_path = tmp_path / "grouped.obj"
    mesh_path.write_text(
        "o first\n"
        "v 0 0 0\nv 1 0 0\nv 1 1 0\n"
        "f 1 2 3\n"
        "o second\n"
        "v 2 0 0\nv 3 0 0\nv 3 1 0\n"
        "f 4 5 6\n",
        encoding="utf-8",
    )

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match="object/group names"):
            register_mesh_asset(
                pkg,
                mesh_path,
                representation_name="grouped",
                stream=True,
            )


def test_streaming_an_unsupported_format_is_refused(tmp_path: Path) -> None:
    # STL is a supported mesh format but has no streaming reader; the caller
    # must be told to load it rather than get a wrong answer.
    mesh_path = tmp_path / "grid.stl"
    _write_grid_mesh(mesh_path)

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match="No streaming reader"):
            register_mesh_asset(
                pkg,
                mesh_path,
                representation_name="grid",
                stream=True,
            )


# ---------------------------------------------------------------------------
# OFF: registered only through USAP's own reader
# ---------------------------------------------------------------------------

# A quad, a triangle and a pentagon: three face records, which trimesh would
# load as six triangles, the file's triangle first.
_MIXED_OFF = (
    "OFF\n"
    "7 3 0\n"
    "0 0 0\n1 0 0\n1 1 0\n0 1 0\n2 0 0\n2 1 5\n0.5 2 1\n"
    "4 0 1 2 3\n"
    "3 1 4 2\n"
    "5 2 4 5 6 3\n"
)

# The same two triangles written in the forms the OFF format allows.
_TWO_TRIANGLES = "0 0 0\n1 0 0\n1 2 0\n0 2 3\n"


def _off_forms() -> list:
    vertices = _TWO_TRIANGLES.splitlines()
    coloured = [f"{v} 255 0 0 255" for v in vertices]
    with_normals = [f"{v} 0 0 1" for v in vertices]
    faces = "3 0 1 2\n3 0 2 3\n"

    return [
        pytest.param("OFF\n4 2 0\n" + _TWO_TRIANGLES + faces, id="plain"),
        pytest.param("OFF 4 2 0\n" + _TWO_TRIANGLES + faces, id="counts-on-keyword-line"),
        pytest.param(
            "# written by hand\nOFF\n\n# counts\n4 2 0\n"
            + "".join(f"{v}  # vertex\n" for v in vertices)
            + "\n3 0 1 2\n# a comment between faces\n3 0 2 3\n",
            id="comments-and-blank-lines",
        ),
        pytest.param("COFF\n4 2 0\n" + "\n".join(coloured) + "\n" + faces, id="coff"),
        pytest.param("NOFF\n4 2 0\n" + "\n".join(with_normals) + "\n" + faces, id="noff"),
        pytest.param(
            "OFF\n4 2 0\n" + _TWO_TRIANGLES + "3 0 1 2 255 0 0\n3 0 2 3 0 255 0\n",
            id="coloured-faces",
        ),
    ]


def test_off_face_index_is_the_face_record(tmp_path: Path) -> None:
    # Face i of an OFF file is its i-th face record, a quad or a polygon
    # counting as one (usap:off-face-record-order-v1). trimesh disagrees twice:
    # it splits the quad and the pentagon into triangles and moves them after
    # the file's triangle, so an OFF file is never registered through it.
    mesh_path = tmp_path / "mixed.off"
    mesh_path.write_text(_MIXED_OFF, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        result = register_mesh_asset(pkg, mesh_path, representation_name="mixed")
        part = result.parts[0]

        assert result.total_face_count == part.face_count == 3
        assert [part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz] == [
            0.0, 0.0, 0.0, 2.0, 2.0, 5.0,
        ]

        asset = pkg.conn.execute(
            "SELECT media_type, metadata_json FROM usap_asset"
        ).fetchone()
        profile = pkg.conn.execute(
            "SELECT indexing_profile FROM usap_asset_part"
        ).fetchone()["indexing_profile"]

        assert profile == "usap:off-face-record-order-v1"
        # No registered media type exists for OFF; the format is in the metadata.
        assert asset["media_type"] == "application/octet-stream"
        metadata = json.loads(asset["metadata_json"])
        assert metadata["format"] == "off"
        assert metadata["streamed"] is True


def test_off_is_never_loaded_through_trimesh(tmp_path: Path) -> None:
    # stream=False would mean trimesh, whose face order is not the file's for
    # anything but triangles. Asking for it is refused rather than ignored.
    mesh_path = tmp_path / "mixed.off"
    mesh_path.write_text(_MIXED_OFF, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match="read only by USAP's own reader"):
            register_mesh_asset(
                pkg, mesh_path, representation_name="mixed", stream=False
            )

        assert pkg.list_assets() == []


def test_off_of_triangles_matches_what_trimesh_reads(tmp_path: Path) -> None:
    # For triangles alone the file order and trimesh's agree, so the reader's
    # count and bounds must be trimesh's too.
    mesh_path = tmp_path / "grid.off"
    _write_grid_mesh(mesh_path)
    loaded = trimesh.load(str(mesh_path), process=False)

    with make_pkg(tmp_path) as pkg:
        part = register_mesh_asset(pkg, mesh_path, representation_name="grid").parts[0]

    assert part.face_count == len(loaded.faces) == 242
    assert [part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz] == (
        pytest.approx(loaded.bounds.ravel().tolist())
    )


@pytest.mark.parametrize("text", _off_forms())
def test_off_forms_are_read_alike(tmp_path: Path, text: str) -> None:
    # Counts on the keyword line or the next one, comments, blank lines,
    # colours and normals after x y z, colours after a face's indices: the
    # same two faces and the same bounds every time.
    from usap.adapters.mesh_stream import read_off_part

    mesh_path = tmp_path / "two.off"
    mesh_path.write_text(text, encoding="utf-8")

    part = read_off_part(mesh_path)

    assert part.face_count == 2
    assert (part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz) == (
        0.0, 0.0, 0.0, 1.0, 2.0, 3.0,
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param("OFF BINARY\n4 2 0\n", "Binary OFF", id="binary"),
        pytest.param("4OFF\n4 2 0\n", "Unsupported OFF variant", id="4off"),
        pytest.param("nOFF\n3\n4 2 0\n", "Unsupported OFF variant", id="noff-dimension"),
        pytest.param("ply\nformat ascii 1.0\n", "Not an OFF file", id="not-off"),
        pytest.param("OFF\n", "count line", id="no-counts"),
        pytest.param(
            "OFF\n4 3 0\n" + _TWO_TRIANGLES + "3 0 1 2\n3 0 2 3\n",
            "declares 3 faces and holds 2",
            id="fewer-faces",
        ),
        pytest.param(
            "OFF\n4 2 0\n0 0 0\n1 0 0\n1 2 0\n0 2\n3 0 1 2\n3 0 2 3\n",
            "fewer vertices than declared, or a vertex without x y z",
            id="short-vertex",
        ),
        pytest.param(
            "OFF\n4 2 0\n" + _TWO_TRIANGLES + "4 0 1 2\n3 0 2 3\n",
            "face record 0",
            id="short-face",
        ),
        pytest.param(
            "OFF\n4 2 0\n0 0 0\n1 0 x\n1 2 0\n0 2 3\n3 0 1 2\n3 0 2 3\n",
            "is not three numbers",
            id="non-numeric-vertex",
        ),
    ],
)
def test_malformed_or_unsupported_off_is_refused(
    tmp_path: Path, text: str, message: str
) -> None:
    # A file whose index space is not the one its header declares, or whose
    # first three vertex values are not x y z, cannot be registered: nothing
    # is written.
    mesh_path = tmp_path / "bad.off"
    mesh_path.write_text(text, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match=message):
            register_mesh_asset(pkg, mesh_path, representation_name="bad")

        assert pkg.list_assets() == []


# ---------------------------------------------------------------------------
# Legacy VTK: registered only through USAP's own reader
# ---------------------------------------------------------------------------

_VTK_HEAD = "# vtk DataFile Version 3.0\ntitle\nASCII\nDATASET POLYDATA\n"

# The mesh of _MIXED_OFF: a quad, a triangle and a pentagon, three polygon
# records in 5 + 4 + 6 values.
_MIXED_VTK = (
    _VTK_HEAD
    + "POINTS 7 double\n"
    "0 0 0\n1 0 0\n1 1 0\n0 1 0\n2 0 0\n2 1 5\n0.5 2 1\n"
    "POLYGONS 3 15\n"
    "4 0 1 2 3\n"
    "3 1 4 2\n"
    "5 2 4 5 6 3\n"
)

# Two triangles over the points of _TWO_TRIANGLES.
_VTK_POINTS = "POINTS 4 double\n" + _TWO_TRIANGLES
_VTK_POLYGONS = "POLYGONS 2 8\n3 0 1 2\n3 0 2 3\n"


def _vtk_forms() -> list:
    return [
        pytest.param(_VTK_HEAD + _VTK_POINTS + _VTK_POLYGONS, id="one-point-per-line"),
        pytest.param(
            _VTK_HEAD + "POINTS 4 float\n0 0 0 1 0 0 1 2 0\n0 2 3\n" + _VTK_POLYGONS,
            id="three-points-per-line",
        ),
        pytest.param(
            _VTK_HEAD
            + "POINTS 4 double\n0 0\n0 1 0 0 1 2 0 0 2 3\n"
            + "POLYGONS 2 8\n3 0 1\n2 3 0 2 3\n",
            id="values-across-lines",
        ),
        pytest.param(
            "# vtk DataFile Version 4.2\nPOLYGONS 9 9 is only the title\nascii\n\n"
            "dataset polydata\n"
            + _VTK_POINTS.lower()
            + "\npolygons 2 8\n3 0 1 2\n3 0 2 3\n",
            id="lowercase-blank-lines-and-a-title-of-keywords",
        ),
        pytest.param(
            _VTK_HEAD
            + "FIELD FieldData 2\nTIME 1 1 double\n0.5\n"
            + "METADATA\nINFORMATION 0\n\n"
            + "labels 2 2 int\n1 2 3 4\n"
            + _VTK_POINTS
            + "METADATA\nINFORMATION 1\nNAME L2_NORM_RANGE LOCATION vtkDataArray\n"
            + "DATA 2 0 3.6\n\n"
            + _VTK_POLYGONS,
            id="field-and-metadata",
        ),
        pytest.param(
            _VTK_HEAD
            + _VTK_POINTS
            + _VTK_POLYGONS
            + "\nCELL_DATA 2\nSCALARS quality double 1\nLOOKUP_TABLE default\n-1\n459\n"
            + "POINT_DATA 4\nSCALARS h float 1\nLOOKUP_TABLE default\n0 0 0 3\n",
            id="cell-and-point-data",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POLYGONS + _VTK_POINTS, id="polygons-before-points"
        ),
    ]


def test_vtk_face_index_is_the_polygon_record(tmp_path: Path) -> None:
    # Face i of a VTK polydata is its i-th POLYGONS record, a quad or a
    # polygon counting as one (usap:vtk-face-record-order-v1). With polygons
    # alone that is also VTK's cell id and the file's CELL_DATA row.
    mesh_path = tmp_path / "mixed.vtk"
    mesh_path.write_text(_MIXED_VTK, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        result = register_mesh_asset(pkg, mesh_path, representation_name="mixed")
        part = result.parts[0]

        assert result.total_face_count == part.face_count == 3
        assert [part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz] == [
            0.0, 0.0, 0.0, 2.0, 2.0, 5.0,
        ]

        asset = pkg.conn.execute(
            "SELECT media_type, metadata_json FROM usap_asset"
        ).fetchone()
        profile = pkg.conn.execute(
            "SELECT indexing_profile FROM usap_asset_part"
        ).fetchone()["indexing_profile"]

        assert profile == "usap:vtk-face-record-order-v1"
        # No registered media type exists for VTK; the format is in the metadata.
        assert asset["media_type"] == "application/octet-stream"
        metadata = json.loads(asset["metadata_json"])
        assert metadata["format"] == "vtk"
        assert metadata["streamed"] is True


def test_vtk_is_never_loaded_through_trimesh(tmp_path: Path) -> None:
    # trimesh has no VTK reader, so stream=False cannot be honoured: it is
    # refused rather than ignored.
    mesh_path = tmp_path / "mixed.vtk"
    mesh_path.write_text(_MIXED_VTK, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match="trimesh has no VTK reader"):
            register_mesh_asset(
                pkg, mesh_path, representation_name="mixed", stream=False
            )

        assert pkg.list_assets() == []


@pytest.mark.parametrize(
    "points_per_line",
    [pytest.param(1, id="one-point-per-line"), pytest.param(3, id="vtk-writer-layout")],
)
def test_vtk_of_triangles_matches_what_trimesh_reads_of_the_same_mesh(
    tmp_path: Path, points_per_line: int
) -> None:
    # trimesh reads no VTK, so the second opinion is the same triangles
    # written as PLY: for triangles alone every reader agrees on the order,
    # so the face count and bounds must be trimesh's.
    ply_path = tmp_path / "grid.ply"
    _write_grid_mesh(ply_path)
    loaded = trimesh.load(str(ply_path), process=False)

    vtk_path = tmp_path / "grid.vtk"
    write_vtk_polydata(
        vtk_path, loaded.vertices, loaded.faces, points_per_line=points_per_line
    )

    with make_pkg(tmp_path) as pkg:
        part = register_mesh_asset(pkg, vtk_path, representation_name="grid").parts[0]

    assert part.face_count == len(loaded.faces) == 242
    assert [part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz] == (
        pytest.approx(loaded.bounds.ravel().tolist())
    )


@pytest.mark.parametrize("text", _vtk_forms())
def test_vtk_forms_are_read_alike(tmp_path: Path, text: str) -> None:
    # Values spread over lines in any way, keywords in any case, a title made
    # of keywords, FIELD and METADATA blocks, attribute data after the
    # geometry, sections in any order: the same two faces and bounds.
    from usap.adapters.mesh_stream import read_vtk_part

    mesh_path = tmp_path / "two.vtk"
    mesh_path.write_text(text, encoding="utf-8")

    part = read_vtk_part(mesh_path)

    assert part.face_count == 2
    assert (part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz) == (
        0.0, 0.0, 0.0, 1.0, 2.0, 3.0,
    )


def test_vtk_polygon_records_are_walked_across_chunks(
    tmp_path: Path, monkeypatch
) -> None:
    # The polygon walk checks a run of same-sized records in one step and
    # carries a record that straddles two chunks into the next. With chunks
    # of a few values every record boundary falls somewhere new; the count
    # must not move, and a header that lies about it must still be caught.
    import usap.adapters.mesh_stream as mesh_stream

    sizes = [3, 3, 3, 4, 3, 5, 5, 3, 3, 3, 3, 6, 3, 4, 4, 4, 3]
    vertices = [[float(i), i * 2.0, i * 0.5] for i in range(6)]
    mesh_path = tmp_path / "mixed.vtk"
    write_vtk_polydata(mesh_path, vertices, [list(range(k)) for k in sizes])

    lying_path = tmp_path / "lying.vtk"
    lying_path.write_text(
        mesh_path.read_text(encoding="utf-8").replace(
            f"POLYGONS {len(sizes)} ", f"POLYGONS {len(sizes) - 1} "
        ),
        encoding="utf-8",
    )

    for chunk in (1, 2, 3, 4, 5, 7, 11, 64):
        monkeypatch.setattr(mesh_stream, "_VTK_CELL_CHUNK", chunk)
        monkeypatch.setattr(mesh_stream, "_VERTEX_CHUNK", max(1, chunk // 3))

        part = mesh_stream.read_vtk_part(mesh_path)

        assert part.face_count == len(sizes), chunk
        assert (part.minx, part.miny, part.minz, part.maxx, part.maxy, part.maxz) == (
            0.0, 0.0, 0.0, 5.0, 10.0, 2.5,
        )

        with pytest.raises(USAPError, match="do not add up"):
            mesh_stream.read_vtk_part(lying_path)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        pytest.param(
            "# vtk DataFile Version 3.0\ntitle\nBINARY\nDATASET POLYDATA\n",
            "Binary VTK",
            id="binary",
        ),
        pytest.param(
            "# vtk DataFile Version 5.1\ntitle\nASCII\nDATASET POLYDATA\n"
            + _VTK_POINTS
            + "POLYGONS 3 6\nOFFSETS vtktypeint64\n0 3 6\n"
            + "CONNECTIVITY vtktypeint64\n0 1 2 0 2 3\n",
            "version 5 and later",
            id="version-5-offsets-connectivity",
        ),
        pytest.param(
            "# vtk DataFile Version 3.0\ntitle\nASCII\nDATASET UNSTRUCTURED_GRID\n",
            "only POLYDATA",
            id="unstructured-grid",
        ),
        pytest.param(
            '<?xml version="1.0"?>\n<VTKFile type="PolyData">\n',
            "XML VTK",
            id="xml",
        ),
        pytest.param("OFF\n4 2 0\n", "Not a legacy VTK file", id="not-vtk"),
        pytest.param(
            "# vtk DataFile Version 3.0\ntitle\nASCII\n" + _VTK_POINTS,
            "no DATASET line",
            id="no-dataset",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "VERTICES 1 2\n1 0\n" + _VTK_POLYGONS,
            "VERTICES section",
            id="vertices",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "LINES 1 3\n2 0 1\n" + _VTK_POLYGONS,
            "LINES section",
            id="lines",
        ),
        pytest.param(
            _VTK_HEAD
            + _VTK_POINTS
            + _VTK_POLYGONS
            + "TRIANGLE_STRIPS 1 5\n4 0 1 2 3\n",
            "TRIANGLE_STRIPS section",
            id="triangle-strips",
        ),
        pytest.param(
            _VTK_HEAD + "POINTS 5 double\n" + _TWO_TRIANGLES + _VTK_POLYGONS,
            "fewer points than its POINTS header declares",
            id="fewer-points",
        ),
        pytest.param(
            _VTK_HEAD + "POINTS 4 double\n0 0 0\n1 0 x\n1 2 0\n0 2 3\n" + _VTK_POLYGONS,
            "a coordinate that is not a number",
            id="non-numeric-coordinate",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "POLYGONS 3 12\n3 0 1 2\n3 0 2 3\n",
            "ends before the 12 values",
            id="fewer-values-than-size",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "POLYGONS 3 8\n3 0 1 2\n3 0 2 3\n",
            "declares 3 polygons in 8 values",
            id="fewer-polygons-than-declared",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "POLYGONS 2 8\n3 0 1 2\n4 0 2 3\n",
            "do not add up",
            id="short-polygon-record",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "POLYGONS 2 5\n3 0 1 2\n0\n",
            "polygon 1 of .* has 0 points",
            id="empty-polygon",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "POLYGONS 2 8\n3 0 1 2\n3 0 2 3.5\n",
            "not an integer",
            id="non-integer-index",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + _VTK_POLYGONS + _VTK_POLYGONS,
            "two POLYGONS sections",
            id="two-polygons-sections",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + _VTK_POLYGONS + "CELL_DATA 3\n",
            "CELL_DATA in .* has 3 values for 2 polygons",
            id="cell-data-count",
        ),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + _VTK_POLYGONS + "POINT_DATA 5\n",
            "POINT_DATA in .* has 5 values for 4 points",
            id="point-data-count",
        ),
        pytest.param(_VTK_HEAD + _VTK_POLYGONS, "no POINTS section", id="no-points"),
        pytest.param(
            _VTK_HEAD + _VTK_POINTS + "SPLINES 1\n" + _VTK_POLYGONS,
            "unexpected 'SPLINES'",
            id="unknown-section",
        ),
        pytest.param(
            _VTK_HEAD
            + "FIELD FieldData 1\nnames 1 1 string\nhello world\n"
            + _VTK_POINTS,
            "only numeric FIELD data",
            id="string-field",
        ),
    ],
)
def test_malformed_or_unsupported_vtk_is_refused(
    tmp_path: Path, text: str, message: str
) -> None:
    # A file whose index space is not the one its header declares, whose
    # cells are not polygons alone, or which this reader cannot read is not
    # registered: nothing is written.
    mesh_path = tmp_path / "bad.vtk"
    mesh_path.write_text(text, encoding="utf-8")

    with make_pkg(tmp_path) as pkg:
        with pytest.raises(USAPError, match=message):
            register_mesh_asset(pkg, mesh_path, representation_name="bad")

        assert pkg.list_assets() == []
