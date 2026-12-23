from __future__ import annotations

import argparse

import _bootstrap  # noqa: F401  -- puts src/ on sys.path from a checkout

from usap import USAPPackage, apply_annotation_batch_file


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Apply a JSON annotation batch to an existing USAP package."
    )

    parser.add_argument("db")
    parser.add_argument("batch_json")

    parser.add_argument(
        "--replace-existing",
        action="store_true",
    )

    parser.add_argument(
        "--detailed-log",
        action="store_true",
        help=(
            "Record every write in the package's edit log (usap_edit_log), "
            "not only one summary row for the whole batch."
        ),
    )

    args = parser.parse_args()

    with USAPPackage.open(args.db, detailed_log=args.detailed_log) as pkg:
        result = apply_annotation_batch_file(
            pkg,
            args.batch_json,
            replace_existing=args.replace_existing,
        )

        print("Applied annotation batch")
        print("  annotations:", result.annotation_count)
        print("  memberships:", result.membership_count)
        print("  value fields:", result.value_field_count)
        print("  path segments:", result.path_segment_count)

        for item in result.annotations:
            print(
                "  -",
                item.annotation_uid,
                "concept=",
                item.concept,
                "memberships=",
                item.membership_count,
                "value_fields=",
                item.value_field_count,
                "path_segments=",
                item.path_segment_count,
            )

        print()

        report = pkg.validate_report()
        report.print()


if __name__ == "__main__":
    main()