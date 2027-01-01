# Tests with a database

## First: which database is this?

Look at the address that the tests use before you run them, and never print the password in it.
Another computer's address, or a name such as `prod` or `live`, means stop: report NOT VERIFIABLE and ask.
A test that clears tables does it to whatever it is connected to.

## Fresh data

- Each test file has a database or schema of its own, so that files can run together.
- Make one ready database with all tables and the basic data, and copy it for each file.
  A copy takes a fraction of the time of running all migrations again. In PostgreSQL: `CREATE DATABASE x TEMPLATE ready`.
- Inside a file, roll back a transaction or delete what the test made.
- Test the migrations once, in a test of their own.
- Data has unique names, so that a crashed run does not disturb the next one.
- Delete left-over test databases by their prefix and age, and nothing else.

## Settings only for throwaway servers

A server that holds only test data needs no safety on disk.
In PostgreSQL `fsync=off`, `synchronous_commit=off` and `full_page_writes=off`, with its data in memory, make tests with many writes clearly faster.
Never suggest this for a server that holds anything else.

## Worth a test

- What the database itself guarantees: unique, required, related rows, deleting with everything below.
- Two writers at the same time, where money, stock or a counter is involved.
- The number of queries for a list: it must not grow with the number of rows.
- Nothing, one row, many rows, and the edge of a page.
