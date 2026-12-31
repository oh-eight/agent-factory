Create an ACID toy database in Odin that supports transactions and four primitives: put, get, delete and scan.

It is one program in one repository and ships as one pull request. `make` builds `./toydb` and `make test` runs the tests; both already work on the empty program in the repository. Use only Odin's own core library.

`./toydb <path>` opens the database stored in the single file at `<path>`, creating it when it is missing, then reads commands from standard input, one per line, and answers each on standard output before it reads the next. At the end of input it drops the transactions still open and exits 0. Several transactions can be open at the same time, each under a name the user picks:

- `begin <tx>` answers `ok`
- `put <tx> <key> <value>` answers `ok`
- `get <tx> <key>` answers `value <value>`, or `none` when the key does not exist
- `delete <tx> <key>` answers `ok`, also when the key does not exist
- `scan <tx> <from> <to>` answers one `row <key> <value>` line per key, from `<from>` up to but not including `<to>`, in byte order, then `end`
- `commit <tx>` answers `ok`, or `conflict` when the transaction cannot be committed
- `abort <tx>` answers `ok`

A transaction name or key is 1 to 256 bytes with no spaces. A value is the rest of the line after one space: 1 to 65536 bytes, and it may contain spaces. After commit, conflict or abort the name is free to use again.

Acceptance criteria:

1. The four primitives work inside a transaction as described above. A transaction sees its own writes.
2. Atomic: a commit applies all of a transaction's writes or none of them. An abort, a conflict, the end of input or a crash before the commit leaves no trace of it.
3. Isolated: every read in a transaction sees the database as it was at its begin, plus its own writes. The transactions that commit leave the database, and saw the data, as if they had run one at a time in some order; one that cannot fit such an order gets `conflict` at commit. Transactions that touch different data, and transactions that only read, never get `conflict`.
4. Durable: once commit answers `ok`, the data survives killing the process at any moment, and a power cut.
5. Damaged files: when the end of the file was cut off in the middle of a write, opening it keeps every complete commit, drops the incomplete one, and new commits work. When earlier data is damaged, opening prints an error on standard error and exits 1 without changing the file; it never returns wrong data or silently loses commits.
6. Misuse is safe: an unknown command, wrong arguments, an unknown transaction, or a begin for a name already open answers one line starting with `error ` and changes nothing, and the program carries on. Opening a file that another running toydb has open prints an error on standard error and exits 1, and the first one is not affected. A wrong command line prints the usage on standard error and exits 2.

Out of scope: a network server, SQL, access from several processes at once, shrinking the file, and Windows.
