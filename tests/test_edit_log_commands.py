from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from conftest import (
    CITYGML_SCHEMA_FIXTURE,
    make_pkg,
    seed_citygml_concepts,
    write_tiny_las,
)
from usap import (
    USAPPackage,
    apply_annotation_batch_file,
    build_project_package,
    build_project_package_from_file,
    create_synthetic_package,
    register_las_asset,
    SyntheticConfig,
)
from usap.constants import CURRENT_PROFILE_VERSION, USAP_VERSION


TINY_CITYGML = """<?xml version="1.0" encoding="UTF-8"?>
<core:CityModel
    xmlns:core="http://www.opengis.net/citygml/3.0"
    xmlns:gml="http://www.opengis.net/gml/3.2"
    xmlns:con="http://www.opengis.net/citygml/construction/3.0"
    xmlns:bldg="http://www.opengis.net/citygml/building/3.0">
  <core:cityObjectMember>
    <bldg:Building gml:id="building_1">
      <core:boundary>
        <con:RoofSurface gml:id="building_1_roof_1"/>
      </core:boundary>
      <core:boundary>
        <con:WallSurface gml:id="building_1_wall_1"/>
      </core:boundary>
    </bldg:Building>
  </core:cityObjectMember>
</core:CityModel>
"""


def _rows(db_path: Path) -> list[tuple[str, dict[str, Any] | None]]:
    with USAPPackage.open(db_path) as pkg:
        return _rows_of(pkg)


def _rows_of(pkg: USAPPackage) -> list[tuple[str, dict[str, Any] | None]]:
    return [
        (row["operation"], json.loads(row["details_json"] or "null"))
        for row in pkg.conn.execute(
            "SELECT operation, details_json FROM usap_edit_log ORDER BY edit_id"
        )
    ]


def _batch(path: Path, las_path: Path, object_uid: str) -> Path:
    path.write_text(
        json.dumps(
            {
                "annotations": [
                    {
                        "city_object_uid": object_uid,
                        "memberships": [
                            {
                                "asset_uri": str(las_path),
                                "element_indices": [0, 1],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    return path


def _project(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    """A config file: CityGML schema and document, one LAS, one batch."""
    citygml_path = tmp_path / "tiny_city.gml"
    citygml_path.write_text(TINY_CITYGML, encoding="utf-8")

    las_path = tmp_path / "tiny.las"
    write_tiny_las(las_path)

    config = {
        "db_path": str(tmp_path / "project.usap.gpkg"),
        "citygml_schema": str(CITYGML_SCHEMA_FIXTURE),
        "citygml": {"path": str(citygml_path)},
        "las": [{"path": str(las_path)}],
        "annotation_batches": [
            str(_batch(tmp_path / "roof.json", las_path, "building_1_roof_1"))
        ],
    }

    config_path = tmp_path / "project.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    return config_path, config


# ---------------------------------------------------------------------------
# A build is one row
# ---------------------------------------------------------------------------


def test_a_build_is_one_edit_log_row(tmp_path: Path) -> None:
    # The point of the change: a build used to write a row per object, edge,
    # annotation and membership -- thousands for a real city -- that said
    # nothing the config and the batch files do not. The create() defaults
    # included: the build registers them inside its own command.
    config_path, _ = _project(tmp_path)

    result = build_project_package_from_file(config_path)

    rows = _rows(result.db_path)

    assert [operation for operation, _ in rows] == ["build_project_package"]

    details = rows[0][1]

    with USAPPackage.open(result.db_path) as pkg:
        package_iri = pkg.get_package_iri()

    assert details["usap_version"] == USAP_VERSION
    assert details["detailed_log"] is False
    assert details["profile_version"] == CURRENT_PROFILE_VERSION
    assert details["package_iri"] == package_iri
    assert details["config"] == "project.json"
    assert details["validation_level"] == "deep"
    assert details["annotation_batches"] == 1
    assert details["package_totals"] == {
        "accepted_concepts": result.accepted_concept_count,
        "city_objects": 3,
        "annotations": 1,
        "las_assets": 1,
        "mesh_assets": 0,
    }

    # The writes are still accounted for, by kind.
    operations = details["operations"]

    assert operations["register_default_relationship_types"] == 1
    assert operations["create_city_object"] == 3
    assert operations["create_annotation"] == 1


def test_detailed_log_records_each_write_as_well(tmp_path: Path) -> None:
    # Off by default, not gone: with the option on, every write has its row,
    # as before, and the build's row closes the list and counts them.
    config_path, _ = _project(tmp_path)

    result = build_project_package_from_file(config_path, detailed_log=True)

    rows = _rows(result.db_path)
    operation, details = rows[-1]

    assert operation == "build_project_package"
    assert details["detailed_log"] is True
    assert len(rows) - 1 == sum(details["operations"].values())
    assert "build_project_package" not in [op for op, _ in rows[:-1]]


def test_an_update_adds_one_row(tmp_path: Path) -> None:
    # The editing procedure is a command too: one more row, under its own
    # name, whatever the update changed.
    config_path, config = _project(tmp_path)

    build_project_package_from_file(config_path)

    las_path = Path(config["las"][0]["path"])
    config["annotation_batches"].append(
        str(_batch(tmp_path / "wall.json", las_path, "building_1_wall_1"))
    )
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = build_project_package_from_file(config_path, update=True)

    rows = _rows(result.db_path)

    assert [operation for operation, _ in rows] == [
        "build_project_package",
        "update_project_package",
    ]
    assert rows[1][1]["annotation_batches"] == 2
    assert rows[1][1]["package_totals"]["annotations"] == 2


def test_a_failed_update_adds_no_row(tmp_path: Path) -> None:
    # The row is written inside the build's transaction, so a build that
    # rolls back takes its row with it.
    config_path, config = _project(tmp_path)

    build_project_package_from_file(config_path)

    broken = dict(config)
    broken["meshes"] = [
        {"path": str(tmp_path / "missing.ply"), "representation_name": "lod2"}
    ]

    with pytest.raises(FileNotFoundError):
        build_project_package(broken, base_dir=tmp_path, update=True)

    assert [op for op, _ in _rows(Path(config["db_path"]))] == [
        "build_project_package"
    ]


def test_a_synthetic_package_is_one_row(tmp_path: Path) -> None:
    result = create_synthetic_package(
        tmp_path / "synthetic.usap.gpkg",
        config=SyntheticConfig(building_count=3),
    )

    rows = _rows(result.db_path)

    assert [operation for operation, _ in rows] == ["create_synthetic_package"]
    assert rows[0][1]["building_count"] == 3
    assert rows[0][1]["operations"]["create_annotation"] == 9


# ---------------------------------------------------------------------------
# Commands called alone, and the methods around them
# ---------------------------------------------------------------------------


def test_a_command_alone_is_one_row_and_a_method_alone_still_its_own(
    tmp_path: Path,
) -> None:
    # Only commands are summarised. A method called on its own is one write,
    # and keeps its row -- including after a command, which must not leave
    # the counting switched on.
    with make_pkg(tmp_path) as pkg:
        seed_citygml_concepts(pkg)
        pkg.create_city_object(object_uid="carrier")

        assert [op for op, _ in _rows_of(pkg)] == [
            "register_default_relationship_types",
            "load_citygml_schema",
            "create_city_object",
        ]


def test_a_nested_command_writes_no_row_of_its_own(tmp_path: Path) -> None:
    # A batch file runs apply_annotation_batch inside its own command, to name
    # the file: one row, not two.
    las_path = tmp_path / "tiny.las"
    write_tiny_las(las_path)

    with make_pkg(tmp_path) as pkg:
        seed_citygml_concepts(pkg)
        pkg.create_city_object(
            object_uid="roof",
            semantic_class_id=pkg.resolve_semantic_class("RoofSurface"),
        )

        register_las_asset(pkg, las_path)
        before = len(_rows_of(pkg))

        apply_annotation_batch_file(
            pkg, _batch(tmp_path / "batch.json", las_path, "roof")
        )

        rows = _rows_of(pkg)[before:]

    assert [operation for operation, _ in rows] == ["apply_annotation_batch"]
    assert rows[0][1]["batch"] == "batch.json"
    assert rows[0][1]["annotations"] == 1


def test_an_unchanged_rerun_writes_no_row(tmp_path: Path) -> None:
    # Seeding is meant to run on every open. A re-run that changes nothing
    # wrote no row when every write had one, and must not start writing one
    # per open now.
    with make_pkg(tmp_path) as pkg:
        seed_citygml_concepts(pkg)
        seed_citygml_concepts(pkg)

        assert [op for op, _ in _rows_of(pkg)].count("load_citygml_schema") == 1


def test_a_failed_command_leaves_no_row_and_no_counting(tmp_path: Path) -> None:
    with make_pkg(tmp_path) as pkg:
        before = _rows_of(pkg)

        with pytest.raises(RuntimeError):
            with pkg.logged_command("doomed"):
                pkg.create_city_object(object_uid="ghost")
                raise RuntimeError("boom")

        assert _rows_of(pkg) == before
        assert pkg.list_city_objects() == []

        # Counting is off again: the next method alone records its row.
        pkg.create_city_object(object_uid="real")

        assert [op for op, _ in _rows_of(pkg)][-1] == "create_city_object"


def test_detailed_log_is_a_package_setting(tmp_path: Path) -> None:
    # The option for commands that take an open package: set on open(), or
    # on the package, it applies to every command run on it.
    with make_pkg(tmp_path) as pkg:
        pass

    with USAPPackage.open(tmp_path / "pkg.usap.gpkg", detailed_log=True) as pkg:
        result = seed_citygml_concepts(pkg)

        rows = _rows_of(pkg)

    assert rows[-1][0] == "load_citygml_schema"
    assert rows[-1][1]["detailed_log"] is True
    assert [op for op, _ in rows].count("create_semantic_class") == len(
        result.by_uri
    )


# ---------------------------------------------------------------------------
# The version a row records
# ---------------------------------------------------------------------------


def test_usap_version_matches_pyproject() -> None:
    # Every command row records USAP_VERSION, and pyproject.toml's version is
    # the one bumped on release: the two must not drift apart.
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"

    if not pyproject.exists():
        pytest.skip("not running from a checkout")

    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))

    assert data["project"]["version"] == USAP_VERSION
