# LotLens

LotLens is a Python/SQLite proof of concept for electronic assembly quality teams. Given one suspect component lot, it calculates a documented scope across production splits, merges and rework. It keeps three separate categories: confirmed descendants, incomplete provenance, and no observed link.

```sh
python -m lotlens --db case.sqlite3 demo --html result.html
python -m lotlens --db case.sqlite3 scope FAULTY-CAP-203 --csv scope.csv
python -m lotlens --db case.sqlite3 upstream LINE-0000/UNIT-B-0000
python -m unittest discover -v
```

The offline report is self-contained. The drill used 400,000 synthetic units and matched a separate arithmetic oracle: 18,200 confirmed descendants, 14,300 units under missing-lineage review, 367,500 with no observed link. No real company or customer records, no permission to release inventory, and no production performance guarantee.
