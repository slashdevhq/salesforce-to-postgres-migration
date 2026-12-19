# Suggest a change

Corrections are welcome, especially from people who have done a move like this.

Open an issue with:

1. What should change
2. Why, with an example
3. For facts about Salesforce, a link to Salesforce's own **public** page

**Please don't post** real export files, even with the names removed, or screenshots of a live Salesforce account. Change the values by hand until nothing real is left.

## Changing the code

The scripts use only Python's standard library. Run the tests before you open a pull request:

```bash
python3 -m unittest discover -s tests
```

If you change `make_sample.py`, run it and commit the new sample files too.

If you change `postgres/` or the list of fields in `migrate.py`, run this as well. You need Docker:

```bash
sh postgres/check.sh
```

`check.py` has its own list of fields on purpose. When you add a field, add it in both files.
