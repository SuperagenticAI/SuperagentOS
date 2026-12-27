# Build and publish the documentation

The configured GitHub Pages destination is
[https://superagenticai.github.io/SuperagentOS/](https://superagenticai.github.io/SuperagentOS/).
The [README](README.md#documentation) links to the Markdown guides on GitHub.
Edit [docs/index.md](docs/index.md) for the site home page,
[mkdocs.yml](mkdocs.yml) for navigation and search, and
[extra.css](docs/stylesheets/extra.css) for styling. Site dependencies stay
outside the OS package list.

## Local preview

From the repository root, use a Python 3.12 virtual environment.

```sh
python3 -m venv .venv-docs
. .venv-docs/bin/activate
python -m pip install -r requirements-docs.txt
python -m mkdocs build --strict
python -m mkdocs serve --dev-addr 127.0.0.1:8000
```

Open [the local site](http://127.0.0.1:8000/) and check the dark and light
themes, search and mobile navigation. The static output goes into `site/`.
Serve it over HTTP so the search worker and directory links can load. To
inspect an unpacked site archive, run `python3 -m http.server 8000 --bind 127.0.0.1`
from the directory containing `index.html`.

## Publish on GitHub Pages

### First deployment

1. Review the files under `docs/`, including downloads and previews. Pages can
   publish these files publicly even when the repository is private. Access to
   a private repository still requires permission.
2. In **Settings > Pages > Build and deployment**, set **Source** to
   **GitHub Actions**. Private repositories need a plan that supports Pages.
3. In **Actions > Publish documentation**, choose **Run workflow** on `main`.
   Confirm that the **deploy** job succeeded. Open the site, search for
   `recursive` and follow a result. Check that the terminal images load on
   the first VM guide.

### Subsequent updates

The [publication workflow](.github/workflows/docs.yml) runs on pushes to
`main` that change `docs/**`, `overrides/**`, `mkdocs.yml`, `tools/docs_links.py`,
`requirements-docs.txt` or the workflow itself. Before Pages is enabled,
these pushes build the site and skip deployment. Once enabled, the workflow
checks the destination and uploads only `site/`. To revert a published change,
restore the previous Markdown on `main`.

The separate [pull request check](.github/workflows/docs-check.yml) is disabled.
To run the same strict build locally with the project path, use

```sh
SAOS_DOCS_URL=https://superagenticai.github.io/SuperagentOS/ python -m mkdocs build --strict
```

The sitemap, canonical links and [social card](docs/brand/launch.png) use
this address. Keep the capital letters and the trailing slash in `/SuperagentOS/`.

## Keep the launch pages accurate

- Add each new guide to the navigation. Link guides with relative `.md`
  paths so links work in the checkout and on the site. Link files outside
  `docs/` with relative paths such as `../tools/qa.py`. The [link hook](tools/docs_links.py)
  checks those paths and builds GitHub links. Pages uses `main` until the tag
  matching `VERSION` is in the history of `main`, then pins the links to that tag.
  After tagging a release, run **Publish documentation** on `main` to refresh
  the links. Pushing a tag alone does not trigger deployment.
  To preview the tagged links locally set `SAOS_SOURCE_REF=v0.6.1` for the build.
- Check command examples against the matching OS version. Label host,
  guest and QA commands separately. Use synthetic data in screenshots.
- Keep [console illustrations](docs/brand/README.md) distinct from CLI
  captures. The browser setup preview is a design aid only.
- Keep image checks and release evidence tied to the exact tested commit.
  Review the launcher, package lock and client versions when updating a guide.
