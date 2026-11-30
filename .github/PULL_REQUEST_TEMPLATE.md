## What this changes

<!-- One or two sentences. For a result: which model, quantization and serving settings. -->

## Checklist

For a result:

- [ ] Written with `alb submit` from an unmodified checkout
- [ ] `alb validate` passes
- [ ] `README.md` and `docs/board.svg` are refreshed (`alb readme`)
- [ ] I kept the full run directory in case a maintainer asks for it

For code:

- [ ] `ruff check src tests` and `pytest` pass
- [ ] `alb selftest --harness bare` passes
- [ ] The change does not alter scores, or it bumps the edition
