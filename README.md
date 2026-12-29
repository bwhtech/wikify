### Wikify

PDFs to Frappe Wiki Spaces/Documents

Read [what Wikify is](docs/what-is-wikify.md) for a tour with screenshots.

### Installation

Wikify needs Frappe 16.66 or later, [Frappe Wiki](https://github.com/frappe/wiki) 3, Python 3.14
and Node 24. Install it with the [bench](https://github.com/frappe/bench) CLI:

```bash
cd $PATH_TO_YOUR_BENCH
bench get-app wiki --branch develop
bench get-app https://github.com/bwhtech/wikify --branch main
bench --site $YOUR_SITE install-app wiki
bench --site $YOUR_SITE install-app wikify
```

Then set an [OpenRouter](https://openrouter.ai) key in **Wikify Settings**. Without a key,
Wikify only reads the text layer of a PDF and does not improve or tag its pages.

### Contributing

[`CLAUDE.md`](CLAUDE.md) explains the code layout and the common commands.
[`specs/`](specs/README.md) holds the product specs.

This app uses [`pre-commit`](https://pre-commit.com/#installation) to format and lint code. Turn it
on for this repository:

```bash
cd apps/wikify
pre-commit install
```

It runs gitleaks, ruff, prettier and eslint.

### CI

- **CI** installs the app and runs the Python and frontend tests on every pull request. It also
  checks the bundle size.
- **Linters** runs pre-commit and the [Frappe Semgrep Rules](https://github.com/frappe/semgrep-rules)
  on every pull request. It runs [pip-audit](https://pypi.org/project/pip-audit/) and
  [gitleaks](https://github.com/gitleaks/gitleaks) on every pull request, on every push to `main`,
  and once a week.
- **E2E** runs the Playwright suite once a week.

### License

mit
