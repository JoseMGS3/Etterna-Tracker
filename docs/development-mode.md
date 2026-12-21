# Experimental development mode

Run from the dev branch after installing the development dependencies:

```powershell
.\.venv\Scripts\python.exe scripts\desktop_dev.py --experimental
```

The development launcher enables Recommended, Personal Performance Model, Library validation, MinaCalc diagnostics, and R33 Sessions in a source build. The default experimental database is separate from the public preview. To reuse an existing development database, pass `--db` with its path (close the other Tracker instance first). Existing R33 artifacts may be required. Select and pin the validated MinaCalc executable in Settings if using Native 527. The engine is not included in the public portable build.

Without `--experimental` or when packaged, the public feature restrictions remain active. Native rating shadow checks are manual; the ordinary published rating is unchanged.
