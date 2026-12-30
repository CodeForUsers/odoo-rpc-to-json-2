# Contributing

Thank you for helping improve this module.

## Branches

Work on the branch that matches the Odoo series: `16.0`, `17.0` or `18.0`. Do not mix view syntax or manifest versions across series.

## Changes

- Keep the public REST contract aligned with Odoo 19 `/json/2` unless a documented exception is required.
- Add or update tests for behaviour changes.
- Update `README.md` and `CHANGELOG.md` when the contract, security model or installation steps change.
- Use an Odoo-style commit header: `[TAG] odoo_rpc_to_json_2: imperative summary`.

## Tests

```bash
./odoo-bin -d your_test_db -i odoo_rpc_to_json_2 --test-enable --stop-after-init --workers=0
```

GitHub Actions runs the same module tests on each version branch.

## Security reports

See [SECURITY.md](SECURITY.md). Do not file public issues for vulnerabilities.
