# Specification

What `pudl_diff` promises about the diffs it produces.
Each item is checked by the tests in `tests/unit/spec/`,
which only look at what a user of the tool sees: the JSON report and the Parquet files of differing rows.
Items the tool doesn't meet yet are tested anyway, and marked as expected failures, which name the change that will fix them.

## Complete and minimal

The same idea applies at every level: to the tables of a dataset, and to the columns and rows of a table.
Each level has an *identity*, which says when two things are the same one, and may have a *value*, which can change.

- A thing whose identity is only on the right was **created**, and one only on the left was **deleted**.
- A thing whose identity is on both sides, with a different value, was **updated**.

A diff is **complete** if every create, delete and update is in it,
and **minimal** if nothing else is: everything in it is a real change.

## Comparing two datasets

- A table's identity is its name.
    Tables have no value at this level, since they are compared by their columns and rows, below.
- The diff of the tables' names is complete and minimal.
- A table that was created or deleted makes the datasets differ.
- A dataset's tables are those its `datapackage.json` lists.
    A listed table without a Parquet file fails to compare,
    and a Parquet file it doesn't list isn't part of the dataset.
    *(Not yet: tables are currently found from the Parquet files.)*

## Comparing two tables with the same name

### Columns

- A column's identity is its name, and its value is its dtype, including the values of an enum.
- The diff of the columns is complete and minimal.

### Primary key

- A table's primary key is a list of column names, from its `datapackage.json`.
- A change to it is reported, like a change to the columns.
    *(Not yet: only the left dataset's primary key is read.)*

### Rows

- Rows are compared over the *comparable* columns: those with the same name and the same dtype on both sides.
    A column that was created, deleted or changed its dtype is left out of the row diff, but is still in the column diff.
    *(Not yet: a table without a primary key whose columns changed, or one with a dtype change, isn't compared row by row.)*
- A row's identity is its primary key, if the table has the same primary key on both sides, made of comparable columns.
    Its value is the rest of the row.
- Otherwise, the table is compared as one without a primary key,
    whose rows' identity is the whole row, and which have no value.
    Such a table has no updates: a changed row is a delete and a create.
    Its rows are a *multiset*: the number of copies of a row counts, and their order doesn't.
    *(Not yet, for a table whose primary key changed.)*
- Floating point values within the tolerance (`rtol` and `atol`) are equal.
- The diff of the rows is complete and minimal.
- The order of the rows and the columns doesn't matter.

### Tables too large to compare by row

- If either side of a table has more rows than `max_compare_rows`, the row diff isn't made.
    The report says so, and why, and the table isn't reported as identical, since its rows weren't checked.
    The command line's default is 100 million rows, so that a default comparison is quick; the Python API's is no limit.
