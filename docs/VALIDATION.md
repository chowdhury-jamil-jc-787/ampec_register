# Validation performed on this project

Build validation performed on 2026-08-10 before packaging:

- Python source compilation completed successfully.
- 11 automated tests passed.
- FastAPI OpenAPI schema generated successfully with 21 public paths.
- End-to-end API flow validated with SQLite:
  - admin login;
  - employee creation;
  - employee login;
  - employee check-in;
  - employee check-out;
  - guest registration;
  - guest check-in;
  - guest check-out;
  - audit history retrieval.
- SQLAlchemy production table definitions compiled successfully with the MySQL dialect.

The target cPanel runtime is Python 3.11.13. The packaging environment used a
newer Python runtime, while `pyproject.toml` explicitly targets Python 3.11+
and the source uses no language features newer than Python 3.11.

Production validation still requires the real cPanel `.env`, MySQL database,
actual Ampec GPS coordinates, migrations, and the public `/health/live` smoke
test because those values are intentionally not embedded in source control.
