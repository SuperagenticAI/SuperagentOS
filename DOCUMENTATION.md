# Build and publish the documentation

The repository [README](README.md) is the launch page on GitHub.
[docs/index.md](docs/index.md) is the website home page. Each article is
Markdown. [mkdocs.yml](mkdocs.yml) controls navigation, search and the Material
theme. Styling lives in [extra.css](docs/stylesheets/extra.css). Site
dependencies stay outside the OS package list.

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

The [pull request check](.github/workflows/docs-check.yml) builds the site in
strict mode with read-only repository permissions. It cannot publish to Pages.

The [publication workflow](.github/workflows/docs.yml) runs only on manual
dispatch from `main`. A push, pull request or OS release never deploys the
site. The job uploads only `site/`. It does not build an OS image.

1. Review all content under `docs/`, including downloads and previews. A
   private GitHub repository can have a publicly accessible Pages site.
   Confirm your plan supports Pages and select the intended site visibility
   before deploying. Repository and Actions links still need repository access.
2. Merge the reviewed documentation into the default branch. In **Settings >
   Pages**, select **GitHub Actions** as the publishing source. Restrict the
   `github-pages` environment to `main` and configure reviewers if needed.
3. In **Actions > Publish documentation**, choose **Run workflow** on `main`.
   Follow the deployment URL shown in the result. Test a deep link, the
   terminal images, search for `recursive` and open the hardware checklist.
4. Once the address is stable, add it to the repository description and
   README. The workflow reads the deployed base URL from Pages for the
   sitemap, canonical links, error page and the [social card](docs/brand/launch.png). For a custom domain, configure
   DNS and HTTPS in Pages settings before running the workflow again.

The site uses relative URLs so it can live under a repository path. To
revert a published change, restore the reviewed Markdown on `main` and
dispatch the workflow again.

## Keep the launch pages accurate

- Add each new guide to the navigation. Link guides with relative `.md`
  paths so links work in the checkout and on the site. Link files outside
  `docs/` with relative paths such as `../tools/qa.py`. The [link hook](tools/docs_links.py)
  checks those paths and builds GitHub links. Pages uses `main` until the tag
  matching `VERSION` is in the history of `main`, then pins the links to that tag.
  To preview the tagged links locally set `SAOS_SOURCE_REF=v0.6.0` for the build.
- Check command examples against the matching OS version. Label host,
  guest and QA commands separately. Use synthetic data in screenshots.
- Keep [console illustrations](docs/brand/README.md) distinct from CLI
  captures. The browser setup preview is a design aid only.
- Keep image checks and release evidence tied to the exact tested commit.
  Review the launcher, package lock and client versions when updating a guide.
