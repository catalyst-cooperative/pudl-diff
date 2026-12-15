# Specification

We want to diff:

- which tables are in a dataset
- which columns are in each table
- what the primary keys are
- the actual data within each table

All the diffs need to be clean for two datasets to be marked identical.

This interface is tested in `tests/unit/spec`.

NOTE 2026-12-14: Because we're writing this spec post-hoc, the current code differs from the spec - these are marked as `xfail` tests.

## Properties of the diffs

Every element at each level has an *identity* and sometimes a *value*.
If we list out the identity/value pairs that are left-only and right-only, we get creates, updates, and deletes:

- **create**: identity is only on the right.
- **delete**: identity is only on the left.
- **update**: identity is on both sides, and its value differs.

Every level of diff needs to be **complete** and **minimal**:

**Complete** means that we don't miss any changes - we can use the diff to get from the left side to the right side.

**Minimal** means that we don't have any *extra* changes - there's nothing we can take away from either side while still maintaining completeness.

If we have the full artifacts for left and right, plus the left-only & right-only listings, we can test these properties as:

Complete: `left - left_only + right_only == right`
Minimal: `intersection(left_only, right_only) == {}`

## Datasets

We diff the table listings of two separate datasets.
NOTE 2026-12-14: currently, a diff here doesn't count for "is_identical".

We use each dataset's `datapackage.json` as the source for the table listings to compare.
NOTE 2026-12-14: currently, we just look at whatever Parquet files are around.

- A table's identity is its name.
- A table has no value.

## Tables with the same name

We can only diff tables with the same name.
We diff the column definitions, the primary key definition, and the rows themselves.
Each diff is complete and minimal.

### Columns

- A column's identity is its name.
- A column's value is its dtype, including any enum values stored in Parquet.

NOTE 2026-12-14: currently, the report only has the names of created and deleted columns, not their dtypes, so you can't rebuild the right side's columns from the diff.

### Primary key

NOTE 2026-12-14: we hand-wave this right now, only reading the left dataset's primary key definition, so we don't do any diffing here.

The primary key is just a subset of the columns:

- A primary key column's identity is its name.
- A primary key column has no value, since we don't need to double-check the dtype.

### Rows

If both sides have the same primary key:

- a row's identity is its key
- its value is the rest of the row

Otherwise, a row's identity is the whole row and it has no value,
i.e., we can have creates & deletes but never updates.

NOTE 2026-12-14: in the event that the PK changed, we currently just use the left PK; instead, we should be treating it as a non-PK table

- Rows are compared over the *comparable* columns: those with the same name and dtype on both sides.
    The others are only in the column diff.
    - NOTE 2026-12-14: currently, we only do this for PK tables where columns were created or deleted.
        In non-PK tables, any created or deleted column means we skip the row diff entirely.
        Columns whose dtype changed don't get left out:
        - if Polars can compare the two dtypes (e.g. int to float), we compare
        - if not (e.g. string to int) we skip the row diff entirely
- Floats within the tolerance (`rtol` and `atol`) are equal.
- The order of the rows and columns doesn't matter.

### Too many rows

We have a `max_compare_rows` flag to skip large tables when we are in a hurry.

If either side has more rows than `max_compare_rows`, then we don't run the row diff, but the report notes that and the tables aren't marked identical.
